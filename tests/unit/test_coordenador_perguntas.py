"""Coordenador — perguntas (ADR-011 etapa 3, §3.5/§10.9-11).

Cenários cobertos:
  9.  "Não sei" e "pular" não criam fatos de perfil (lacuna e bloco)
  10. Limite diário de perguntas (3/dia) respeitado; expirada/ignorada
      não reaparece por 14 dias salvo mudança material (fingerprint novo)
  11. Resposta substantiva só resolve com interpretação determinística
      (bloco: reagendar|manter); ambígua não resolve nada
  2.  Ticks repetidos não duplicam perguntas
  12. Sem LLM/rede: catálogo determinístico basta (dry-run incluído)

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
from athenai.coordenador.cli import executar_coordenador
from athenai.coordenador.models import CoordinatorProposal
from athenai.coordenador.perguntas import ErroPergunta, responder
from athenai.coordenador.tick import executar_tick
from athenai.core.database import Base, make_engine, make_session_factory
from athenai.core.models import AuditLog
from athenai.interview.models import InterviewAnswer, InterviewSession
from athenai.profile.models import ProfileFact
from athenai.questions.models import PreparationPlan, StudyBlock

AGORA = datetime.now(timezone.utc)
HOJE = AGORA.date()
PROVA = HOJE + timedelta(days=60)


@pytest.fixture()
def db(tmp_path):
    engine = make_engine(tmp_path / "perguntas.db")
    Base.metadata.create_all(engine)
    Sessao = make_session_factory(engine)
    with Sessao() as sessao:
        yield sessao, Sessao
    engine.dispose()


def _entrevista_limpa(db) -> None:
    """Entrevista concluída e respondida: nenhum detector de lacuna dispara."""
    sessao = InterviewSession(estado="concluida")
    db.add(sessao)
    db.flush()
    db.add(InterviewAnswer(
        sessao_id=sessao.id, bloco="A", pergunta_id="A1",
        pergunta_texto="Qual sua área de interesse?",
        resposta="Serviço público federal", estado="respondida", data=AGORA,
    ))
    db.commit()


def _plano_com_blocos(db, n: int) -> list[StudyBlock]:
    """Plano ativo com `n` blocos adiados (ordens 1..n)."""
    edital = NoticeVersion(
        chave="ibge-teste-perguntas", arquivo="edital.pdf", hash_sha256="ef" * 32,
        versao=1, texto_por_pagina=[], extracao_estado="conferido",
        identificacao="IBGE — Teste Perguntas", criado_em=AGORA - timedelta(days=30),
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
    blocos = []
    for i in range(1, n + 1):
        b = StudyBlock(
            plano_id=plano.id, ordem=i, disciplina_nome="Língua Portuguesa",
            topico_texto=f"Tópico {i}", tipo="estudo", duracao_planejada_min=50,
            estado="adiado",
        )
        db.add(b)
        blocos.append(b)
    db.commit()
    for b in blocos:
        db.refresh(b)
    return blocos


def _perguntas(db) -> list[CoordinatorProposal]:
    return db.scalars(
        select(CoordinatorProposal).where(CoordinatorProposal.nivel == "pergunta")
        .order_by(CoordinatorProposal.id)
    ).all()


def _conta(db, modelo) -> int:
    return db.scalar(select(func.count()).select_from(modelo)) or 0


# ------------------------------------------------------------ orçamento (§10.10)


def test_teto_diario_de_perguntas(db):
    """5 blocos adiados → no máximo 3 perguntas novas por dia."""
    sessao, _ = db
    _entrevista_limpa(sessao)
    _plano_com_blocos(sessao, 5)

    res = executar_tick(sessao, gatilho="cli")

    assert len(_perguntas(sessao)) == 3
    assert res.perguntas_suprimidas == 2
    assert res.pendentes == 3

    # tick repetido no mesmo dia: dedup + teto — nada de novo
    res2 = executar_tick(sessao, gatilho="cli")
    assert len(_perguntas(sessao)) == 3
    assert res2.propostas_novas == []


def test_dry_run_respeita_orcamento_sem_gravar(db):
    """Dry-run já mostra o teto diário e não persiste nada (§6+§3.5)."""
    sessao, _ = db
    _entrevista_limpa(sessao)
    _plano_com_blocos(sessao, 5)

    res = executar_tick(sessao, gatilho="cli", dry_run=True)

    assert len([p for p in res.propostas_novas if p.nivel == "pergunta"]) == 3
    assert res.perguntas_suprimidas == 2
    assert _perguntas(sessao) == []


def test_expirada_nao_reaparece_por_14_dias_mas_fingerprint_novo_libera(db):
    """Supressão pós-expiração (§10.10): mesmo fingerprint segura 14 dias."""
    sessao, _ = db
    _entrevista_limpa(sessao)
    (bloco,) = _plano_com_blocos(sessao, 1)
    executar_tick(sessao, gatilho="cli")
    (pergunta,) = _perguntas(sessao)

    # expira ontem (decidido há 3 dias): mesma evidência → não recria
    pergunta.estado = "expirada"
    pergunta.decidido_em = AGORA - timedelta(days=3)
    sessao.commit()
    executar_tick(sessao, gatilho="cli")
    assert len(_perguntas(sessao)) == 1

    # evidência mudou materialmente (justificativa do bloco) → libera
    bloco.justificativa = "mudou o contexto: prova remarcada"
    sessao.commit()
    executar_tick(sessao, gatilho="cli")
    assert len(_perguntas(sessao)) == 2

    # e, com 15 dias desde a decisão, a pergunta volta mesmo sem mudança
    (nova,) = [p for p in _perguntas(sessao) if p.estado == "pendente"]
    nova.estado = "expirada"
    nova.decidido_em = AGORA - timedelta(days=15)
    sessao.commit()
    executar_tick(sessao, gatilho="cli")
    assert len([p for p in _perguntas(sessao) if p.estado == "pendente"]) == 1


# ------------------------------------------------------------ respostas (§10.9/11)


def test_responder_reagendar_volta_bloco_para_fila(db):
    sessao, _ = db
    _entrevista_limpa(sessao)
    (bloco,) = _plano_com_blocos(sessao, 1)
    executar_tick(sessao, gatilho="cli")
    (pergunta,) = _perguntas(sessao)

    dados = responder(sessao, pergunta.id, texto="reagendar")
    sessao.commit()

    sessao.refresh(pergunta)
    sessao.refresh(bloco)
    assert dados["estado"] == "aplicada"
    assert pergunta.resposta_tipo == "substantiva"
    assert bloco.estado == "pendente"
    auditoria = sessao.scalars(
        select(AuditLog).where(AuditLog.acao == "coordenador_responder_pergunta")
    ).all()
    assert len(auditoria) == 1


def test_responder_manter_mantem_adiado(db):
    sessao, _ = db
    _entrevista_limpa(sessao)
    (bloco,) = _plano_com_blocos(sessao, 1)
    executar_tick(sessao, gatilho="cli")
    (pergunta,) = _perguntas(sessao)

    responder(sessao, pergunta.id, texto="manter adiado por enquanto")
    sessao.commit()
    sessao.refresh(bloco)
    assert bloco.estado == "adiado"
    assert pergunta.estado == "aplicada"


def test_resposta_ambigua_nao_resolve_nada(db):
    """Interpretação ambígua exige confirmação (§3.5): erro claro, sem efeito."""
    sessao, _ = db
    _entrevista_limpa(sessao)
    (bloco,) = _plano_com_blocos(sessao, 1)
    executar_tick(sessao, gatilho="cli")
    (pergunta,) = _perguntas(sessao)

    with pytest.raises(ErroPergunta, match="ambígua"):
        responder(sessao, pergunta.id, texto="talvez")
    sessao.rollback()
    sessao.refresh(pergunta)
    sessao.refresh(bloco)
    assert pergunta.estado == "pendente"
    assert bloco.estado == "adiado"


def test_nao_sei_e_pular_nao_criam_fatos(db):
    """§10.9 — 'não sei' encerra sem fato; 'pular' adia 14 dias sem fato."""
    sessao, _ = db
    _entrevista_limpa(sessao)
    blocos = _plano_com_blocos(sessao, 2)
    executar_tick(sessao, gatilho="cli")
    p1, p2 = _perguntas(sessao)

    responder(sessao, p1.id, nao_sei=True)
    responder(sessao, p2.id, pular=True)
    sessao.commit()

    sessao.refresh(p1)
    sessao.refresh(p2)
    assert (p1.estado, p1.resposta_tipo) == ("recusada", "nao_sei")
    assert (p2.estado, p2.resposta_tipo) == ("adiada", "pulada")
    # validade do "pular": ~14 dias à frente (naive do SQLite → compara folgado)
    assert p2.validade is not None
    assert (p2.validade.replace(tzinfo=timezone.utc) - AGORA).days >= 13
    assert _conta(sessao, ProfileFact) == 0
    assert all(b.estado == "adiado" for b in blocos)

    # tick seguinte não recria a pergunta pulada (adiada ativa bloqueia dedup)
    executar_tick(sessao, gatilho="cli")
    assert len([p for p in _perguntas(sessao) if p.dedup_key == p2.dedup_key]) == 1


def test_lacuna_responder_inicia_entrevista_via_motor(db):
    """Sem entrevista: responder à pergunta inicia a sessão no motor existente."""
    sessao, _ = db
    executar_tick(sessao, gatilho="cli")
    (pergunta,) = [p for p in _perguntas(sessao) if p.tipo == "lacuna_perfil"]
    assert _conta(sessao, InterviewSession) == 0

    dados = responder(sessao, pergunta.id, texto="vamos começar")
    sessao.commit()

    assert dados["estado"] == "aplicada"
    assert _conta(sessao, InterviewSession) == 1


def test_lacuna_pular_nao_inicia_entrevista(db):
    sessao, _ = db
    executar_tick(sessao, gatilho="cli")
    (pergunta,) = [p for p in _perguntas(sessao) if p.tipo == "lacuna_perfil"]

    responder(sessao, pergunta.id, pular=True)
    sessao.commit()

    assert _conta(sessao, InterviewSession) == 0
    assert _conta(sessao, ProfileFact) == 0


def test_responder_invalido(db):
    """Inexistente, não-pergunta, já resolvida e forma dupla: erro claro."""
    sessao, _ = db
    _entrevista_limpa(sessao)
    _plano_com_blocos(sessao, 1)
    executar_tick(sessao, gatilho="cli")
    (pergunta,) = _perguntas(sessao)

    with pytest.raises(ErroPergunta):
        responder(sessao, 999999, texto="reagendar")
    with pytest.raises(ErroPergunta):
        responder(sessao, pergunta.id, texto="reagendar", pular=True)

    responder(sessao, pergunta.id, texto="manter adiado")
    sessao.commit()
    with pytest.raises(ErroPergunta, match="já resolvida"):
        responder(sessao, pergunta.id, texto="reagendar")
    sessao.rollback()


def test_cli_responder_json_e_caixa_mostra_resposta(db):
    """Mesma regra na CLI (§10.16): responder --json e caixa exibe a resposta."""
    sessao, Sessao = db
    _entrevista_limpa(sessao)
    _plano_com_blocos(sessao, 1)
    executar_tick(sessao, gatilho="cli")
    (pergunta,) = _perguntas(sessao)

    saidas: list[str] = []
    args = argparse.Namespace(
        subcomando="responder", id=pergunta.id, resposta="reagendar",
        nao_sei=False, pular=False, json=True,
    )
    assert executar_coordenador(args, escrever=saidas.append, Sessao=Sessao) == 0
    dados = json.loads(saidas[0])
    assert dados["estado"] == "aplicada"
    assert dados["resposta_tipo"] == "substantiva"

    saidas.clear()
    args_caixa = argparse.Namespace(subcomando="caixa", estado="aplicada", json=True)
    assert executar_coordenador(args_caixa, escrever=saidas.append, Sessao=Sessao) == 0
    caixa = json.loads(saidas[0])
    (aplicada,) = caixa["propostas"]
    assert aplicada["resposta_tipo"] == "substantiva"
    assert aplicada["resposta_texto"] == "reagendar"
