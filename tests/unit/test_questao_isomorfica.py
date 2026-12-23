"""Questão isomórfica (Fase 3.3): geração validada + salvamento revisado.

Gateway é fake (nenhuma chamada real); banco é arquivo temporário.
Cobre: candidata diferente da base, recusa de idêntica, schema
(alternativas/gabarito), salvamento como `gerado_ia` com proveniência
e o fluxo CLI sem `--salvar` (não grava) vs. com `--salvar` (grava).
"""

from types import SimpleNamespace

import pytest

from athenai.core.database import Base, make_engine, make_session_factory
import athenai.core.models  # noqa: F401
import athenai.profile.models  # noqa: F401
import athenai.questions.models  # noqa: F401
from athenai.questions.models import Question
from athenai.questions.teaching.professor import (
    QuestaoIsomorficaGerada,
    gerar_questao_isomorfica,
    salvar_questao_isomorfica,
)


def _questao_base() -> Question:
    return Question(
        banca="Cebraspe", ano=2026, orgao="IBGE", cargo="Recenseador",
        disciplina="Matemática", assunto="Porcentagem",
        enunciado="Um produto custa R$ 200,00 e recebe desconto de 10%. Qual o preço final?",
        gabarito="C",
        alternativas={"A": "R$ 180,00", "B": "R$ 190,00", "C": "R$ 180,00", "D": "R$ 220,00"},
        origem="oficial",
    )


def _gerada(**kw) -> QuestaoIsomorficaGerada:
    dados = {
        "enunciado": "Uma camisa de R$ 80,00 está com 25% de desconto. Quanto custa após o desconto?",
        "alternativas": {"A": "R$ 55,00", "B": "R$ 60,00", "C": "R$ 65,00", "D": "R$ 70,00"},
        "gabarito": "B",
        "justificativa": "25% de 80 = 20; 80 - 20 = 60.",
    }
    dados.update(kw)
    return QuestaoIsomorficaGerada(**dados)


class _GatewayFake:
    def __init__(self, gerada):
        self._gerada = gerada
        self.chamadas = []

    def gerar_estruturado(self, tarefa, prompt, schema, sistema=None):
        self.chamadas.append(prompt)
        return self._gerada, SimpleNamespace(texto="{}", tokens_entrada=1, tokens_saida=1)


class TestGerarIsomorfica:
    def test_gera_candidata_diferente_da_base(self):
        base = _questao_base()
        gw = _GatewayFake(_gerada())
        gerada = gerar_questao_isomorfica(base, gw)
        assert gerada.gabarito == "B"
        assert "200,00" in gw.chamadas[0]  # prompt carrega a base

    def test_recusa_enunciado_identico(self):
        base = _questao_base()
        gw = _GatewayFake(_gerada(enunciado=base.enunciado))
        with pytest.raises(ValueError, match="idêntica"):
            gerar_questao_isomorfica(base, gw)

    def test_recusa_gabarito_fora_das_alternativas(self):
        base = _questao_base()
        gw = _GatewayFake(_gerada(gabarito="E"))
        with pytest.raises(ValueError, match="alternativas"):
            gerar_questao_isomorfica(base, gw)

    def test_schema_exige_quatro_alternativas(self):
        with pytest.raises(Exception):
            _gerada(alternativas={"A": "x", "B": "y"})


@pytest.fixture()
def db(tmp_path):
    engine = make_engine(tmp_path / "isomorfica.db")
    Base.metadata.create_all(engine)
    sessao = make_session_factory(engine)()
    yield sessao
    sessao.close()
    engine.dispose()


class TestSalvarIsomorfica:
    def test_salva_rotulado_com_proveniencia(self, db):
        base = _questao_base()
        db.add(base)
        db.flush()
        nova = salvar_questao_isomorfica(db, base, _gerada())
        db.commit()
        assert nova.id != base.id
        assert nova.origem == "gerado_ia"
        assert nova.banca is None and nova.orgao is None and nova.cargo is None and nova.ano is None
        assert nova.fonte_arquivo == f"isomorfica:questao-{base.id}"
        assert nova.disciplina == "Matemática" and nova.assunto == "Porcentagem"
        assert nova.gabarito == "B"

    def test_recusa_salvar_identica(self, db):
        base = _questao_base()
        db.add(base)
        db.flush()
        with pytest.raises(ValueError):
            salvar_questao_isomorfica(db, base, _gerada(enunciado=base.enunciado))


def _args(questao_id, salvar=False):
    return SimpleNamespace(
        modo="isomorfica", disciplina="Matemática", assunto=None,
        questao=questao_id, tipo_desafio="tentar_antes",
        edital="ibge-03-2026", salvar=salvar,
    )


class TestCliIsomorfica:
    def _setup(self, db, monkeypatch):
        from athenai.llm import gateway as gw_mod

        base = _questao_base()
        db.add(base)
        db.commit()

        class _FakeGateway(_GatewayFake):
            def __init__(self, *a, **k):
                super().__init__(_gerada())

        monkeypatch.setattr(gw_mod, "ModelGateway", _FakeGateway)
        return base

    def test_sem_salvar_nao_grava(self, db, monkeypatch):
        from athenai.cli import cmd_questoes_professor

        base = self._setup(db, monkeypatch)
        linhas: list[str] = []
        codigo = cmd_questoes_professor(
            _args(base.id, salvar=False), escrever=linhas.append,
            Sessao=lambda: _sessao(db),
        )
        assert codigo == 0
        assert any("NÃO salva" in l for l in linhas)
        assert db.query(Question).count() == 1

    def test_com_salvar_grava_rotulado(self, db, monkeypatch):
        from athenai.cli import cmd_questoes_professor

        base = self._setup(db, monkeypatch)
        linhas: list[str] = []
        codigo = cmd_questoes_professor(
            _args(base.id, salvar=True), escrever=linhas.append,
            Sessao=lambda: _sessao(db),
        )
        assert codigo == 0
        assert any("Salva como questão" in l for l in linhas)
        assert db.query(Question).count() == 2
        assert db.query(Question).filter_by(origem="gerado_ia").count() == 1


def _sessao(db):
    """Context manager mínimo sobre a sessão do fixture (padrão Sessao())."""
    import contextlib

    @contextlib.contextmanager
    def _ctx():
        yield db

    return _ctx()
