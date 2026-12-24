"""E2E pela GUI: diagnóstico QConcursos-style com sessão não inicial."""

from __future__ import annotations

import importlib
import os
from datetime import date, timedelta

import pytest

from athenai.core.database import Base, make_engine, make_session_factory

# Modelos registrados no metadata.
import athenai.core.models  # noqa: F401
import athenai.profile.models  # noqa: F401
import athenai.interview.models  # noqa: F401
import athenai.contests.models  # noqa: F401
import athenai.questions.models  # noqa: F401
import athenai.knowledge.models  # noqa: F401
import athenai.questions.simulados  # noqa: F401


@pytest.fixture()
def diagnostico_e2e(tmp_path, monkeypatch):
    original = os.environ.get("ATHENAI_DB_PATH")
    db_path = tmp_path / "diagnostico_gui_e2e.db"
    monkeypatch.setenv("ATHENAI_DB_PATH", str(db_path))

    engine = make_engine(db_path)
    Base.metadata.create_all(engine)
    Sessao = make_session_factory(engine)

    with Sessao() as db:
        import hashlib

        from athenai.contests.models import Discipline, NoticeVersion, Position, Topic
        from athenai.questions.models import (
            DiagnosticItem,
            DiagnosticSession,
            PreparationPlan,
            Question,
            StudyBlock,
        )

        nv = NoticeVersion(
            chave="e2e-diagnostico",
            arquivo="e2e.pdf",
            nome_original="Edital E2E Diagnóstico",
            identificacao="E2E — Diagnóstico",
            hash_sha256=hashlib.sha256(b"diagnostico-e2e").hexdigest(),
            versao=1,
            data_publicacao=None,
            texto_por_pagina=[],
            extracao_estado="conferido",
        )
        db.add(nv)
        db.flush()

        cargo = Position(
            notice_version_id=nv.id,
            nome="Analista E2E",
            origem="CONFERIDO",
            estado_revisao="confirmado",
        )
        db.add(cargo)
        db.flush()

        disc = Discipline(position_id=cargo.id, nome="Matemática", peso=2.0)
        db.add(disc)
        db.flush()

        assunto_fraco = Topic(discipline_id=disc.id, texto="Porcentagem")
        assunto_forte = Topic(discipline_id=disc.id, texto="Geometria")
        db.add_all([assunto_fraco, assunto_forte])
        db.flush()

        questoes = []
        for numero in range(1, 6):
            assunto = "Porcentagem" if numero <= 3 else "Geometria"
            questoes.append(Question(
                banca="E2E",
                ano=2026,
                orgao="Órgão E2E",
                cargo="Analista E2E",
                disciplina="Matemática",
                assunto=assunto,
                enunciado=f"Questão E2E {numero}: alternativa correta é B.",
                gabarito="B",
                alternativas={
                    "A": f"Alternativa A da questão {numero}",
                    "B": f"Alternativa B da questão {numero}",
                    "C": f"Alternativa C da questão {numero}",
                    "D": f"Alternativa D da questão {numero}",
                    "E": f"Alternativa E da questão {numero}",
                },
                origem="importado",
            ))
        db.add_all(questoes)
        db.flush()

        # Sessão #1: concluída e não usada no fluxo deste teste.
        sessao_1 = DiagnosticSession(
            edital_chave="e2e-diagnostico",
            disciplinas=["Matemática"],
            questoes_por_disciplina=5,
            estado="concluido",
        )
        db.add(sessao_1)
        db.flush()

        # Sessão #2: em andamento; é a sessão retomada pela GUI.
        sessao_2 = DiagnosticSession(
            edital_chave="e2e-diagnostico",
            disciplinas=["Matemática"],
            questoes_por_disciplina=5,
            estado="em_andamento",
        )
        db.add(sessao_2)
        db.flush()

        for questao in questoes:
            db.add(DiagnosticItem(
                sessao_id=sessao_2.id,
                question_id=questao.id,
                disciplina=questao.disciplina,
            ))

        hoje = date.today()
        plano = PreparationPlan(
            position_id=cargo.id,
            estado="ativo",
            data_inicio=hoje,
            data_prova=hoje + timedelta(days=60),
            dias_restantes=60,
            horas_liquidas_total=10,
            horas_estudo_novo=6,
            horas_revisao=2,
            horas_simulados=1,
            horas_folga=1,
            deficit_horas=False,
        )
        db.add(plano)
        db.flush()

        db.add_all([
            StudyBlock(
                plano_id=plano.id,
                ordem=1,
                tipo="estudo",
                disciplina_nome="Matemática",
                topico_texto="Porcentagem",
                discipline_id=disc.id,
                topico_id=assunto_fraco.id,
                duracao_planejada_min=45,
                estado="pendente",
            ),
            StudyBlock(
                plano_id=plano.id,
                ordem=2,
                tipo="estudo",
                disciplina_nome="Matemática",
                topico_texto="Geometria",
                discipline_id=disc.id,
                topico_id=assunto_forte.id,
                duracao_planejada_min=45,
                estado="pendente",
            ),
        ])

        db.commit()
        ids = {
            "sessao_1": sessao_1.id,
            "sessao_2": sessao_2.id,
            "itens": [q.id for q in questoes],
            "db_path": str(db_path),
        }

    import athenai.gui.main as m
    importlib.reload(m)

    from fastapi.testclient import TestClient

    yield m, TestClient(m.app), ids

    engine.dispose()
    if original is None:
        os.environ.pop("ATHENAI_DB_PATH", None)
    else:
        os.environ["ATHENAI_DB_PATH"] = original


def test_comecar_ignora_sessao_vazia_mais_recente(diagnostico_e2e):
    _m, cliente, ids = diagnostico_e2e

    engine = make_engine(ids["db_path"])
    Sessao = make_session_factory(engine)
    with Sessao() as db:
        from athenai.questions.models import DiagnosticSession

        vazia = DiagnosticSession(
            edital_chave="e2e-diagnostico",
            disciplinas=["Matemática"],
            questoes_por_disciplina=5,
            estado="em_andamento",
        )
        db.add(vazia)
        db.commit()

    inicio = cliente.post("/diagnostico/comecar", follow_redirects=False)

    assert inicio.status_code in (303, 307)
    assert inicio.headers["location"] == f"/diagnostico/{ids['sessao_2']}/item/1"
    engine.dispose()


def test_concluir_rejeita_sessao_com_pendentes(diagnostico_e2e):
    _m, cliente, ids = diagnostico_e2e

    resposta = cliente.post("/diagnostico/concluir", data={"sessao_id": str(ids["sessao_2"])})

    assert resposta.status_code == 409
    assert resposta.json()["pendentes"] == 5
    assert "pendente" in resposta.json()["erro"].lower()


def test_diagnostico_qconcursos_responde_5_questoes_e_conclui(diagnostico_e2e):
    _m, cliente, ids = diagnostico_e2e

    assert ids["sessao_2"] != ids["sessao_1"]
    assert ids["sessao_2"] > ids["sessao_1"]

    pagina = cliente.get("/diagnostico")
    assert pagina.status_code == 200
    html = pagina.text
    assert "Começar" in html or "Continuar de onde parei" in html
    assert 'name="sessao_id"' not in html
    assert 'name="item_id"' not in html

    inicio = cliente.post("/diagnostico/comecar", follow_redirects=False)
    assert inicio.status_code in (303, 307)
    assert inicio.headers["location"] == f"/diagnostico/{ids['sessao_2']}/item/1"

    respostas = ["B", "A", "B", "B", "A"]  # 3 acertos, 2 erros
    Sessao_itens = make_session_factory(make_engine(ids["db_path"]))
    with Sessao_itens() as db:
        from athenai.questions.models import DiagnosticItem

        itens = sorted(
            db.query(DiagnosticItem)
            .filter(DiagnosticItem.sessao_id == ids["sessao_2"])
            .all(),
            key=lambda item: item.id,
        )
        item_ids = [item.id for item in itens]

    for ordem, (item_id, resposta) in enumerate(zip(item_ids, respostas, strict=True), start=1):
        tela = cliente.get(f"/diagnostico/{ids['sessao_2']}/item/{ordem}")
        assert tela.status_code == 200
        assert f"Questão {ordem} de 5" in tela.text
        assert "Alternativa A da questão" in tela.text
        assert "Alternativa B da questão" in tela.text

        post = cliente.post("/diagnostico/responder", data={
            "sessao_id": str(ids["sessao_2"]),
            "item_id": str(item_id),
            "resposta": resposta,
            "tempo_segundos": str(10 + ordem),
            "confianca": "acho",
        })
        assert post.status_code == 200

    conclusao = cliente.post("/diagnostico/concluir", data={"sessao_id": str(ids["sessao_2"])})
    assert conclusao.status_code == 200
    assert conclusao.json()["estado"] == "concluido"

    resultado = cliente.get(f"/diagnostico/{ids['sessao_2']}/resultado")
    assert resultado.status_code == 200
    assert "Por assunto:" in resultado.text
    assert "Porcentagem:" in resultado.text
    assert "Geometria:" in resultado.text

    # Resultado influencia a memória pedagógica do tópico via conclusão.
    engine = make_engine(ids["db_path"])
    Sessao = make_session_factory(engine)
    with Sessao() as db:
        from athenai.contests.models import Topic

        porcentagem = db.query(Topic).filter(Topic.texto == "Porcentagem").one()
        geometria = db.query(Topic).filter(Topic.texto == "Geometria").one()
        assert porcentagem.dominio == pytest.approx(2 / 3, abs=0.01)
        assert geometria.dominio == pytest.approx(0.5, abs=0.01)
        assert porcentagem.prioridade_evidencia is not None
        assert geometria.prioridade_evidencia is not None
    engine.dispose()
