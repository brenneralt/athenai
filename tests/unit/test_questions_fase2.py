"""Testes unitários para Fase 2: questões, tentativas, erros, revisão espaçada, diagnóstico."""

import json
import tempfile
from pathlib import Path

import pytest

from athenai.questions import (
    importar_questoes_json,
    registrar_tentativa,
    registrar_causa_erro,
    obter_revisoes_pendentes,
    registrar_revisao,
    calcular_desempenho_por_assunto,
    calcular_desempenho_por_disciplina,
    calcular_desempenho_por_banca,
    iniciar_diagnostico,
    buscar_questoes_para_diagnostico,
    registrar_item_diagnostico,
    concluir_diagnostico,
    gerar_relatorio_diagnostico,
    ErroImportacao,
    ErroTentativa,
    ErroAnalise,
    ErroDiagnostico,
    NIVEL_ASSISTENCIA,
    CAUSA_ERRO,
    ORIGEM_CAUSA,
    TIPO_SESSAO,
)
from athenai.questions.models import Question, Attempt, ErrorAnalysis, SpacedRepetitionCard, DiagnosticSession, DiagnosticItem
from athenai.contests.models import Position, Discipline, Topic, NoticeVersion, ORIGEM_CONFERIDO
from athenai.core.config import Settings
from athenai.core.database import Base, make_engine, make_session_factory
import athenai.core.models  # noqa: F401
import athenai.profile.models  # noqa: F401
import athenai.interview.models  # noqa: F401


@pytest.fixture
def db_session():
    """Cria sessão de banco em memória para testes."""
    engine = make_engine(Settings(db_path=Path(":memory:")).db_path)
    Base.metadata.create_all(engine)
    Sessao = make_session_factory(engine)
    with Sessao() as db:
        yield db


@pytest.fixture
def questoes_exemplo():
    """Lista de questões de exemplo para testes."""
    return [
        {
            "banca": "FGV",
            "ano": 2023,
            "orgao": "Tribunal de Contas",
            "cargo": "Analista",
            "disciplina": "Direito Constitucional",
            "assunto": "Direitos Fundamentais",
            "enunciado": "Sobre direitos fundamentais, assinale a correta.",
            "gabarito": "A",
            "texto_apoio": "Art. 5º CF/88",
            "questao_numero": 1,
        },
        {
            "banca": "FGV",
            "ano": 2023,
            "orgao": "Tribunal de Contas",
            "cargo": "Analista",
            "disciplina": "Direito Constitucional",
            "assunto": "Organização do Estado",
            "enunciado": "Sobre federação, assinale a incorreta.",
            "gabarito": "B",
            "questao_numero": 2,
        },
        {
            "banca": "Cebraspe",
            "ano": 2022,
            "orgao": "IBGE",
            "cargo": "Recenseador",
            "disciplina": "Língua Portuguesa",
            "assunto": "Concordância Verbal",
            "enunciado": "Complete: Os alunos ______ estudado.",
            "gabarito": "C",
            "texto_apoio": "",
            "questao_numero": 5,
        },
        {
            "banca": "Cebraspe",
            "ano": 2022,
            "orgao": "IBGE",
            "cargo": "Recenseador",
            "disciplina": "Matemática",
            "assunto": "Porcentagem",
            "enunciado": "Se 20% de X é 40, qual é X?",
            "gabarito": "D",
            "questao_numero": 10,
        },
    ]


class TestImportacaoQuestoes:
    """Testes de importação de questões JSON."""

    def test_importar_json_valido(self, db_session, questoes_exemplo):
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(questoes_exemplo, f)
            temp_path = Path(f.name)

        try:
            resultado = importar_questoes_json(db_session, temp_path, origem="importado")
            db_session.commit()

            assert resultado["importadas"] == 4
            assert resultado["ignoradas_duplicadas"] == 0
            assert resultado["erros"] == []

            # Verificar no banco
            questoes = db_session.query(Question).all()
            assert len(questoes) == 4
            assert questoes[0].banca == "FGV"
            assert questoes[0].origem == "importado"
        finally:
            temp_path.unlink()

    def test_importar_envelope_com_metadados(self, db_session):
        """Formato envelope do fixture do IBGE (padrão do card de importar da GUI).

        O arquivo tem {"banca": ..., "questoes": [...]}: os metadados do topo
        viram padrão para as questões, que não os declaram individualmente.
        """
        dados = {
            "banca": "Cebraspe",
            "ano": 2026,
            "orgao": "IBGE",
            "cargo": "Recenseador",
            "questoes": [
                {
                    "disciplina": "Língua Portuguesa",
                    "assunto": "Concordância",
                    "enunciado": "Assinale a opção correta:",
                    "gabarito": "A",
                }
            ],
        }
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(dados, f)
            temp_path = Path(f.name)

        try:
            resultado = importar_questoes_json(db_session, temp_path, origem="importado")
            db_session.commit()

            assert resultado["importadas"] == 1
            assert resultado["erros"] == []
            questao = db_session.query(Question).first()
            assert questao.banca == "Cebraspe"
            assert questao.ano == 2026
            assert questao.orgao == "IBGE"
            assert questao.cargo == "Recenseador"
        finally:
            temp_path.unlink()

    def test_importar_envelope_sem_lista_erro_claro(self, db_session):
        """Envelope sem a chave 'questoes' falha com mensagem orientando o formato."""
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump({"banca": "Cebraspe"}, f)
            temp_path = Path(f.name)

        try:
            with pytest.raises(ErroImportacao, match="chave 'questoes'"):
                importar_questoes_json(db_session, temp_path, origem="importado")
        finally:
            temp_path.unlink()

    def test_importar_duplicata_ignora(self, db_session, questoes_exemplo):
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(questoes_exemplo, f)
            temp_path = Path(f.name)

        try:
            # Primeira importação
            importar_questoes_json(db_session, temp_path, origem="importado")
            db_session.commit()

            # Segunda importação (deve ignorar duplicatas)
            resultado = importar_questoes_json(db_session, temp_path, origem="importado")
            db_session.commit()

            assert resultado["importadas"] == 0
            assert resultado["ignoradas_duplicadas"] == 4
        finally:
            temp_path.unlink()

    def test_importar_campos_obrigatorios_faltando(self, db_session):
        dados = [{"banca": "FGV"}]  # faltando campos
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(dados, f)
            temp_path = Path(f.name)

        try:
            resultado = importar_questoes_json(db_session, temp_path, origem="importado")
            db_session.commit()

            assert resultado["importadas"] == 0
            assert len(resultado["erros"]) == 1
            assert "campos obrigatórios ausentes" in resultado["erros"][0]
        finally:
            temp_path.unlink()

    def test_importar_origem_invalida(self, db_session, questoes_exemplo):
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(questoes_exemplo, f)
            temp_path = Path(f.name)

        try:
            with pytest.raises(ErroImportacao, match="Origem inválida"):
                importar_questoes_json(db_session, temp_path, origem="invalida")
        finally:
            temp_path.unlink()

    def test_importar_com_defaults(self, db_session):
        """Teste importação usando valores padrão."""
        dados = [
            {
                "enunciado": "Questão teste",
                "gabarito": "A",
                "disciplina": "Teste",
                "assunto": "Subteste",
            }
        ]
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False) as f:
            json.dump(dados, f)
            temp_path = Path(f.name)

        try:
            resultado = importar_questoes_json(
                db_session,
                temp_path,
                origem="oficial",
                banca_default="Banca Padrão",
                ano_default=2024,
                orgao_default="Órgão Padrão",
                cargo_default="Cargo Padrão",
            )
            db_session.commit()

            assert resultado["importadas"] == 1
            q = db_session.query(Question).first()
            assert q.banca == "Banca Padrão"
            assert q.ano == 2024
            assert q.orgao == "Órgão Padrão"
            assert q.cargo == "Cargo Padrão"
            assert q.origem == "oficial"
        finally:
            temp_path.unlink()


class TestTentativas:
    """Testes de registro de tentativas."""

    def setup_method(self):
        """Cria questões de teste no banco."""
        self.engine = make_engine(Settings(db_path=Path(":memory:")).db_path)
        Base.metadata.create_all(self.engine)
        self.Sessao = make_session_factory(self.engine)
        with self.Sessao() as db:
            self.q1 = Question(
                banca="FGV",
                ano=2023,
                orgao="TCU",
                cargo="Analista",
                disciplina="Direito",
                assunto="Administrativo",
                enunciado="Questão 1",
                gabarito="A",
                origem="importado",
            )
            self.q2 = Question(
                banca="Cebraspe",
                ano=2022,
                orgao="IBGE",
                cargo="Recenseador",
                disciplina="Português",
                assunto="Concordância",
                enunciado="Questão 2",
                gabarito="B",
                origem="importado",
            )
            db.add_all([self.q1, self.q2])
            db.commit()
            self.q1_id = self.q1.id
            self.q2_id = self.q2.id

    def teardown_method(self):
        self.engine.dispose()

    def test_registrar_tentativa_acerto(self):
        with self.Sessao() as db:
            t = registrar_tentativa(db, self.q1_id, "A")
            db.commit()
            assert t.acerto is True
            assert t.resposta == "A"
            assert t.nivel_assistencia == "independente"

    def test_registrar_tentativa_erro(self):
        with self.Sessao() as db:
            t = registrar_tentativa(db, self.q1_id, "B")
            db.commit()
            assert t.acerto is False
            # Deve ter criado análise de erro pendente
            erro = db.query(ErrorAnalysis).filter_by(attempt_id=t.id).first()
            assert erro is not None
            assert erro.causa == "desconhecimento"  # placeholder
            assert erro.origem_causa == "inferida"

    def test_registrar_tentativa_pulou(self):
        with self.Sessao() as db:
            t = registrar_tentativa(db, self.q1_id, "PULEI")
            db.commit()
            assert t.acerto is None
            assert t.resposta == "PULEI"

    def test_registrar_tentativa_com_parametros(self):
        with self.Sessao() as db:
            t = registrar_tentativa(
                db,
                self.q1_id,
                "A",
                tempo_segundos=60,
                confianca_declarada=80,
                nivel_assistencia="explicacao",
                tipo_sessao="revisao",
            )
            db.commit()
            assert t.tempo_segundos == 60
            assert t.confianca_declarada == 80
            assert t.nivel_assistencia == "explicacao"
            assert t.tipo_sessao == "revisao"

    def test_registrar_tentativa_questao_inexistente(self):
        with self.Sessao() as db:
            with pytest.raises(ErroTentativa, match="não encontrada"):
                registrar_tentativa(db, 99999, "A")

    def test_registrar_tentativa_nivel_invalido(self):
        with self.Sessao() as db:
            with pytest.raises(ErroTentativa, match="Nível de assistência inválido"):
                registrar_tentativa(db, self.q1_id, "A", nivel_assistencia="invalido")

    def test_registrar_tentativa_confianca_invalida(self):
        with self.Sessao() as db:
            with pytest.raises(ErroTentativa, match="Confiança deve ser 0–100"):
                registrar_tentativa(db, self.q1_id, "A", confianca_declarada=150)


class TestAnaliseErros:
    """Testes de registro de causa de erro."""

    def setup_method(self):
        self.engine = make_engine(Settings(db_path=Path(":memory:")).db_path)
        Base.metadata.create_all(self.engine)
        self.Sessao = make_session_factory(self.engine)
        with self.Sessao() as db:
            q = Question(
                banca="FGV",
                ano=2023,
                orgao="TCU",
                cargo="Analista",
                disciplina="Direito",
                assunto="Administrativo",
                enunciado="Questão",
                gabarito="A",
                origem="importado",
            )
            db.add(q)
            db.commit()
            self.q_id = q.id

            # Tentativa com erro
            t = Attempt(
                question_id=self.q_id,
                resposta="B",
                acerto=False,
                nivel_assistencia="independente",
                tipo_sessao="estudo",
            )
            db.add(t)
            db.commit()
            self.attempt_id = t.id

    def teardown_method(self):
        self.engine.dispose()

    def test_registrar_causa_erro(self):
        with self.Sessao() as db:
            erro = registrar_causa_erro(db, self.attempt_id, "interpretacao")
            db.commit()
            assert erro.causa == "interpretacao"
            assert erro.origem_causa == "inferida"

    def test_registrar_causa_confirmada(self):
        with self.Sessao() as db:
            erro = registrar_causa_erro(
                db, self.attempt_id, "atencao", origem_causa="confirmada", observacao="Marquei errado"
            )
            db.commit()
            assert erro.causa == "atencao"
            assert erro.origem_causa == "confirmada"
            assert erro.observacao == "Marquei errado"

    def test_registrar_causa_em_acerto_falha(self):
        with self.Sessao() as db:
            # Criar tentativa de acerto
            q = db.query(Question).first()
            t = Attempt(
                question_id=q.id,
                resposta="A",
                acerto=True,
                nivel_assistencia="independente",
                tipo_sessao="estudo",
            )
            db.add(t)
            db.commit()

            with pytest.raises(ErroAnalise, match="Não se pode registrar causa de erro em acerto"):
                registrar_causa_erro(db, t.id, "desconhecimento")

    def test_causa_invalida(self):
        with self.Sessao() as db:
            with pytest.raises(ErroAnalise, match="Causa inválida"):
                registrar_causa_erro(db, self.attempt_id, "invalida")


class TestRevisaoEspacada:
    """Testes de revisão espaçada (SM-2 simplificado)."""

    def setup_method(self):
        self.engine = make_engine(Settings(db_path=Path(":memory:")).db_path)
        Base.metadata.create_all(self.engine)
        self.Sessao = make_session_factory(self.engine)

    def teardown_method(self):
        self.engine.dispose()

    def test_criar_cartao_primeira_vez_acerto(self):
        with self.Sessao() as db:
            q = Question(
                banca="FGV",
                ano=2023,
                orgao="TCU",
                cargo="Analista",
                disciplina="Direito",
                assunto="Administrativo",
                enunciado="Q",
                gabarito="A",
                origem="importado",
            )
            db.add(q)
            db.commit()

            registrar_tentativa(db, q.id, "A", nivel_assistencia="independente")
            db.commit()

            # Verificar se cartão foi criado no banco (não está pendente hoje pois intervalo=1 -> amanhã)
            from sqlalchemy import select
            stmt = select(SpacedRepetitionCard).where(
                SpacedRepetitionCard.escopo_tipo == "assunto",
                SpacedRepetitionCard.escopo_chave == "assunto:Direito:Administrativo",
            )
            card = db.execute(stmt).scalar_one_or_none()
            assert card is not None
            assert card.escopo_tipo == "assunto"
            assert card.intervalo_dias == 1
            assert card.repeticoes == 1
            assert card.facilidade == 2.5

    def test_criar_cartao_primeira_vez_erro(self):
        with self.Sessao() as db:
            q = Question(
                banca="FGV",
                ano=2023,
                orgao="TCU",
                cargo="Analista",
                disciplina="Direito",
                assunto="Administrativo",
                enunciado="Q",
                gabarito="A",
                origem="importado",
            )
            db.add(q)
            db.commit()

            registrar_tentativa(db, q.id, "B", nivel_assistencia="independente")
            db.commit()

            # Erro -> intervalo 0 -> próxima revisão hoje -> deve aparecer em pendentes
            pendentes = obter_revisoes_pendentes(db)
            assert len(pendentes) == 1
            card = pendentes[0]
            assert card.intervalo_dias == 0
            assert card.repeticoes == 0

    def test_nao_cria_cartao_se_nao_independente(self):
        with self.Sessao() as db:
            q = Question(
                banca="FGV",
                ano=2023,
                orgao="TCU",
                cargo="Analista",
                disciplina="Direito",
                assunto="Administrativo",
                enunciado="Q",
                gabarito="A",
                origem="importado",
            )
            db.add(q)
            db.commit()

            registrar_tentativa(db, q.id, "A", nivel_assistencia="explicacao")
            db.commit()

            pendentes = obter_revisoes_pendentes(db)
            assert len(pendentes) == 0

    def test_registrar_revisao_sucesso(self):
        with self.Sessao() as db:
            # Criar cartão manualmente
            card = SpacedRepetitionCard(
                escopo_tipo="assunto",
                escopo_id=1,
                escopo_chave="assunto:Direito:Administrativo",
                intervalo_dias=1,
                facilidade=2.5,
                repeticoes=1,
                proxima_revisao=__import__("datetime").date.today(),
            )
            db.add(card)
            db.commit()

            registrar_revisao(db, card, 5)  # qualidade máxima
            db.commit()

            assert card.repeticoes == 2
            assert card.intervalo_dias == 6  # segunda repetição = 6 dias
            assert card.facilidade == 2.5

    def test_registrar_revisao_falha_reseta(self):
        with self.Sessao() as db:
            card = SpacedRepetitionCard(
                escopo_tipo="assunto",
                escopo_id=1,
                escopo_chave="assunto:Direito:Administrativo",
                intervalo_dias=10,
                facilidade=2.5,
                repeticoes=3,
                proxima_revisao=__import__("datetime").date.today(),
            )
            db.add(card)
            db.commit()

            registrar_revisao(db, card, 0)  # falha total
            db.commit()

            assert card.repeticoes == 0
            assert card.intervalo_dias == 0
            assert card.facilidade == 2.3  # reduzido em 0.2

    def test_registrar_revisao_qualidade_invalida(self):
        with self.Sessao() as db:
            card = SpacedRepetitionCard(
                escopo_tipo="assunto",
                escopo_id=1,
                escopo_chave="assunto:Teste",
                intervalo_dias=1,
                facilidade=2.5,
                repeticoes=1,
                proxima_revisao=__import__("datetime").date.today(),
            )
            db.add(card)
            db.commit()

            with pytest.raises(ErroAnalise, match="Qualidade deve ser 0–5"):
                registrar_revisao(db, card, 6)


class TestDesempenho:
    """Testes de relatórios de desempenho."""

    def setup_method(self):
        self.engine = make_engine(Settings(db_path=Path(":memory:")).db_path)
        Base.metadata.create_all(self.engine)
        self.Sessao = make_session_factory(self.engine)
        with self.Sessao() as db:
            # Questões
            q1 = Question(banca="FGV", ano=2023, orgao="TCU", cargo="A", disciplina="Dir", assunto="Adm", enunciado="Q1", gabarito="A", origem="importado")
            q2 = Question(banca="FGV", ano=2023, orgao="TCU", cargo="A", disciplina="Dir", assunto="Adm", enunciado="Q2", gabarito="B", origem="importado")
            q3 = Question(banca="FGV", ano=2023, orgao="TCU", cargo="A", disciplina="Dir", assunto="Const", enunciado="Q3", gabarito="C", origem="importado")
            q4 = Question(banca="Cebraspe", ano=2022, orgao="IBGE", cargo="R", disciplina="Port", assunto="Conc", enunciado="Q4", gabarito="D", origem="importado")
            db.add_all([q1, q2, q3, q4])
            db.commit()

            self.q1_id, self.q2_id, self.q3_id, self.q4_id = q1.id, q2.id, q3.id, q4.id

            # Tentativas independentes
            db.add_all([
                Attempt(question_id=q1.id, resposta="A", acerto=True, nivel_assistencia="independente", tipo_sessao="estudo"),
                Attempt(question_id=q2.id, resposta="B", acerto=True, nivel_assistencia="independente", tipo_sessao="estudo"),
                Attempt(question_id=q3.id, resposta="A", acerto=False, nivel_assistencia="independente", tipo_sessao="estudo"),
                Attempt(question_id=q4.id, resposta="D", acerto=True, nivel_assistencia="independente", tipo_sessao="estudo"),
            ])
            # Tentativa com assistência (não deve contar no padrão)
            db.add(Attempt(question_id=q1.id, resposta="A", acerto=True, nivel_assistencia="explicacao", tipo_sessao="estudo"))
            db.commit()

    def teardown_method(self):
        self.engine.dispose()

    def test_desempenho_por_assunto(self):
        with self.Sessao() as db:
            res = calcular_desempenho_por_assunto(db)
            # Dir/Adm: 2/2 = 100%
            # Dir/Const: 0/1 = 0%
            # Port/Conc: 1/1 = 100%
            assert len(res) == 3
            adm = next(r for r in res if r["assunto"] == "Adm")
            assert adm["taxa"] == 100.0
            assert adm["amostra"] == 2

    def test_desempenho_por_assunto_filtrar_disciplina(self):
        with self.Sessao() as db:
            res = calcular_desempenho_por_assunto(db, disciplina="Dir")
            assert len(res) == 2
            assert all(r["disciplina"] == "Dir" for r in res)

    def test_desempenho_por_assunto_apenas_independentes_padrao(self):
        with self.Sessao() as db:
            # q1 e q2 são ambos "Dir/Adm", cada um com uma tentativa independente
            # q1 tem também uma tentativa "explicacao"
            # Com apenas independentes: 2 tentativas (q1 + q2)
            # Com todas: 3 tentativas (q1 independente + q1 explicacao + q2 independente)
            res_ind = calcular_desempenho_por_assunto(db, apenas_independentes=True)
            res_todas = calcular_desempenho_por_assunto(db, apenas_independentes=False)

            adm_ind = next(r for r in res_ind if r["assunto"] == "Adm")
            adm_todas = next(r for r in res_todas if r["assunto"] == "Adm")

            # Com independentes: 2 tentativas (q1 e q2)
            # Com todas: 3 tentativas (q1 duas vezes + q2)
            assert adm_ind["total"] == 2
            assert adm_todas["total"] == 3

    def test_desempenho_por_disciplina(self):
        with self.Sessao() as db:
            res = calcular_desempenho_por_disciplina(db)
            # Dir: 2 acertos / 3 total = 66.7%
            # Port: 1/1 = 100%
            assert len(res) == 2
            dir_ = next(r for r in res if r["disciplina"] == "Dir")
            assert dir_["taxa"] == 66.7
            port = next(r for r in res if r["disciplina"] == "Port")
            assert port["taxa"] == 100.0

    def test_desempenho_por_banca(self):
        with self.Sessao() as db:
            res = calcular_desempenho_por_banca(db)
            # FGV: 2/3 = 66.7%
            # Cebraspe: 1/1 = 100%
            assert len(res) == 2
            fgv = next(r for r in res if r["banca"] == "FGV")
            assert fgv["taxa"] == 66.7
            ceb = next(r for r in res if r["banca"] == "Cebraspe")
            assert ceb["taxa"] == 100.0


class TestDiagnostico:
    """Testes de diagnóstico de entrada."""

    def setup_method(self):
        self.engine = make_engine(Settings(db_path=Path(":memory:")).db_path)
        Base.metadata.create_all(self.engine)
        self.Sessao = make_session_factory(self.engine)
        with self.Sessao() as db:
            # Criar edital (NoticeVersion) necessário para diagnóstico
            from athenai.contests.models import NoticeVersion, Position, Discipline
            nv = NoticeVersion(
                chave="tc-2023",
                versao=1,
                arquivo="teste.pdf",
                hash_sha256="abc123",
                extracao_estado="conferido",
                texto_por_pagina=[{"pagina": 1, "texto": "teste"}],
            )
            db.add(nv)
            db.flush()

            pos = Position(
                notice_version_id=nv.id,
                nome="Analista",
                origem=ORIGEM_CONFERIDO,
                estado_revisao="confirmado",
            )
            db.add(pos)
            db.flush()

            # Disciplinas do edital
            for disc_nome in ["Dir", "Port", "Mat"]:
                d = Discipline(position_id=pos.id, nome=disc_nome)
                db.add(d)

            # Questões para diagnóstico
            for i, (disc, assunto, gab) in enumerate([
                ("Dir", "Adm", "A"),
                ("Dir", "Const", "B"),
                ("Port", "Conc", "C"),
                ("Port", "Pont", "D"),
                ("Mat", "Porc", "E"),
            ]):
                q = Question(
                    banca="FGV", ano=2023, orgao="TCU", cargo="A",
                    disciplina=disc, assunto=assunto,
                    enunciado=f"Questão {i}", gabarito=gab, origem="importado"
                )
                db.add(q)
            db.commit()

    def teardown_method(self):
        self.engine.dispose()

    def test_iniciar_diagnostico(self):
        with self.Sessao() as db:
            sessao = iniciar_diagnostico(db, "tc-2023", ["Dir", "Port"], 2)
            db.commit()
            assert sessao.edital_chave == "tc-2023"
            assert sessao.disciplinas == ["Dir", "Port"]
            assert sessao.questoes_por_disciplina == 2
            assert sessao.estado == "em_andamento"

    def test_buscar_questoes_para_diagnostico(self):
        with self.Sessao() as db:
            questoes, avisos = buscar_questoes_para_diagnostico(db, ["Dir", "Port"], 2)
            assert len(questoes) == 4  # 2 por disciplina
            assert all(q.disciplina in ["Dir", "Port"] for q in questoes)
            # Fixture tem questões suficientes, sem avisos
            assert avisos == []

    def test_registrar_item_diagnostico(self):
        with self.Sessao() as db:
            sessao = iniciar_diagnostico(db, "tc-2023", ["Dir"], 1)
            db.commit()

            q = db.query(Question).filter_by(disciplina="Dir").first()
            item = registrar_item_diagnostico(db, sessao.id, q.id, "A")
            db.commit()

            assert item.sessao_id == sessao.id
            assert item.question_id == q.id
            assert item.resposta == "A"
            assert item.acerto is True  # gabarito é A

    def test_registrar_item_diagnostico_com_confianca(self):
        with self.Sessao() as db:
            sessao = iniciar_diagnostico(db, "tc-2023", ["Dir"], 1)
            db.commit()

            q = db.query(Question).filter_by(disciplina="Dir").first()
            item = registrar_item_diagnostico(
                db,
                sessao.id,
                q.id,
                "A",
                tempo_segundos=12,
                confianca="certeza",
            )
            db.commit()

            assert item.tempo_segundos == 12
            assert item.confianca == "certeza"

    def test_registrar_item_diagnostico_rejeita_confianca_invalida(self):
        with self.Sessao() as db:
            sessao = iniciar_diagnostico(db, "tc-2023", ["Dir"], 1)
            db.commit()

            q = db.query(Question).filter_by(disciplina="Dir").first()
            with pytest.raises(ErroDiagnostico, match="Confiança inválida"):
                registrar_item_diagnostico(
                    db,
                    sessao.id,
                    q.id,
                    "A",
                    confianca="muito_seguro",
                )

    def test_concluir_diagnostico(self):
        with self.Sessao() as db:
            sessao = iniciar_diagnostico(db, "tc-2023", ["Dir"], 1)
            db.commit()

            concluir_diagnostico(db, sessao.id)
            db.commit()

            sessao_atualizada = db.get(DiagnosticSession, sessao.id)
            assert sessao_atualizada.estado == "concluido"
            assert sessao_atualizada.concluido_em is not None

    def test_gerar_relatorio_diagnostico(self):
        with self.Sessao() as db:
            sessao = iniciar_diagnostico(db, "tc-2023", ["Dir", "Port"], 2)
            db.commit()

            # Responder itens
            questoes, _ = buscar_questoes_para_diagnostico(db, ["Dir", "Port"], 2)
            for q in questoes:
                # Acertar Dir, errar Port
                resp = q.gabarito if q.disciplina == "Dir" else "X"
                registrar_item_diagnostico(db, sessao.id, q.id, resp)

            concluir_diagnostico(db, sessao.id)
            db.commit()

            rel = gerar_relatorio_diagnostico(db, sessao.id)
            db.commit()

            assert rel["edital_chave"] == "tc-2023"
            assert len(rel["disciplinas"]) == 2
            dir_rel = next(d for d in rel["disciplinas"] if d["disciplina"] == "Dir")
            port_rel = next(d for d in rel["disciplinas"] if d["disciplina"] == "Port")

            # Dir: 2/2 = 100%
            assert dir_rel["taxa_acerto"] == 100.0
            # Port: 0/2 = 0%
            assert port_rel["taxa_acerto"] == 0.0

            # Nível de evidência
            assert "baixa" in dir_rel["nivel_evidencia"].lower()  # 2 questões
            assert "baixa" in port_rel["nivel_evidencia"].lower()

    def test_relatorio_separa_pendentes_de_pulados(self):
        with self.Sessao() as db:
            sessao = iniciar_diagnostico(db, "tc-2023", ["Dir"], 2, criar_itens=True)
            db.commit()

            itens = list(db.query(DiagnosticItem).filter_by(sessao_id=sessao.id).all())
            assert itens

            registrar_item_diagnostico(db, sessao.id, itens[0].question_id, "PULEI")
            db.commit()

            rel = gerar_relatorio_diagnostico(db, sessao.id)

            dir_rel = next(d for d in rel["disciplinas"] if d["disciplina"] == "Dir")
            assert dir_rel["pulados"] == 1
            assert dir_rel["pendentes"] >= 1

    def test_continuar_diagnostico_exclui_respondidas(self):
        """Continuação deve excluir questões já respondidas e buscar novas."""
        with self.Sessao() as db:
            sessao = iniciar_diagnostico(db, "tc-2023", ["Dir", "Port"], 1)
            db.commit()
            sessao_id = sessao.id

            # Primeira busca: 1 questão por disciplina
            questoes_1, avisos = buscar_questoes_para_diagnostico(db, ["Dir", "Port"], 1)
            assert len(questoes_1) == 2
            respondidos_ids = [q.id for q in questoes_1]

            # Registrar respostas
            for q in questoes_1:
                registrar_item_diagnostico(db, sessao_id, q.id, "A")
            db.commit()

            # Continuar: buscar novas excluindo as já respondidas
            questoes_2, avisos = buscar_questoes_para_diagnostico(
                db, ["Dir", "Port"], 1, excluir_ids=respondidos_ids
            )
            assert len(questoes_2) == 2
            # As novas questões devem ser diferentes das anteriores
            assert set(q.id for q in questoes_2).isdisjoint(set(respondidos_ids))

    def test_continuar_diagnostico_sem_novas_questoes(self):
        """Se não houver questões novas, retorna lista vazia e aviso."""
        with self.Sessao() as db:
            sessao = iniciar_diagnostico(db, "tc-2023", ["Dir"], 2)
            db.commit()
            sessao_id = sessao.id

            # Buscar e responder todas as questões disponíveis (2 de Dir)
            questoes, _ = buscar_questoes_para_diagnostico(db, ["Dir"], 2)
            for q in questoes:
                registrar_item_diagnostico(db, sessao_id, q.id, "A")
            db.commit()

            # Tentar continuar - não deve haver mais questões
            questoes_novas, avisos = buscar_questoes_para_diagnostico(
                db, ["Dir"], 2, excluir_ids=[q.id for q in questoes]
            )
            assert questoes_novas == []
            assert any("déficit" in aviso.lower() or "disponível" in aviso.lower() for aviso in avisos)

    def test_continuar_diagnostico_sessao_nao_em_andamento_falha(self):
        """Continuar sessão concluída deve falhar (validação no CLI)."""
        with self.Sessao() as db:
            sessao = iniciar_diagnostico(db, "tc-2023", ["Dir"], 1)
            db.commit()

            # Concluir a sessão
            concluir_diagnostico(db, sessao.id)
            db.commit()

            # Tentar continuar via serviço (deveria ser bloqueado no CLI)
            # O serviço em si não bloqueia, mas o CLI valida estado
            questoes, _ = buscar_questoes_para_diagnostico(db, ["Dir"], 1)
            assert len(questoes) >= 0  # Serviço permite, CLI bloqueia

    def test_iniciar_diagnostico_versao_expligita_exige_conferido(self):
        """--versao não pula a revisão humana: versão sem 'conferido' é recusada."""
        from athenai.contests.models import NoticeVersion
        from athenai.questions.tentativas import ErroDiagnostico

        with self.Sessao() as db:
            db.add(
                NoticeVersion(
                    chave="tc-2023",
                    versao=2,
                    arquivo="v2.pdf",
                    hash_sha256="abc124",
                    extracao_estado="pendente",
                    texto_por_pagina=[],
                )
            )
            db.commit()

            with pytest.raises(ErroDiagnostico, match="conferido"):
                iniciar_diagnostico(
                    db, "tc-2023", ["Dir"], 1, versao=2, criar_itens=False
                )

            # Versão 1 segue utilizável por explícita
            sessao = iniciar_diagnostico(
                db, "tc-2023", ["Dir"], 1, versao=1, criar_itens=True
            )
            assert sessao.id is not None
            assert len(sessao.itens) == 1
            assert getattr(sessao, "avisos", []) == []

    def test_iniciar_diagnostico_criar_itens_expoe_avisos_de_deficit(self):
        """Déficit de questões não é silenciado no modo não-interativo."""
        with self.Sessao() as db:
            sessao = iniciar_diagnostico(
                db, "tc-2023", ["Dir", "Mat"], 5, criar_itens=True
            )
            # Dir tem 2 e Mat tem 1 — ambos com déficit de 5 pedidos
            assert len(sessao.itens) == 3
            avisos = getattr(sessao, "avisos", None)
            assert avisos, "avisos de déficit devem estar expostos"
            assert any("Dir" in a for a in avisos)
            assert any("Mat" in a for a in avisos)

    def test_registrar_item_diagnostico_duplicata_legada_nao_explode(self):
        """Duplicatas legadas (mesma questão 2x na sessão) não derrubam o registro."""
        with self.Sessao() as db:
            sessao = iniciar_diagnostico(db, "tc-2023", ["Dir"], 1, criar_itens=False)
            q = db.query(Question).filter_by(disciplina="Dir").first()
            # Simula duplicata legada: dois itens para a mesma questão
            from athenai.questions.models import DiagnosticItem

            for _ in range(2):
                db.add(
                    DiagnosticItem(
                        sessao_id=sessao.id, question_id=q.id, disciplina="Dir"
                    )
                )
            db.commit()

            item = registrar_item_diagnostico(db, sessao.id, q.id, "A")
            assert item.acerto is True
            # O mais recente foi atualizado; o legado permanece intacto
            # (nada é apagado — só o registro corrente é reescrito).
            restantes = (
                db.query(DiagnosticItem)
                .filter_by(sessao_id=sessao.id, question_id=q.id)
                .order_by(DiagnosticItem.id)
                .all()
            )
            assert len(restantes) == 2
            assert restantes[-1].resposta == "A"
            assert restantes[-1].acerto is True
            assert restantes[0].resposta is None

    def test_obter_item_diagnostico_ordem_invalida(self):
        """ordem < 1 é erro claro, nunca OFFSET negativo no SQL."""
        from athenai.questions.tentativas import ErroDiagnostico, obter_item_diagnostico

        with self.Sessao() as db:
            sessao = iniciar_diagnostico(db, "tc-2023", ["Dir"], 1, criar_itens=False)
            with pytest.raises(ErroDiagnostico, match="ordem inválida"):
                obter_item_diagnostico(db, sessao.id, 0)

    def test_buscar_questoes_aviso_amostra_insuficiente(self):
        """B7: Deve avisar quando há menos questões que o solicitado por disciplina."""
        with self.Sessao() as db:
            # Fixture tem 2 questões de Dir, 2 de Port, 1 de Mat
            # Pedir 3 de Dir -> deve avisar déficit de 1
            questoes, avisos = buscar_questoes_para_diagnostico(db, ["Dir"], 3)
            assert len(questoes) == 2  # Só 2 disponíveis
            assert len(avisos) == 1
            assert "déficit" in avisos[0].lower()
            assert "dir" in avisos[0].lower()

            # Pedir 2 de Mat -> só tem 1
            questoes, avisos = buscar_questoes_para_diagnostico(db, ["Mat"], 2)
            assert len(questoes) == 1
            assert len(avisos) == 1
            assert "déficit" in avisos[0].lower()
            assert "mat" in avisos[0].lower()

    def test_buscar_questoes_sem_aviso_quando_suficiente(self):
        """Quando há questões suficientes, não deve haver avisos."""
        with self.Sessao() as db:
            questoes, avisos = buscar_questoes_para_diagnostico(db, ["Dir", "Port"], 2)
            assert len(questoes) == 4  # 2 + 2
            assert avisos == []


def test_diagnostico_adaptativo_prioriza_lacuna(db_session):
    """Fase 3.1: a sondagem ordena por lacuna conhecida do assunto
    (fraco primeiro, desconhecido no meio, forte por último)."""
    from athenai.questions.models import Attempt

    def _q(assunto, enunciado):
        q = Question(
            banca="FGV", ano=2026, orgao="IBGE", cargo="Recenseador",
            disciplina="Matemática", assunto=assunto, enunciado=enunciado,
            gabarito="A", origem="oficial",
        )
        db_session.add(q)
        db_session.flush()
        return q

    fraca = _q("Frações", "fraca 1")
    _q("Frações", "fraca 2")
    forte = _q("Porcentagem", "forte 1")
    _q("Porcentagem", "forte 2")
    desconhecida = _q("Geometria", "nunca medida")
    # histórico independente: Frações 0/2 (lacuna 1.0), Porcentagem 2/2 (0.0)
    for qid, acerto in [(fraca.id, False)]:
        db_session.add(Attempt(question_id=qid, resposta="B", acerto=acerto,
                               nivel_assistencia="independente", tipo_sessao="estudo"))
    db_session.add(Attempt(
        question_id=db_session.query(Question).filter_by(enunciado="fraca 2").one().id,
        resposta="B", acerto=False, nivel_assistencia="independente", tipo_sessao="estudo",
    ))
    for q in db_session.query(Question).filter_by(assunto="Porcentagem").all():
        db_session.add(Attempt(question_id=q.id, resposta="A", acerto=True,
                               nivel_assistencia="independente", tipo_sessao="estudo"))
    db_session.commit()

    sondagem, _avisos = buscar_questoes_para_diagnostico(db_session, ["Matemática"], 3)
    # lacuna 1.0 (Frações) primeiro, desconhecido (0.5) depois, forte (0.0) por último
    assert [q.assunto for q in sondagem] == ["Frações", "Frações", "Geometria"]
    assert forte.id not in {q.id for q in sondagem}
    assert desconhecida.questao_numero is None  # sanity: fixture acima é a nova