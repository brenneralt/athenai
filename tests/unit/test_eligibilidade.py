"""Testes unitários do Eligibility Engine (GEMINI 9.4)."""

from unittest.mock import MagicMock

import pytest

from athenai.contests.eligibilidade import (
    EstadoElegibilidade,
    RequisitoAvaliado,
    ResultadoElegibilidade,
    _eh_em_andamento,
    _nivel_escolaridade,
    _normalizar,
    avaliar_elegibilidade,
)
from athenai.contests.models import Position, Requirement
from athenai.profile.models import ProfileFact


def _make_position(requisitos: list[dict]) -> Position:
    """Cria uma Position mock com requisitos."""
    pos = Position(
        id=1,
        notice_version_id=1,
        nome="Recenseador",
        origem="declarado e conferido",
        estado_revisao="confirmado",
    )
    reqs = []
    for r in requisitos:
        req = Requirement(
            id=r.get("id", 1),
            position_id=1,
            texto=r["texto"],
            categoria=r["categoria"],
            pagina=r.get("pagina", 1),
            origem="declarado e conferido",
            estado_revisao="confirmado",
        )
        reqs.append(req)
    pos.requisitos = reqs
    return pos


def _make_db(fatos: dict[str, object]) -> MagicMock:
    """Cria um db mock com fatos de perfil."""
    db = MagicMock()
    fatos_list = []
    for chave, valor in fatos.items():
        f = ProfileFact(chave=chave, valor=valor, estado="ativo")
        fatos_list.append(f)

    # Mock para scalars().all()
    mock_scalars = MagicMock()
    mock_scalars.all.return_value = fatos_list
    db.scalars.return_value = mock_scalars
    db.refresh = MagicMock()
    db.get = MagicMock(return_value=None)
    return db


class TestNormalizar:
    def test_normalizar_minusculas(self):
        assert _normalizar("Ensino Médio") == "ensino médio"

    def test_normalizar_strip(self):
        assert _normalizar("  teste  ") == "teste"


class TestNivelEscolaridade:
    def test_fundamental(self):
        assert _nivel_escolaridade("ensino fundamental completo") == 1

    def test_medio(self):
        assert _nivel_escolaridade("ensino médio completo") == 2

    def test_superior(self):
        assert _nivel_escolaridade("graduação em direito") == 4

    def test_nao_identificado(self):
        assert _nivel_escolaridade("registro profissional") is None


class TestEmAndamento:
    def test_cursando(self):
        assert _eh_em_andamento("técnico em enfermagem (cursando)") is True

    def test_concluido(self):
        assert _eh_em_andamento("ensino médio completo") is False


class TestAvaliarElegibilidade:
    def test_sem_requisitos(self):
        pos = _make_position([])
        db = _make_db({})
        res = avaliar_elegibilidade(db, pos)
        assert res.estado == "indeterminado"
        assert "Sem requisitos" in res.resumo

    def test_escolaridade_atendida(self):
        pos = _make_position([
            {"texto": "ensino médio completo", "categoria": "escolaridade"},
        ])
        db = _make_db({"objetivo.nivel": "médio"})
        res = avaliar_elegibilidade(db, pos)
        assert res.estado == "elegivel"
        assert res.requisitos[0].estado == "atendido"

    def test_escolaridade_nao_atendida(self):
        pos = _make_position([
            {"texto": "ensino superior completo", "categoria": "escolaridade"},
        ])
        db = _make_db({"objetivo.nivel": "médio"})
        res = avaliar_elegibilidade(db, pos)
        assert res.estado == "nao_elegivel"
        assert res.requisitos[0].estado == "nao_atendido"

    def test_escolaridade_sem_dado(self):
        pos = _make_position([
            {"texto": "ensino médio completo", "categoria": "escolaridade"},
        ])
        db = _make_db({})
        res = avaliar_elegibilidade(db, pos)
        assert res.estado == "indeterminado"
        assert res.requisitos[0].estado == "indeterminado"

    def test_formacao_especifica_atendida(self):
        pos = _make_position([
            {"texto": "curso técnico em enfermagem", "categoria": "formacao_especifica"},
        ])
        db = _make_db({"formacao.cursos": ["técnico em enfermagem completo"]})
        res = avaliar_elegibilidade(db, pos)
        assert res.estado == "elegivel"
        assert res.requisitos[0].estado == "atendido"

    def test_formacao_especifica_em_andamento(self):
        pos = _make_position([
            {"texto": "curso técnico em enfermagem", "categoria": "formacao_especifica"},
        ])
        db = _make_db({"formacao.cursos": ["técnico em enfermagem (cursando)"]})
        res = avaliar_elegibilidade(db, pos)
        assert res.estado == "indeterminado"
        assert res.requisitos[0].estado == "indeterminado"
        assert "em andamento" in res.requisitos[0].justificativa

    def test_formacao_especifica_nao_atendida(self):
        pos = _make_position([
            {"texto": "curso técnico em enfermagem", "categoria": "formacao_especifica"},
        ])
        db = _make_db({"formacao.cursos": ["direito completo"]})
        res = avaliar_elegibilidade(db, pos)
        assert res.estado == "nao_elegivel"
        assert res.requisitos[0].estado == "nao_atendido"

    def test_formacao_sem_dado(self):
        pos = _make_position([
            {"texto": "curso técnico em enfermagem", "categoria": "formacao_especifica"},
        ])
        db = _make_db({})
        res = avaliar_elegibilidade(db, pos)
        assert res.estado == "indeterminado"

    def test_registro_atendido(self):
        pos = _make_position([
            {"texto": "registro no COREN", "categoria": "registro"},
        ])
        db = _make_db({"formacao.documentos": ["COREN ativo"]})
        res = avaliar_elegibilidade(db, pos)
        assert res.estado == "elegivel"
        assert res.requisitos[0].estado == "atendido"

    def test_registro_nao_atendido(self):
        pos = _make_position([
            {"texto": "registro no COREN", "categoria": "registro"},
        ])
        db = _make_db({"formacao.documentos": ["CNH"]})
        res = avaliar_elegibilidade(db, pos)
        assert res.estado == "nao_elegivel"
        assert res.requisitos[0].estado == "nao_atendido"

    def test_registro_sem_dado(self):
        pos = _make_position([
            {"texto": "registro no COREN", "categoria": "registro"},
        ])
        db = _make_db({})
        res = avaliar_elegibilidade(db, pos)
        assert res.estado == "indeterminado"

    def test_multiplos_requisitos_mistos(self):
        pos = _make_position([
            {"texto": "ensino médio completo", "categoria": "escolaridade"},
            {"texto": "registro no COREN", "categoria": "registro"},
        ])
        db = _make_db({"objetivo.nivel": "médio"})
        res = avaliar_elegibilidade(db, pos)
        # registro não tem dado → indeterminado
        assert res.estado == "indeterminado"

    def test_multiplos_requisitos_todos_atendidos(self):
        pos = _make_position([
            {"texto": "ensino médio completo", "categoria": "escolaridade"},
            {"texto": "registro no COREN", "categoria": "registro"},
        ])
        db = _make_db({
            "objetivo.nivel": "médio",
            "formacao.documentos": ["COREN ativo"],
        })
        res = avaliar_elegibilidade(db, pos)
        assert res.estado == "elegivel"

    def test_nao_elegivel_tem_prioridade_sobre_indeterminado(self):
        pos = _make_position([
            {"texto": "ensino superior completo", "categoria": "escolaridade"},
            {"texto": "registro no COREN", "categoria": "registro"},
        ])
        db = _make_db({"objetivo.nivel": "médio"})
        res = avaliar_elegibilidade(db, pos)
        # escolaridade não atendida → nao_elegivel (prioridade sobre indeterminado do registro)
        assert res.estado == "nao_elegivel"

    def test_requisito_adicional_idade(self):
        pos = _make_position([
            {"texto": "ser maior de 18 anos na data de inscrição", "categoria": "requisito"},
        ])
        db = _make_db({})
        res = avaliar_elegibilidade(db, pos)
        assert res.estado == "indeterminado"
        assert "idade" in res.requisitos[0].justificativa.lower() or "18" in res.requisitos[0].justificativa

    def test_resultado_tem_pagina(self):
        pos = _make_position([
            {"texto": "ensino médio completo", "categoria": "escolaridade", "pagina": 5},
        ])
        db = _make_db({"objetivo.nivel": "médio"})
        res = avaliar_elegibilidade(db, pos)
        assert res.requisitos[0].pagina == 5

    def test_resultado_tem_dado_perfil(self):
        pos = _make_position([
            {"texto": "ensino médio completo", "categoria": "escolaridade"},
        ])
        db = _make_db({"objetivo.nivel": "médio"})
        res = avaliar_elegibilidade(db, pos)
        assert res.requisitos[0].dado_perfil is not None

    def test_resumo_contem_contagens(self):
        pos = _make_position([
            {"texto": "ensino médio completo", "categoria": "escolaridade"},
        ])
        db = _make_db({"objetivo.nivel": "médio"})
        res = avaliar_elegibilidade(db, pos)
        assert "1 requisito(s)" in res.resumo
        assert "1 atendido(s)" in res.resumo
