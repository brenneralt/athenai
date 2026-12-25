"""Testes unitários do Professor adaptativo (Fase 3b/4, GEMINI 10.4, 12)."""

from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from athenai.core.config import Settings
from athenai.core.database import Base, make_engine, make_session_factory
from athenai.questions.teaching.professor import (
    gerar_explicacao,
    gerar_pista_progresiva,
    corrigir_com_feedback,
    estimar_dominio_habilidade,
    gerar_aula_estruturada,
    gerar_resolucao_guiada,
    propor_desafio_deliberado,
    calcular_dependencia_ajuda,
    montar_resumo_historico,
    gerar_revisao_sm2,
    ProfessorContext,
    RespostaProfessor,
    AulaEstruturada,
    DesafioDeliberado,
    DependenciaAjuda,
)
from athenai.questions.models import (
    Question,
    Attempt,
    ErrorAnalysis,
    SpacedRepetitionCard,
    NivelAssistencia,
)
import athenai.core.models  # noqa: F401
import athenai.profile.models  # noqa: F401
import athenai.interview.models  # noqa: F401
import athenai.contests.models  # noqa: F401


@pytest.fixture
def question_teste() -> Question:
    """Cria uma questão de teste."""
    return Question(
        id=1001,
        banca="CESPE",
        ano=2023,
        orgao="IBGE",
        cargo="Recenseador",
        disciplina="Língua Portuguesa",
        assunto="Acentuação Gráfica",
        enunciado="Assinale a alternativa em que a acentuação gráfica está incorreta: (A) O menino; (B) A menina; (C) O meninos; (D) As meninas; (E) Os meninos.",
        gabarito="C",
        origem="importado",
    )


@pytest.fixture
def contexto_teste() -> ProfessorContext:
    """Cria um contexto de professor para testes."""
    return ProfessorContext(
        edital_chave="ibge-03-2026",
        disciplinas=["Língua Portuguesa", "Matemática"],
        prioridades={"Língua Portuguesa": 0.8, "Matemática": 0.6},
        dominio_medido={"língua portuguesa": 0.75, "matemática": 0.45},
    )


class TestGerarExplicacao:
    """Testes da função gerar_explicacao."""
    
    def test_retorna_resposta_professor(
        self,
        contexto_teste: ProfessorContext,
        question_teste: Question,
    ):
        """Verifica que retorna RespostaProfessor com estrutura correta."""
        resposta = gerar_explicacao(contexto_teste, question_teste)
        
        assert isinstance(resposta, RespostaProfessor)
        assert resposta.nivel_assistencia == "demonstracao"
        assert "gabarito" in resposta.mensagem.lower()
        assert "fonte" in resposta.mensagem.lower() or "referência" in resposta.mensagem.lower()
    
    def test_inclui_informacoes_questao(
        self,
        contexto_teste: ProfessorContext,
        question_teste: Question,
    ):
        """Verifica que o enunciado é incluído na resposta."""
        resposta = gerar_explicacao(contexto_teste, question_teste)
        
        assert question_teste.enunciado in resposta.mensagem
        assert "Língua Portuguesa" in resposta.mensagem
        assert "Acentuação Gráfica" in resposta.mensagem


class TestGerarPistaProgressiva:
    """Testes da função gerar_pista_progresiva."""
    
    def test_pista_nivel_1(
        self,
        contexto_teste: ProfessorContext,
        question_teste: Question,
    ):
        """Pista nível 1 identifica o tema."""
        resposta = gerar_pista_progresiva(contexto_teste, question_teste, nível=1)
        
        assert "Acentuação Gráfica" in resposta.mensagem or "Língua Portuguesa" in resposta.mensagem
        assert resposta.nivel_assistencia == "pistas"
    
    def test_pista_nivel_2(
        self,
        contexto_teste: ProfessorContext,
        question_teste: Question,
    ):
        """Pista nível 2 dá dica mais específica."""
        resposta = gerar_pista_progresiva(contexto_teste, question_teste, nível=2)
        
        assert resposta.mensagem != ""
        assert resposta.nivel_assistencia == "pistas"
    
    def test_pista_nivel_3(
        self,
        contexto_teste: ProfessorContext,
        question_teste: Question,
    ):
        """Pista nível 3 indica o gabarito."""
        resposta = gerar_pista_progresiva(contexto_teste, question_teste, nível=3)
        
        assert question_teste.gabarito in resposta.mensagem
        assert resposta.proxima_acao == "marcar_correto"


class TestCorrigirComFeedback:
    """Testes da função corrigir_com_feedback."""
    
    def test_correto(
        self,
        contexto_teste: ProfessorContext,
        question_teste: Question,
    ):
        """Verifica feedback quando usuário acerta."""
        resposta = corrigir_com_feedback(
            contexto_teste,
            question_teste,
            resposta_usuario="C",
        )
        
        assert "Correto" in resposta.mensagem or "🎉" in resposta.mensagem
        assert resposta.proxima_acao == "continuar"
        assert resposta.nivel_assistencia == "independente"
    
    def test_incorreto(
        self,
        contexto_teste: ProfessorContext,
        question_teste: Question,
    ):
        """Verifica feedback quando usuário erra."""
        resposta = corrigir_com_feedback(
            contexto_teste,
            question_teste,
            resposta_usuario="A",
        )
        
        assert "Incorreto" in resposta.mensagem or "❌" in resposta.mensagem
        assert question_teste.gabarito in resposta.mensagem
    
    def test_sem_acervo_nao_inventa_fonte(
        self,
        contexto_teste: ProfessorContext,
        question_teste: Question,
    ):
        """Regressão (GEMINI 4.7): sem fonte recuperada, NUNCA simular
        documento do Knowledge Engine — lista vazia + nota honesta."""
        resposta = corrigir_com_feedback(
            contexto_teste,
            question_teste,
            resposta_usuario="A",
        )

        assert isinstance(resposta.fontes, list)
        assert resposta.fontes == []
        # nota honesta com motivo + ação, no padrão de gerar_aula_estruturada
        assert "Sem fonte direta no Knowledge Engine" in resposta.mensagem
        assert "nenhuma fonte foi consultada" in resposta.mensagem

    def test_com_busca_injeta_fontes_reais(
        self,
        contexto_teste: ProfessorContext,
        question_teste: Question,
    ):
        """Com `buscar_fn` devolvendo chunk, as fontes vêm do acervo real."""
        def buscar_fn(edital, disciplina, assunto, limite):
            return [
                SimpleNamespace(
                    documento="edital.pdf",
                    pagina=3,
                    trecho="trecho recuperado do acervo",
                )
            ][:limite]

        resposta = corrigir_com_feedback(
            contexto_teste,
            question_teste,
            resposta_usuario="A",
            buscar_fn=buscar_fn,
        )

        assert len(resposta.fontes) >= 1
        assert resposta.fontes[0]["documento"] == "edital.pdf"
        assert resposta.fontes[0]["pagina"] == 3
        assert "Sem fonte direta" not in resposta.mensagem


class TestEstimarDominioHabilidade:
    """Testes da função estimar_dominio_habilidade."""
    
    def test_usa_dominio_do_contexto(
        self,
        contexto_teste: ProfessorContext,
    ):
        """Usa o domínio já calculado do contexto."""
        resultado = estimar_dominio_habilidade(contexto_teste, "Língua Portuguesa")
        
        assert "dominio" in resultado
        assert resultado["dominio"] == 0.75
        assert "confianca" in resultado
        assert "num_tentativas" in resultado
    
    def test_confianca_aumenta_com_tentativas(
        self,
        contexto_teste: ProfessorContext,
    ):
        """Quanto mais tentativas, maior a confiança."""
        # Contexto com 0 tentativas
        contexto_vazio = ProfessorContext(
            edital_chave="ibge-03-2026",
            niveis_assistencia_usados={},
        )
        resultado_poucas = estimar_dominio_habilidade(contexto_vazio, "Língua Portuguesa")
        
        # Contexto com várias tentativas
        contexto_muitas = ProfessorContext(
            edital_chave="ibge-03-2026",
            niveis_assistencia_usados={"língua portuguesa": 15},
        )
        resultado_muitas = estimar_dominio_habilidade(contexto_muitas, "Língua Portuguesa")
        
        assert resultado_muitas["confianca"] > resultado_poucas["confianca"]
        assert resultado_muitas["num_tentativas"] == 15


class TestProfessorContext:
    """Testes do ProfessorContext."""
    
    def test_criacao_padrao(self):
        """Contexto pode ser criado com valores padrão."""
        contexto = ProfessorContext(
            edital_chave="ibge-03-2026",
        )
        
        assert contexto.edital_chave == "ibge-03-2026"
        assert contexto.disciplinas == []
        assert contexto.prioridades == {}
        assert contexto.dominio_medido == {}
    
    def test_atualizacao_automatica_data(self):
        """Data atual é preenchida automaticamente."""
        antes = datetime.now(timezone.utc)
        contexto = ProfessorContext(edital_chave="teste")
        depois = datetime.now(timezone.utc)
        
        assert antes <= contexto.data_atual <= depois


@pytest.fixture
def db_session():
    """Cria sessão de banco em memória para testes."""
    engine = make_engine(Settings(db_path=Path(":memory:")).db_path)
    Base.metadata.create_all(engine)
    Sessao = make_session_factory(engine)
    with Sessao() as db:
        yield db
    engine.dispose()


@pytest.fixture
def questoes_para_testes(db_session):
    """Cria questões de teste no banco."""
    q1 = Question(
        banca="FGV", ano=2023, orgao="TCU", cargo="Analista",
        disciplina="Direito", assunto="Administrativo",
        enunciado="Questão sobre ato administrativo", gabarito="A", origem="importado"
    )
    q2 = Question(
        banca="FGV", ano=2023, orgao="TCU", cargo="Analista",
        disciplina="Direito", assunto="Administrativo",
        enunciado="Questão sobre improbidade", gabarito="B", origem="importado"
    )
    q3 = Question(
        banca="Cebraspe", ano=2022, orgao="IBGE", cargo="Recenseador",
        disciplina="Português", assunto="Concordância",
        enunciado="Complete a frase", gabarito="C", origem="importado"
    )
    db_session.add_all([q1, q2, q3])
    db_session.commit()
    return {"q1": q1, "q2": q2, "q3": q3}


class TestGerarAulaEstruturada:
    """Testes da função gerar_aula_estruturada (GEMINI 12)."""

    def test_retorna_aula_estruturada(
        self,
        contexto_teste: ProfessorContext,
    ):
        """Verifica que retorna AulaEstruturada com estrutura correta."""
        aula = gerar_aula_estruturada(contexto_teste, "Direito", "Administrativo")
        
        assert isinstance(aula, AulaEstruturada)
        assert aula.disciplina == "Direito"
        assert aula.assunto == "Administrativo"
        assert "Direito" in aula.teoria
        assert "Administrativo" in aula.teoria
        assert isinstance(aula.exemplos, list)
        assert isinstance(aula.exercicios, list)
        assert isinstance(aula.fontes, list)

    def test_com_db_inclui_exemplos_exercicios(
        self,
        contexto_teste: ProfessorContext,
        db_session,
        questoes_para_testes,
    ):
        """Com db, inclui exemplos e exercícios de questões reais."""
        # Adicionar mais uma questão para ter exemplos (2) + exercicios (1+)
        q4 = Question(
            banca="FGV", ano=2023, orgao="TCU", cargo="Analista",
            disciplina="Direito", assunto="Administrativo",
            enunciado="Questão sobre processo administrativo", gabarito="C", origem="importado"
        )
        db_session.add(q4)
        db_session.commit()
        
        aula = gerar_aula_estruturada(
            contexto_teste, "Direito", "Administrativo", db=db_session
        )
        
        assert len(aula.exemplos) >= 2
        assert len(aula.exercicios) >= 1
        assert "enunciado" in aula.exemplos[0]
        assert "gabarito" in aula.exemplos[0]


class TestGerarResolucaoGuiada:
    """Testes da função gerar_resolucao_guiada (GEMINI 12)."""

    def test_retorna_resposta_professor(
        self,
        contexto_teste: ProfessorContext,
        question_teste: Question,
    ):
        """Verifica que retorna RespostaProfessor no nível tentativa_guiada."""
        resposta = gerar_resolucao_guiada(contexto_teste, question_teste)
        
        assert isinstance(resposta, RespostaProfessor)
        assert resposta.nivel_assistencia == "tentativa_guiada"
        assert "Passo 1" in resposta.mensagem
        assert "Passo 5" in resposta.mensagem
        assert question_teste.gabarito in resposta.mensagem
        assert resposta.proxima_acao == "tentar_independente"


class TestProporDesafioDeliberado:
    """Testes da função propor_desafio_deliberado (GEMINI 12)."""

    def test_tentar_antes(
        self,
        contexto_teste: ProfessorContext,
        question_teste: Question,
    ):
        """Desafio tentar_antes incentiva autonomia."""
        desafio = propor_desafio_deliberado(
            contexto_teste, question_teste, tipo="tentar_antes"
        )
        
        assert isinstance(desafio, DesafioDeliberado)
        assert desafio.questao_id == question_teste.id
        assert desafio.tipo == "tentar_antes"
        assert "autonomia" in desafio.objetivo
        assert desafio.configuravel is True

    def test_variacao(
        self,
        contexto_teste: ProfessorContext,
        question_teste: Question,
    ):
        """Desafio variacao testa transferência."""
        desafio = propor_desafio_deliberado(
            contexto_teste, question_teste, tipo="variacao"
        )
        
        assert desafio.tipo == "variacao"
        assert "transferência" in desafio.objetivo

    def test_inversao(
        self,
        contexto_teste: ProfessorContext,
        question_teste: Question,
    ):
        """Desafio inversao pede explicação reversa."""
        desafio = propor_desafio_deliberado(
            contexto_teste, question_teste, tipo="inversao"
        )
        
        assert desafio.tipo == "inversao"
        assert "compreensão profunda" in desafio.objetivo
        assert question_teste.gabarito in desafio.descricao

    def test_sem_pista(
        self,
        contexto_teste: ProfessorContext,
        question_teste: Question,
    ):
        """Desafio sem_pista avalia domínio real."""
        desafio = propor_desafio_deliberado(
            contexto_teste, question_teste, tipo="sem_pista"
        )
        
        assert desafio.tipo == "sem_pista"
        assert "sozinho" in desafio.descricao


class TestCalcularDependenciaAjuda:
    """Testes da função calcular_dependencia_ajuda (GEMINI 12)."""

    def test_sem_db_usa_contexto(
        self,
        contexto_teste: ProfessorContext,
    ):
        """Sem db, usa niveis_assistencia_usados do contexto."""
        contexto_teste.niveis_assistencia_usados = {"português": 10}
        dep = calcular_dependencia_ajuda(contexto_teste, "Português", "Concordância")
        
        assert isinstance(dep, DependenciaAjuda)
        assert dep.disciplina == "Português"
        assert dep.assunto == "Concordância"
        assert dep.total_tentativas == 10

    def test_com_db_calcula_metricas(
        self,
        contexto_teste: ProfessorContext,
        db_session,
        questoes_para_testes,
    ):
        """Com db, calcula métricas reais de dependência."""
        q = questoes_para_testes["q3"]
        # Adicionar tentativas com diferentes níveis
        for nivel in ["demonstracao", "explicacao", "pistas", "independente", "independente"]:
            t = Attempt(
                question_id=q.id,
                resposta="C",
                acerto=True,
                nivel_assistencia=nivel,
                tipo_sessao="estudo",
            )
            db_session.add(t)
        db_session.commit()
        
        dep = calcular_dependencia_ajuda(
            contexto_teste, "Português", "Concordância", db=db_session
        )
        
        assert dep.total_tentativas == 5
        assert dep.com_ajuda == 3
        assert dep.sem_ajuda == 2
        assert dep.taxa_sem_ajuda == 0.4
        assert dep.tendencia in ["aumentando", "estavel", "diminuindo"]
        assert dep.recomendacao != ""


class TestResumoHistorico:
    """Resumo histórico rotulado: fatos, hipóteses e insuficiência explícita."""

    def _seed(self, db, disciplina, assunto, specs):
        """specs: lista de (acerto, nivel, causa|None, origem_causa, dia)."""
        q = Question(
            banca="FGV", ano=2023, orgao="TCU", cargo="Analista",
            disciplina=disciplina, assunto=assunto, enunciado="E",
            gabarito="A", origem="importado",
        )
        db.add(q)
        db.flush()
        base = datetime(2026, 1, 1, tzinfo=timezone.utc)
        for acerto, nivel, causa, origem, dia in specs:
            t = Attempt(
                question_id=q.id, resposta="A" if acerto else "C",
                acerto=acerto, nivel_assistencia=nivel,
                tipo_sessao="estudo", data=base + timedelta(days=dia),
            )
            db.add(t)
            db.flush()
            if causa:
                db.add(
                    ErrorAnalysis(
                        attempt_id=t.id, question_id=q.id,
                        causa=causa, origem_causa=origem,
                    )
                )
        db.commit()
        return q

    def test_fatos_e_hipoteses_rotulados(self, db_session):
        self._seed(
            db_session, "Matemática", "Derivadas",
            [
                (True, "independente", None, "confirmada", 1),
                (False, "independente", "aplicacao", "inferida", 5),
                (True, "independente", None, "confirmada", 9),
                (False, "pistas", "aplicacao", "inferida", 12),
            ],
        )
        texto = montar_resumo_historico(db_session, "Matemática", "Derivadas")
        assert "FATOS REGISTRADOS" in texto
        assert "4 tentativa(s)" in texto
        assert "2 acerto(s)" in texto
        assert "HIPÓTESES A VERIFICAR" in texto
        assert "aplicacao" in texto
        assert "2 inferida(s)" in texto
        assert "nunca afirme domínio comprovado" in texto
        assert "EVIDÊNCIA INSUFICIENTE" not in texto

    def test_insuficiente_declarada_sem_inventar_numero(self, db_session):
        self._seed(
            db_session, "Física", "Cinemática",
            [(True, "independente", None, "confirmada", 1)],
        )
        texto = montar_resumo_historico(db_session, "Física", "Cinemática")
        assert "EVIDÊNCIA INSUFICIENTE" in texto
        assert "menos de 3" in texto

    def test_sem_tentativas_retorna_vazio(self, db_session):
        assert montar_resumo_historico(db_session, "X", "Y") == ""
        assert montar_resumo_historico(None, "X", "Y") == ""

    def test_truncamento_preserva_insuficiencia_e_instrucao(self, db_session):
        self._seed(
            db_session, "Física", "Cinemática " + "x" * 200,
            [(False, "independente", "interpretacao", "inferida", 1)],
        )
        texto = montar_resumo_historico(
            db_session, "Física", max_chars=650
        )
        assert len(texto) <= 650
        assert "Assuntos mais registrados" not in texto  # detalhe opcional cortado
        assert "EVIDÊNCIA INSUFICIENTE" in texto
        assert "nunca afirme domínio comprovado" in texto
        assert "FATOS REGISTRADOS" in texto

    def test_ultima_tentativa_naive_aparece_na_linha(self, db_session):
        self._seed(
            db_session, "Química", "Estequiometria",
            [(True, "independente", None, "confirmada", 1)],
        )
        texto = montar_resumo_historico(db_session, "Química", "Estequiometria")
        assert "Última tentativa registrada há" in texto

    def test_tendencia_usa_ordem_cronologica(self, contexto_teste, db_session):
        # Inseridas fora de ordem cronológica de propósito: recentes
        # independentes primeiro no banco, antigas assistidas depois.
        specs = [
            (True, "independente", None, "confirmada", 20),
            (True, "independente", None, "confirmada", 21),
            (True, "independente", None, "confirmada", 22),
            (True, "pistas", None, "confirmada", 1),
            (True, "pistas", None, "confirmada", 2),
            (True, "explicacao", None, "confirmada", 3),
        ]
        self._seed(db_session, "Português", "Concordância", specs)
        dep = calcular_dependencia_ajuda(
            contexto_teste, "Português", "Concordância", db=db_session
        )
        assert dep.tendencia == "diminuindo"


class TestGerarRevisaoSM2:
    """Testes da função gerar_revisao_sm2 (GEMINI 12)."""

    def test_retorna_lista_sessao(
        self,
        contexto_teste: ProfessorContext,
        db_session,
        questoes_para_testes,
    ):
        """Retorna lista de cartões pendentes formatados."""
        # Criar cartão de revisão pendente
        card = SpacedRepetitionCard(
            escopo_tipo="assunto",
            escopo_id=1,
            escopo_chave="assunto:Direito:Administrativo",
            intervalo_dias=1,
            facilidade=2.5,
            repeticoes=1,
            proxima_revisao=date.today() - timedelta(days=1),
        )
        db_session.add(card)
        db_session.commit()
        
        sessao = gerar_revisao_sm2(contexto_teste, db_session)
        
        assert isinstance(sessao, list)
        assert len(sessao) == 1
        assert sessao[0]["disciplina"] == "Direito"
        assert sessao[0]["assunto"] == "Administrativo"
        assert sessao[0]["nivel_assistencia_sugerido"] == "revisao"

    def test_filtra_por_disciplina(
        self,
        contexto_teste: ProfessorContext,
        db_session,
    ):
        """Filtra cartões por disciplina."""
        card1 = SpacedRepetitionCard(
            escopo_tipo="assunto", escopo_id=1,
            escopo_chave="assunto:Direito:Administrativo",
            intervalo_dias=1, facilidade=2.5, repeticoes=1,
            proxima_revisao=date.today() - timedelta(days=1),
        )
        card2 = SpacedRepetitionCard(
            escopo_tipo="assunto", escopo_id=2,
            escopo_chave="assunto:Português:Concordância",
            intervalo_dias=1, facilidade=2.5, repeticoes=1,
            proxima_revisao=date.today() - timedelta(days=1),
        )
        db_session.add_all([card1, card2])
        db_session.commit()
        
        sessao_dir = gerar_revisao_sm2(contexto_teste, db_session, disciplina="Direito")
        sessao_port = gerar_revisao_sm2(contexto_teste, db_session, disciplina="Português")
        
        assert len(sessao_dir) == 1
        assert sessao_dir[0]["disciplina"] == "Direito"
        assert len(sessao_port) == 1
        assert sessao_port[0]["disciplina"] == "Português"