"""Coordenador — nível 2 com desfazer condicional (ADR-011 etapa 4, §10.6).

Cenários:
  6.  Desfazer só restaura se nada mudou depois da execução automática;
      alteração posterior nunca é sobrescrita por snapshot antigo.
  14. Falha de ação vira estado honesto, execução parcial auditada.
  16. CLI/GUI executam as mesmas regras (botão Desfazer via CLI).
  +   Pausa global impede a execução nível 2 (§6); detector só dispara
      para bloco adiado há >=7 dias (pergunta vencida sem resposta).

Banco SQLite em tmp_path; nunca o banco real.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select

import athenai.core.models  # noqa: F401
import athenai.profile.models  # noqa: F401
import athenai.interview.models  # noqa: F401
import athenai.contests.models  # noqa: F401
import athenai.questions.models  # noqa: F401
import athenai.knowledge.models  # noqa: F401
import athenai.focus.models  # noqa: F401
import athenai.coordenador.models  # noqa: F401
from athenai.contests.models import NoticeVersion, Position
from athenai.coordenador import execucao, pausa
from athenai.coordenador.cli import executar_coordenador
from athenai.coordenador.execucao import ErroDesfazer, desfazer
from athenai.coordenador.models import CoordinatorProposal
from athenai.coordenador.tick import executar_tick
from athenai.core.database import Base, make_engine, make_session_factory
from athenai.core.models import AuditLog
from athenai.interview.models import InterviewAnswer, InterviewSession
from athenai.questions.models import PreparationPlan, SpacedRepetitionCard, StudyBlock

AGORA = datetime.now(timezone.utc)
HOJE = AGORA.date()
PROVA = HOJE + timedelta(days=60)


@pytest.fixture()
def db(tmp_path):
    engine = make_engine(tmp_path / "nivel2.db")
    Base.metadata.create_all(engine)
    Sessao = make_session_factory(engine)
    with Sessao() as sessao:
        yield sessao, Sessao
    engine.dispose()


def _entrevista_limpa(db) -> None:
    sessao = InterviewSession(estado="concluida")
    db.add(sessao)
    db.flush()
    db.add(InterviewAnswer(
        sessao_id=sessao.id, bloco="A", pergunta_id="A1",
        pergunta_texto="Qual sua área de interesse?",
        resposta="Serviço público federal", estado="respondida", data=AGORA,
    ))
    db.commit()


def _bloco_adiado(db, *, dias_parado: int, justificativa: str | None = "sem tempo") -> StudyBlock:
    edital = NoticeVersion(
        chave="ibge-teste-nivel2", arquivo="edital.pdf", hash_sha256="cd" * 32,
        versao=1, texto_por_pagina=[], extracao_estado="conferido",
        identificacao="IBGE — Teste Nível 2", criado_em=AGORA - timedelta(days=30),
    )
    db.add(edital)
    db.flush()
    pos = Position(notice_version_id=edital.id, nome="Recenseador", origem="declarado",
                   estado_revisao="confirmado")
    db.add(pos)
    db.flush()
    plano = PreparationPlan(
        position_id=pos.id, data_inicio=HOJE, data_prova=PROVA, dias_restantes=60,
        horas_liquidas_total=120, horas_estudo_novo=80, horas_revisao=20,
        horas_simulados=15, horas_folga=5, estado="ativo",
    )
    db.add(plano)
    db.flush()
    bloco = StudyBlock(
        plano_id=plano.id, ordem=1, disciplina_nome="Língua Portuguesa",
        topico_texto="Concordância verbal", tipo="estudo",
        duracao_planejada_min=50, estado="adiado", justificativa=justificativa,
        atualizado_em=AGORA - timedelta(days=dias_parado),
    )
    db.add(bloco)
    db.commit()
    db.refresh(bloco)
    return bloco


def _proposta_nivel2(db) -> CoordinatorProposal:
    return db.scalars(
        select(CoordinatorProposal).where(CoordinatorProposal.nivel == "2")
    ).one()


def test_tick_executa_nivel2_com_snapshot(db):
    """Bloco adiado há 8 dias: reagenda automático, snapshot completo, sem pergunta."""
    sessao, _ = db
    _entrevista_limpa(sessao)
    bloco = _bloco_adiado(sessao, dias_parado=8)

    res = executar_tick(sessao, gatilho="cli")

    proposta = _proposta_nivel2(sessao)
    sessao.refresh(bloco)
    assert res.executadas_nivel_2 == 1
    assert proposta.estado == "aplicada"
    assert bloco.estado == "pendente"
    snap = proposta.dados_desfazer
    assert snap["entidade"] == "study_block"
    assert snap["estado_anterior"] == "adiado"
    assert snap["justificativa_anterior"] == "sem tempo"
    assert snap["estado_aplicado"] == "pendente"
    assert snap["atualizado_em_apos"]
    # nenhuma pergunta criada para este bloco (nível 2 cobre o caso)
    perguntas = sessao.scalars(
        select(CoordinatorProposal).where(CoordinatorProposal.nivel == "pergunta")
    ).all()
    assert [p for p in perguntas if p.dedup_key == f"bloco_adiado:{bloco.id}"] == []
    auditoria = sessao.scalars(
        select(AuditLog).where(AuditLog.acao == "coordenador_executar_nivel_2")
    ).all()
    assert len(auditoria) == 1


def test_bloco_adiado_recente_so_vira_pergunta(db):
    """Adiado há 2 dias: pergunta (etapa 3), nada de execução nível 2."""
    sessao, _ = db
    _entrevista_limpa(sessao)
    bloco = _bloco_adiado(sessao, dias_parado=2)

    res = executar_tick(sessao, gatilho="cli")

    sessao.refresh(bloco)
    assert res.executadas_nivel_2 == 0
    assert bloco.estado == "adiado"
    assert sessao.scalar(select(func.count()).select_from(CoordinatorProposal).where(
        CoordinatorProposal.nivel == "2")) == 0


def test_desfazer_restaura_quando_nada_mudou(db):
    """§10.6 caminho feliz: volta ao snapshot exato, proposta desfeita."""
    sessao, _ = db
    _entrevista_limpa(sessao)
    bloco = _bloco_adiado(sessao, dias_parado=9)
    executar_tick(sessao, gatilho="cli")
    proposta = _proposta_nivel2(sessao)

    dados = desfazer(sessao, proposta.id)
    sessao.commit()

    sessao.refresh(bloco)
    sessao.refresh(proposta)
    assert dados["estado"] == "desfeita"
    assert bloco.estado == "adiado"
    assert bloco.justificativa == "sem tempo"
    assert proposta.estado == "desfeita"


def test_desfazer_recusa_quando_usuario_alterou_depois(db):
    """§10.6 conflito: alteração posterior NUNCA é sobrescrita pelo snapshot."""
    sessao, _ = db
    _entrevista_limpa(sessao)
    bloco = _bloco_adiado(sessao, dias_parado=9)
    executar_tick(sessao, gatilho="cli")
    proposta = _proposta_nivel2(sessao)

    # usuário mexe no bloco depois da execução automática
    bloco.justificativa = "decidi adiar de novo, com outro motivo"
    sessao.commit()

    with pytest.raises(ErroDesfazer, match="mudou depois"):
        desfazer(sessao, proposta.id)
    sessao.rollback()

    sessao.refresh(bloco)
    sessao.refresh(proposta)
    assert bloco.justificativa == "decidi adiar de novo, com outro motivo"
    assert bloco.estado == "pendente"          # execução automática intacta
    assert proposta.estado == "aplicada"       # não marcada como desfeita


def test_desfazer_invalido(db):
    sessao, _ = db
    _entrevista_limpa(sessao)
    # proposta nível 1 aplicada (cartão vencido) não é desfazível aqui
    sessao.add(SpacedRepetitionCard(
        escopo_tipo="questao", escopo_id=1, escopo_chave="questao:1",
        proxima_revisao=HOJE - timedelta(days=2), ultima_qualidade=4,
    ))
    sessao.commit()
    executar_tick(sessao, gatilho="cli")

    with pytest.raises(ErroDesfazer):
        desfazer(sessao, 999999)
    n1 = sessao.scalars(
        select(CoordinatorProposal).where(CoordinatorProposal.nivel == "1")
    ).one()
    assert n1.estado == "aplicada"
    with pytest.raises(ErroDesfazer, match="nível 2"):
        desfazer(sessao, n1.id)
    sessao.rollback()


def test_pausa_impede_execucao_nivel_2(db):
    """§6: pausa ativa barreira antes de qualquer ação autônoma."""
    sessao, _ = db
    _entrevista_limpa(sessao)
    bloco = _bloco_adiado(sessao, dias_parado=10)
    pausa.pausar(sessao, motivo="teste")
    sessao.commit()

    res = executar_tick(sessao, gatilho="cli")

    sessao.refresh(bloco)
    assert res.resultado == "pausada"
    assert bloco.estado == "adiado"
    assert sessao.scalar(select(func.count()).select_from(CoordinatorProposal)) == 0
    # defesa em profundidade: chamada direta do executor também não age
    proposta = CoordinatorProposal(
        run_id=1, tipo="bloco_adiado", nivel="2", estado="pendente",
        titulo="x", justificativa="y", evidencias=[],
        acao={"tipo": "reagendar_bloco_adiado", "params": {"bloco_id": bloco.id}},
        dedup_key=f"bloco_adiado_reagendar:{bloco.id}", fingerprint="f" * 32,
    )
    # run_id=1 não existe (tick pausado não criou run nosso): cria mínimo
    from athenai.coordenador.models import CoordinatorRun

    run = CoordinatorRun(gatilho="cli", resultado="ok")
    sessao.add(run)
    sessao.flush()
    proposta.run_id = run.id
    sessao.add(proposta)
    sessao.commit()
    saida = execucao.executar_proposta_nivel_2(sessao, proposta)
    assert saida["estado"] == "pendente"  # pausado: não executa nem falha
    sessao.refresh(bloco)
    assert bloco.estado == "adiado"


def test_cli_desfazer_json(db):
    sessao, Sessao = db
    _entrevista_limpa(sessao)
    _bloco_adiado(sessao, dias_parado=8)
    executar_tick(sessao, gatilho="cli")
    proposta = _proposta_nivel2(sessao)

    saidas: list[str] = []
    args = argparse.Namespace(subcomando="desfazer", id=proposta.id, json=True)
    assert executar_coordenador(args, escrever=saidas.append, Sessao=Sessao) == 0
    dados = json.loads(saidas[0])
    assert dados["estado"] == "desfeita"
    assert dados["estado_restaurado"] == "adiado"
