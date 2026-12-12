"""Coordenador de estudos (ADR-011, etapa 1) — cenários de aceitação.

Cenários cobertos por este arquivo (§10 do ADR-011):

  1.  Tick sem pendências termina corretamente e registra a execução
  2.  Dois ticks consecutivos não duplicam propostas
  3.  Dry-run não altera plano, perfil, revisões nem registros de domínio
  8.  Proposta com evidências obsoletas é reavaliada (fingerprint novo) ou
      marcada como obsoleta — nunca executada silenciosamente
  12. Sem LLM e sem rede, detectores e tick continuam funcionando
  16. CLI expõe JSON que a GUI consome (mesmos serviços, sem regra duplicada)

Testes de migration (cenário 17) ficam em
`tests/integration/test_migracao_coordenador.py`.

Nenhum teste toca `storage/athenai.db`: banco SQLite em tmp_path.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import socket
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import func, select

import athenai.core.models  # noqa: F401  (registra as tabelas na Base)
import athenai.profile.models  # noqa: F401
import athenai.interview.models  # noqa: F401
import athenai.contests.models  # noqa: F401
import athenai.questions.models  # noqa: F401
import athenai.knowledge.models  # noqa: F401
import athenai.focus.models  # noqa: F401
import athenai.coordenador.models  # noqa: F401
from athenai.contests.models import NoticeVersion, Position
from athenai.core.database import Base, make_engine, make_session_factory
from athenai.coordenador import tick as mod_tick
from athenai.coordenador.cli import executar_coordenador
from athenai.coordenador.detectores import (
    PropostaSugerida,
    construir_retrato,
    detectar_tudo,
)
from athenai.coordenador.models import (
    CoordinatorProposal,
    CoordinatorRun,
)
from athenai.coordenador.tick import (
    ErroCoordenador,
    caixa_de_entrada,
    executar_tick,
    fingerprint_evidencias,
)
from athenai.interview.models import InterviewAnswer, InterviewSession
from athenai.questions.models import (
    PreparationPlan,
    SpacedRepetitionCard,
    StudyBlock,
)

AGORA = datetime.now(timezone.utc)
HOJE = AGORA.date()
PROVA = HOJE + timedelta(days=60)


@pytest.fixture()
def db(tmp_path):
    """Sessão em banco temporário (nunca o arquivo real)."""
    engine = make_engine(tmp_path / "coordenador.db")
    Base.metadata.create_all(engine)
    Sessao = make_session_factory(engine)
    with Sessao() as sessao:
        yield sessao
    engine.dispose()


# ---------------------------------------------------------------- helpers


def _limpo(db) -> None:
    """Estado sem pendências: entrevista respondida e mais nada relevante."""
    sessao = InterviewSession(estado="concluida")
    db.add(sessao)
    db.flush()
    db.add(
        InterviewAnswer(
            sessao_id=sessao.id,
            bloco="A",
            pergunta_id="A1",
            pergunta_texto="Qual sua área de interesse?",
            resposta="Serviço público federal",
            estado="respondida",
            data=AGORA,
        )
    )
    db.commit()


def _card(db, *, vencida: bool, escopo_id: int = 1) -> SpacedRepetitionCard:
    card = SpacedRepetitionCard(
        escopo_tipo="questao",
        escopo_id=escopo_id,
        escopo_chave=f"questao:{escopo_id}",
        proxima_revisao=HOJE - timedelta(days=3) if vencida else HOJE + timedelta(days=5),
        ultima_qualidade=4,
    )
    db.add(card)
    db.commit()
    db.refresh(card)
    return card


def _bloco(db, *, estado_plano: str = "ativo", estado_bloco: str = "adiado") -> StudyBlock:
    """Cadeia real de FKs: NoticeVersion → Position → PreparationPlan → StudyBlock."""
    edital = NoticeVersion(
        chave="ibge-teste-coordenador",
        arquivo="edital.pdf",
        hash_sha256="cd" * 32,
        versao=1,
        texto_por_pagina=[],
        extracao_estado="conferido",
        identificacao="IBGE — Teste Coordenador",
        # antigo o suficiente para NÃO entrar no detector de editais novos
        criado_em=AGORA - timedelta(days=30),
    )
    db.add(edital)
    db.flush()
    pos = Position(
        notice_version_id=edital.id,
        nome="Recenseador",
        origem="declarado e conferido",
        estado_revisao="confirmado",
    )
    db.add(pos)
    db.flush()
    plano = PreparationPlan(
        position_id=pos.id,
        data_inicio=HOJE,
        data_prova=PROVA,
        dias_restantes=60,
        horas_liquidas_total=120,
        horas_estudo_novo=80,
        horas_revisao=20,
        horas_simulados=15,
        horas_folga=5,
        estado=estado_plano,
    )
    db.add(plano)
    db.flush()
    bloco = StudyBlock(
        plano_id=plano.id,
        ordem=1,
        disciplina_nome="Língua Portuguesa",
        topico_texto="Concordância verbal",
        tipo="estudo",
        duracao_planejada_min=50,
        estado=estado_bloco,
    )
    db.add(bloco)
    db.commit()
    db.refresh(bloco)
    return bloco


def _edital_novo(db, *, extracao_estado: str = "conferido",
                 criado_em: datetime | None = None) -> NoticeVersion:
    nv = NoticeVersion(
        chave=f"novo-{extracao_estado}",
        arquivo="novo.pdf",
        # único por chamada: hash_sha256 é constraint de unicidade
        hash_sha256=hashlib.sha256(
            f"{extracao_estado}-{(criado_em or AGORA).isoformat()}".encode()
        ).hexdigest(),
        versao=1,
        texto_por_pagina=[],
        extracao_estado=extracao_estado,
        identificacao="TRT — Analista",
        criado_em=criado_em or AGORA,
    )
    db.add(nv)
    db.commit()
    db.refresh(nv)
    return nv


def _conta(db, modelo) -> int:
    return db.scalar(select(func.count()).select_from(modelo)) or 0


# ============================================================ cenários §10


def test_tick_sem_pendencias_registra_execucao(db):
    """§10.1 — tick limpo termina ok e registra a execução."""
    _limpo(db)
    res = executar_tick(db, gatilho="cli")
    assert res.resultado == "ok"
    assert res.propostas_novas == []
    assert res.pendentes == 0

    run = db.get(CoordinatorRun, res.run_id)
    assert run is not None
    assert run.resultado == "ok"
    assert run.terminado_em is not None
    assert run.resumo == {
        "propostas_novas": 0,
        "atualizadas": 0,
        "obsoletas": 0,
        "pendentes": 0,
    }
    # auditoria do tick (§3.2, item 7)
    from athenai.core.models import AuditLog
    auditorias = db.scalars(
        select(AuditLog).where(AuditLog.acao == "coordenador_tick")
    ).all()
    assert len(auditorias) == 1


def test_dois_ticks_nao_duplicam_propostas(db):
    """§10.2 — deduplicação por chave: segundo tick não cria nada novo."""
    _card(db, vencida=True)
    _bloco(db)
    _edital_novo(db)

    primeira = executar_tick(db, gatilho="cli")
    assert primeira.resultado == "ok"
    assert len(primeira.propostas_novas) >= 3  # revisão + bloco + edital
    total = _conta(db, CoordinatorProposal)

    segunda = executar_tick(db, gatilho="cli")
    assert segunda.resultado == "ok"
    assert segunda.propostas_novas == []
    assert _conta(db, CoordinatorProposal) == total  # nada duplicado
    assert _conta(db, CoordinatorRun) == 2           # mas as duas execuções contam


def test_dry_run_nao_grava_nada(db):
    """§10.3 — dry-run não altera domínio nem grava run/proposta."""
    card = _card(db, vencida=True)
    bloco = _bloco(db)
    res = executar_tick(db, gatilho="cli", dry_run=True)

    assert res.resultado == "dry_run"
    assert len(res.propostas_novas) >= 2
    assert all(not p.persistida for p in res.propostas_novas)

    # nenhum registro técnico, nenhum efeito de domínio
    assert _conta(db, CoordinatorRun) == 0
    assert _conta(db, CoordinatorProposal) == 0
    db.refresh(card)
    db.refresh(bloco)
    assert card.proxima_revisao == HOJE - timedelta(days=3)
    assert bloco.estado == "adiado"


def test_evidencias_mudam_reavalia_proposta_pendente(db):
    """§10.8a — evidências novas atualizam a pendente (fingerprint muda)."""
    _card(db, vencida=True, escopo_id=1)
    primeira = executar_tick(db, gatilho="cli")
    chave = next(p for p in primeira.propostas_novas if p.tipo == "revisao_vencida")
    fp_original = chave.fingerprint

    _card(db, vencida=True, escopo_id=2)  # segunda revisão vencida
    executar_tick(db, gatilho="cli")

    proposta = db.scalar(
        select(CoordinatorProposal).where(
            CoordinatorProposal.dedup_key == "revisao_vencida"
        )
    )
    assert proposta.estado == "pendente"          # não duplica
    assert proposta.fingerprint != fp_original    # reavaliada
    assert proposta.evidencias[0]["amostra"] == 2


def test_situacao_sumiu_vira_obsoleta(db):
    """§10.8b — pendente cuja situação acabou é marcada obsoleta, sem execução."""
    card = _card(db, vencida=True)
    res = executar_tick(db, gatilho="cli")
    assert any(p.tipo == "revisao_vencida" for p in res.propostas_novas)

    card.proxima_revisao = HOJE + timedelta(days=10)  # revisão em dia
    db.commit()
    executar_tick(db, gatilho="cli")

    proposta = db.scalar(
        select(CoordinatorProposal).where(
            CoordinatorProposal.dedup_key == "revisao_vencida"
        )
    )
    assert proposta.estado == "obsoleta"
    assert proposta.decidido_em is not None


def test_falha_nunca_aparece_como_sucesso(db, monkeypatch):
    """§10.14 — falha do tick vira run 'falhou' com erro sanitizado."""
    def _explodir(*args, **kwargs):
        raise RuntimeError("falha simulada com segredo abc123")

    monkeypatch.setattr(mod_tick, "construir_retrato", _explodir)
    res = executar_tick(db, gatilho="cli")
    assert res.resultado == "falhou"
    assert "RuntimeError" in res.erro

    run = db.get(CoordinatorRun, res.run_id)
    assert run.resultado == "falhou"
    assert "falha simulada" in run.erro
    assert len(run.erro) <= 300  # sanitizado/truncado


def test_falha_em_dry_run_nao_grava_nada(db, monkeypatch):
    """Dry-run com falha propaga o erro e não escreve (nem registro)."""
    def _explodir(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(mod_tick, "construir_retrato", _explodir)
    with pytest.raises(ErroCoordenador):
        executar_tick(db, gatilho="cli", dry_run=True)
    assert _conta(db, CoordinatorRun) == 0


def test_trava_impede_execucao_concorrente(db):
    """Uma execução por vez (§6 — concorrência)."""
    mod_tick._TRAVA.acquire()
    try:
        with pytest.raises(ErroCoordenador, match="em andamento"):
            executar_tick(db, gatilho="cli")
    finally:
        mod_tick._TRAVA.release()
    # liberada, o tick volta a funcionar
    assert executar_tick(db, gatilho="cli").resultado == "ok"


def test_sem_rede_e_sem_llm(db, monkeypatch):
    """§10.12 — detectores e tick funcionam sem rede e sem LLM."""
    def _sem_rede(*args, **kwargs):
        raise AssertionError("rede não pode ser usada no tick")

    monkeypatch.setattr(socket, "socket", _sem_rede)
    monkeypatch.setattr(socket, "create_connection", _sem_rede)

    _card(db, vencida=True)
    res = executar_tick(db, gatilho="cli")
    assert res.resultado == "ok"
    assert any(p.tipo == "revisao_vencida" for p in res.propostas_novas)

    # fonte do pacote não referencia LLM/gateway/provedores
    pacote = Path(mod_tick.__file__).parent
    for py in pacote.glob("*.py"):
        texto = py.read_text(encoding="utf-8").lower()
        assert "athenai.llm" not in texto, py.name
        assert "model_gateway" not in texto, py.name
        assert "openrouter" not in texto, py.name
        assert "gemini" not in texto, py.name


# ============================================================ detectores


def test_detector_revisoes_vencidas(db):
    _limpo(db)
    _card(db, vencida=True)
    retrato = construir_retrato(db, hoje=HOJE)
    propostas = detectar_tudo(retrato)
    revisoes = [p for p in propostas if p.tipo == "revisao_vencida"]
    assert len(revisoes) == 1
    assert revisoes[0].nivel == "1"          # alertar = nível 1 (§3.4)
    assert revisoes[0].dedup_key == "revisao_vencida"
    assert revisoes[0].evidencias[0].amostra == 1


def test_revisao_futura_nao_gera_proposta(db):
    _limpo(db)
    _card(db, vencida=False)
    retrato = construir_retrato(db, hoje=HOJE)
    assert not [p for p in detectar_tudo(retrato) if p.tipo == "revisao_vencida"]


def test_detector_blocos_adiados(db):
    _limpo(db)
    _bloco(db, estado_plano="ativo", estado_bloco="adiado")
    retrato = construir_retrato(db, hoje=HOJE)
    adiados = [p for p in detectar_tudo(retrato) if p.tipo == "bloco_adiado"]
    assert len(adiados) == 1
    assert adiados[0].nivel == "pergunta"    # precisa da decisão do usuário
    assert adiados[0].dedup_key.startswith("bloco_adiado:")


def test_bloco_fora_do_plano_ativo_ignorado(db):
    _limpo(db)
    _bloco(db, estado_plano="rascunho", estado_bloco="adiado")
    retrato = construir_retrato(db, hoje=HOJE)
    assert not [p for p in detectar_tudo(retrato) if p.tipo == "bloco_adiado"]


def test_detector_lacuna_sem_entrevista(db):
    """Banco novo: proposta de iniciar entrevista (pergunta)."""
    retrato = construir_retrato(db, hoje=HOJE)
    lacunas = [p for p in detectar_tudo(retrato) if p.tipo == "lacuna_perfil"]
    assert len(lacunas) == 1
    assert lacunas[0].nivel == "pergunta"
    assert lacunas[0].dedup_key == "lacuna_perfil:sem_entrevista"


def test_detector_lacuna_com_pergunta_pulada(db):
    sessao = InterviewSession(estado="em_andamento")
    db.add(sessao)
    db.flush()
    db.add(
        InterviewAnswer(
            sessao_id=sessao.id,
            bloco="B",
            pergunta_id="B3",
            pergunta_texto="Quando é a prova?",
            resposta=None,
            estado="pulada",
            data=AGORA,
        )
    )
    db.commit()

    retrato = construir_retrato(db, hoje=HOJE)
    lacunas = [p for p in detectar_tudo(retrato) if p.tipo == "lacuna_perfil"]
    assert len(lacunas) == 1
    assert lacunas[0].dedup_key == f"lacuna_perfil:sessao:{sessao.id}"
    assert "B3" in lacunas[0].evidencias[0].resumo


def test_entrevista_completa_nao_gera_lacuna(db):
    _limpo(db)
    retrato = construir_retrato(db, hoje=HOJE)
    assert not [p for p in detectar_tudo(retrato) if p.tipo == "lacuna_perfil"]


def test_detector_editais_novos(db):
    _limpo(db)
    _edital_novo(db, extracao_estado="conferido", criado_em=AGORA)
    retrato = construir_retrato(db, hoje=HOJE)
    novos = [p for p in detectar_tudo(retrato) if p.tipo == "edital_novo"]
    assert len(novos) == 1
    assert novos[0].nivel == "1"
    assert novos[0].dedup_key.startswith("edital_novo:")


def test_edital_pendente_ou_antigo_ignorado(db):
    _limpo(db)
    _edital_novo(db, extracao_estado="pendente", criado_em=AGORA)
    _edital_novo(db, extracao_estado="conferido",
                 criado_em=AGORA - timedelta(days=30))
    retrato = construir_retrato(db, hoje=HOJE)   # primeira execução: janela de 7 dias
    assert not [p for p in detectar_tudo(retrato) if p.tipo == "edital_novo"]


# ==================================================== contrato de proposta


def test_proposta_fora_da_allowlist_rejeitada():
    with pytest.raises(ValueError, match="allowlist"):
        PropostaSugerida(
            tipo="executar_shell",
            nivel="1",
            titulo="x",
            justificativa="x",
            evidencias=(),
            acao={"tipo": "x", "params": {}},
            dedup_key="x",
        )
    with pytest.raises(ValueError, match="nível"):
        PropostaSugerida(
            tipo="edital_novo",
            nivel="9",
            titulo="x",
            justificativa="x",
            evidencias=(),
            acao={"tipo": "x", "params": {}},
            dedup_key="x",
        )


def test_fingerprint_estavel_e_sensivel():
    ev = [{"origem": "x", "data": "2026-12-12", "resumo": "r", "confianca": "alta"}]
    assert fingerprint_evidencias(ev) == fingerprint_evidencias(list(ev))
    ev2 = [dict(ev[0], amostra=2)]
    assert fingerprint_evidencias(ev) != fingerprint_evidencias(ev2)


# ============================================================ caixa + CLI


def test_caixa_de_entrada_filtro_e_saude(db):
    _card(db, vencida=True)
    executar_tick(db, gatilho="cli")

    caixa = caixa_de_entrada(db, estado="pendente")
    assert caixa["saude"]["pendentes"] >= 1
    assert caixa["saude"]["ultima_execucao"]["resultado"] == "ok"
    assert all(p["estado"] == "pendente" for p in caixa["propostas"])

    todos = caixa_de_entrada(db, estado="todos")
    assert len(todos["propostas"]) >= len(caixa["propostas"])


def test_cli_rodar_dry_run_e_caixa_json(tmp_path):
    """CLI devolve JSON legível que a GUI consome (§10.16 — mesmos serviços)."""
    engine = make_engine(tmp_path / "cli.db")
    Base.metadata.create_all(engine)
    Sessao = make_session_factory(engine)

    with Sessao() as db:
        _limpo(db)
        _card(db, vencida=True)

    saidas: list[str] = []
    args = argparse.Namespace(subcomando="rodar", dry_run=True, json=True)
    cod = executar_coordenador(args, escrever=saidas.append, Sessao=Sessao)
    assert cod == 0
    payload = json.loads(saidas[0])
    assert payload["resultado"] == "dry_run"
    assert payload["dry_run"] is True
    assert payload["propostas"]

    saidas.clear()
    args_caixa = argparse.Namespace(subcomando="caixa", estado="todos", json=True)
    assert executar_coordenador(args_caixa, escrever=saidas.append, Sessao=Sessao) == 0
    caixa = json.loads(saidas[0])
    assert "saude" in caixa and "propostas" in caixa
    # dry-run não gravou: caixa vazia e honesta
    saidas.clear()
    args_texto = argparse.Namespace(subcomando="caixa", estado="todos", json=False)
    assert executar_coordenador(args_texto, escrever=saidas.append, Sessao=Sessao) == 0
    assert "nenhuma proposta" in "\n".join(saidas)
    engine.dispose()


def test_cli_erro_de_banco_mensagem_limpa(tmp_path):
    """Banco sem as tabelas do Coordenador → mensagem limpa, sem traceback.

    (Validação funcional contra o banco real, que ainda está em 0022:
    a migration 0023 exige autorização do usuário.)
    """
    engine = make_engine(tmp_path / "vazio.db")   # sem create_all: sem tabelas
    Sessao = make_session_factory(engine)
    saidas: list[str] = []
    args = argparse.Namespace(subcomando="caixa", estado="pendente", json=False)
    cod = executar_coordenador(args, escrever=saidas.append, Sessao=Sessao)
    assert cod == 1
    texto = "\n".join(saidas)
    assert "falha de banco de dados" in texto
    assert "coordinator" in texto or "migration 0023" in texto
    assert "Traceback" not in texto
    engine.dispose()


def test_cli_rodar_persiste_e_reporta(tmp_path):
    engine = make_engine(tmp_path / "cli2.db")
    Base.metadata.create_all(engine)
    Sessao = make_session_factory(engine)

    with Sessao() as db:
        _limpo(db)
        _card(db, vencida=True)

    saidas: list[str] = []
    args = argparse.Namespace(subcomando="rodar", dry_run=False, json=True)
    cod = executar_coordenador(args, escrever=saidas.append, Sessao=Sessao)
    assert cod == 0
    payload = json.loads(saidas[0])
    assert payload["resultado"] == "ok"
    assert payload["propostas_novas"] >= 1

    with Sessao() as db:
        assert _conta(db, CoordinatorRun) == 1
        assert _conta(db, CoordinatorProposal) >= 1

    # modo texto da caixa (regressão: bug de atributo em dict pego na
    # validação funcional — `p.nivel` em vez de `p['nivel']`)
    saidas.clear()
    args_texto = argparse.Namespace(subcomando="caixa", estado="todos", json=False)
    assert executar_coordenador(args_texto, escrever=saidas.append, Sessao=Sessao) == 0
    texto = "\n".join(saidas)
    assert "#1 [" in texto
    assert "NÃO executada" in texto
    engine.dispose()
