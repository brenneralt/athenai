"""Testes unitários do Compatibility Engine (GEMINI 9.5)."""

from unittest.mock import MagicMock

import pytest

from athenai.contests.compatibilidade import (
    EstadoProbabilidade,
    FatorAdequacao,
    IndiceAdequacao,
    Prontidao,
    ProbabilidadeAprovacao,
    ResultadoCompatibilidade,
    _avaliar_escolaridade,
    _avaliar_regiao,
    _avaliar_remuneracao,
    _avaliar_preferencias,
    _avaliar_disciplinas,
    _avaliar_vagas,
    _avaliar_exigencias_adicionais,
    _avaliar_elegibilidade_para_adequacao,
    calcular_indice_adequacao,
    calcular_prontidao,
    estimar_probabilidade_aprovacao,
)
from athenai.contests.eligibilidade import RequisitoAvaliado, ResultadoElegibilidade
from athenai.contests.models import Discipline, NoticeVersion, Position, Requirement, Topic


def _make_position(requisitos: list[dict] = None, disciplinas: list[dict] = None) -> Position:
    """Cria uma Position mock."""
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
    
    # Adiciona edital mock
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
                "prova_objetiva": {"valor": "2027-01-31"},
            },
        },
        extracao_estado="conferido",
    )
    pos.edital = ev
    
    # Requisitos
    if requisitos:
        reqs = []
        for i, r in enumerate(requisitos):
            req = Requirement(
                id=i+1,
                position_id=1,
                texto=r["texto"],
                categoria=r["categoria"],
                pagina=r.get("pagina", 1),
                origem="declarado e conferido",
                estado_revisao="confirmado",
            )
            reqs.append(req)
        pos.requisitos = reqs
    else:
        pos.requisitos = []
    
    # Disciplinas
    if disciplinas:
        discs = []
        for i, d in enumerate(disciplinas):
            disc = Discipline(
                id=i+1,
                position_id=1,
                nome=d["nome"],
                quantidade_questoes=d.get("quantidade_questoes"),
                peso=d.get("peso"),
            )
            discs.append(disc)
        pos.disciplinas = discs
    else:
        pos.disciplinas = []
    
    return pos


def _make_db(fatos: dict[str, object] = None) -> MagicMock:
    """Cria um db mock com fatos de perfil."""
    db = MagicMock()
    fatos_list = []
    if fatos:
        for chave, valor in fatos.items():
            f = MagicMock()
            f.chave = chave
            f.valor = valor
            f.estado = "ativo"
            fatos_list.append(f)

    mock_scalars = MagicMock()
    mock_scalars.all.return_value = fatos_list
    db.scalars.return_value = mock_scalars
    db.refresh = MagicMock()
    return db


class TestAvaliarElegibilidadeParaAdequacao:
    def test_elegivel(self):
        res = ResultadoElegibilidade(
            estado="elegivel",
            requisitos=[RequisitoAvaliado("", "", None, "atendido", None, "")],
            resumo="",
        )
        assert _avaliar_elegibilidade_para_adequacao(res) == 100

    def test_provavelmente_elegivel(self):
        res = ResultadoElegibilidade(
            estado="provavelmente_elegivel",
            requisitos=[],
            resumo="",
        )
        assert _avaliar_elegibilidade_para_adequacao(res) == 70

    def test_indeterminado(self):
        res = ResultadoElegibilidade(
            estado="indeterminado",
            requisitos=[],
            resumo="",
        )
        assert _avaliar_elegibilidade_para_adequacao(res) == 40

    def test_nao_elegivel(self):
        res = ResultadoElegibilidade(
            estado="nao_elegivel",
            requisitos=[],
            resumo="",
        )
        assert _avaliar_elegibilidade_para_adequacao(res) == 0


class TestAvaliarEscolaridade:
    def test_atende(self):
        pos = _make_position()
        pos.escolaridade_exigida = "ensino médio completo"
        score, desc = _avaliar_escolaridade(pos, {"objetivo.nivel": "médio"})
        assert score == 20
        assert "atende" in desc

    def test_excede(self):
        pos = _make_position()
        pos.escolaridade_exigida = "ensino médio completo"
        score, desc = _avaliar_escolaridade(pos, {"objetivo.nivel": "superior"})
        assert score == 20

    def test_nao_atende(self):
        pos = _make_position()
        pos.escolaridade_exigida = "ensino superior completo"
        score, desc = _avaliar_escolaridade(pos, {"objetivo.nivel": "médio"})
        assert score == -20
        assert "inferior" in desc

    def test_sem_dado(self):
        pos = _make_position()
        score, desc = _avaliar_escolaridade(pos, {})
        assert score == 0


class TestAvaliarRegiao:
    def test_dentro(self):
        pos = _make_position()
        pos.localidade = "Brasília - DF"
        score, desc = _avaliar_regiao(pos, {"objetivo.regioes": ["DF", "Goiás"]})
        assert score == 20
        assert "dentro" in desc

    def test_fora(self):
        pos = _make_position()
        pos.localidade = "São Paulo - SP"
        score, desc = _avaliar_regiao(pos, {"objetivo.regioes": ["DF", "Goiás"]})
        assert score == -15
        assert "fora" in desc

    def test_sem_dado(self):
        pos = _make_position()
        pos.localidade = ""
        score, desc = _avaliar_regiao(pos, {})
        assert score == 0


class TestAvaliarRemuneracao:
    def test_prioridade(self):
        pos = _make_position()
        score, desc = _avaliar_remuneracao(pos, {"objetivo.prioridades": "salário"})
        assert score == 15

    def test_sem_prioridade(self):
        pos = _make_position()
        score, desc = _avaliar_remuneracao(pos, {"objetivo.prioridades": "estabilidade"})
        assert score == 5


class TestAvaliarPreferencias:
    def test_federal(self):
        pos = _make_position()
        pos.edital.extracao["edital"]["orgao"]["valor"] = "Ministério Federal"
        score, desc = _avaliar_preferencias(pos, {"objetivo.tipos_orgao": "federal"})
        assert score == 10
        assert "federal" in desc.lower()

    def test_banca(self):
        pos = _make_position()
        pos.edital.extracao["edital"]["banca"]["valor"] = "Cesgranrio"
        score, desc = _avaliar_preferencias(pos, {"objetivo.bancas": "Cesgranrio"})
        assert score == 10


class TestAvaliarDisciplinas:
    def test_com_dificuldade(self):
        pos = _make_position(disciplinas=[
            {"nome": "Língua Portuguesa", "quantidade_questoes": 10, "peso": 2.0},
            {"nome": "Matemática", "quantidade_questoes": 5, "peso": 1.0},
        ])
        # "portuguesa" está em "Língua Portuguesa"
        score, desc = _avaliar_disciplinas(pos, {"dificuldade.materias": ["portuguesa"]})
        assert score == -10
        assert "portuguesa" in desc.lower() or "língua" in desc.lower()

    def test_sem_dificuldade(self):
        pos = _make_position(disciplinas=[
            {"nome": "Língua Portuguesa", "quantidade_questoes": 10, "peso": 2.0},
        ])
        score, desc = _avaliar_disciplinas(pos, {"dificuldade.materias": ["informática"]})
        assert score == 5
        assert "nenhuma" in desc.lower()


class TestAvaliarVagas:
    def test_muitas(self):
        pos = _make_position()
        pos.vagas_ampla = 100
        score, desc = _avaliar_vagas(pos, {})
        assert score == 10

    def test_moderadas(self):
        pos = _make_position()
        pos.vagas_ampla = 20
        score, desc = _avaliar_vagas(pos, {})
        assert score == 5

    def test_poucas(self):
        pos = _make_position()
        pos.vagas_ampla = 5
        score, desc = _avaliar_vagas(pos, {})
        assert score == 0

    def test_nao_informado(self):
        pos = _make_position()
        pos.vagas_ampla = None
        pos.vagas_pcd = None
        pos.vagas_outras_reservas = None
        score, desc = _avaliar_vagas(pos, {})
        assert score == -5


class TestAvaliarExigenciasAdicionais:
    def test_com_exigencia(self):
        pos = _make_position(requisitos=[
            {"texto": "Teste de aptidão física", "categoria": "requisito"},
        ])
        score, desc = _avaliar_exigencias_adicionais(pos)
        assert score == -10
        assert "físico" in desc.lower() or "aptidão" in desc.lower()

    def test_sem_exigencia(self):
        pos = _make_position(requisitos=[
            {"texto": "Ser maior de 18 anos", "categoria": "requisito"},
        ])
        score, desc = _avaliar_exigencias_adicionais(pos)
        assert score == 0


class TestCalcularIndiceAdequacao:
    def test_completo(self):
        pos = _make_position(
            requisitos=[{"texto": "ensino médio completo", "categoria": "escolaridade"}],
            disciplinas=[{"nome": "Língua Portuguesa", "quantidade_questoes": 10, "peso": 2.0}],
        )
        db = _make_db({
            "objetivo.nivel": "médio",
            "objetivo.regioes": ["DF"],
            "objetivo.prioridades": "salário",
            "objetivo.tipos_orgao": "federal",
            "objetivo.bancas": "Cesgranrio",
            "dificuldade.materias": [],
        })
        eleg = ResultadoElegibilidade(
            estado="elegivel",
            requisitos=[RequisitoAvaliado("ensino médio completo", "escolaridade", 1, "atendido", "nivel", "")],
            resumo="1 requisito(s): 1 atendido(s)",
        )
        idx = calcular_indice_adequacao(db, pos, eleg)
        
        assert 0 <= idx.valor <= 100
        assert len(idx.fatores_positivos) > 0
        assert idx.peso_versionado == "v1"

    def test_nao_elegivel_baixo(self):
        pos = _make_position()
        db = _make_db({})
        eleg = ResultadoElegibilidade(estado="nao_elegivel", requisitos=[], resumo="")
        idx = calcular_indice_adequacao(db, pos, eleg)
        
        # Elegibilidade 0 puxa para baixo
        assert idx.valor < 50


class TestCalcularProntidao:
    def test_sem_diagnostico(self):
        pos = _make_position()
        db = _make_db({})
        pront = calcular_prontidao(db, pos)
        
        assert pront.valor is None
        assert pront.tamanho_amostra == 0
        assert len(pront.detalhes_por_disciplina) >= 0


class TestEstimarProbabilidadeAprovacao:
    def test_nao_elegivel(self):
        eleg = ResultadoElegibilidade(estado="nao_elegivel", requisitos=[], resumo="")
        pront = Prontidao(valor=None, detalhes_por_disciplina=[], tamanho_amostra=0)
        adeq = IndiceAdequacao(valor=80, fatores_positivos=[], fatores_negativos=[], peso_versionado="v1")
        
        prob = estimar_probabilidade_aprovacao(adeq, pront, eleg)
        
        assert prob.estado == "baixa"
        assert "não elegível" in prob.justificativa.lower()

    def test_sem_diagnostico_alta_adequacao(self):
        eleg = ResultadoElegibilidade(estado="elegivel", requisitos=[], resumo="")
        pront = Prontidao(valor=None, detalhes_por_disciplina=[], tamanho_amostra=0)
        adeq = IndiceAdequacao(valor=85, fatores_positivos=[], fatores_negativos=[], peso_versionado="v1")
        
        prob = estimar_probabilidade_aprovacao(adeq, pront, eleg)
        
        assert prob.estado == "media"
        assert "sem diagnóstico" in prob.justificativa.lower() or "sem base" in prob.justificativa.lower()

    def test_sem_diagnostico_adequacao_media(self):
        eleg = ResultadoElegibilidade(estado="elegivel", requisitos=[], resumo="")
        pront = Prontidao(valor=None, detalhes_por_disciplina=[], tamanho_amostra=0)
        adeq = IndiceAdequacao(valor=65, fatores_positivos=[], fatores_negativos=[], peso_versionado="v1")
        
        prob = estimar_probabilidade_aprovacao(adeq, pront, eleg)
        
        assert prob.estado == "media"

    def test_sem_diagnostico_adequacao_baixa(self):
        eleg = ResultadoElegibilidade(estado="elegivel", requisitos=[], resumo="")
        pront = Prontidao(valor=None, detalhes_por_disciplina=[], tamanho_amostra=0)
        adeq = IndiceAdequacao(valor=40, fatores_positivos=[], fatores_negativos=[], peso_versionado="v1")
        
        prob = estimar_probabilidade_aprovacao(adeq, pront, eleg)
        
        assert prob.estado == "baixa"