"""Serviço de importação de editais: PDF → NoticeVersion → Knowledge Engine.

Coordena duas regras que já existem, sem reimplementar nenhuma delas:

- `contests.edital.importar_edital` — idempotente por SHA-256 (9.2);
- `knowledge.ingestion.ingest_file` — chunking + índice FTS5 (Fase 3).

Contrato honesto (ADR-006):

- o edital é gravado ANTES do acervo: se a indexação falhar, o edital
  continua lá e a falha fica registrada no `Document.error_message`;
- nada de ID numérico na interface — a chave é o slug da identificação;
- o resultado devolve estados lidos do banco (`indexado`/`pendente`/
  `falhou`, `extraido`/`pendente`/`falhou`), nunca pressupostos.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from athenai.contests import edital as mod_edital
from athenai.contests.models import NoticeVersion
from athenai.knowledge.ingestion import ingest_file
from athenai.knowledge.models import Document, DocumentStatus

logger = logging.getLogger(__name__)

# Estados do acervo (Knowledge Engine) reportados ao usuário.
ACEVRO_INDEXADO = "indexado"
ACEVRO_PENDENTE = "pendente"
ACEVRO_FALHOU = "falhou"
ACEVRO_AUSENTE = "ausente"  # nem chegou a tentar

# Estados da extração estruturada (Edital Analyzer) nesta etapa.
EXTRACAO_NAO_SOLICITADA = "nao_solicitada"
EXTRACAO_ESCANEADO = "escaneado"  # OCR é pré-condição, não é falha do modelo
EXTRACAO_FALHOU = "falhou"


class ErroEnvio(Exception):
    """Falha ao preparar o envio (identificação/SLUG inválido)."""


@dataclass
class ResultadoEnvio:
    """O que aconteceu, de fato, com o PDF enviado."""

    versao: NoticeVersion
    ja_conhecido: bool
    documento: Document | None
    acervo: str = ACEVRO_AUSENTE
    acervo_detalhe: str | None = None
    extracao: str = EXTRACAO_NAO_SOLICITADA
    extracao_detalhe: str | None = None
    mensagens: list[str] = field(default_factory=list)


def chave_de_identificacao(texto: str) -> str:
    """Slug estável da identificação (minúsculo, sem acento, sem travessia).

    É a chave do edital — um identificador legível, nunca um ID numérico
    (ADR-006). Ex.: "IBGE — Recenseador 2026" → "ibge-recenseador-2026".
    """
    normalizado = unicodedata.normalize("NFKD", texto or "")
    sem_acento = "".join(c for c in normalizado if not unicodedata.combining(c))
    sujo = re.sub(r"[^a-z0-9]+", "-", sem_acento.lower()).strip("-")
    return sujo[:80] or "edital"


def _estado_acervo(db: Session, hash_sha256: str) -> tuple[str, Document | None, str | None]:
    """Lê o estado REAL do documento no acervo (nenhuma suposição)."""
    doc = db.scalars(
        select(Document).where(Document.file_hash == hash_sha256)
    ).first()
    if doc is None:
        return ACEVRO_AUSENTE, None, None
    if doc.status == DocumentStatus.READY:
        return ACEVRO_INDEXADO, doc, None
    if doc.status == DocumentStatus.ERROR:
        return ACEVRO_FALHOU, doc, (doc.error_message or "falha ao processar")[:300]
    return ACEVRO_PENDENTE, doc, None


def enviar_edital(
    db: Session,
    caminho: Path | str,
    *,
    chave: str,
    identificacao: str | None = None,
    nome_original: str | None = None,
    conhecimento: bool = True,
    extrair: bool = False,
    escrever: Callable[[str], None] = print,
) -> ResultadoEnvio:
    """Importa o PDF e (opcional) indexa no acervo e extrai a estrutura.

    - idempotente: mesmo hash devolve a versão existente sem duplicar;
    - `conhecimento=False` apenas cadastra o edital (estado `ausente`);
    - `extrair=True` só tem efeito quando o PDF tem texto extraível e a
      extração ainda não foi feita; a falha do provedor nunca desfaz o
      import — fica em `falhou` com o motivo.
    """
    caminho = Path(caminho)
    if not caminho.is_file():
        raise ErroEnvio(f"arquivo não encontrado: {caminho}")
    if not chave.strip():
        raise ErroEnvio("identificação do edital é obrigatória")

    ident = (identificacao or "").strip()[:200] or None

    resultado = mod_edital.importar_edital(db, caminho, chave=chave)
    versao = resultado.versao
    mensagens: list[str] = []

    # Rótulo exibido (nunca o ID). Na 1ª versão vem do envio; numa
    # retificação sem rótulo novo, herda o da versão anterior.
    if ident:
        versao.identificacao = ident
    elif not versao.identificacao:
        anterior = db.scalars(
            select(NoticeVersion)
            .where(NoticeVersion.chave == chave, NoticeVersion.id != versao.id)
            .order_by(NoticeVersion.versao.desc())
        ).first()
        versao.identificacao = anterior.identificacao if anterior else None
    if nome_original and not versao.nome_original:
        versao.nome_original = str(nome_original)[:255]

    # Persiste o edital ANTES do acervo: uma falha de indexação nunca
    # apaga o que já foi importado.
    db.commit()

    resultado_out = ResultadoEnvio(
        versao=versao,
        ja_conhecido=resultado.ja_conhecido,
        documento=None,
        mensagens=mensagens,
    )
    if resultado.ja_conhecido:
        mensagens.append(
            f"PDF idêntico já importado — {versao.chave} v{versao.versao} (sem duplicar)"
        )
    else:
        esc = " · PDF escaneado (OCR necessário)" if versao.escaneado else ""
        mensagens.append(
            f"Importado: {versao.chave} v{versao.versao} · {len(versao.texto_por_pagina)} página(s){esc}"
        )

    # --- Knowledge Engine (Fase 3) -------------------------------------
    if conhecimento:
        try:
            # `ingest_file` faz commit interno (chunking + FTS5).
            ingest_file(db, str(caminho), notice_version_id=versao.id)
        except Exception as erro:  # noqa: BLE001 - falha honesta, sem derrubar o import
            try:
                db.commit()  # grava o estado ERROR que `process_document` marcou
            except Exception:  # noqa: BLE001 - transação corrompida: descarta
                db.rollback()
            # Tentamos e falhou: `ausente` seria mentira (só vale para
            # `conhecimento=False`). A linha pode nem ter sido criada.
            _, doc, _ = _estado_acervo(db, versao.hash_sha256)
            resultado_out.documento = doc
            resultado_out.acervo = ACEVRO_FALHOU
            resultado_out.acervo_detalhe = str(erro)[:300]
            mensagens.append(f"Acervo: falhou — {resultado_out.acervo_detalhe}")
        else:
            estado, doc, detalhe = _estado_acervo(db, versao.hash_sha256)
            resultado_out.documento = doc
            resultado_out.acervo = estado
            resultado_out.acervo_detalhe = detalhe
            if estado == ACEVRO_INDEXADO:
                total = doc.total_chunks if doc else 0
                mensagens.append(f"Acervo: indexado ({total} trecho(s) no FTS5)")
            elif estado == ACEVRO_FALHOU:
                mensagens.append(f"Acervo: falhou — {detalhe}")
            elif estado == ACEVRO_PENDENTE:
                mensagens.append("Acervo: documento criado, aguardando processamento")

    # --- Extração estruturada (Edital Analyzer) ------------------------
    if extrair:
        if versao.escaneado:
            resultado_out.extracao = EXTRACAO_ESCANEADO
            resultado_out.extracao_detalhe = "PDF escaneado — OCR é pré-condição da extração"
            mensagens.append(f"Extração: {resultado_out.extracao_detalhe}")
        elif versao.extracao_estado == "conferido":
            resultado_out.extracao = "conferido"
            mensagens.append("Extração: já revisada e conferida (inalterada)")
        else:
            try:
                from athenai.contests.analisador import (
                    ErroExtracao,
                    extrair_edital,
                    registrar_extracao,
                )
                from athenai.llm.gateway import ModelGateway
                from athenai.llm.provedores import criar_provedores_padrao

                gateway = ModelGateway(provedores=criar_provedores_padrao())
                extracao, resposta = extrair_edital(gateway, versao)
                registrar_extracao(db, versao, extracao, origem="gateway")
                db.commit()
                resultado_out.extracao = "extraido"
                mensagens.append(
                    "Extração: concluída "
                    f"({resposta.tokens_entrada}+{resposta.tokens_saida} tokens, "
                    f"{len(extracao.alertas)} alerta(s))"
                )
            except Exception as erro:  # noqa: BLE001 - provedor ausente é estado, não erro fatal
                db.rollback()
                db.refresh(versao)
                motivo = str(erro)[:300]
                logger.warning(
                    "extração falhou (etapa: edital_analyzer) %s v%s: %s",
                    versao.chave, versao.versao, erro,
                )
                resultado_out.extracao = EXTRACAO_FALHOU
                resultado_out.extracao_detalhe = motivo
                # Estado vira `falhou` de verdade — nunca pendente eterno
                # após timeout/queda. `conferido` é revisão humana e não é
                # sobrescrito por falha do provedor. O motivo vai para a
                # auditoria (GEMINI 8) junto com o estado.
                if versao.extracao_estado != "conferido":
                    from athenai.core.audit import registrar_auditoria

                    versao.extracao_estado = EXTRACAO_FALHOU
                    registrar_auditoria(
                        db,
                        ator="sistema",
                        acao="edital_extracao_falhou",
                        entrada={
                            "chave": versao.chave,
                            "versao": versao.versao,
                            "etapa": "extracao",
                            "motivo": motivo,
                        },
                        reversivel=True,
                    )
                    db.commit()
                    mensagens.append(
                        f"Extração: falhou — {motivo} "
                        "(estado 'falhou' registrado; tentar de novo não duplica)"
                    )
                else:
                    mensagens.append(f"Extração: falhou — {motivo}")

    for linha in mensagens:
        escrever(linha)
    return resultado_out
