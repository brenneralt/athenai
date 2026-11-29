"""Testes unitários do Planejamento Reverso (GEMINI 5.5, Apêndice D)."""

from datetime import date, timedelta
from unittest.mock import MagicMock

import pytest

from athenai.contests.planejamento import (
    DisciplinaPlano,
    ParametrosPlanejamento,
    PlanoSemanal,
    SemanaPlano,
    _calcular_prioridades,
    _distribuir_horas,
    _dias_uteis_ate_prova,
    _extrair_datas_edital,
    _extrair_disciplinas_posicao,
    gerar_plano_semanal,
)
from athenai.contests.models import Discipline, NoticeVersion, Position, Topic


def _make_position() -> Position:
    """Cria uma Position mock com disciplinas e edital."""
    pos = Position(
        id=1,
        notice_version_id=1,
        nome="Recenseador",
        escolaridade_exigida="ensino médio completo",
        localidade="Brasília - DF",
        remuneracao="R$ 4.166,27",
        vagas_ampla=40,
        vagas_pcd=4,
        origem="declarado e conferido",
        estado_revisao="confirmado",
    )
    
    # Edital com data da prova futura
    ev = NoticeVersion(
        id=1,
        chave="ibge-03-2026",
        arquivo="edital.pdf",
        hash_sha256="abc123",
        versao=1,
        extracao={
            "edital": {
                "orgao": {"valor": "Instituto Brasileiro de Geografia e Estatística (IBGE)"},
                "banca": {"valor": "Cesgranrio"},
            },
            "datas": {
                "prova_objetiva": {"valor": (date.today() + timedelta(days=60)).isoformat()},
                "inscricao_inicio": {"valor": "2026-11-05"},
                "inscricao_fim": {"valor": "2026-11-25"},
            },
        },
        extracao_estado="conferido",
    )
    pos.edital = ev
    
    # Disciplinas
    disc1 = Discipline(id=1, position_id=1, nome="Língua Portuguesa", peso=2.0, quantidade_questoes=10)
    disc2 = Discipline(id=2, position_id=1, nome="Matemática", peso=1.0, quantidade_questoes=5)
    disc3 = Discipline(id=3, position_id=1, nome="Informática", peso=1.0, quantidade_questoes=5)
    
    # Tópicos
    disc1.topicos = [
        Topic(id=1, discipline_id=1, texto="Concordância verbal", pagina=12),
        Topic(id=2, discipline_id=1, texto="Regência verbal", pagina=13),
    ]
    disc2.topicos = [
        Topic(id=3, discipline_id=2, texto="Porcentagem", pagina=15),
    ]
    disc3.topicos = [
        Topic(id=4, discipline_id=3, texto="Pacote Office", pagina=18),
    ]
    
    pos.disciplinas = [disc1, disc2, disc3]
    pos.requisitos = []
    
    return pos


def _make_db(fatos: dict = None) -> MagicMock:
    """Cria db mock."""
    db = MagicMock()
    if fatos:
        fatos_list = []
        for chave, valor in fatos.items():
            f = MagicMock()
            f.chave = chave
            f.valor = valor
            f.estado = "ativo"
            fatos_list.append(f)
        mock_scalars = MagicMock()
        mock_scalars.all.return_value = fatos_list
        mock_scalars.first.return_value = fatos_list[0] if fatos_list else None
        db.scalars.return_value = mock_scalars
    else:
        mock_scalars = MagicMock()
        mock_scalars.all.return_value = []
        mock_scalars.first.return_value = None
        db.scalars.return_value = mock_scalars
    
    db.refresh = MagicMock()
    return db


class TestDiasUteisAteProva:
    def test_prova_futura(self):
        hoje = date.today()
        prova = hoje + timedelta(days=10)
        dias = _dias_uteis_ate_prova(hoje, prova)
        assert dias > 0
        assert dias <= 10  # não pode ser mais que dias corridos

    def test_prova_hoje(self):
        # Usa uma segunda-feira como "hoje" para testar
        segunda = date(2026, 11, 30)  # uma segunda-feira
        dias = _dias_uteis_ate_prova(segunda, segunda)
        assert dias == 1  # hoje conta se for dia útil

    def test_prova_passada(self):
        hoje = date.today()
        prova = hoje - timedelta(days=5)
        dias = _dias_uteis_ate_prova(hoje, prova)
        assert dias == 0


class TestExtrairDatasEdital:
    def test_com_datas(self):
        pos = _make_position()
        datas = _extrair_datas_edital(pos.edital)
        assert "prova_objetiva" in datas
        assert isinstance(datas["prova_objetiva"], date)

    def test_sem_datas(self):
        ev = NoticeVersion(
            id=1, chave="x", arquivo="x.pdf", hash_sha256="x", versao=1,
            extracao={"datas": {}}, extracao_estado="conferido"
        )
        datas = _extrair_datas_edital(ev)
        assert datas == {}


class TestExtrairDisciplinasPosicao:
    def test_extrair(self):
        pos = _make_position()
        disciplinas = _extrair_disciplinas_posicao(pos)
        assert len(disciplinas) == 3
        assert disciplinas[0]["nome"] == "Língua Portuguesa"
        assert disciplinas[0]["peso"] == 2.0
        assert len(disciplinas[0]["topicos"]) == 2


class TestCalcularPrioridades:
    def test_prioridade_peso_dominio(self):
        disciplinas = [
            {"nome": "A", "peso": 2.0, "topicos": []},
            {"nome": "B", "peso": 1.0, "topicos": []},
        ]
        # Domínio padrão = 0.5
        resultado = _calcular_prioridades(disciplinas, {})
        assert len(resultado) == 2
        # Prioridade = peso * (1 - 0.5) = peso * 0.5
        assert resultado[0].prioridade == 1.0  # 2.0 * 0.5
        assert resultado[1].prioridade == 0.5  # 1.0 * 0.5
        # Ordenado decrescente
        assert resultado[0].nome == "A"
        assert resultado[1].nome == "B"

    def test_dominio_medido(self):
        disciplinas = [
            {"nome": "A", "peso": 2.0, "topicos": []},
            {"nome": "B", "peso": 1.0, "topicos": []},
        ]
        dominios = {"a": 0.8, "b": 0.2}  # A tem domínio alto, B baixo
        resultado = _calcular_prioridades(disciplinas, dominios)
        # A: 2.0 * (1-0.8) = 0.4
        # B: 1.0 * (1-0.2) = 0.8
        assert resultado[0].nome == "B"  # B tem prioridade maior
        assert resultado[1].nome == "A"


class TestDistribuirHoras:
    def test_proporcional(self):
        disciplinas = [
            DisciplinaPlano(nome="A", peso=2.0, dominio=0.5, prioridade=1.0, horas_sugeridas=0, topicos=[]),
            DisciplinaPlano(nome="B", peso=1.0, dominio=0.5, prioridade=0.5, horas_sugeridas=0, topicos=[]),
        ]
        resultado = _distribuir_horas(disciplinas, 10.0)
        # A tem prioridade 2x B, então deve receber ~6.67h e B ~3.33h
        assert resultado[0].horas_sugeridas > resultado[1].horas_sugeridas
        assert abs(sum(d.horas_sugeridas for d in resultado) - 10.0) < 0.1

    def test_minimo_por_disciplina(self):
        disciplinas = [
            DisciplinaPlano(nome="A", peso=1.0, dominio=0.5, prioridade=0.5, horas_sugeridas=0, topicos=[]),
            DisciplinaPlano(nome="B", peso=1.0, dominio=0.5, prioridade=0.5, horas_sugeridas=0, topicos=[]),
            DisciplinaPlano(nome="C", peso=1.0, dominio=0.5, prioridade=0.5, horas_sugeridas=0, topicos=[]),
            DisciplinaPlano(nome="D", peso=1.0, dominio=0.5, prioridade=0.5, horas_sugeridas=0, topicos=[]),
            DisciplinaPlano(nome="E", peso=1.0, dominio=0.5, prioridade=0.5, horas_sugeridas=0, topicos=[]),
        ]
        # 5 disciplinas, minimo 2h cada = 10h, mas só temos 8h
        resultado = _distribuir_horas(disciplinas, 8.0)
        for d in resultado:
            assert d.horas_sugeridas >= ParametrosPlanejamento.MIN_HORAS_DISCIPLINA


class TestGerarPlanoSemanal:
    def test_sem_horas_declaradas(self):
        pos = _make_position()
        db = _make_db({})  # sem fatos de horas
        plano = gerar_plano_semanal(db, pos)
        
        assert isinstance(plano, PlanoSemanal)
        assert len(plano.avisos) > 0
        assert "não declaradas" in plano.avisos[0].lower()

    def test_com_horas_declaradas(self):
        pos = _make_position()
        db = _make_db({
            "tempo.semana_horas": "3",
            "tempo.fim_semana_horas": "4",
        })
        plano = gerar_plano_semanal(db, pos)
        
        assert isinstance(plano, PlanoSemanal)
        assert plano.horas_liquidas_totais > 0
        assert plano.horas_estudo_novo > 0
        assert len(plano.disciplinas) == 3
        assert len(plano.semanas) > 0
        
        # Verifica reservas
        assert plano.horas_revisao > 0
        assert plano.horas_simulado > 0
        assert plano.horas_folga > 0
        
        # Soma das reservas + estudo novo ~= total
        soma = (plano.horas_estudo_novo + plano.horas_revisao + 
                plano.horas_simulado + plano.horas_folga)
        assert abs(soma - plano.horas_liquidas_totais) < 1.0

    def test_prova_passada(self):
        pos = _make_position()
        pos.edital.extracao["datas"]["prova_objetiva"]["valor"] = (date.today() - timedelta(days=1)).isoformat()
        db = _make_db({"tempo.semana_horas": "3", "tempo.fim_semana_horas": "4"})
        plano = gerar_plano_semanal(db, pos)
        
        assert plano.dias_restantes == 0
        assert "passou" in plano.avisos[0].lower()

    def test_sem_disciplinas(self):
        pos = _make_position()
        pos.disciplinas = []
        db = _make_db({"tempo.semana_horas": "3", "tempo.fim_semana_horas": "4"})
        plano = gerar_plano_semanal(db, pos)
        
        assert "disciplina" in plano.avisos[0].lower()


class TestParametros:
    def test_versao(self):
        assert ParametrosPlanejamento.VERSAO == "v1"
    
    def test_reservas_somam_menos_que_1(self):
        total = (ParametrosPlanejamento.RESERVA_REVISAO + 
                 ParametrosPlanejamento.RESERVA_SIMULADO + 
                 ParametrosPlanejamento.RESERVA_FOLGA)
        assert total < 1.0
        assert total == 0.40  # 20% + 10% + 10%