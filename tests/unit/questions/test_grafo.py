"""Testes do Knowledge Graph — grafo de conhecimento (GEMINI 5.8, seção 11)."""

from pathlib import Path

import pytest

from athenai.core.config import Settings
from athenai.core.database import Base, make_engine, make_session_factory
from athenai.questions.grafo import (
    Aresta,
    KnowledgeGraph,
    No,
    construir_grafo,
    exportar_grafo_para_obsidian,
)
from athenai.questions.models import Attempt, ErrorAnalysis, Question
import athenai.core.models  # noqa: F401
import athenai.profile.models  # noqa: F401
import athenai.interview.models  # noqa: F401
import athenai.contests.models  # noqa: F401


@pytest.fixture
def db_session():
    """Sessão de banco em memória para testes."""
    engine = make_engine(Settings(db_path=Path(":memory:")).db_path)
    Base.metadata.create_all(engine)
    Sessao = make_session_factory(engine)
    with Sessao() as db:
        yield db
    engine.dispose()


def _criar_questao(db, *, disciplina, assunto, gabarito="A", banca="FGV"):
    q = Question(
        banca=banca,
        ano=2023,
        orgao="IBGE",
        cargo="Recenseador",
        disciplina=disciplina,
        assunto=assunto,
        enunciado=f"Questão de {assunto}",
        gabarito=gabarito,
        origem="importado",
    )
    db.add(q)
    db.flush()
    return q


def _criar_topico(db, *, disciplina, texto, edital="ibge-03-2026"):
    """Cadeia NoticeVersion → Position → Discipline → Topic (reaproveita se já houver)."""
    from sqlalchemy import select

    from athenai.contests.models import (
        Discipline,
        NoticeVersion,
        Position,
        Topic,
    )

    nv = db.scalar(select(NoticeVersion).where(NoticeVersion.chave == edital))
    if nv is None:
        nv = NoticeVersion(
            chave=edital,
            arquivo="edital.pdf",
            hash_sha256="a" * 64,
            versao=1,
            extracao={},
            extracao_estado="conferido",
            texto_por_pagina=[],
        )
        db.add(nv)
        db.flush()
    pos = db.scalar(
        select(Position).where(Position.notice_version_id == nv.id)
    )
    if pos is None:
        pos = Position(
            notice_version_id=nv.id,
            nome="Recenseador",
            origem="declarado",
            estado_revisao="conferido",
        )
        db.add(pos)
        db.flush()
    disc = db.scalar(
        select(Discipline).where(
            Discipline.position_id == pos.id, Discipline.nome == disciplina
        )
    )
    if disc is None:
        disc = Discipline(position_id=pos.id, nome=disciplina)
        db.add(disc)
        db.flush()
    topico = db.scalar(
        select(Topic).where(Topic.discipline_id == disc.id, Topic.texto == texto)
    )
    if topico is None:
        topico = Topic(discipline_id=disc.id, texto=texto)
        db.add(topico)
        db.flush()
    return topico


def _ligar_pre_requisito(
    db,
    topico,
    base,
    *,
    confianca=0.9,
    estado="confirmado",
    origem="edital",
    evidencia="edital, conteúdo programático, seção 3.2",
):
    """Registra pré-requisito ESTRUTURADO: `topico` exige `base` antes."""
    from athenai.contests.models import TopicPreRequisito

    db.add(
        TopicPreRequisito(
            topico_id=topico.id,
            pre_requisito_id=base.id,
            confianca=confianca,
            estado=estado,
            origem=origem,
            evidencia=evidencia,
        )
    )
    db.flush()


class TestKnowledgeGraphEstrutura:
    """Testes das estruturas básicas do grafo em memória."""

    def test_adicionar_no(self):
        grafo = KnowledgeGraph()
        grafo.adicionar_no(No(id="d1", tipo="disciplina", rotulo="Português"))
        assert grafo.obter_no("d1") is not None
        assert grafo.obter_no("d1").rotulo == "Português"

    def test_adicionar_aresta_evita_duplicata(self):
        grafo = KnowledgeGraph()
        grafo.adicionar_no(No(id="a", tipo="assunto", rotulo="A"))
        grafo.adicionar_no(No(id="b", tipo="assunto", rotulo="B"))
        aresta = Aresta(
            origem_id="a",
            destino_id="b",
            tipo="similar_a",
            origem="inferido",
            evidencia="x",
            confianca=0.5,
            estado="inferido",
        )
        grafo.adicionar_aresta(aresta)
        grafo.adicionar_aresta(aresta)
        assert len(grafo.arestas) == 1

    def test_vizinhos(self):
        grafo = KnowledgeGraph()
        grafo.adicionar_no(No(id="a", tipo="assunto", rotulo="A"))
        grafo.adicionar_no(No(id="b", tipo="disciplina", rotulo="B"))
        grafo.adicionar_aresta(
            Aresta("a", "b", "pertence_a", "banco_questoes", "ev", 1.0, "confirmado")
        )
        viz = grafo.vizinhos("a")
        assert len(viz) == 1
        assert viz[0][1].id == "b"

    def test_caminho_entre(self):
        grafo = KnowledgeGraph()
        for nid, rot in [("a", "A"), ("b", "B"), ("c", "C")]:
            grafo.adicionar_no(No(id=nid, tipo="assunto", rotulo=rot))
        grafo.adicionar_aresta(
            Aresta("a", "b", "similar_a", "inferido", "ev", 0.5, "inferido")
        )
        grafo.adicionar_aresta(
            Aresta("b", "c", "similar_a", "inferido", "ev", 0.5, "inferido")
        )
        caminho = grafo.caminho_entre("a", "c")
        assert caminho == ["a", "b", "c"]

    def test_caminho_entre_inexistente(self):
        grafo = KnowledgeGraph()
        grafo.adicionar_no(No(id="a", tipo="assunto", rotulo="A"))
        assert grafo.caminho_entre("a", "z") is None

    def test_estatisticas(self):
        grafo = KnowledgeGraph()
        grafo.adicionar_no(No(id="a", tipo="assunto", rotulo="A"))
        grafo.adicionar_no(No(id="b", tipo="disciplina", rotulo="B"))
        grafo.adicionar_aresta(
            Aresta("a", "b", "pertence_a", "banco_questoes", "ev", 1.0, "confirmado")
        )
        stats = grafo.estatisticas()
        assert stats["total_nos"] == 2
        assert stats["total_arestas"] == 1
        assert stats["nos_por_tipo"]["assunto"] == 1
        assert stats["arestas_por_tipo"]["pertence_a"] == 1


class TestConstruirGrafo:
    """Testes de construção do grafo a partir do banco."""

    def test_grafo_vazio(self, db_session):
        grafo = construir_grafo(db_session)
        assert grafo.estatisticas()["total_nos"] == 0

    def test_nos_de_disciplina_assunto_questao(self, db_session):
        _criar_questao(db_session, disciplina="Português", assunto="Acentuação")
        db_session.commit()

        grafo = construir_grafo(db_session)
        stats = grafo.estatisticas()
        assert stats["nos_por_tipo"]["disciplina"] == 1
        assert stats["nos_por_tipo"]["assunto"] == 1
        assert stats["nos_por_tipo"]["questao"] == 1
        # pertence_a + testa por questão
        assert stats["arestas_por_tipo"]["pertence_a"] == 1
        assert stats["arestas_por_tipo"]["testa"] == 1

    def test_filtro_por_disciplina(self, db_session):
        _criar_questao(db_session, disciplina="Português", assunto="Acentuação")
        _criar_questao(db_session, disciplina="Matemática", assunto="Porcentagem")
        db_session.commit()

        grafo = construir_grafo(db_session, disciplina="Português")
        disciplinas = [
            n.rotulo for n in grafo.nos.values() if n.tipo == "disciplina"
        ]
        assert disciplinas == ["Português"]

    def test_conceito_fraco_derivado(self, db_session):
        # 3 questões do mesmo assunto, usuário erra 2 (taxa 33% < 60%)
        q1 = _criar_questao(db_session, disciplina="Português", assunto="Crase")
        q2 = _criar_questao(db_session, disciplina="Português", assunto="Crase")
        q3 = _criar_questao(db_session, disciplina="Português", assunto="Crase")
        db_session.commit()
        for q, acerto in [(q1, False), (q2, False), (q3, True)]:
            db_session.add(
                Attempt(
                    question_id=q.id,
                    resposta="A" if acerto else "B",
                    acerto=acerto,
                    nivel_assistencia="independente",
                    tipo_sessao="estudo",
                )
            )
        db_session.commit()

        grafo = construir_grafo(db_session)
        fracos = grafo.conceitos_fracos()
        assert len(fracos) == 1
        assert fracos[0]["assunto"] == "Crase"
        assert fracos[0]["taxa_acerto"] == 33.3
        assert fracos[0]["amostra"] == 3

    def test_conceito_fraco_ignora_amostra_pequena(self, db_session):
        # Apenas 2 tentativas (< AMOSTRA_MINIMA_FRACO) → não deriva fraco
        q1 = _criar_questao(db_session, disciplina="Português", assunto="Crase")
        q2 = _criar_questao(db_session, disciplina="Português", assunto="Crase")
        db_session.commit()
        for q in (q1, q2):
            db_session.add(
                Attempt(
                    question_id=q.id,
                    resposta="B",
                    acerto=False,
                    nivel_assistencia="independente",
                    tipo_sessao="estudo",
                )
            )
        db_session.commit()

        grafo = construir_grafo(db_session)
        assert grafo.conceitos_fracos() == []

    def test_conceito_fraco_ignora_assistencia(self, db_session):
        # Tentativas com assistência não contam para desempenho
        q1 = _criar_questao(db_session, disciplina="Português", assunto="Crase")
        q2 = _criar_questao(db_session, disciplina="Português", assunto="Crase")
        q3 = _criar_questao(db_session, disciplina="Português", assunto="Crase")
        db_session.commit()
        for q in (q1, q2, q3):
            db_session.add(
                Attempt(
                    question_id=q.id,
                    resposta="B",
                    acerto=False,
                    nivel_assistencia="explicacao",
                    tipo_sessao="estudo",
                )
            )
        db_session.commit()

        grafo = construir_grafo(db_session)
        assert grafo.conceitos_fracos() == []

    def test_erro_recorrente(self, db_session):
        q = _criar_questao(db_session, disciplina="Português", assunto="Crase")
        db_session.commit()
        t = Attempt(
            question_id=q.id,
            resposta="B",
            acerto=False,
            nivel_assistencia="independente",
            tipo_sessao="estudo",
        )
        db_session.add(t)
        db_session.flush()
        db_session.add(
            ErrorAnalysis(
                attempt_id=t.id,
                question_id=q.id,
                causa="desconhecimento",
                origem_causa="confirmada",
            )
        )
        db_session.commit()

        grafo = construir_grafo(db_session)
        erros = [n for n in grafo.nos.values() if n.tipo == "erro_recorrente"]
        assert len(erros) == 1
        assert erros[0].atributos["causa"] == "desconhecimento"
        assert erros[0].atributos["ocorrencias"] == 1

    def test_sem_pre_requisito_quando_nao_ha_evidencia(self, db_session):
        """Sem registro em `topic_pre_requisito`, NÃO existe aresta.

        Regressão do Lote A: a heurística anterior ligava assuntos por ordem
        alfabética (confiança 0.4). Ordernar nomes não é evidência de
        dependência — agora a aresta só nasce de registro estruturado.
        """
        _criar_questao(db_session, disciplina="Português", assunto="Acentuação")
        _criar_questao(db_session, disciplina="Português", assunto="Concordância")
        db_session.commit()

        grafo = construir_grafo(db_session)
        pre = [a for a in grafo.arestas if a.tipo == "tem_pre_requisito"]
        assert pre == []

    def test_pre_requisito_estruturado_carrega_metadados(self, db_session):
        """Aresta vem de `topic_pre_requisito` com confiança/estado/origem reais."""
        base = _criar_topico(db_session, disciplina="Português", texto="Acentuação")
        topico = _criar_topico(db_session, disciplina="Português", texto="Concordância")
        _ligar_pre_requisito(
            db_session,
            topico,
            base,
            confianca=0.95,
            estado="confirmado",
            origem="edital",
            evidencia="edital, conteúdo programático, item 4.1",
        )
        db_session.commit()

        grafo = construir_grafo(db_session)
        pre = [a for a in grafo.arestas if a.tipo == "tem_pre_requisito"]
        assert len(pre) == 1
        # Concordância depende de Acentuação
        assert pre[0].origem_id == "assunto:Português:Concordância"
        assert pre[0].destino_id == "assunto:Português:Acentuação"
        assert pre[0].confianca == 0.95
        assert pre[0].estado == "confirmado"
        assert pre[0].origem == "edital"
        assert "item 4.1" in pre[0].evidencia

    def test_pre_requisito_registrado_pelo_usuario(self, db_session):
        """Origem `usuario` e estado `hipotese` são preservados como registrados."""
        base = _criar_topico(db_session, disciplina="Matemática", texto="Regra de três")
        topico = _criar_topico(db_session, disciplina="Matemática", texto="Porcentagem")
        _ligar_pre_requisito(
            db_session,
            topico,
            base,
            confianca=0.6,
            estado="hipotese",
            origem="usuario",
            evidencia="anotação do usuário no cofre",
        )
        db_session.commit()

        grafo = construir_grafo(db_session)
        pre = [a for a in grafo.arestas if a.tipo == "tem_pre_requisito"]
        assert len(pre) == 1
        assert pre[0].estado == "hipotese"
        assert pre[0].origem == "usuario"
        assert pre[0].confianca == 0.6

    def test_pre_requisito_filtro_por_disciplina(self, db_session):
        """Filtro de disciplina não vaza pré-requisito de outra disciplina."""
        _criar_topico(db_session, disciplina="Português", texto="Acentuação")
        topico_pt = _criar_topico(db_session, disciplina="Português", texto="Crase")
        base_pt = _criar_topico(db_session, disciplina="Português", texto="Acentuação")
        _ligar_pre_requisito(db_session, topico_pt, base_pt)

        _criar_topico(db_session, disciplina="Matemática", texto="Fração")
        topico_mt = _criar_topico(db_session, disciplina="Matemática", texto="Decimal")
        base_mt = _criar_topico(db_session, disciplina="Matemática", texto="Fração")
        _ligar_pre_requisito(db_session, topico_mt, base_mt)
        db_session.commit()

        grafo = construir_grafo(db_session, disciplina="Português")
        pre = [a for a in grafo.arestas if a.tipo == "tem_pre_requisito"]
        assert len(pre) == 1
        assert "Português" in pre[0].origem_id

    def test_similaridade_inferida_por_erro_compartilhado(self, db_session):
        # Dois assuntos, mesma causa de erro → similar_a
        q1 = _criar_questao(db_session, disciplina="Português", assunto="Acentuação")
        q2 = _criar_questao(db_session, disciplina="Português", assunto="Concordância")
        db_session.commit()
        for q in (q1, q2):
            t = Attempt(
                question_id=q.id,
                resposta="B",
                acerto=False,
                nivel_assistencia="independente",
                tipo_sessao="estudo",
            )
            db_session.add(t)
            db_session.flush()
            db_session.add(
                ErrorAnalysis(
                    attempt_id=t.id,
                    question_id=q.id,
                    causa="interpretacao",
                    origem_causa="inferida",
                )
            )
        db_session.commit()

        grafo = construir_grafo(db_session)
        sim = [a for a in grafo.arestas if a.tipo == "similar_a"]
        assert len(sim) == 1
        assert sim[0].origem == "inferido"

    def test_assuntos_relacionados(self, db_session):
        base = _criar_topico(db_session, disciplina="Português", texto="Acentuação")
        topico = _criar_topico(db_session, disciplina="Português", texto="Concordância")
        _ligar_pre_requisito(db_session, topico, base)
        db_session.commit()

        grafo = construir_grafo(db_session)
        # A aresta tem_pre_requisito vai do assunto que DEPENDO para o que
        # é pré-requisito (Concordância -> Acentuação).
        rel = grafo.assuntos_relacionados("assunto:Português:Concordância")
        assert any(r["tipo"] == "tem_pre_requisito" for r in rel)
        assert any(r["assunto"] == "Acentuação" for r in rel)


class TestExportacaoObsidian:
    """Testes da exportação do grafo para Markdown (links internos)."""

    def test_exporta_markdown_com_links(self, db_session):
        _criar_questao(db_session, disciplina="Português", assunto="Acentuação")
        db_session.commit()

        grafo = construir_grafo(db_session)
        md = exportar_grafo_para_obsidian(grafo)
        assert "# Grafo de conhecimento" in md
        assert "[[" in md  # links internos
        assert "Português" in md

    def test_exporta_confianca_em_arestas_inferidas(self, db_session):
        base = _criar_topico(db_session, disciplina="Português", texto="Acentuação")
        topico = _criar_topico(db_session, disciplina="Português", texto="Concordância")
        _ligar_pre_requisito(
            db_session,
            topico,
            base,
            confianca=0.45,
            estado="inferido",
            origem="analise_curricular",
            evidencia="inferido da ordem das aulas do material",
        )
        db_session.commit()

        grafo = construir_grafo(db_session)
        md = exportar_grafo_para_obsidian(grafo)
        # Aresta não-confirmada exibe estado e confiança (não passa por certeza)
        assert "inferido" in md
        assert "conf" in md