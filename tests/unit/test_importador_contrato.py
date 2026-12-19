"""Contrato de importação de questões e regras do Lote B (auditoria funcional).

Cobre:

1. questão **sem gabarito** importa com `gabarito is None` (gabarito deixou de
   ser obrigatório);
2. `alternativas` do JSON persiste como dict no `Question`;
3. dedup por `id_externo`: mesmo ID duas vezes = 1 importada + 1 ignorada;
   IDs diferentes = 2 importadas; `id_externo` também deduplica entre
   importações distintas;
4. sem `id_externo`, vale o dedup de sempre (constraint da prova);
5. `gerar_simulado` **não inclui** questão sem gabarito (regra em código);
6. migração `0019loteb`: upgrade → downgrade → upgrade em banco temporário,
   com as garantias do índice único parcial.

Banco sempre temporário (`tmp_path` ou `:memory:`); `storage/athenai.db`
nunca é tocado.
"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

from athenai.core.config import Settings
from athenai.core.database import Base, make_engine, make_session_factory
from athenai.questions import (
    DisciplinaComposicao,
    ErroComposicaoInvalida,
    SimuladoItem,
    gerar_simulado,
    importar_questoes_json,
)
from athenai.questions.models import Question

import athenai.core.models  # noqa: F401  # registra tabelas no metadata
import athenai.contests.models  # noqa: F401
import athenai.interview.models  # noqa: F401
import athenai.profile.models  # noqa: F401

RAIZ = Path(__file__).resolve().parents[2]
REVISAO_0018 = "0018etapa3"
REVISAO_0019 = "0019loteb"


# ---------------------------------------------------------------- fixtures


@pytest.fixture()
def db_session():
    """Sessão em memória (banco descartável, nunca o arquivo real)."""
    engine = make_engine(Settings(db_path=Path(":memory:")).db_path)
    Base.metadata.create_all(engine)
    Sessao = make_session_factory(engine)
    with Sessao() as db:
        yield db
    engine.dispose()


@pytest.fixture()
def alembic_env(tmp_path, monkeypatch):
    """Banco novo em tmp_path + runner do Alembic (padrão de test_ciclo_cli)."""
    db_path = tmp_path / "contrato.db"
    monkeypatch.setenv("ATHENAI_DB_PATH", str(db_path))

    cfg = Config(str(RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(RAIZ / "migrations"))

    def rodar(comando, *args):
        getattr(command, comando)(cfg, *args)

    yield rodar, db_path


# ---------------------------------------------------------------- helpers


def _questao(**campos) -> dict:
    """Questão-base do contrato; `campos` sobrescreve o padrão."""
    base = {
        "banca": "Cebraspe",
        "ano": 2026,
        "orgao": "IBGE",
        "cargo": "Recenseador",
        "disciplina": "Língua Portuguesa",
        "assunto": "Concordância",
        "enunciado": "Assinale a opção correta:",
        "gabarito": "A",
        "questao_numero": 1,
    }
    base.update(campos)
    return base


def _importar(db, tmp_path, dados, nome="questoes.json") -> dict:
    caminho = tmp_path / nome
    caminho.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")
    resultado = importar_questoes_json(db, caminho, origem="importado")
    db.commit()
    return resultado


def _semear_questoes(db, *, cargo="Recenseador", disciplina="Língua Portuguesa",
                     com_gabarito: int, sem_gabarito: int) -> list[int]:
    """Cria questões direto no ORM; devolve os IDs das que têm gabarito."""
    ids: list[int] = []
    numero = 0
    for com_gab in [True] * com_gabarito + [False] * sem_gabarito:
        numero += 1
        q = Question(
            banca="Cebraspe",
            ano=2026,
            orgao="IBGE",
            cargo=cargo,
            disciplina=disciplina,
            assunto="Concordância",
            enunciado=f"Questão {numero}",
            gabarito="A" if com_gab else None,
            origem="importado",
            questao_numero=numero,
        )
        db.add(q)
        db.flush()
        if com_gab:
            ids.append(q.id)
    db.commit()
    return ids


def _coluna(db_path: Path, tabela: str, coluna: str) -> tuple:
    """(tipo, notnull) de uma coluna via PRAGMA; None se não existir."""
    con = sqlite3.connect(str(db_path))
    try:
        for linha in con.execute(f"PRAGMA table_info({tabela})"):
            if linha[1] == coluna:
                return linha[2], linha[3]
        return None
    finally:
        con.close()


def _existe_indice(db_path: Path, nome: str) -> str | None:
    con = sqlite3.connect(str(db_path))
    try:
        linha = con.execute(
            "SELECT sql FROM sqlite_master WHERE type='index' AND name=?", (nome,)
        ).fetchone()
        return linha[0] if linha else None
    finally:
        con.close()


def _sql_tabela(db_path: Path, tabela: str) -> str:
    con = sqlite3.connect(str(db_path))
    try:
        linha = con.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (tabela,)
        ).fetchone()
        return re.sub(r"\s+", " ", linha[0]) if linha else ""
    finally:
        con.close()


def _inserir_questao_bruta(db_path: Path, *, gabarito, questao_numero=1,
                           id_externo=None) -> None:
    con = sqlite3.connect(str(db_path))
    try:
        con.execute(
            "INSERT INTO question (banca, ano, orgao, cargo, disciplina, assunto,"
            " enunciado, gabarito, origem, questao_numero, id_externo,"
            " criado_em, atualizado_em)"
            " VALUES ('Cebraspe', 2026, 'IBGE', 'Recenseador',"
            " 'Língua Portuguesa', 'Concordância', 'Enunciado', ?, 'importado',"
            " ?, ?, '2026-01-01', '2026-01-01')",
            (gabarito, questao_numero, id_externo),
        )
        con.commit()
    finally:
        con.close()


# ------------------------------------------------- contrato do importador


class TestContratoDeImportacao:
    """Campos novos/opcionais do JSON: gabarito, alternativas, id_externo."""

    def test_questao_sem_gabarito_importa_com_none(self, db_session, tmp_path):
        """gabarito deixou de ser obrigatório: ausente ou null → None."""
        sem_chave = _questao(questao_numero=1)
        del sem_chave["gabarito"]          # chave ausente
        dados = [
            sem_chave,
            _questao(questao_numero=2, gabarito=None),  # null explícito
        ]
        resultado = _importar(db_session, tmp_path, dados)

        assert resultado["importadas"] == 2
        assert resultado["erros"] == []
        questoes = db_session.query(Question).order_by(Question.questao_numero).all()
        assert [q.gabarito for q in questoes] == [None, None]

    def test_gabarito_presente_continua_normalizado(self, db_session, tmp_path):
        resultado = _importar(db_session, tmp_path, [_questao(gabarito=" b ")])
        assert resultado["importadas"] == 1
        assert db_session.query(Question).one().gabarito == "B"

    def test_reimportar_sem_numero_ignora_sem_erros(self, db_session, tmp_path):
        """Sem questao_numero, reimportar ignora duplicatas (não erra por item).

        Regressão reproduzida (prompt 01, lote 2.4): o fixture real não tem
        questao_numero e a reimportação devolvia 14 erros "Multiple rows"
        com 0 ignoradas.
        """
        dados = [
            _questao(questao_numero=None, enunciado="Primeira?"),
            _questao(questao_numero=None, enunciado="Segunda?", gabarito="B"),
        ]
        primeira = _importar(db_session, tmp_path, dados, nome="a.json")
        assert primeira["importadas"] == 2

        segunda = _importar(db_session, tmp_path, dados, nome="b.json")
        assert segunda["importadas"] == 0
        assert segunda["ignoradas_duplicadas"] == 2
        assert segunda["erros"] == []
        assert db_session.query(Question).count() == 2

    def test_anulada_persiste_e_ausente_vira_false(self, db_session, tmp_path):
        """Anulada é estado próprio, distinto de sem-gabarito (lote 2.2)."""
        sem_chave = _questao(questao_numero=3)
        dados = [
            _questao(questao_numero=1, anulada=True, gabarito="A"),
            _questao(questao_numero=2, anulada=False, gabarito=None),
            sem_chave,
        ]
        resultado = _importar(db_session, tmp_path, dados)

        assert resultado["importadas"] == 3
        assert resultado["erros"] == []
        questoes = db_session.query(Question).order_by(Question.questao_numero).all()
        assert [q.anulada for q in questoes] == [True, False, False]
        # anulada com gabarito E sem-gabarito não-anulada coexistem
        assert questoes[0].gabarito == "A"
        assert questoes[1].gabarito is None

    def test_anulada_tipo_invalido_vira_erro(self, db_session, tmp_path):
        resultado = _importar(db_session, tmp_path, [_questao(anulada="sim")])
        assert resultado["importadas"] == 0
        assert len(resultado["erros"]) == 1
        assert "anulada" in resultado["erros"][0]

    def test_gabarito_tipo_invalido_vira_erro(self, db_session, tmp_path):
        resultado = _importar(db_session, tmp_path, [_questao(gabarito=5)])
        assert resultado["importadas"] == 0
        assert len(resultado["erros"]) == 1
        assert "gabarito" in resultado["erros"][0]

    def test_alternativas_persiste_como_dict(self, db_session, tmp_path):
        alternativas = {"A": "Primeira", "B": "Segunda", "C": "Terceira"}
        dados = [
            _questao(questao_numero=1, alternativas=alternativas),
            _questao(questao_numero=2),  # sem alternativas → None
        ]
        resultado = _importar(db_session, tmp_path, dados)

        assert resultado["importadas"] == 2
        assert resultado["erros"] == []
        questoes = db_session.query(Question).order_by(Question.questao_numero).all()
        assert questoes[0].alternativas == alternativas
        assert questoes[1].alternativas is None

    def test_alternativas_tipo_invalido_vira_erro(self, db_session, tmp_path):
        resultado = _importar(
            db_session, tmp_path, [_questao(alternativas=["A", "B"])]
        )
        assert resultado["importadas"] == 0
        assert len(resultado["erros"]) == 1
        assert "alternativas" in resultado["erros"][0]

    def test_id_externo_aceita_alias_com_precedencia(self, db_session, tmp_path):
        """Aceita `id_externo` > `external_id` > `id` (id do catálogo)."""
        dados = [
            _questao(questao_numero=1, id_externo="conc-1", id="nao-deve-vencer"),
            _questao(questao_numero=2, external_id="conc-2"),
            _questao(questao_numero=3, id="conc-3"),
        ]
        resultado = _importar(db_session, tmp_path, dados)

        assert resultado["importadas"] == 3
        questoes = db_session.query(Question).order_by(Question.questao_numero).all()
        assert [q.id_externo for q in questoes] == ["conc-1", "conc-2", "conc-3"]

    def test_sem_id_externo_mantem_dedup_atual(self, db_session, tmp_path):
        """Sem ID externo vale a lógica de sempre (constraint da prova)."""
        dados = [_questao(questao_numero=1), _questao(questao_numero=2)]
        primeira = _importar(db_session, tmp_path, dados, nome="a.json")
        segunda = _importar(db_session, tmp_path, dados, nome="b.json")

        assert primeira == {
            "importadas": 2, "ignoradas_duplicadas": 0, "atualizadas": 0, "erros": []
        }
        assert segunda["importadas"] == 0
        assert segunda["ignoradas_duplicadas"] == 2
        assert db_session.query(Question).count() == 2


class TestDedupPorIdExterno:
    """Mesmo id_externo = mesma questão, mesmo quando o resto diverge."""

    def test_mesmo_id_duas_vezes_uma_importada_uma_ignorada(
        self, db_session, tmp_path
    ):
        dados = [
            _questao(questao_numero=1, id_externo="conc-1"),
            _questao(questao_numero=1, id_externo="conc-1", enunciado="Outro texto"),
        ]
        resultado = _importar(db_session, tmp_path, dados)

        assert resultado["importadas"] == 1
        assert resultado["ignoradas_duplicadas"] == 1
        assert resultado["erros"] == []
        assert db_session.query(Question).count() == 1
        assert db_session.query(Question).one().id_externo == "conc-1"

    def test_ids_diferentes_importam_as_duas(self, db_session, tmp_path):
        dados = [
            _questao(questao_numero=1, id_externo="conc-1"),
            _questao(questao_numero=2, id_externo="conc-2"),
        ]
        resultado = _importar(db_session, tmp_path, dados)

        assert resultado["importadas"] == 2
        assert resultado["ignoradas_duplicadas"] == 0
        assert db_session.query(Question).count() == 2

    def test_dedup_por_id_externo_entre_importacoes_distintas(
        self, db_session, tmp_path
    ):
        """Mesmo ID em arquivos diferentes = mesma questão, mesmo com
        identificação da prova diferente (o constraint não pegaria)."""
        primeira = _importar(
            db_session, tmp_path, [_questao(questao_numero=1, id_externo="conc-1")],
            nome="prova-a.json",
        )
        segunda = _importar(
            db_session,
            tmp_path,
            [_questao(questao_numero=9, id_externo="conc-1", enunciado="Repetida")],
            nome="prova-b.json",
        )

        assert primeira["importadas"] == 1
        assert segunda["importadas"] == 0
        assert segunda["ignoradas_duplicadas"] == 1
        assert db_session.query(Question).count() == 1

    def test_reimportacao_sincroniza_apenas_anulada_por_id_externo(
        self, db_session, tmp_path
    ):
        """Política (saneamento prompt 01): por id_externo, só `anulada` sincroniza.

        A banca anula depois da 1ª importação; a reimportação marca a questão
        sem tocar enunciado/gabarito gravados nem o histórico de tentativas.
        """
        from athenai.questions.models import Attempt

        _importar(
            db_session, tmp_path,
            [_questao(questao_numero=1, id_externo="conc-9", anulada=False)],
            nome="a.json",
        )
        questao = db_session.query(Question).one()
        db_session.add(Attempt(
            question_id=questao.id, resposta="A", acerto=True,
            nivel_assistencia="independente", tipo_sessao="estudo",
        ))
        db_session.flush()

        resultado = _importar(
            db_session, tmp_path,
            [_questao(questao_numero=1, id_externo="conc-9", anulada=True,
                      gabarito="B", enunciado="Texto novo da banca")],
            nome="b.json",
        )

        assert resultado["importadas"] == 0
        assert resultado["atualizadas"] == 1
        assert resultado["ignoradas_duplicadas"] == 0
        db_session.refresh(questao)
        assert questao.anulada is True
        # nada mais é sobrescrito: o histórico pertence ao texto importado
        assert questao.enunciado == "Assinale a opção correta:"
        assert questao.gabarito == "A"
        assert db_session.query(Attempt).filter_by(question_id=questao.id).count() == 1

        # Reimportar de novo com o mesmo estado: duplicata comum, sem atualizar
        de_novo = _importar(
            db_session, tmp_path,
            [_questao(questao_numero=1, id_externo="conc-9", anulada=True)],
            nome="c.json",
        )
        assert de_novo["atualizadas"] == 0
        assert de_novo["ignoradas_duplicadas"] == 1

    def test_reimportacao_sem_id_externo_nao_atualiza_anulada(
        self, db_session, tmp_path
    ):
        """Sem identidade estável, dedup continua insert-only (não sincroniza)."""
        _importar(
            db_session, tmp_path,
            [_questao(questao_numero=5, anulada=False)],
            nome="a.json",
        )
        resultado = _importar(
            db_session, tmp_path,
            [_questao(questao_numero=5, anulada=True)],
            nome="b.json",
        )

        assert resultado["atualizadas"] == 0
        assert resultado["ignoradas_duplicadas"] == 1
        assert db_session.query(Question).one().anulada is False

    def test_id_externo_nulo_nao_cobra_unicidade(self, db_session, tmp_path):
        """Questões sem ID externo convivem: o índice único é parcial."""
        dados = [
            _questao(questao_numero=1, id_externo=None),
            _questao(questao_numero=2, id_externo=None),
        ]
        resultado = _importar(db_session, tmp_path, dados)
        assert resultado["importadas"] == 2
        assert db_session.query(Question).count() == 2


# --------------------------------------------------------- regra de simulado


class TestSimuladoSemGabarito:
    """`gerar_simulado` nunca seleciona questão sem gabarito (regra em código)."""

    def test_gerar_simulado_exclui_questao_anulada_com_gabarito(self, db_session):
        """Anulada com gabarito também fica fora — não é correção válida."""
        ids = _semear_questoes(db_session, com_gabarito=3, sem_gabarito=0)
        anulada = db_session.get(Question, ids[0])
        anulada.anulada = True
        db_session.flush()

        simulado = gerar_simulado(
            db_session,
            edital_chave="ibge-03-2026",
            cargo="Recenseador",
            nome="Simulado sem anulada",
            composicao=[DisciplinaComposicao(disciplina="Língua Portuguesa", qtd=3)],
            seed=7,
        )

        itens = db_session.query(SimuladoItem).filter_by(
            simulado_id=simulado.id
        ).all()
        assert len(itens) == 2  # parcial: só 2 válidas
        assert {item.question_id for item in itens} == set(ids[1:])

    def test_gerar_simulado_exclui_questoes_sem_gabarito(self, db_session):
        ids_com_gabarito = _semear_questoes(
            db_session, com_gabarito=3, sem_gabarito=2
        )

        simulado = gerar_simulado(
            db_session,
            edital_chave="ibge-03-2026",
            cargo="Recenseador",
            nome="Simulado sem anuladas",
            composicao=[DisciplinaComposicao(disciplina="Língua Portuguesa", qtd=3)],
            seed=7,
        )

        itens = db_session.query(SimuladoItem).filter_by(
            simulado_id=simulado.id
        ).all()
        assert len(itens) == 3
        assert all(item.gabarito is not None for item in itens)
        assert {item.question_id for item in itens} == set(ids_com_gabarito)

    def test_gerar_simulado_sem_gabarito_suficiente_gera_parcial_com_aviso(
        self, db_session
    ):
        """Só há 1 questão com gabarito; pedir 2 gera parcial e avisa (não falha)."""
        ids = _semear_questoes(db_session, com_gabarito=1, sem_gabarito=2)

        simulado = gerar_simulado(
            db_session,
            edital_chave="ibge-03-2026",
            cargo="Recenseador",
            nome="Simulado parcial",
            composicao=[
                DisciplinaComposicao(disciplina="Língua Portuguesa", qtd=2)
            ],
        )

        itens = db_session.query(SimuladoItem).filter_by(
            simulado_id=simulado.id
        ).all()
        assert len(itens) == 1
        assert {item.question_id for item in itens} == set(ids)
        # Aviso explícito do que faltou (regra: parcial com aviso)
        assert len(simulado.avisos) == 1
        assert "parcial" in simulado.avisos[0]
        assert "faltam 1" in simulado.avisos[0]

    def test_gerar_simulado_nenhuma_questao_disponivel_levanta_erro(
        self, db_session
    ):
        """Falha só quando NENHUMA questão com gabarito existe para a composição."""
        _semear_questoes(db_session, com_gabarito=0, sem_gabarito=2)

        with pytest.raises(ErroComposicaoInvalida, match="nenhuma questão"):
            gerar_simulado(
                db_session,
                edital_chave="ibge-03-2026",
                cargo="Recenseador",
                nome="Simulado impossível",
                composicao=[
                    DisciplinaComposicao(disciplina="Língua Portuguesa", qtd=2)
                ],
            )

    def test_gerar_simulado_disciplina_sem_questao_pula_com_aviso(self, db_session):
        """Disciplina zera, mas outra tem: a zera é pulada com aviso."""
        _semear_questoes(db_session, com_gabarito=3, sem_gabarito=0)

        simulado = gerar_simulado(
            db_session,
            edital_chave="ibge-03-2026",
            cargo="Recenseador",
            nome="Simulado misto",
            composicao=[
                DisciplinaComposicao(disciplina="Língua Portuguesa", qtd=3),
                DisciplinaComposicao(disciplina="Matemática", qtd=5),
            ],
        )

        itens = db_session.query(SimuladoItem).filter_by(
            simulado_id=simulado.id
        ).all()
        assert len(itens) == 3
        assert all(item.disciplina == "Língua Portuguesa" for item in itens)
        assert len(simulado.avisos) == 1
        assert "Matemática" in simulado.avisos[0]
        assert "nenhuma questão" in simulado.avisos[0]


# ------------------------------------------------------------ migração 0019


class TestMigracao0019Loteb:
    """Ciclo completo em banco temporário + garantias do índice parcial."""

    def test_upgrade_relaxa_gabarito_e_cria_id_externo(self, alembic_env):
        rodar, db_path = alembic_env
        rodar("upgrade", "head")

        assert _coluna(db_path, "question", "id_externo") == ("VARCHAR(255)", 0)
        assert _coluna(db_path, "question", "gabarito")[1] == 0  # nullable
        assert _coluna(db_path, "simulado_item", "gabarito")[1] == 0

        # constraint da prova preservada pela recriação em batch
        assert "uq_questao_prova" in _sql_tabela(db_path, "question")

    def test_indice_parcial_aceita_null_e_bloqueia_id_duplicado(self, alembic_env):
        rodar, db_path = alembic_env
        rodar("upgrade", "head")

        sql_indice = _existe_indice(db_path, "uq_question_id_externo") or ""
        assert "UNIQUE" in sql_indice.upper()
        assert "id_externo IS NOT NULL" in sql_indice

        con = sqlite3.connect(str(db_path))
        try:
            # duas NULLs convivem (unicidade só entre valores preenchidos)
            _inserir_questao_bruta(db_path, gabarito="A", questao_numero=1)
            _inserir_questao_bruta(db_path, gabarito="B", questao_numero=2)
            _inserir_questao_bruta(
                db_path, gabarito="A", questao_numero=3, id_externo="conc-1"
            )

            # mesmo id_externo de novo → unicidade do índice parcial
            with pytest.raises(sqlite3.IntegrityError):
                con.execute(
                    "INSERT INTO question (banca, ano, orgao, cargo, disciplina,"
                    " assunto, enunciado, gabarito, origem, questao_numero,"
                    " id_externo, criado_em, atualizado_em)"
                    " VALUES ('Cebraspe', 2026, 'IBGE', 'Recenseador',"
                    " 'Língua Portuguesa', 'Concordância', 'Dup', 'A', 'importado',"
                    " 4, 'conc-1', '2026-01-01', '2026-01-01')"
                )
        finally:
            con.close()

    def test_ciclo_upgrade_downgrade_upgrade(self, alembic_env):
        rodar, db_path = alembic_env
        rodar("upgrade", "head")
        _inserir_questao_bruta(db_path, gabarito="A", questao_numero=1)

        # downgrade → 0018: coluna e índice somem, NOT NULL volta, dado fica
        rodar("downgrade", REVISAO_0018)
        assert _coluna(db_path, "question", "id_externo") is None
        assert _coluna(db_path, "question", "gabarito")[1] == 1
        assert _coluna(db_path, "simulado_item", "gabarito")[1] == 1
        assert _existe_indice(db_path, "uq_question_id_externo") is None
        con = sqlite3.connect(str(db_path))
        try:
            assert con.execute("SELECT COUNT(*) FROM question").fetchone()[0] == 1
        finally:
            con.close()

        # re-upgrade → 0019: schema de volta, dado preservado
        rodar("upgrade", "head")
        assert _coluna(db_path, "question", "id_externo") == ("VARCHAR(255)", 0)
        assert _coluna(db_path, "question", "gabarito")[1] == 0
        con = sqlite3.connect(str(db_path))
        try:
            assert con.execute(
                "SELECT gabarito FROM question"
            ).fetchone()[0] == "A"
        finally:
            con.close()

    def test_downgrade_bloqueado_se_houver_gabarito_null(self, alembic_env):
        """Sem gabarito preenchido o rebaixamento falha ANTES do DDL, com
        mensagem clara — nada é apagado nem fica meio-mutado."""
        rodar, db_path = alembic_env
        rodar("upgrade", "head")
        _inserir_questao_bruta(db_path, gabarito=None, questao_numero=1)

        with pytest.raises(RuntimeError, match="gabarito"):
            rodar("downgrade", REVISAO_0018)

        # esquema intacto: continua na 0019
        assert _coluna(db_path, "question", "id_externo") == ("VARCHAR(255)", 0)
        assert _coluna(db_path, "question", "gabarito")[1] == 0
        assert _existe_indice(db_path, "uq_question_id_externo") is not None
        con = sqlite3.connect(str(db_path))
        try:
            assert con.execute("SELECT COUNT(*) FROM question").fetchone()[0] == 1
        finally:
            con.close()
