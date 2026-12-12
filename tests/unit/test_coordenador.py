"""Coordenador de estudos (ADR-011, etapas 1 e 2) — cenários de aceitação.

Cenários cobertos por este arquivo (§10 do ADR-011):

  1.  Tick sem pendências termina corretamente e registra a execução
  2.  Dois ticks consecutivos não duplicam propostas nem repetem efeitos
  3.  Dry-run não altera plano, perfil, revisões nem registros de domínio
  4.  Pausa global: tick registra "pausada" e não executa nada; dry-run
      continua disponível (etapa 2)
  5.  Ações nível 1 são executadas no tick e auditadas com evidências e
      fingerprint (etapa 2)
  8.  Proposta com evidências obsoletas é reavaliada (fingerprint novo) ou
      marcada como obsoleta — nunca executada silenciosamente
  12. Sem LLM e sem rede, detectores e tick continuam funcionando
  14. Falha em uma ação vira estado "falhou" honesto e não derruba o tick
      (etapa 2)
  16. CLI expõe JSON que a GUI consome (mesmos serviços, sem regra duplicada)

Cenários 9–11 (perguntas: "não sei"/"pular" sem fato, orçamento diário e
supressão de 14 dias, resposta determinística) ficam em
`test_coordenador_perguntas.py` (etapa 3).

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
        "expiradas": 0,
        "suprimidas": 0,
        "perguntas_suprimidas": 0,
        "executadas": 0,
        "executadas_nivel_2": 0,
        "falharam": 0,
        "pendentes": 0,
    }
    # auditoria do tick (§3.2, item 7)
    from athenai.core.models import AuditLog
    auditorias = db.scalars(
        select(AuditLog).where(AuditLog.acao == "coordenador_tick")
    ).all()
    assert len(auditorias) == 1


def test_dois_ticks_nao_duplicam_propostas(db):
    """§10.2 — deduplicação por chave: segundo tick não cria nada novo.

    Ações nível 1 são executadas no primeiro tick e o efeito não se
    repete: a proposta ``aplicada`` dentro da janela suprime a recriação.
    O edital é criado 1 min antes do tick para sair da janela "desde a
    última execução" do 2º tick (borda de 1 s de `_desde_ultima_execucao`
    tornava a contagem dependente da velocidade da máquina).
    """
    _card(db, vencida=True)
    _bloco(db)
    _edital_novo(db, criado_em=AGORA - timedelta(minutes=1))

    primeira = executar_tick(db, gatilho="cli")
    assert primeira.resultado == "ok"
    assert len(primeira.propostas_novas) >= 3  # revisão + bloco + edital
    assert primeira.executadas >= 2            # nível 1: revisão + edital
    total = _conta(db, CoordinatorProposal)

    segunda = executar_tick(db, gatilho="cli")
    assert segunda.resultado == "ok"
    assert segunda.propostas_novas == []       # nada recriado
    assert segunda.suprimidas == 1             # revisão re-sugerida e suprimida
    assert segunda.executadas == 0             # efeito não se repete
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
    """§10.8a — evidências novas atualizam a pendente (fingerprint muda).

    Usa uma proposta "pergunta" (lacuna_perfil), que nunca é executada e
    portanto permanece ``pendente`` — alvo legítimo da reavaliação.
    """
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

    primeira = executar_tick(db, gatilho="cli")
    chave = next(p for p in primeira.propostas_novas if p.tipo == "lacuna_perfil")
    fp_original = chave.fingerprint

    db.add(
        InterviewAnswer(
            sessao_id=sessao.id,
            bloco="B",
            pergunta_id="B4",
            pergunta_texto="Como prefere revisar?",
            resposta=None,
            estado="pulada",
            data=AGORA,
        )
    )
    db.commit()
    executar_tick(db, gatilho="cli")

    proposta = db.scalar(
        select(CoordinatorProposal).where(
            CoordinatorProposal.tipo == "lacuna_perfil"
        )
    )
    assert proposta.estado == "pendente"          # não duplica
    assert proposta.fingerprint != fp_original    # reavaliada
    assert proposta.evidencias[0]["resumo"].count("B") == 2  # B3 e B4


def test_situacao_sumiu_vira_obsoleta(db):
    """§10.8b — pendente cuja situação acabou é marcada obsoleta, sem execução."""
    bloco = _bloco(db)                            # bloco adiado → pergunta
    res = executar_tick(db, gatilho="cli")
    assert any(p.tipo == "bloco_adiado" for p in res.propostas_novas)

    bloco.estado = "concluido"                    # situação resolvida
    db.commit()
    executar_tick(db, gatilho="cli")

    proposta = db.scalar(
        select(CoordinatorProposal).where(
            CoordinatorProposal.tipo == "bloco_adiado"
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


# ============================================== etapa 2: pausa + executor


def test_pausa_global_tick_nada_executa(db):
    """§10.4 — pausa ativa: run 'pausada', sem propostas nem ações."""
    from athenai.coordenador import pausa
    from athenai.core.models import AuditLog

    _card(db, vencida=True)
    pausa.pausar(db, motivo="prova próxima")
    db.commit()

    res = executar_tick(db, gatilho="cli")
    assert res.resultado == "pausada"
    assert res.propostas_novas == []
    assert res.executadas == 0
    assert res.run_id is not None

    run = db.get(CoordinatorRun, res.run_id)
    assert run.resultado == "pausada"
    assert run.terminado_em is not None
    assert run.resumo == {"pausada": True, "propostas_novas": 0}
    assert _conta(db, CoordinatorProposal) == 0        # nada detectado/criado

    auditorias = db.scalars(
        select(AuditLog).where(AuditLog.acao == "coordenador_tick")
    ).all()
    assert len(auditorias) == 1
    assert auditorias[0].resultado == {"pausada": True}


def test_dry_run_funciona_mesmo_com_pausa_ativa(db):
    """§10.4/§6 — dry-run é somente leitura e ignora a pausa."""
    from athenai.coordenador import pausa

    _card(db, vencida=True)
    pausa.pausar(db)
    db.commit()

    res = executar_tick(db, gatilho="cli", dry_run=True)
    assert res.resultado == "dry_run"
    assert any(p.tipo == "revisao_vencida" for p in res.propostas_novas)
    assert _conta(db, CoordinatorRun) == 0             # nem registro de pausada
    assert _conta(db, CoordinatorProposal) == 0


def test_pausar_e_retomar_sao_idempotentes_e_auditam(db):
    """§10.4 — pausar/retomar persistentes, idempotentes e auditados."""
    from athenai.coordenador import pausa
    from athenai.core.models import AuditLog

    cfg = pausa.pausar(db, motivo="férias")
    db.commit()
    assert cfg.pausada is True
    assert cfg.pausada_em is not None
    assert cfg.pausada_por == "usuario"
    assert cfg.motivo == "férias"
    em_original = cfg.pausada_em

    # idempotente: segunda pausa não zera o momento nem duplica efeito
    cfg2 = pausa.pausar(db, motivo="férias")
    db.commit()
    assert cfg2.pausada_em == em_original

    auditorias = db.scalars(
        select(AuditLog).where(AuditLog.acao == "coordenador_pausar")
    ).all()
    assert len(auditorias) == 2
    assert auditorias[0].entrada["ja_pausada"] is False
    assert auditorias[1].entrada["ja_pausada"] is True

    # retomar limpa o estado e audita
    cfg3 = pausa.retomar(db)
    db.commit()
    assert cfg3.pausada is False
    assert cfg3.pausada_em is None
    assert cfg3.pausada_por is None
    assert cfg3.motivo is None

    retomadas = db.scalars(
        select(AuditLog).where(AuditLog.acao == "coordenador_retomar")
    ).all()
    assert len(retomadas) == 1
    assert retomadas[0].ator == "usuario"

    # retomar de novo: idempotente, sem nova auditoria de estado mudado
    pausa.retomar(db)
    db.commit()
    assert len(db.scalars(
        select(AuditLog).where(AuditLog.acao == "coordenador_retomar")
    ).all()) == 2


def test_caixa_mostra_estado_da_pausa(db):
    """Painel de saúde expõe a pausa (CLI e GUI leem o mesmo JSON)."""
    from athenai.coordenador import pausa

    caixa = caixa_de_entrada(db, estado="todos")
    assert caixa["saude"]["pausa"] == {
        "pausada": False, "pausada_em": None,
        "pausada_por": None, "motivo": None,
    }

    pausa.pausar(db, motivo="foco total")
    db.commit()
    caixa = caixa_de_entrada(db, estado="todos")
    pausa_dados = caixa["saude"]["pausa"]
    assert pausa_dados["pausada"] is True
    assert pausa_dados["motivo"] == "foco total"
    assert pausa_dados["pausada_por"] == "usuario"
    assert pausa_dados["pausada_em"] is not None


def test_executor_nivel_1_aplica_e_audita(db):
    """§10.5 — ação nível 1: estado 'aplicada' + audit com evidências."""
    from athenai.core.models import AuditLog

    _card(db, vencida=True)
    res = executar_tick(db, gatilho="cli")
    assert res.resultado == "ok"
    assert res.executadas == 1
    assert res.falharam == 0

    proposta = db.scalar(
        select(CoordinatorProposal).where(
            CoordinatorProposal.tipo == "revisao_vencida"
        )
    )
    assert proposta.estado == "aplicada"
    assert proposta.decidido_em is not None

    auditorias = db.scalars(
        select(AuditLog).where(
            AuditLog.acao == "coordenador_executar_nivel_1"
        )
    ).all()
    assert len(auditorias) == 1
    entrada = auditorias[0].entrada
    assert entrada["proposta_id"] == proposta.id
    assert entrada["fingerprint"] == proposta.fingerprint
    assert entrada["evidencias"] == proposta.evidencias
    assert auditorias[0].resultado["ok"] is True
    assert auditorias[0].resultado["estado"] == "aplicada"
    assert auditorias[0].ator == "sistema"


def test_perguntas_e_niveis_2_3_nunca_sao_executados(db):
    """§3.4 — só nível 1 com ação na allowlist executa; perguntas ficam."""
    from athenai.coordenador.execucao import ACOES_NIVEL_1

    _bloco(db)                            # bloco_adiado → pergunta
    res = executar_tick(db, gatilho="cli")
    assert res.resultado == "ok"
    assert res.executadas == 0

    proposta = db.scalar(
        select(CoordinatorProposal).where(CoordinatorProposal.tipo == "bloco_adiado")
    )
    assert proposta.estado == "pendente"  # aguarda decisão, não executada
    assert proposta.acao["tipo"] not in ACOES_NIVEL_1


def test_executor_acao_fora_da_allowlist_falha(db):
    """§10.14 — ação desconhecida nunca executa: estado 'falhou' honesto."""
    from athenai.coordenador.execucao import executar_proposta

    run = CoordinatorRun(gatilho="teste")
    db.add(run)
    db.flush()
    proposta = CoordinatorProposal(
        run=run,
        tipo="revisao_vencida",
        nivel="1",
        estado="pendente",
        titulo="t",
        justificativa="j",
        evidencias=[{"origem": "x", "data": "2026-12-12",
                     "resumo": "r", "confianca": "alta"}],
        acao={"tipo": "executar_shell", "params": {"cmd": "rm -rf /"}},
        dedup_key="revisao_vencida",
        fingerprint="0" * 32,
    )
    db.add(proposta)
    db.commit()

    saida = executar_proposta(db, proposta)
    assert saida["ok"] is False
    assert saida["estado"] == "falhou"
    assert "allowlist" in saida["erro"]
    db.refresh(proposta)
    assert proposta.estado == "falhou"
    assert proposta.decidido_em is not None


def test_executor_situacao_sumiu_vira_obsoleta(db):
    """§10.8 — revalidação leve: situação acabou → 'obsoleta', sem aplicar."""
    from athenai.coordenador.execucao import executar_proposta

    run = CoordinatorRun(gatilho="teste")
    db.add(run)
    db.flush()
    proposta = CoordinatorProposal(
        run=run,
        tipo="revisao_vencida",
        nivel="1",
        estado="pendente",
        titulo="t",
        justificativa="j",
        evidencias=[{"origem": "x", "data": "2026-12-12",
                     "resumo": "r", "confianca": "alta"}],
        acao={"tipo": "alertar_revisoes_vencidas", "params": {"cartoes": 3}},
        dedup_key="revisao_vencida",
        fingerprint="0" * 32,
    )
    db.add(proposta)
    db.commit()

    saida = executar_proposta(db, proposta)   # sem cartões vencidos no banco
    assert saida["ok"] is False
    assert saida["estado"] == "obsoleta"
    db.refresh(proposta)
    assert proposta.estado == "obsoleta"


def test_falha_por_proposta_nao_derruba_o_tick(db, monkeypatch):
    """§10.14 — erro em UMA ação: 'falhou' honesta; tick segue e termina ok."""
    from athenai.coordenador import execucao as mod_execucao
    from athenai.core.models import AuditLog

    def _explodir(db, params):
        raise RuntimeError("revalidação explodiu com segredo xyz")

    monkeypatch.setitem(
        mod_execucao._REVALIDACOES, "alertar_revisoes_vencidas", _explodir
    )

    _card(db, vencida=True)
    res = executar_tick(db, gatilho="cli")
    assert res.resultado == "ok"              # tick não caiu
    assert res.executadas == 0
    assert res.falharam == 1

    run = db.get(CoordinatorRun, res.run_id)
    assert run.resultado == "ok"
    assert run.resumo["falharam"] == 1
    assert run.resumo["executadas"] == 0

    proposta = db.scalar(
        select(CoordinatorProposal).where(
            CoordinatorProposal.tipo == "revisao_vencida"
        )
    )
    assert proposta.estado == "falhou"
    assert proposta.decidido_em is not None

    auditorias = db.scalars(
        select(AuditLog).where(
            AuditLog.acao == "coordenador_executar_nivel_1"
        )
    ).all()
    assert len(auditorias) == 1
    assert auditorias[0].resultado["ok"] is False
    assert auditorias[0].resultado["erro"].startswith("RuntimeError")


def test_expiracao_marca_vencidas_e_permite_recriacao(db):
    """§4 — pendente com validade vencida vira 'expirada'; situação viva é
    recriada como nova pendente (chave liberada pela expiração)."""
    run = CoordinatorRun(gatilho="antigo")
    db.add(run)
    db.flush()
    antiga = CoordinatorProposal(
        run=run,
        tipo="bloco_adiado",
        nivel="pergunta",
        estado="pendente",
        titulo="antiga",
        justificativa="j",
        evidencias=[{"origem": "x", "data": "2026-12-01",
                     "resumo": "r", "confianca": "alta"}],
        acao={"tipo": "perguntar_reagendamento", "params": {"bloco_id": 999}},
        dedup_key="bloco_adiado:999",
        fingerprint="0" * 32,
        validade=AGORA - timedelta(days=1),   # vencida
    )
    db.add(antiga)
    db.commit()

    bloco = _bloco(db)                        # situação viva: bloco #novo adiado
    res = executar_tick(db, gatilho="cli")

    assert res.resultado == "ok"
    assert res.expiradas == 1
    db.refresh(antiga)
    assert antiga.estado == "expirada"
    assert antiga.decidido_em is not None

    nova = db.scalar(
        select(CoordinatorProposal).where(
            CoordinatorProposal.dedup_key == f"bloco_adiado:{bloco.id}",
            CoordinatorProposal.estado == "pendente",
        )
    )
    assert nova is not None                   # situação viva foi recriada
    assert nova.id != antiga.id


def test_aplicada_recente_nao_e_marcada_obsoleta_nem_recriada(db):
    """§10.2 — proposta aplicada não vira obsoleta quando a situação some
    (o alerta já aconteceu) e a recriação dentro da janela é suprimida."""
    _card(db, vencida=True)
    executar_tick(db, gatilho="cli")          # cria e executa (aplicada)

    card = db.scalar(select(SpacedRepetitionCard))
    card.proxima_revisao = HOJE + timedelta(days=10)
    db.commit()
    res = executar_tick(db, gatilho="cli")    # situação sumiu

    assert res.resultado == "ok"
    assert res.suprimidas == 0                # detector nem sugere (sem cartão)
    proposta = db.scalar(
        select(CoordinatorProposal).where(
            CoordinatorProposal.tipo == "revisao_vencida"
        )
    )
    assert proposta.estado == "aplicada"      # permanece aplicada

    # e se o cartão vencer de novo dentro da janela, não recria nem reexecuta
    card.proxima_revisao = HOJE - timedelta(days=2)
    db.commit()
    res2 = executar_tick(db, gatilho="cli")
    assert res2.propostas_novas == []
    assert res2.suprimidas == 1
    assert res2.executadas == 0
    total_revisao = db.scalar(
        select(func.count()).select_from(CoordinatorProposal).where(
            CoordinatorProposal.tipo == "revisao_vencida"
        )
    )
    assert total_revisao == 1                  # nunca duplicado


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
        _bloco(db)                            # pergunta: nunca é executada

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
    assert "executada automaticamente" in texto   # revisão (nível 1)
    assert "NÃO executada" in texto               # bloco adiado (pergunta)
    engine.dispose()


def test_cli_pausar_e_retomar_json(tmp_path):
    """§10.16 — pausar/retomar via CLI com JSON que a GUI consome."""
    engine = make_engine(tmp_path / "cli3.db")
    Base.metadata.create_all(engine)
    Sessao = make_session_factory(engine)

    saidas: list[str] = []
    args = argparse.Namespace(subcomando="pausar", motivo="prova", json=True)
    assert executar_coordenador(args, escrever=saidas.append, Sessao=Sessao) == 0
    pausa_dados = json.loads(saidas[0])
    assert pausa_dados["pausada"] is True
    assert pausa_dados["motivo"] == "prova"
    assert pausa_dados["pausada_por"] == "usuario"

    # tick via CLI respeita a pausa
    saidas.clear()
    args_tick = argparse.Namespace(subcomando="rodar", dry_run=False, json=True)
    assert executar_coordenador(args_tick, escrever=saidas.append, Sessao=Sessao) == 0
    payload = json.loads(saidas[0])
    assert payload["resultado"] == "pausada"

    # modo texto também reporta a pausa
    saidas.clear()
    args_tick_txt = argparse.Namespace(subcomando="rodar", dry_run=False, json=False)
    assert executar_coordenador(
        args_tick_txt, escrever=saidas.append, Sessao=Sessao
    ) == 0
    assert "pausado" in "\n".join(saidas)

    # retomar volta ao normal
    saidas.clear()
    args_ret = argparse.Namespace(subcomando="retomar", json=True)
    assert executar_coordenador(args_ret, escrever=saidas.append, Sessao=Sessao) == 0
    dados = json.loads(saidas[0])
    assert dados["pausada"] is False

    with Sessao() as db:
        assert _conta(db, CoordinatorRun) == 2   # os dois ticks pausados
        assert _conta(db, CoordinatorProposal) == 0
        runs = db.scalars(select(CoordinatorRun)).all()
        assert all(r.resultado == "pausada" for r in runs)
    engine.dispose()


def test_cli_pausar_modo_texto_e_caixa_pausada(tmp_path):
    """§10.16 — modo texto do pausar e badge do PAUSADO na caixa."""
    engine = make_engine(tmp_path / "cli4.db")
    Base.metadata.create_all(engine)
    Sessao = make_session_factory(engine)

    saidas: list[str] = []
    args = argparse.Namespace(subcomando="pausar", motivo="foco total", json=False)
    assert executar_coordenador(args, escrever=saidas.append, Sessao=Sessao) == 0
    texto = "\n".join(saidas)
    assert "pausado" in texto
    assert "foco total" in texto
    assert "retomar" in texto

    saidas.clear()
    args_caixa = argparse.Namespace(subcomando="caixa", estado="pendente", json=False)
    assert executar_coordenador(args_caixa, escrever=saidas.append, Sessao=Sessao) == 0
    texto = "\n".join(saidas)
    assert "⏸ PAUSADO" in texto
    assert "desde" in texto
    assert "foco total" in texto
    engine.dispose()
