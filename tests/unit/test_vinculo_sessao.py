"""Vínculo Attempt ↔ StudySession (ADR-010 §7, prompt 02, lote 2).

Regras cobertas:
- vínculo válido persiste com todos os campos da tentativa preservados
  (tipo_sessão, assistência, tempo, confiança) e o comportamento anterior
  (ErrorAnalysis em erro, cartão SM-2) intacto;
- sessão inexistente, encerrada ou de ciclo inativo recusa o vínculo
  **antes de gravar** (nada é registrado);
- questão de outra disciplina/assunto recusa só o vínculo — a reenviada
  pela modalidade independente grava com `study_session_id = NULL`;
- sem vínculo, nada muda (comportamento legado);
- duas sessões distintas ficam isoladas; tentativa antiga sem vínculo
  continua válida (NULL).

Banco sempre temporário (`tmp_path`/`create_all`); nunca o banco real.
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from athenai.contests import ciclo
from athenai.contests.models import Discipline, NoticeVersion, Position, Topic
from athenai.core.database import Base, make_engine, make_session_factory
from athenai.cli import cmd_questoes_responder
from athenai.questions.models import (
    Attempt,
    ErrorAnalysis,
    Question,
    SpacedRepetitionCard,
    StudySession,
)
from athenai.questions.tentativas import (
    ErroVinculoSessao,
    registrar_tentativa,
)

import athenai.core.models  # noqa: F401
import athenai.profile.models  # noqa: F401
import athenai.interview.models  # noqa: F401
import athenai.contests.models  # noqa: F401
import athenai.questions.models  # noqa: F401
import athenai.knowledge.models  # noqa: F401
import athenai.focus.models  # noqa: F401
import athenai.coordenador.models  # noqa: F401

HOJE = date.today()
PROVA = HOJE + timedelta(days=60)


# ---------- fixtures e apoio ----------


@pytest.fixture()
def caminho_banco(tmp_path):
    arquivo = tmp_path / "vinculo.db"
    engine = make_engine(arquivo)
    Base.metadata.create_all(engine)
    engine.dispose()
    return arquivo


@pytest.fixture()
def db(caminho_banco):
    engine = make_engine(caminho_banco)
    sessao = make_session_factory(engine)()
    yield sessao
    sessao.close()
    engine.dispose()


def _semear(db) -> Position:
    """Edital conferido + cargo + disciplinas com tópicos (padrão do test_ciclo)."""
    edital = NoticeVersion(
        chave="ibge-teste-2027",
        arquivo="edital.pdf",
        hash_sha256="ab" * 32,
        versao=1,
        texto_por_pagina=[],
        extracao_estado="conferido",
        extracao={"datas": {"prova_objetiva": {"valor": PROVA.isoformat()}}},
        identificacao="IBGE — Teste 2027",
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
    disc = Discipline(position_id=pos.id, nome="Língua Portuguesa", peso=5.0)
    db.add(disc)
    db.flush()
    db.add(Topic(discipline_id=disc.id, texto="Concordância verbal"))
    db.commit()
    return pos


def _iniciar_sessao(db) -> StudySession:
    pos = _semear(db)
    plano = ciclo.criar_ciclo(db, pos.id)
    sessao = ciclo.iniciar_bloco(db, plano.sequencia[0].id)
    db.commit()
    return sessao


def _questao_para_bloco(db, sessao: StudySession, **trocas) -> int:
    """Cria questão compatível com disciplina/assunto do bloco da sessão."""
    bloco = sessao.bloco
    dados = dict(
        banca="Cebraspe",
        ano=2026,
        orgao="IBGE",
        cargo="Recenseador",
        disciplina=bloco.disciplina_nome,
        assunto=bloco.topico_texto,
        enunciado="Enunciado de teste?",
        gabarito="B",
        origem="importado",
    )
    dados.update(trocas)
    q = Question(**dados)
    db.add(q)
    db.commit()
    return q.id


def _contar(db, modelo) -> int:
    return db.execute(select(func.count()).select_from(modelo)).scalar_one()


def _args(question_id: int, resposta: str, **extra) -> SimpleNamespace:
    base = dict(
        question_id=question_id,
        resposta=resposta,
        tempo=None,
        confianca=None,
        assistencia="independente",
        sessao="estudo",
        study_session_id=None,
    )
    base.update(extra)
    return SimpleNamespace(**base)


# ---------- Serviço ----------


class TestVinculoValido:
    def test_vinculo_persiste_com_campos_preservados(self, db):
        sessao = _iniciar_sessao(db)
        questao_id = _questao_para_bloco(db, sessao)

        tentativa = registrar_tentativa(
            db,
            questao_id,
            "B",
            tempo_segundos=45,
            confianca_declarada=80,
            nivel_assistencia="independente",
            tipo_sessao="estudo",
            study_session_id=sessao.id,
        )
        db.commit()

        assert tentativa.study_session_id == sessao.id
        assert tentativa.tipo_sessao == "estudo"
        assert tentativa.nivel_assistencia == "independente"
        assert tentativa.tempo_segundos == 45
        assert tentativa.confianca_declarada == 80
        assert tentativa.acerto is True

    def test_erro_com_vinculo_ainda_cria_error_analysis_e_cartao(self, db):
        sessao = _iniciar_sessao(db)
        questao_id = _questao_para_bloco(db, sessao)

        tentativa = registrar_tentativa(
            db, questao_id, "A", study_session_id=sessao.id
        )
        db.commit()

        assert tentativa.study_session_id == sessao.id
        assert tentativa.acerto is False
        erro = db.execute(
            select(ErrorAnalysis).where(
                ErrorAnalysis.attempt_id == tentativa.id
            )
        ).scalar_one()
        assert erro.origem_causa == "inferida"  # placeholder preservado
        cartao = db.execute(
            select(SpacedRepetitionCard).where(
                SpacedRepetitionCard.escopo_tipo == "assunto"
            )
        ).scalar_one()
        assert cartao is not None  # SM-2 inalterado pelo vínculo

    def test_sessao_aberta_e_recuperavel_pela_relacao(self, db, caminho_banco):
        sessao = _iniciar_sessao(db)
        questao_id = _questao_para_bloco(db, sessao)
        tentativa = registrar_tentativa(
            db, questao_id, "B", study_session_id=sessao.id
        )
        db.commit()
        tentativa_id = tentativa.id
        sessao_id = sessao.id
        db.close()

        engine = make_engine(caminho_banco)
        nova = make_session_factory(engine)()
        try:
            t = nova.get(Attempt, tentativa_id)
            assert t.study_session_id == sessao_id
            assert t.sessao_estudo.id == sessao_id
        finally:
            nova.close()
            engine.dispose()


class TestRecusaDeVinculo:
    """A recusa acontece ANTES de gravar; a resposta independente segue possível."""

    def _tentar(self, db, questao_id, sessao_id):
        with pytest.raises(ErroVinculoSessao):
            registrar_tentativa(
                db, questao_id, "B", study_session_id=sessao_id
            )
        db.rollback()
        assert _contar(db, Attempt) == 0

    def test_sessao_inexistente(self, db):
        sessao = _iniciar_sessao(db)
        questao_id = _questao_para_bloco(db, sessao)
        self._tentar(db, questao_id, 999_999)

    def test_sessao_encerrada_nunca_retroativo(self, db):
        sessao = _iniciar_sessao(db)
        questao_id = _questao_para_bloco(db, sessao)
        ciclo.encerrar_bloco(
            db, sessao.block_id, resultado="interrompido"
        )
        db.commit()
        self._tentar(db, questao_id, sessao.id)

    def test_ciclo_nao_ativo(self, db):
        sessao = _iniciar_sessao(db)
        questao_id = _questao_para_bloco(db, sessao)
        sessao.bloco.plano.estado = "concluido"
        db.commit()
        self._tentar(db, questao_id, sessao.id)

    def test_questao_de_disciplina_divergente_recusa_só_o_vinculo(self, db):
        sessao = _iniciar_sessao(db)
        questao_id = _questao_para_bloco(
            db, sessao, disciplina="Matemática", assunto="Porcentagem"
        )
        with pytest.raises(ErroVinculoSessao) as exc:
            registrar_tentativa(
                db, questao_id, "B", study_session_id=sessao.id
            )
        assert "Matemática" in str(exc.value)
        db.rollback()
        assert _contar(db, Attempt) == 0

        # modalidade independente preservada (sem vínculo)
        tentativa = registrar_tentativa(db, questao_id, "B")
        db.commit()
        assert tentativa.study_session_id is None

    def test_questao_de_assunto_divergente_recusa_só_o_vinculo(self, db):
        sessao = _iniciar_sessao(db)
        questao_id = _questao_para_bloco(
            db, sessao, assunto="Regra de três"
        )
        with pytest.raises(ErroVinculoSessao) as exc:
            registrar_tentativa(
                db, questao_id, "B", study_session_id=sessao.id
            )
        assert "Regra de três" in str(exc.value)
        db.rollback()
        assert _contar(db, Attempt) == 0


class TestComportamentoLegadoEEsolamento:
    def test_sem_vinculo_nada_muda(self, db):
        sessao = _iniciar_sessao(db)
        questao_id = _questao_para_bloco(db, sessao)
        tentativa = registrar_tentativa(db, questao_id, "B")
        db.commit()
        assert tentativa.study_session_id is None

    def test_duas_sessoes_isoladas(self, db):
        sessao_a = _iniciar_sessao(db)
        questao_id = _questao_para_bloco(db, sessao_a)
        t_a = registrar_tentativa(
            db, questao_id, "A", study_session_id=sessao_a.id
        )
        db.commit()

        # encerra A e retoma o mesmo bloco → sessão B nova
        ciclo.encerrar_bloco(db, sessao_a.block_id, resultado="interrompido")
        db.commit()
        sessao_b = ciclo.iniciar_bloco(db, sessao_a.block_id)
        db.commit()
        t_b = registrar_tentativa(
            db, questao_id, "B", study_session_id=sessao_b.id
        )
        db.commit()

        assert sessao_b.id != sessao_a.id
        assert t_a.study_session_id == sessao_a.id
        assert t_b.study_session_id == sessao_b.id

    def test_tentativa_antiga_sem_vinculo_continua_valida(self, db):
        # linha legada: NULL, sem inferência retroativa
        sessao = _iniciar_sessao(db)
        questao_id = _questao_para_bloco(db, sessao)
        db.add(
            Attempt(
                question_id=questao_id,
                resposta="B",
                acerto=True,
                nivel_assistencia="independente",
                tipo_sessao="estudo",
            )
        )
        db.commit()
        legada = db.execute(select(Attempt)).scalars().first()
        assert legada.study_session_id is None


# ---------- CLI ----------


class TestCliResponderComVinculo:
    def test_cli_com_flag_grava_vinculo(self, db, caminho_banco):
        sessao = _iniciar_sessao(db)
        questao_id = _questao_para_bloco(db, sessao)
        db.close()

        engine = make_engine(caminho_banco)
        fabrica = make_session_factory(engine)
        linhas: list[str] = []
        try:
            codigo = cmd_questoes_responder(
                _args(questao_id, "B", study_session_id=sessao.id),
                escrever=linhas.append,
                Sessao=fabrica,
            )
            assert codigo == 0
            with fabrica() as nova:
                t = nova.execute(select(Attempt)).scalars().one()
                assert t.study_session_id == sessao.id
        finally:
            engine.dispose()

    def test_cli_vinculo_recusado_exit_2_sem_registro(self, db, caminho_banco):
        sessao = _iniciar_sessao(db)
        questao_id = _questao_para_bloco(
            db, sessao, disciplina="Matemática", assunto="Porcentagem"
        )
        db.close()

        engine = make_engine(caminho_banco)
        fabrica = make_session_factory(engine)
        linhas: list[str] = []
        try:
            codigo = cmd_questoes_responder(
                _args(questao_id, "B", study_session_id=sessao.id),
                escrever=linhas.append,
                Sessao=fabrica,
            )
            assert codigo == 2
            texto = "\n".join(linhas)
            assert "Vínculo de sessão recusado" in texto
            assert "modalidade independente" in texto
            with fabrica() as nova:
                assert _contar(nova, Attempt) == 0
        finally:
            engine.dispose()

    def test_cli_sem_flag_comportamento_anterior(self, db, caminho_banco):
        sessao = _iniciar_sessao(db)
        questao_id = _questao_para_bloco(db, sessao)
        db.close()

        engine = make_engine(caminho_banco)
        fabrica = make_session_factory(engine)
        # namespace legado SEM o campo study_session_id (getattr default)
        args = _args(questao_id, "B")
        del args.study_session_id
        linhas: list[str] = []
        try:
            codigo = cmd_questoes_responder(
                args, escrever=linhas.append, Sessao=fabrica
            )
            assert codigo == 0
            with fabrica() as nova:
                t = nova.execute(select(Attempt)).scalars().one()
                assert t.study_session_id is None
        finally:
            engine.dispose()
