"""Questões acadêmicas (Fase 2, ADR-014 Decisão 2): importação sem
banca/órgão/cargo/ano, mantendo o comportamento oficial intacto.

Banco em arquivo temporário via `create_all` — nunca o banco real.
"""

import json
from pathlib import Path

import pytest

from athenai.core.database import Base, make_engine, make_session_factory
import athenai.core.models  # noqa: F401
import athenai.profile.models  # noqa: F401
import athenai.questions.models  # noqa: F401
from athenai.questions.importador import importar_questoes_json
from athenai.questions.models import Question
from athenai.questions.tentativas import registrar_tentativa


@pytest.fixture()
def db(tmp_path):
    engine = make_engine(tmp_path / "academicas.db")
    Base.metadata.create_all(engine)
    sessao = make_session_factory(engine)()
    yield sessao
    sessao.close()
    engine.dispose()


def _arquivo(tmp_path: Path, payload, nome="lista.json") -> Path:
    caminho = tmp_path / nome
    caminho.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return caminho


ITEM_ACADEMICO = {
    "disciplina": "Probabilidade e Estatística",
    "assunto": "Teorema de Bayes",
    "enunciado": "Se P(A)=0,5 e P(B|A)=0,8, qual P(A|B) dado P(B)=0,5?",
    "gabarito": "B",
    "alternativas": {"A": "0,5", "B": "0,8", "C": "0,2", "D": "0,4"},
}


class TestImportarAcademica:
    def test_sem_banca_sem_flag_continua_erro(self, db, tmp_path):
        resultado = importar_questoes_json(db, _arquivo(tmp_path, [ITEM_ACADEMICO]))
        assert resultado["importadas"] == 0
        assert any("banca" in e for e in resultado["erros"])

    def test_com_flag_importa_com_nulos_e_origem_academica(self, db, tmp_path):
        resultado = importar_questoes_json(
            db, _arquivo(tmp_path, [ITEM_ACADEMICO]), academica=True
        )
        db.commit()
        assert resultado["importadas"] == 1
        q = db.query(Question).one()
        assert q.banca is None
        assert q.ano is None
        assert q.orgao is None
        assert q.cargo is None
        assert q.origem == "academica"
        assert q.disciplina == "Probabilidade e Estatística"

    def test_envelope_com_academica_true(self, db, tmp_path):
        payload = {"academica": True, "questoes": [ITEM_ACADEMICO]}
        resultado = importar_questoes_json(db, _arquivo(tmp_path, payload))
        assert resultado["importadas"] == 1

    def test_reimportar_nao_duplica(self, db, tmp_path):
        caminho = _arquivo(tmp_path, [ITEM_ACADEMICO])
        r1 = importar_questoes_json(db, caminho, academica=True)
        db.commit()
        r2 = importar_questoes_json(db, caminho, academica=True)
        db.commit()
        assert r1["importadas"] == 1
        assert r2["importadas"] == 0
        assert r2["ignoradas_duplicadas"] == 1
        assert db.query(Question).count() == 1

    def test_tentativa_em_questao_academica(self, db, tmp_path):
        importar_questoes_json(db, _arquivo(tmp_path, [ITEM_ACADEMICO]), academica=True)
        db.commit()
        q = db.query(Question).one()
        t = registrar_tentativa(db, q.id, "B")
        db.commit()
        assert t.acerto is True
