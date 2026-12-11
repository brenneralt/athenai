"""Testes de integração da sincronização do cofre via outbox (Lote A, fase A3).

Banco e cofre em `tmp_path` — nunca `storage/athenai.db` nem o cofre real.
Cobrem: idempotência do enfileiramento, validação que previne
`IntegrityError`, conclusão com `processed_at` + arquivo no cofre, falha com
retry/backoff, teto de `max_tentativas`, resgate de órfãos, não reprocessar
`done`, `last_sync_at` só em rodada sem falhas, `resumo_fila` e
reexportação byte a byte igual.
"""

from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

import athenai.vault.sincronizar as mod_sync
from athenai.core.database import Base, make_engine, make_session_factory
from athenai.core.models import VaultConfig, VaultSyncOutbox
from athenai.questions.models import Question
from athenai.vault.config import obter_config
from athenai.vault.sincronizar import (
    atraso_backoff,
    enfileirar,
    processar_pendentes,
    recuperar_orfaos,
    resumo_fila,
    sincronizar,
)

HOJE = date(2026, 11, 28)
#: "Agora + 1 dia": simula tempo passando para vencer o backoff em testes.
FUTURO = datetime.now(timezone.utc) + timedelta(days=1)


@pytest.fixture()
def db(tmp_path):
    engine = make_engine(tmp_path / "sync.db")
    Base.metadata.create_all(engine)
    Sessao = make_session_factory(engine)
    with Sessao() as sessao:
        yield sessao, Sessao


def _criar_questao(sessao, **campos) -> Question:
    dados = dict(
        banca="FGV",
        ano=2023,
        orgao="IBGE",
        cargo="Recenseador",
        disciplina="Português",
        assunto="Crase",
        enunciado="Assinale a alternativa correta.",
        gabarito="A",
        origem="importado",
    )
    dados.update(campos)
    questao = Question(**dados)
    sessao.add(questao)
    sessao.commit()
    return questao


def _contar(sessao) -> int:
    return int(
        sessao.scalar(select(func.count()).select_from(VaultSyncOutbox)) or 0
    )


def _buscar(sessao, item_id: int) -> VaultSyncOutbox:
    item = sessao.get(VaultSyncOutbox, item_id)
    assert item is not None, f"linha {item_id} sumiu da fila"
    return item


# ------------------------------------------------------- enfileirar


def test_enfileirar_e_idempotente(db):
    sessao, _ = db
    primeiro = enfileirar(sessao, entity_type="questao", entity_id=42)
    segundo = enfileirar(sessao, entity_type="questao", entity_id=42)

    assert primeiro.id == segundo.id
    assert _contar(sessao) == 1
    assert primeiro.idempotency_key == "upsert:questao:42"
    assert primeiro.status == "pending"
    assert primeiro.attempts == 0

    # Operação diferente = chave diferente = outra linha
    enfileirar(sessao, entity_type="questao", entity_id=42, operation="delete")
    assert _contar(sessao) == 2


def test_chave_unica_viola_integrity_e_validacao_previne(db):
    sessao, _ = db
    original = enfileirar(sessao, entity_type="questao", entity_id=1)

    # A constraint UNIQUE existe e dispara IntegrityError no INSERT direto...
    duplicado = VaultSyncOutbox(
        entity_type="questao",
        entity_id=1,
        operation="upsert",
        payload={},
        idempotency_key="upsert:questao:1",
        status="pending",
        attempts=0,
    )
    sessao.add(duplicado)
    with pytest.raises(IntegrityError):
        sessao.commit()
    sessao.rollback()

    # ...mas o enfileiramento valida a chave antes de gravar: nunca chega lá.
    devolvido = enfileirar(sessao, entity_type="questao", entity_id=1)
    assert devolvido.id == original.id
    assert _contar(sessao) == 1

    # Operação fora do CHECK: ValueError claro, nada gravado.
    with pytest.raises(ValueError, match="opera"):
        enfileirar(sessao, entity_type="questao", entity_id=9, operation="update")
    assert _contar(sessao) == 1


def test_enfileirar_rearma_failed_preservando_tentativas(db):
    sessao, _ = db
    item = enfileirar(sessao, entity_type="erro", entity_id=7)
    item.status = "failed"
    item.attempts = 5
    item.last_error = "RuntimeError: cofre em disco cheio"
    sessao.commit()

    de_novo = enfileirar(sessao, entity_type="erro", entity_id=7)
    assert de_novo.id == item.id
    assert de_novo.status == "pending"  # rearma…
    assert de_novo.attempts == 5  # …mas não zera a memória da falha
    assert de_novo.last_error == "RuntimeError: cofre em disco cheio"
    assert _contar(sessao) == 1


# ------------------------------------------------------- processar


def test_processamento_conclui_grava_processed_at_e_arquivo(db, tmp_path):
    sessao, _ = db
    questao = _criar_questao(sessao)
    item = enfileirar(sessao, entity_type="questao", entity_id=questao.id)
    vault = tmp_path / "cofre"

    resumo = processar_pendentes(sessao, vault, hoje=HOJE)

    assert resumo["processados"] == 1
    assert resumo["falhas"] == 0
    assert resumo["restantes"] == 0

    depois = _buscar(sessao, item.id)
    assert depois.status == "done"
    assert depois.processed_at is not None
    assert depois.last_error is None

    arquivo = (
        vault / "AthenAI" / "Questoes" / "portugues" / "crase"
        / f"questao-{questao.id}.md"
    )
    assert arquivo.exists(), f"faltou {arquivo}"
    assert "Gabarito: **A**" in arquivo.read_text(encoding="utf-8")


def test_falha_incrementa_tentativas_e_volta_pendente(db, tmp_path, monkeypatch):
    sessao, _ = db
    item = enfileirar(sessao, entity_type="questao", entity_id=1)

    def boom(*_args, **_kwargs):
        raise RuntimeError("cofre indisponível")

    monkeypatch.setattr(mod_sync, "exportar_vault", boom)
    resumo = processar_pendentes(sessao, tmp_path / "cofre")

    assert resumo["falhas"] == 1
    assert resumo["processados"] == 0

    depois = _buscar(sessao, item.id)
    assert depois.status == "pending"  # volta para a fila
    assert depois.attempts == 1
    assert "cofre indisponível" in (depois.last_error or "")
    assert "RuntimeError" in (depois.last_error or "")
    assert depois.processed_at is None


def test_falha_repetida_vira_failed_e_para_de_tentar(db, tmp_path, monkeypatch):
    sessao, _ = db
    item = enfileirar(sessao, entity_type="questao", entity_id=1)
    chamadas: list[int] = []

    def sempre_falha(*_args, **_kwargs):
        chamadas.append(1)
        raise RuntimeError("falha sempre")

    monkeypatch.setattr(mod_sync, "exportar_vault", sempre_falha)
    max_tentativas = 2

    primeira = processar_pendentes(
        sessao, tmp_path / "cofre", max_tentativas=max_tentativas, agora=FUTURO
    )
    assert primeira["falhas"] == 1
    assert _buscar(sessao, item.id).attempts == 1

    segunda = processar_pendentes(
        sessao, tmp_path / "cofre", max_tentativas=max_tentativas, agora=FUTURO
    )
    assert segunda["falhas"] == 1
    falho = _buscar(sessao, item.id)
    assert falho.status == "failed"
    assert falho.attempts == max_tentativas

    # Teto atingido: mais uma rodada (mesmo com tempo passado) não tenta.
    terceira = processar_pendentes(
        sessao, tmp_path / "cofre", max_tentativas=max_tentativas, agora=FUTURO
    )
    assert terceira["processados"] == 0
    assert terceira["falhas"] == 0
    assert terceira["restantes"] == 0
    assert len(chamadas) == max_tentativas  # exportação não foi chamada de novo
    assert _buscar(sessao, item.id).attempts == max_tentativas


def test_backoff_bloqueia_retry_imediato(db, tmp_path, monkeypatch):
    assert atraso_backoff(0) == timedelta(0)
    assert atraso_backoff(1) == timedelta(seconds=60)
    assert atraso_backoff(2) == timedelta(seconds=120)
    assert atraso_backoff(10) == timedelta(seconds=60 * 2**9)

    sessao, _ = db
    item = enfileirar(sessao, entity_type="questao", entity_id=1)

    def boom(*_args, **_kwargs):
        raise RuntimeError("cofre indisponível")

    monkeypatch.setattr(mod_sync, "exportar_vault", boom)

    primeira = processar_pendentes(sessao, tmp_path / "cofre")
    assert primeira["falhas"] == 1

    # Mesmo instante: backoff ainda ativo → não reprocessa.
    segunda = processar_pendentes(sessao, tmp_path / "cofre")
    assert segunda["falhas"] == 0
    assert segunda["pulados_backoff"] == 1
    assert _buscar(sessao, item.id).attempts == 1

    # Tempo passou → tenta de novo (e falha de novo).
    terceira = processar_pendentes(sessao, tmp_path / "cofre", agora=FUTURO)
    assert terceira["falhas"] == 1
    assert _buscar(sessao, item.id).attempts == 2


def test_done_nao_reprocessado(db, tmp_path, monkeypatch):
    sessao, _ = db
    questao = _criar_questao(sessao)
    item = enfileirar(sessao, entity_type="questao", entity_id=questao.id)
    chamadas: list[int] = []
    exportar_real = mod_sync.exportar_vault

    def espiao(*args, **kwargs):
        chamadas.append(1)
        return exportar_real(*args, **kwargs)

    monkeypatch.setattr(mod_sync, "exportar_vault", espiao)

    primeira = processar_pendentes(sessao, tmp_path / "cofre", hoje=HOJE)
    assert primeira["processados"] == 1
    processado_em = _buscar(sessao, item.id).processed_at
    assert processado_em is not None

    segunda = processar_pendentes(sessao, tmp_path / "cofre", hoje=HOJE)
    assert segunda["processados"] == 0
    assert segunda["falhas"] == 0
    assert segunda["pulados_backoff"] == 0
    assert len(chamadas) == 1  # exportação não rodou de novo
    assert _buscar(sessao, item.id).processed_at == processado_em


# ------------------------------------------------------- órfãos e resumo


def test_recuperar_orfaos_devolve_processing_para_pending(db):
    sessao, _ = db
    item = enfileirar(sessao, entity_type="questao", entity_id=1)
    item.status = "processing"  # processo caiu no meio do claim
    sessao.commit()

    resgatados = recuperar_orfaos(sessao)
    assert resgatados == 1

    depois = _buscar(sessao, item.id)
    assert depois.status == "pending"
    # A interrupção consome uma tentativa (documentado no módulo).
    assert depois.attempts == 1
    assert "órfão" in (depois.last_error or "")

    # Nada órfão agora: segunda chamada não acha nada.
    assert recuperar_orfaos(sessao) == 0


def test_resumo_fila_contabiliza_por_status(db):
    sessao, _ = db
    enfileirar(sessao, entity_type="questao", entity_id=1)
    enfileirar(sessao, entity_type="erro", entity_id=2)

    feito = enfileirar(sessao, entity_type="assunto", entity_id=3)
    feito.status = "done"
    feito.processed_at = datetime.now(timezone.utc)

    falho = enfileirar(sessao, entity_type="conceito_fraco", entity_id=4)
    falho.status = "failed"
    falho.attempts = 5

    em_curso = enfileirar(sessao, entity_type="material", entity_id=5)
    em_curso.status = "processing"
    sessao.commit()

    assert resumo_fila(sessao) == {
        "pending": 2,
        "processing": 1,
        "done": 1,
        "failed": 1,
        "total": 5,
    }


# ------------------------------------------------------- sincronizar


def test_sincronizar_atualiza_last_sync_somente_sem_falhas(
    db, tmp_path, monkeypatch
):
    sessao, _ = db
    config = obter_config(sessao)
    assert config.last_sync_at is None

    exportar_real = mod_sync.exportar_vault
    falhar = {"on": True}

    def espiao(*args, **kwargs):
        if falhar["on"]:
            raise RuntimeError("cofre indisponível")
        return exportar_real(*args, **kwargs)

    monkeypatch.setattr(mod_sync, "exportar_vault", espiao)
    enfileirar(sessao, entity_type="questao", entity_id=1)

    # Rodada com falha: last_sync_at NÃO pode dizer que deu certo.
    com_falha = sincronizar(sessao, tmp_path / "cofre", hoje=HOJE)
    assert com_falha["falhas"] == 1
    assert com_falha["last_sync_at"] is None
    assert sessao.get(VaultConfig, 1).last_sync_at is None

    # Rodada limpa (backoff vencido com tempo simulado): atualiza.
    falhar["on"] = False
    limpa = sincronizar(
        sessao, tmp_path / "cofre", hoje=HOJE, agora=FUTURO
    )
    assert limpa["falhas"] == 0
    assert limpa["processados"] == 1
    assert sessao.get(VaultConfig, 1).last_sync_at is not None


def test_sincronizar_resgata_orfaos_e_processa(db, tmp_path):
    sessao, _ = db
    questao = _criar_questao(sessao)
    item = enfileirar(sessao, entity_type="questao", entity_id=questao.id)
    item.status = "processing"  # caiu antes de concluir
    sessao.commit()

    # `agora` no futuro: o resgate consome 1 tentativa e o backoff medido
    # desde `created_at` já venceu (é o caso real de reinício depois de
    # um tempo; a tentativa imediata é coberta no teste de backoff).
    resumo = sincronizar(sessao, tmp_path / "cofre", hoje=HOJE, agora=FUTURO)

    assert resumo["orfaos"] == 1
    assert resumo["processados"] == 1
    assert resumo["falhas"] == 0
    assert _buscar(sessao, item.id).status == "done"
    assert (
        tmp_path / "cofre" / "AthenAI" / "Questoes" / "portugues" / "crase"
        / f"questao-{questao.id}.md"
    ).exists()


def test_segunda_rodada_nao_reescreve_cofre(db, tmp_path):
    sessao, _ = db
    questao = _criar_questao(sessao)
    item = enfileirar(sessao, entity_type="questao", entity_id=questao.id)
    vault = tmp_path / "cofre"

    primeira = sincronizar(sessao, vault, hoje=HOJE)
    assert primeira["processados"] == 1

    arquivos = sorted(vault.rglob("*.md"))
    assert arquivos
    snapshot = {a: a.read_bytes() for a in arquivos}

    # Mesma entidade de novo: chave já concluída → não reenfileira.
    de_novo = enfileirar(sessao, entity_type="questao", entity_id=questao.id)
    assert de_novo.id == item.id
    assert de_novo.status == "done"
    assert _contar(sessao) == 1

    segunda = sincronizar(sessao, vault, hoje=HOJE)
    assert segunda["processados"] == 0
    assert segunda["falhas"] == 0
    assert segunda["restantes"] == 0

    depois = {a: a.read_bytes() for a in sorted(vault.rglob("*.md"))}
    assert depois == snapshot  # byte a byte igual, nada reescrito
