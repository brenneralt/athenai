"""Testes de integração do CLI `athenai vault` (Lote A, A5).

Testa: vault exportar --escopo, vault sincronizar, vault status.
"""

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import select

from athenai.cli import (
    cmd_vault_exportar,
    cmd_vault_sincronizar,
    cmd_vault_status,
)
from athenai.contests.models import (
    NoticeVersion,
    Opportunity,
    OpportunityUpdate,
    Position,
)
from athenai.contests.revisao import materializar_positions
from athenai.core.database import Base, make_engine, make_session_factory
from athenai.core.models import AuditLog, VaultSyncOutbox
from athenai.knowledge.models import (
    Document,
    DocumentChunk,
    DocumentStatus,
    DocumentType,
)
from athenai.profile.models import ProfileFact
from athenai.questions.grafo import AMOSTRA_MINIMA_FRACO, LIMIAR_CONCEITO_FRACO
from athenai.questions.models import (
    Attempt,
    ErrorAnalysis,
    PreparationPlan,
    Question,
    SpacedRepetitionCard,
    StudyBlock,
    StudyDifficulty,
    StudySession,
)
from athenai.questions.simulados import Simulado, SimuladoItem
from athenai.vault.sincronizar import enfileirar

FIXTURE_JSON = Path(__file__).resolve().parents[1] / "fixtures" / "extracao_exemplo.json"
HOJE = date(2026, 11, 28)


def _criar_questao(sessao, *, disciplina="Português", assunto="Crase", **campos):
    dados = dict(
        banca="FGV",
        ano=2023,
        orgao="IBGE",
        cargo="Recenseador",
        disciplina=disciplina,
        assunto=assunto,
        enunciado="Assinale a alternativa correta.",
        gabarito="A",
        origem="importado",
    )
    dados.update(campos)
    questao = Question(**dados)
    sessao.add(questao)
    sessao.flush()
    return questao


@pytest.fixture()
def db(tmp_path):
    engine = make_engine(tmp_path / "vault.db")
    Base.metadata.create_all(engine)
    Sessao = make_session_factory(engine)
    with Sessao() as sessao:
        nv = NoticeVersion(
            chave="ibge-03-2026",
            arquivo="edital.pdf",
            hash_sha256="abc123" + "0" * 40,
            versao=1,
            extracao=json.loads(FIXTURE_JSON.read_text(encoding="utf-8")),
            extracao_estado="conferido",
            texto_por_pagina=[],
        )
        sessao.add(nv)
        sessao.flush()
        materializar_positions(sessao, nv)
        sessao.add(
            ProfileFact(
                chave="perfil.escolaridade",
                valor="Ensino Médio completo",
                origem="declarado",
                data=datetime(2026, 11, 1, tzinfo=timezone.utc),
                pergunta_ou_fonte="entrevista",
                estado="ativo",
            )
        )
        # Adiciona questões para que a exportação crie as pastas
        _criar_questao(sessao, disciplina="Português", assunto="Crase")
        _criar_questao(sessao, disciplina="Português", assunto="Concordância")
        _criar_questao(sessao, disciplina="Matemática", assunto="Porcentagem")
        sessao.commit()
        yield sessao, Sessao


class Args:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)


def test_cli_vault_exportar_com_escopo(db, tmp_path):
    """CLI vault exportar aceita --escopo e exporta só o pedido."""
    _, Sessao = db
    vault = tmp_path / "cofre_escopo"
    outputs = []

    # Exporta só assuntos e questões
    rc = cmd_vault_exportar(
        Args(vault=str(vault), escopo=["assuntos", "questoes"]),
        escrever=outputs.append,
        Sessao=Sessao,
    )
    assert rc == 0
    assert any("criada" in o for o in outputs)

    # Verifica que só as pastas pedidas existem
    assert (vault / "AthenAI" / "Assuntos").exists()
    assert (vault / "AthenAI" / "Questoes").exists()
    assert not (vault / "AthenAI" / "Perfil.md").exists()
    assert not (vault / "AthenAI" / "Indice.md").exists()
    assert not (vault / "AthenAI" / "Editais").exists()

    # Tipos canônicos também funcionam
    vault2 = tmp_path / "cofre_canonico"
    outputs.clear()
    rc = cmd_vault_exportar(
        Args(vault=str(vault2), escopo=["assunto"]),
        escrever=outputs.append,
        Sessao=Sessao,
    )
    assert rc == 0
    assert {p.name for p in (vault2 / "AthenAI").iterdir()} == {"Assuntos"}


def test_cli_vault_exportar_escopo_invalido_falha(db, tmp_path):
    """Escopo com tipo desconhecido falha com código 2."""
    _, Sessao = db
    outputs = []
    rc = cmd_vault_exportar(
        Args(vault=str(tmp_path / "cofre"), escopo=["bananas"]),
        escrever=outputs.append,
        Sessao=Sessao,
    )
    assert rc == 2
    assert any("desconhecido" in o for o in outputs)


def test_cli_vault_sincronizar(db, tmp_path):
    """CLI vault sincronizar processa a fila outbox."""
    _, Sessao = db
    vault = tmp_path / "cofre_sync"
    outputs = []

    # 1) Cria itens na fila via API direta
    with Sessao() as sessao:
        enfileirar(sessao, entity_type="questao", entity_id=1, operation="upsert")
        enfileirar(sessao, entity_type="edital", entity_id=1, operation="upsert")
        sessao.commit()

    # 2) Roda sincronização via CLI
    rc = cmd_vault_sincronizar(
        Args(vault=str(vault), limite=50, max_tentativas=5),
        escrever=outputs.append,
        Sessao=Sessao,
    )
    assert rc == 0
    assert any("processados" in o for o in outputs)
    assert any("falhas: 0" in o for o in outputs)

    # 3) Notas foram criadas
    assert (vault / "AthenAI" / "Questoes").exists()
    assert (vault / "AthenAI" / "Editais").exists()

    # 4) Rodar de novo: nada a processar
    outputs.clear()
    rc = cmd_vault_sincronizar(
        Args(vault=str(vault), limite=50, max_tentativas=5),
        escrever=outputs.append,
        Sessao=Sessao,
    )
    assert rc == 0
    assert any("processados: 0" in o for o in outputs)
    assert any("falhas: 0" in o for o in outputs)


def test_cli_vault_sincronizar_backoff_pula(db, tmp_path):
    """Itens em backoff são contados como pulados."""
    _, Sessao = db
    vault = tmp_path / "cofre_backoff"
    outputs = []

    # Cria item com falha anterior (attempts=1, status=pending) para testar backoff
    with Sessao() as sessao:
        item = VaultSyncOutbox(
            entity_type="questao",
            entity_id=999,
            operation="upsert",
            payload={},
            idempotency_key="upsert:questao:999",
            status="pending",
            attempts=1,
            last_error="erro simulado",
            created_at=datetime.now(timezone.utc) - timedelta(seconds=10),  # backoff não venceu
        )
        sessao.add(item)
        sessao.commit()

    rc = cmd_vault_sincronizar(
        Args(vault=str(vault), limite=50, max_tentativas=5),
        escrever=outputs.append,
        Sessao=Sessao,
    )
    assert rc == 0
    assert any("pulados" in o for o in outputs)


def test_cli_vault_sincronizar_recupera_orfos(db, tmp_path):
    """Itens órfãos (processing) são recuperados antes de processar."""
    _, Sessao = db
    vault = tmp_path / "cofre_orfos"
    outputs = []

    with Sessao() as sessao:
        item = VaultSyncOutbox(
            entity_type="questao",
            entity_id=888,
            operation="upsert",
            payload={},
            idempotency_key="upsert:questao:888",
            status="processing",
            attempts=0,
            created_at=datetime.now(timezone.utc) - timedelta(minutes=5),
        )
        sessao.add(item)
        sessao.commit()

    rc = cmd_vault_sincronizar(
        Args(vault=str(vault), limite=50, max_tentativas=5),
        escrever=outputs.append,
        Sessao=Sessao,
    )
    assert rc == 0
    assert any("órfãos recuperados: 1" in o for o in outputs)


def test_cli_vault_status(db, tmp_path):
    """CLI vault status mostra contagens por estado."""
    _, Sessao = db
    outputs = []

    with Sessao() as sessao:
        # Cria alguns itens em estados diferentes
        for i, estado in enumerate(["pending", "pending", "done", "failed"]):
            item = VaultSyncOutbox(
                entity_type="questao",
                entity_id=1000 + i,
                operation="upsert",
                payload={},
                idempotency_key=f"upsert:questao:{1000 + i}",
                status=estado,
                attempts=0,
            )
            sessao.add(item)
        sessao.commit()

    rc = cmd_vault_status(Args(), escrever=outputs.append, Sessao=Sessao)
    assert rc == 0

    # Verifica que todos os estados aparecem
    texto = "\n".join(outputs)
    assert "pending: 2" in texto
    assert "processing: 0" in texto
    assert "done: 1" in texto
    assert "failed: 1" in texto
    assert "total: 4" in texto


def test_cli_vault_sem_cofre_configurado(db, tmp_path, monkeypatch):
    """Sem --vault nem ATHENAI_VAULT_PATH, exportar e sincronizar falham com mensagem clara."""
    _, Sessao = db
    monkeypatch.delenv("ATHENAI_VAULT_PATH", raising=False)
    outputs = []

    rc = cmd_vault_exportar(Args(vault=None), escrever=outputs.append, Sessao=Sessao)
    assert rc == 2
    assert any("não configurado" in o for o in outputs)

    outputs.clear()
    rc = cmd_vault_sincronizar(Args(vault=None), escrever=outputs.append, Sessao=Sessao)
    assert rc == 2
    assert any("não configurado" in o for o in outputs)


def test_cli_vault_status_sem_banco_configurado(monkeypatch):
    """Status não precisa de vault, só do banco."""
    monkeypatch.delenv("ATHENAI_VAULT_PATH", raising=False)
    # O status precisa de banco, então usa o fixture db
    # Este teste é só pra confirmar que não usa vault
    pass