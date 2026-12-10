"""Sincronização do cofre Obsidian via outbox (Lote A, fase A3).

Fila curta (`vault_sync_outbox`) processada por **processo curto** chamado
pela CLI (fase A5) ou pela GUI — nunca um serviço residente: sem thread,
loop, Docker, Redis ou Kafka (GEMINI 6.3 e 7). Resiliência a reinício vem
de `recuperar_orfaos`: item preso em `processing` volta para `pending`.

Decisões de design (documentadas para auditoria):

1. **Chave de idempotência**: ``{operation}:{entity_type}:{entity_id}``
   (ex.: ``upsert:questao:42``). Determinística e ≤ 100 caracteres (limite
   da coluna): a mesma mudança cai sempre na mesma linha, então
   `enfileirar` duas vezes não duplica. Com linha já existente o payload
   novo **não** substitui o antigo (primeira escrita vence).

2. **Estados da chave já existente**:
   - `done` → não reenfileira (nada a fazer): o export é idempotente e
     reflete o banco atual. Consequência honesta: uma mudança posterior da
     mesma entidade não gera nova linha por esta chave — a consistência
     volta por exportação completa (`exportar_vault` sem escopo); uma chave
     com sufixo de versão fica para fase futura, se a necessidade aparecer.
   - `pending` → devolve a existente, sem duplicar.
   - `failed` → **rearma** para `pending` **preservando `attempts`** (não
     zera): zerar transformaria cada `enfileirar` num retry infinito
     silencioso e apagaria a memória da falha. Como `attempts` segue
     alto, o backoff continua valendo e a próxima falha re-entra em
     `failed` rápido (tentativa única por rearmação explícita — que só
     acontece quando o chamador acredita que vale tentar de novo).
   - `processing` → devolve como está (outra rodada está com o item).

3. **Backoff** (sem coluna nova — o schema está congelado na migration
   0016): elegível quando ``agora - created_at >= BACKOFF * 2**(attempts-1)``
   segundos; `attempts == 0` é sempre elegível. O `created_at` é âncora
   fixa: entre rodadas distantes a espera já venceu naturalmente — o que
   o backoff bloqueia é retry em rajada logo após uma falha. O teto real
   é `max_tentativas`. `processar_pendentes` aceita `agora` para simular
   tempo em teste.

4. **`delete`**: reexporta o escopo do tipo (o exportador regenera a
   partir do banco). Remover arquivo do cofre é exclusão de dado do
   usuário — nível 3 (GEMINI 12.2) e sem suporte no exportador — e fica
   fora do escopo desta fase; a fila não inventa exclusão que não executa.

5. **`entity_type` sem nota própria** (material, revisao, simulado,
   ciclo, historico): exporta **tudo** (`escopo=None`). Conservador:
   reexportar tudo sempre converge o cofre; escolher escopo errado em
   silêncio seria pior. `entity_type` não é validado contra lista fechada
   (não há CHECK para isso) — só `operation`, contra o CHECK da tabela.

6. **Nunca lançar exceção para fora** em `processar_pendentes`: erro vira
   `last_error` (truncado) e vira contagem em `falhas`. Se nem o registro
   da falha for possível (banco fora), o item fica `processing` e a
   próxima rodada o recupera via `recuperar_orfaos`.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from athenai.core.models import VaultConfig, VaultSyncOutbox
from athenai.vault.config import obter_config
from athenai.vault.exportador import exportar_vault

#: Operações aceitas pelo CHECK `ck_vault_sync_outbox_operation`.
OPERACOES_VALIDAS: frozenset[str] = frozenset({"upsert", "delete"})

#: Teto de caracteres de `last_error` (a coluna é Text; erro gigante só
#: polui a fila e a leitura na GUI).
LIMITE_ERRO = 500

#: Espera mínima após a 1ª falha, em segundos; dobra a cada tentativa
#: (60s, 120s, 240s, 480s... com expoente limitado a 16 ≈ 45 dias).
BACKOFF_BASE_SEGUNDOS = 60
_EXPONENTE_MAXIMO = 16

#: `entity_type` → tipos de nota (canônicos de `exportar_vault`) a
#: reexportar. Ausente do mapa = exportar tudo (ver decisão 5 da docstring).
ESCOPO_POR_ENTIDADE: dict[str, frozenset[str]] = {
    "perfil": frozenset({"perfil"}),
    "edital": frozenset({"edital"}),
    "cargo": frozenset({"cargo"}),
    "plano": frozenset({"plano"}),
    "disciplina": frozenset({"disciplina"}),
    "indice": frozenset({"indice"}),
    "assunto": frozenset({"assunto"}),
    "questao": frozenset({"questao"}),
    "erro": frozenset({"erro"}),
    "conceito_fraco": frozenset({"conceito_fraco"}),
}


# --------------------------------------------------------------- utilitários


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _como_utc(momento: datetime) -> datetime:
    """Normaliza para UTC: o SQLite devolve `DateTime` sem fuso horário."""
    if momento.tzinfo is None:
        return momento.replace(tzinfo=timezone.utc)
    return momento.astimezone(timezone.utc)


def _truncar(mensagem: object, limite: int = LIMITE_ERRO) -> str:
    texto = str(mensagem)
    if len(texto) <= limite:
        return texto
    return texto[: limite - 1] + "…"


def chave_idempotencia(operation: str, entity_type: str, entity_id: int) -> str:
    """Chave determinística: ``{operation}:{entity_type}:{entity_id}``."""
    return f"{operation}:{entity_type}:{entity_id}"


def escopo_para_entidade(entity_type: str) -> Iterable[str] | None:
    """Tipos de nota a reexportar para o `entity_type`; `None` = exportar tudo."""
    return ESCOPO_POR_ENTIDADE.get((entity_type or "").strip().lower())


def atraso_backoff(attempts: int) -> timedelta:
    """Espera exigida antes de reprocessar item com `attempts` falhas.

    Regra (decisão 3 da docstring): 0 tentativas → imediato; depois
    ``BACKOFF_BASE_SEGUNDOS * 2**(attempts - 1)`` desde `created_at`.
    """
    if attempts <= 0:
        return timedelta(0)
    expoente = min(attempts - 1, _EXPONENTE_MAXIMO)
    return timedelta(seconds=BACKOFF_BASE_SEGUNDOS * 2**expoente)


def _backoff_vencido(item: VaultSyncOutbox, agora: datetime) -> bool:
    return agora - _como_utc(item.created_at) >= atraso_backoff(item.attempts)


# --------------------------------------------------------------- enfileirar


def enfileirar(
    db: Session,
    *,
    entity_type: str,
    entity_id: int,
    operation: str = "upsert",
    payload: dict | None = None,
) -> VaultSyncOutbox:
    """Enfileira uma mudança de forma idempotente; devolve a linha da fila.

    Valida `operation` (e demais campos) **antes** de gravar: um valor fora
    do CHECK vira `ValueError` claro, nunca `IntegrityError` crua. A
    existência da `idempotency_key` é verificada antes do INSERT, o que
    impede a violação de unique no fluxo normal (ver decisão 2 da docstring
    para o tratamento de cada estado; a corrida entre duas sessões é
    capturada pelo `IntegrityError` e resolvida devolvendo a linha vencedora).
    """
    if operation not in OPERACOES_VALIDAS:
        raise ValueError(
            f"operação inválida para a fila de sincronização: {operation!r} "
            f"— use uma de {sorted(OPERACOES_VALIDAS)}"
        )
    tipo = str(entity_type or "").strip()
    if not tipo:
        raise ValueError(
            "entity_type vazio — informe o tipo da entidade (ex.: 'questao')"
        )
    try:
        identificador = int(entity_id)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"entity_id inválido: {entity_id!r} — esperado número inteiro"
        ) from exc
    if payload is not None:
        try:
            json.dumps(payload)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"payload não serializável em JSON: {exc}") from exc

    chave = chave_idempotencia(operation, tipo, identificador)
    if len(chave) > 100:
        raise ValueError(
            f"idempotency_key com {len(chave)} caracteres (máx. 100): {chave!r}"
        )

    consulta = select(VaultSyncOutbox).where(VaultSyncOutbox.idempotency_key == chave)
    existente = db.scalar(consulta)
    if existente is not None:
        if existente.status == "failed":
            # Rearmação explícita preservando attempts (decisão 2).
            existente.status = "pending"
            db.commit()
        return existente

    item = VaultSyncOutbox(
        entity_type=tipo,
        entity_id=identificador,
        operation=operation,
        payload=payload or {},
        idempotency_key=chave,
        status="pending",
        attempts=0,
    )
    db.add(item)
    try:
        db.commit()
    except IntegrityError:
        # Corrida: outra sessão inseriu a mesma chave entre a leitura e o
        # commit. Devolve a linha vencedora em vez de propagar o erro.
        db.rollback()
        vencedora = db.scalar(consulta)
        if vencedora is None:
            raise
        return vencedora
    return item


# ------------------------------------------------------- processar pendentes


def _registrar_falha(
    db: Session, item_id: int, exc: BaseException, *, max_tentativas: int
) -> None:
    """`attempts += 1`, `last_error` truncado; `failed` ao chegar no teto.

    Nunca propaga: se até o registro falhar (banco indisponível), o item
    permanece `processing` e `recuperar_orfaos` o resgata na próxima rodada.
    """
    try:
        db.rollback()
        item = db.get(VaultSyncOutbox, item_id)
        if item is None:
            return
        item.attempts += 1
        item.last_error = _truncar(f"{type(exc).__name__}: {exc}")
        item.status = "failed" if item.attempts >= max_tentativas else "pending"
        db.commit()
    except Exception:  # pragma: no cover - última linha de defesa
        try:
            db.rollback()
        except Exception:  # pragma: no cover
            pass


def _tentar_processar(
    db: Session,
    vault: Path | str,
    item: VaultSyncOutbox,
    *,
    hoje: date | None,
    max_tentativas: int,
) -> bool:
    """Reivindica o item, exporta e conclui; `True` = sucesso.

    Qualquer exceção vira `last_error` + contagem de falha; nunca sobe.
    """
    item_id = item.id
    try:
        item.status = "processing"  # claim: sobrevive a crash (vira órfão)
        db.commit()
    except Exception:  # pragma: no cover - banco indisponível
        try:
            db.rollback()
        except Exception:  # pragma: no cover
            pass
        return False

    try:
        exportar_vault(
            db,
            Path(vault),
            hoje=hoje,
            escopo=escopo_para_entidade(item.entity_type),
        )
        # O exportador chama `expire_all`; recarrega antes de concluir.
        concluido = db.get(VaultSyncOutbox, item_id)
        if concluido is None:  # pragma: no cover - linha sumiu no meio
            return False
        concluido.status = "done"
        concluido.processed_at = _utcnow()
        concluido.last_error = None
        db.commit()
        return True
    except Exception as exc:
        _registrar_falha(db, item_id, exc, max_tentativas=max_tentativas)
        return False


def processar_pendentes(
    db: Session,
    vault: Path | str,
    *,
    limite: int = 50,
    max_tentativas: int = 5,
    hoje: date | None = None,
    agora: datetime | None = None,
) -> dict[str, int]:
    """Processa itens `pending` (ordem de `id`) e devolve um resumo.

    - Marca `processing` (claim), exporta com o `escopo` do `entity_type`
      e conclui em `done` com `processed_at`.
    - Falha: `attempts += 1`, `last_error` truncado; com
      `attempts >= max_tentativas` vira `failed`, senão volta a `pending`.
    - Backoff (decisão 3): item cujo tempo de espera não venceu é pulado e
      contado em `pulados_backoff` — conta no `limite` da rodada.
    - Nunca lança exceção para fora: erro vira `last_error`.

    Resumo: `{processados, falhas, pulados_backoff, restantes}` —
    `restantes` = `pending` + `processing` ainda na fila ao fim da rodada.
    """
    momento = _como_utc(agora) if agora is not None else _utcnow()
    pendentes = list(
        db.scalars(
            select(VaultSyncOutbox)
            .where(VaultSyncOutbox.status == "pending")
            .order_by(VaultSyncOutbox.id)
            .limit(limite)
        ).all()
    )

    processados = falhas = pulados = 0
    for item in pendentes:
        try:
            if not _backoff_vencido(item, momento):
                pulados += 1
                continue
            if _tentar_processar(
                db, vault, item, hoje=hoje, max_tentativas=max_tentativas
            ):
                processados += 1
            else:
                falhas += 1
        except Exception:  # pragma: no cover - nunca propaga (contrato)
            try:
                db.rollback()
            except Exception:  # pragma: no cover
                pass
            falhas += 1

    restantes = int(
        db.scalar(
            select(func.count())
            .select_from(VaultSyncOutbox)
            .where(VaultSyncOutbox.status.in_(("pending", "processing")))
        )
        or 0
    )
    return {
        "processados": processados,
        "falhas": falhas,
        "pulados_backoff": pulados,
        "restantes": restantes,
    }


# --------------------------------------------------- resiliência e visão


def recuperar_orfaos(db: Session) -> int:
    """Itens presos em `processing` (processo caiu no meio) voltam a `pending`.

    Uma interrupção **consome uma tentativa** (`attempts += 1` com
    `last_error` explicando): sem isso, um crash recorrente no meio da
    exportação re-tentaria para sempre, imune a `max_tentativas`.
    Devolve quantos itens foram resgatados.
    """
    orfaos = list(
        db.scalars(
            select(VaultSyncOutbox).where(VaultSyncOutbox.status == "processing")
        ).all()
    )
    if not orfaos:
        return 0
    for item in orfaos:
        item.attempts += 1
        item.last_error = _truncar(
            "processo interrompido durante o processamento (órfão recuperado)"
        )
        item.status = "pending"
    db.commit()
    return len(orfaos)


def resumo_fila(db: Session) -> dict[str, int]:
    """Contagens por `status` (+ `total`) — leitura pura para GUI/CLI."""
    linhas = db.execute(
        select(VaultSyncOutbox.status, func.count()).group_by(VaultSyncOutbox.status)
    ).all()
    contagem = {str(estado): int(n) for estado, n in linhas}
    resumo = {
        estado: contagem.get(estado, 0)
        for estado in ("pending", "processing", "done", "failed")
    }
    resumo["total"] = sum(resumo.values())
    return resumo


# ------------------------------------------------------------ orquestração


def sincronizar(db: Session, vault: Path | str, **kw) -> dict[str, Any]:
    """Uma rodada curta de sincronização: órfãos + pendentes + `last_sync_at`.

    Aceita os mesmos kwargs de `processar_pendentes` (`limite`,
    `max_tentativas`, `hoje`, `agora`). `VaultConfig.last_sync_at` só é
    atualizado em rodada **sem falhas** — se algo falhou, a data não pode
    dizer que a sincronização deu certo (4.7, honestidade epistêmica).
    """
    orfaos = recuperar_orfaos(db)
    resumo: dict[str, Any] = processar_pendentes(db, vault, **kw)
    resumo["orfaos"] = orfaos
    if resumo["falhas"] == 0:
        config = obter_config(db)
        config.last_sync_at = _utcnow()
        db.add(config)
        db.commit()
        resumo["last_sync_at"] = config.last_sync_at
    else:
        resumo["last_sync_at"] = None
    return resumo
