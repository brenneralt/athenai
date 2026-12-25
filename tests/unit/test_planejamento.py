"""Testes unitários do Planejamento Reverso (GEMINI 5.5, Apêndice D)."""

from datetime import date, datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

from athenai.contests.planejamento import (
    DisciplinaPlano,
    ParametrosPlanejamento,
    PlanoSemanal,
    SemanaPlano,
    _buscar_dominio_por_disciplina,
    _calcular_prioridades,
    _distribuir_horas,
    _dias_uteis_ate_prova,
    _extrair_datas_edital,
    _extrair_disciplinas_posicao,
    gerar_plano_semanal,
)
from athenai.contests.models import Discipline, NoticeVersion, Position, Topic
from athenai.questions.models import DiagnosticItem, DiagnosticSession, Question, Attempt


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
    def test_sem_mediacao_nao_assume_50_por_cento(self):
        """ADR-010: ausência de dados ≠ domínio 50%.

        Sem medição, `dominio` fica `None` ("não medido") e a prioridade usa
        lacuna total (peso × 1.0) — o plano agenda estudo em vez de assumir
        domínio médio. Antes da correção o padrão era `DOMINIO_PADRAO = 0.5`
        (prioridade = peso × 0.5), o que escondia a falta de evidência.
        """
        disciplinas = [
            {"nome": "A", "peso": 2.0, "topicos": []},
            {"nome": "B", "peso": 1.0, "topicos": []},
        ]
        resultado = _calcular_prioridades(disciplinas, {})

        assert len(resultado) == 2
        for d in resultado:
            assert d.dominio is None, "sem medição → None (nunca 0.5)"
            assert d.prioridade == pytest.approx(
                d.peso * ParametrosPlanejamento.LACUNA_SEM_MEDIACAO
            )
        # Ordenado por prioridade decrescente (lacuna total × peso)
        assert resultado[0].nome == "A"
        assert resultado[0].prioridade == pytest.approx(2.0)
        assert resultado[1].nome == "B"
        assert resultado[1].prioridade == pytest.approx(1.0)
        # Regressão: o valor antigo (peso × 0.5) NÃO pode voltar
        assert resultado[0].prioridade != 1.0
        assert ParametrosPlanejamento.DOMINIO_NAO_MEDIDO is None

    def test_mistura_disciplina_medida_e_nao_medida(self):
        """Medição real manda na prioridade; sem medição, lacuna total."""
        disciplinas = [
            {"nome": "A", "peso": 2.0, "topicos": []},  # medido 0.8 → lacuna 0.2
            {"nome": "B", "peso": 1.0, "topicos": []},  # sem medição → lacuna 1.0
        ]
        resultado = _calcular_prioridades(disciplinas, {"a": 0.8})
        por_nome = {d.nome: d for d in resultado}

        assert por_nome["A"].dominio == 0.8
        assert por_nome["A"].prioridade == pytest.approx(2.0 * 0.2)  # 0.4
        assert por_nome["B"].dominio is None
        assert por_nome["B"].prioridade == pytest.approx(1.0)
        # B (sem medição, lacuna total) fica à frente de A (medido em 0.8):
        # ausência de evidência não pode parecer "metade dominada".
        assert resultado[0].nome == "B"
        assert resultado[1].nome == "A"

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


class TestImprimirPlano:
    def test_disciplina_sem_mediacao_exibe_nao_medido(self):
        """ADR-010: exibição honesta — "não medido", nunca 50%."""
        from athenai.contests.planejamento import imprimir_plano

        plano = PlanoSemanal(
            posicao_id=1,
            cargo="Recenseador",
            data_prova=date.today() + timedelta(days=60),
            hoje=date.today(),
            dias_restantes=40,
            horas_liquidas_totais=100.0,
            horas_estudo_novo=60.0,
            horas_revisao=20.0,
            horas_simulado=10.0,
            horas_folga=10.0,
            disciplinas=[
                DisciplinaPlano(
                    nome="Informática",
                    peso=1.0,
                    dominio=None,  # sem medição (ADR-010)
                    prioridade=1.0,
                    horas_sugeridas=2.0,
                    topicos=[],
                )
            ],
            semanas=[],
        )

        linhas: list[str] = []
        imprimir_plano(plano, linhas.append)
        texto = "\n".join(linhas)

        assert "não medido" in texto
        assert "50%" not in texto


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

    def test_disciplinas_sem_mediacao_ficam_nao_medido(self):
        """ADR-010: plano sem diagnóstico não marca 50% de domínio.

        Ausência de dados fica `None` ("não medido") e a prioridade usa
        lacuna total — o plano agenda estudo em vez de assumir domínio médio.
        """
        pos = _make_position()
        db = _make_db({"tempo.semana_horas": "3", "tempo.fim_semana_horas": "4"})
        plano = gerar_plano_semanal(db, pos)

        assert len(plano.disciplinas) == 3
        for d in plano.disciplinas:
            assert d.dominio is None
            assert d.prioridade == pytest.approx(d.peso)  # lacuna total
        assert plano.parametros["dominio_ausente"] == "nao_medido"


class TestParametros:
    def test_versao(self):
        assert ParametrosPlanejamento.VERSAO == "v1"
    
    def test_reservas_somam_menos_que_1(self):
        total = (ParametrosPlanejamento.RESERVA_REVISAO + 
                 ParametrosPlanejamento.RESERVA_SIMULADO + 
                 ParametrosPlanejamento.RESERVA_FOLGA)
        assert total < 1.0
        assert total == 0.40  # 20% + 10% + 10%


class TestBuscarDominioPorDisciplina:
    """Testes da integração planejamento ↔ banco de questões (Fase 2)."""
    
    def _make_diagnostic_session(self, db, disc_acerto: dict):
        """Cria sessão de diagnóstico com itens."""
        sessao = DiagnosticSession(
            id=1,
            edital_chave="ibge-03-2026",
            disciplinas=list(disc_acerto.keys()),
            questoes_por_disciplina=5,
            estado="concluido",
            concluido_em=datetime.now(timezone.utc),
        )
        db.add(sessao)
        db.flush()
        
        qid = 1
        for disc, (acertos, total) in disc_acerto.items():
            for i in range(total):
                q = Question(
                    id=qid,
                    banca="Cebraspe",
                    ano=2026,
                    orgao="IBGE",
                    cargo="Recenseador",
                    disciplina=disc,
                    assunto="Teste",
                    enunciado=f"Questão {qid}",
                    gabarito="A",
                    origem="importado",
                )
                db.add(q)
                db.flush()
                
                item = DiagnosticItem(
                    sessao_id=sessao.id,
                    question_id=q.id,
                    disciplina=disc,
                    resposta="A" if i < acertos else "B",
                    acerto=(i < acertos),
                    tempo_segundos=60,
                    confianca_declarada=80,
                )
                db.add(item)
                qid += 1
        db.flush()
        return sessao
    
    def _make_attempts(self, db, disc_acerto: dict, nivel="independente", start_id=100):
        """Cria tentativas independentes/avaliação."""
        qid = start_id
        for disc, (acertos, total) in disc_acerto.items():
            for i in range(total):
                q = Question(
                    id=qid,
                    banca="Cebraspe",
                    ano=2026,
                    orgao="IBGE",
                    cargo="Recenseador",
                    disciplina=disc,
                    assunto="Teste",
                    enunciado=f"Questão {qid}",
                    gabarito="A",
                    origem="importado",
                )
                db.add(q)
                db.flush()
                
                t = Attempt(
                    question_id=q.id,
                    resposta="A" if i < acertos else "B",
                    acerto=(i < acertos),
                    tempo_segundos=60,
                    confianca_declarada=80,
                    nivel_assistencia=nivel,
                    tipo_sessao="estudo",
                    data=datetime.now(timezone.utc),
                )
                db.add(t)
                qid += 1
        db.flush()
    
    def test_apenas_diagnostico(self, db_session):
        """Domínio vem apenas do diagnóstico concluído."""
        # Diagnóstico: Português 4/5 (80%), Matemática 2/5 (40%)
        self._make_diagnostic_session(db_session, {
            "Língua Portuguesa": (4, 5),
            "Matemática": (2, 5),
        })
        
        dominios = _buscar_dominio_por_disciplina(db_session)
        
        assert "língua portuguesa" in dominios
        assert "matemática" in dominios
        assert abs(dominios["língua portuguesa"] - 0.8) < 0.01
        assert abs(dominios["matemática"] - 0.4) < 0.01
    
    def test_apenas_tentativas_independentes(self, db_session):
        """Domínio vem apenas de tentativas independentes (amostra >= 3)."""
        # Tentativas: Português 7/10 (70%), Matemática 3/5 (60%)
        self._make_attempts(db_session, {
            "Língua Portuguesa": (7, 10),
            "Matemática": (3, 5),
        })
        
        dominios = _buscar_dominio_por_disciplina(db_session)
        
        assert abs(dominios["língua portuguesa"] - 0.7) < 0.01
        assert abs(dominios["matemática"] - 0.6) < 0.01
    
    def test_tentativas_ignoram_nao_independentes(self, db_session):
        """Tentativas com assistência não contam para domínio."""
        # 10 tentativas com assistência (não devem contar)
        self._make_attempts(db_session, {
            "Língua Portuguesa": (9, 10),  # 90% mas com ajuda
        }, nivel="explicacao", start_id=100)
        
        # 3 tentativas independentes (devem contar)
        self._make_attempts(db_session, {
            "Língua Portuguesa": (1, 3),  # 33% independente
        }, nivel="independente", start_id=200)
        
        dominios = _buscar_dominio_por_disciplina(db_session)
        
        # Deve usar apenas as independentes (33%)
        assert abs(dominios["língua portuguesa"] - 1/3) < 0.02
    
    def test_combinacao_diagnostico_e_tentativas(self, db_session):
        """Combina diagnóstico (peso maior) com tentativas (ponderado por amostra)."""
        # Diagnóstico: Português 4/5 = 80%
        self._make_diagnostic_session(db_session, {
            "Língua Portuguesa": (4, 5),
        })
        # Tentativas: Português 6/10 = 60% (amostra maior)
        self._make_attempts(db_session, {
            "Língua Portuguesa": (6, 10),
        })
        
        dominios = _buscar_dominio_por_disciplina(db_session)
        
        # Média ponderada: diagnóstico peso 1, tentativas peso min(10/10, 2) = 1
        # (0.8 * 1 + 0.6 * 1) / 2 = 0.7
        assert abs(dominios["língua portuguesa"] - 0.7) < 0.02
    
    def test_sem_dados_retorna_vazio(self, db_session):
        """Sem diagnóstico nem tentativas retorna dict vazio."""
        dominios = _buscar_dominio_por_disciplina(db_session)
        assert dominios == {}
    
    def test_amostra_insuficiente_ignora_tentativas(self, db_session):
        """Tentativas com menos de 3 questões são ignoradas."""
        self._make_attempts(db_session, {
            "Língua Portuguesa": (2, 2),  # 100% mas só 2 questões
        })
        
        dominios = _buscar_dominio_por_disciplina(db_session)
        
        # Não deve considerar (amostra < 3)
        assert "língua portuguesa" not in dominios


# Fixture para sessão de banco real
@pytest.fixture
def db_session(tmp_path):
    """Fixture que fornece sessão de banco para testes de integração.

    Banco temporário (nunca o `storage/athenai.db` do projeto): um `drop_all`
    no final não pode apagar dados reais do usuário.
    """
    from athenai.core.database import Base, make_engine, make_session_factory

    engine = make_engine(tmp_path / "plano_teste.db")
    Base.metadata.create_all(engine)
    factory = make_session_factory(engine)
    session = factory()
    yield session
    session.close()
    Base.metadata.drop_all(engine)
    engine.dispose()