"""Testes unitários para avaliação de recuperação (Retrieval Evaluation) — Fase 3."""

import json
import tempfile
from pathlib import Path

import pytest
from sqlalchemy import text

from athenai.knowledge.evaluation import (
    RetrievalMetrics,
    EvaluationResult,
    GroundTruthItem,
    load_ground_truth,
    save_ground_truth,
    create_ground_truth_template,
    evaluate_retrieval,
)
from athenai.knowledge import (
    importar_documento,
    buscar_chunks,
)
from athenai.knowledge.models import Document, DocumentChunk, DocumentType, DocumentStatus
from athenai.core.config import Settings
from athenai.core.database import Base, make_engine, make_session_factory
import athenai.core.models  # noqa: F401
import athenai.profile.models  # noqa: F401
import athenai.interview.models  # noqa: F401
import athenai.contests.models  # noqa: F401
import athenai.questions.models  # noqa: F401


@pytest.fixture
def db_session():
    """Cria sessão de banco em memória com FTS5 para testes."""
    engine = make_engine(Settings(db_path=Path(":memory:")).db_path)
    Base.metadata.create_all(engine)
    # Cria tabela virtual FTS5
    with engine.connect() as conn:
        conn.execute(text("""
            CREATE VIRTUAL TABLE document_chunk_fts USING fts5(
                chunk_id UNINDEXED,
                document_id UNINDEXED,
                chunk_index UNINDEXED,
                page_start UNINDEXED,
                page_end UNINDEXED,
                text_clean,
                tokenize='unicode61'
            );
        """))
        conn.commit()
    Sessao = make_session_factory(engine)
    with Sessao() as db:
        yield db


@pytest.fixture
def temp_dir():
    """Cria diretório temporário para arquivos de teste."""
    with tempfile.TemporaryDirectory() as tmp:
        yield Path(tmp)


def test_retrieval_metrics_basico():
    """Testa métricas básicas: precision, recall, F1."""
    # 3 recuperados, 2 relevantes no total, 1 relevante recuperado
    m = RetrievalMetrics(
        question="test query",
        k=3,
        retrieved_chunk_ids=[1, 2, 3],
        relevant_chunk_ids=[1, 4],
    )
    
    assert m.precision_at_k == 1/3  # 1 relevante em 3 recuperados
    assert m.recall_at_k == 1/2     # 1 recuperado de 2 relevantes
    assert abs(m.f1_at_k - 2*(1/3)*(1/2)/(1/3+1/2)) < 0.001
    assert m.reciprocal_rank == 1.0  # primeiro resultado é relevante


def test_retrieval_metrics_sem_relevantes():
    """Testa quando não há chunks relevantes no ground truth."""
    m = RetrievalMetrics(
        question="test query",
        k=5,
        retrieved_chunk_ids=[1, 2, 3, 4, 5],
        relevant_chunk_ids=[],
    )
    
    assert m.precision_at_k == 0.0
    assert m.recall_at_k == 0.0
    assert m.f1_at_k == 0.0
    assert m.reciprocal_rank == 0.0


def test_retrieval_metrics_sem_recuperados():
    """Testa quando busca não retorna nada."""
    m = RetrievalMetrics(
        question="test query",
        k=5,
        retrieved_chunk_ids=[],
        relevant_chunk_ids=[1, 2, 3],
    )
    
    assert m.precision_at_k == 0.0
    assert m.recall_at_k == 0.0
    assert m.f1_at_k == 0.0
    assert m.reciprocal_rank == 0.0


def test_retrieval_metrics_perfeito():
    """Testa caso perfeito: todos relevantes recuperados na ordem."""
    m = RetrievalMetrics(
        question="test query",
        k=5,
        retrieved_chunk_ids=[1, 2, 3],
        relevant_chunk_ids=[1, 2, 3],
    )
    
    assert m.precision_at_k == 1.0
    assert m.recall_at_k == 1.0
    assert m.f1_at_k == 1.0
    assert m.reciprocal_rank == 1.0
    assert m.avg_precision == 1.0
    assert m.ndcg_at_k == 1.0


def test_retrieval_metrics_ap():
    """Testa Average Precision (AP)."""
    # Relevantes: [1, 3, 5]
    # Recuperados: [1, 2, 3, 4, 5]
    # P@1=1/1, P@3=2/3, P@5=3/5 -> AP = (1 + 2/3 + 3/5) / 3 = 0.7555...
    m = RetrievalMetrics(
        question="test query",
        k=5,
        retrieved_chunk_ids=[1, 2, 3, 4, 5],
        relevant_chunk_ids=[1, 3, 5],
    )
    
    assert abs(m.avg_precision - 0.7555) < 0.01


def test_evaluation_result_agregados():
    """Testa agregação de métricas em EvaluationResult."""
    from datetime import datetime
    
    per_query = [
        RetrievalMetrics(question="q1", k=5, retrieved_chunk_ids=[1,2,3], relevant_chunk_ids=[1,4]),
        RetrievalMetrics(question="q2", k=5, retrieved_chunk_ids=[2,3,4], relevant_chunk_ids=[2,3]),
    ]
    
    result = EvaluationResult(
        timestamp=datetime.now().isoformat(),
        total_queries=2,
        k=5,
        per_query=per_query,
    )
    
    # Verifica médias
    assert abs(result.mean_precision_at_k - 0.5) < 0.001
    assert abs(result.mean_recall_at_k - 0.75) < 0.001
    assert abs(result.mean_f1_at_k - 0.6) < 0.001
    assert abs(result.map_score - 0.75) < 0.001
    assert abs(result.mean_ndcg_at_k - 0.75) < 0.001
    assert abs(result.mrr - 1.0) < 0.001


def test_ground_truth_json_roundtrip(temp_dir):
    """Testa salvar/carregar ground truth JSON."""
    items = [
        GroundTruthItem(question="Pergunta 1", relevant_chunk_ids=[1, 2], category="direito"),
        GroundTruthItem(question="Pergunta 2", relevant_chunk_ids=[3], difficulty="facil"),
    ]
    
    path = temp_dir / "ground_truth.json"
    save_ground_truth(path, items)
    
    loaded = load_ground_truth(path)
    
    assert len(loaded) == 2
    assert loaded[0].question == "Pergunta 1"
    assert loaded[0].relevant_chunk_ids == [1, 2]
    assert loaded[0].category == "direito"
    assert loaded[1].question == "Pergunta 2"
    assert loaded[1].relevant_chunk_ids == [3]
    assert loaded[1].difficulty == "facil"


def test_create_ground_truth_template(temp_dir):
    """Testa criação de template de ground truth."""
    perguntas = ["Pergunta A", "Pergunta B", "Pergunta C"]
    path = temp_dir / "template.json"
    
    create_ground_truth_template(path, perguntas)
    
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    
    assert len(data) == 3
    assert data[0]["question"] == "Pergunta A"
    assert data[0]["relevant_chunk_ids"] == []
    assert data[1]["question"] == "Pergunta B"
    assert data[2]["question"] == "Pergunta C"


def test_evaluate_retrieval_integracao(db_session, temp_dir):
    """Testa avaliação ponta-a-ponta com documentos reais."""
    # Cria documentos de teste
    arquivo1 = temp_dir / "portugues.txt"
    arquivo1.write_text(
        "PORTUGUÊS PARA CONCURSOS\n\n"
        "1. CRASE\n"
        "Crase é a fusão de duas vogais idênticas: preposição 'a' + artigo 'a'.\n"
        "Ocorre antes de palavra feminina que admita artigo definido.\n\n"
        "2. ACENTUAÇÃO\n"
        "Regras gerais de acentuação gráfica.",
        encoding="utf-8"
    )
    
    arquivo2 = temp_dir / "logica.txt"
    arquivo2.write_text(
        "RACIOCÍNIO LÓGICO\n\n"
        "1. SILÓGISMOS\n"
        "Silogismo é um argumento dedutivo com duas premissas e uma conclusão.\n"
        "Exemplo: Todo homem é mortal. Sócrates é homem. Logo, Sócrates é mortal.\n\n"
        "2. PROPOSIÇÕES\n"
        "Proposição é uma frase que pode ser verdadeira ou falsa.",
        encoding="utf-8"
    )
    
    # Importa documentos
    doc1 = importar_documento(db_session, arquivo1)
    doc2 = importar_documento(db_session, arquivo2)
    
    # Busca os chunk IDs para criar ground truth
    chunks_doc1 = db_session.query(DocumentChunk).filter_by(document_id=doc1.id).all()
    chunks_doc2 = db_session.query(DocumentChunk).filter_by(document_id=doc2.id).all()
    
    # Cria ground truth: chunks sobre crase (doc1) e silogismo (doc2)
    crase_chunk_ids = [c.id for c in chunks_doc1 if "crase" in c.text_clean.lower()]
    silogismo_chunk_ids = [c.id for c in chunks_doc2 if "silogismo" in c.text_clean.lower()]
    
    assert len(crase_chunk_ids) > 0, "Deveria haver chunks sobre crase"
    assert len(silogismo_chunk_ids) > 0, "Deveria haver chunks sobre silogismo"
    
    ground_truth = [
        GroundTruthItem(
            question="O que é crase?",
            relevant_chunk_ids=crase_chunk_ids,
        ),
        GroundTruthItem(
            question="Explique silogismo",
            relevant_chunk_ids=silogismo_chunk_ids,
        ),
    ]
    
    # Executa avaliação
    result = evaluate_retrieval(db_session, ground_truth, k=5)
    
    assert result.total_queries == 2
    assert result.k == 5
    assert len(result.per_query) == 2
    
    # Verifica que recuperou algo relevante
    for m in result.per_query:
        assert m.retrieved_chunk_ids is not None
        # Pelo menos um relevante deve ter sido recuperado
        relevant_retrieved = sum(1 for cid in m.retrieved_chunk_ids if cid in m.relevant_chunk_ids)
        assert relevant_retrieved > 0, f"Query '{m.question}' não recuperou nenhum chunk relevante"
    
    # Métricas devem ser > 0
    assert result.mean_precision_at_k > 0
    assert result.mean_recall_at_k > 0
    assert result.map_score > 0
    assert result.mrr > 0


def test_evaluate_retrieval_com_filtro_oportunidade(db_session, temp_dir):
    """Testa avaliação com filtro de oportunidade."""
    from athenai.contests.models import Opportunity, NoticeVersion
    from datetime import date
    
    # Cria oportunidade
    opp = Opportunity(
        orgao="IBGE",
        cargo="Recenseador",
        localidade="CE",
        situacao="edital_publicado",
        banca="FGV",
        datas={"prova_objetiva": "2027-01-31"}
    )
    db_session.add(opp)
    db_session.flush()
    
    # Importa documento associado à oportunidade
    arquivo = temp_dir / "material.txt"
    arquivo.write_text("Material IBGE: crase, acentuação, porcentagem.", encoding="utf-8")
    
    doc = importar_documento(db_session, arquivo, opportunity_id=opp.id)
    
    # Busca chunk IDs
    chunks = db_session.query(DocumentChunk).filter_by(document_id=doc.id).all()
    crase_chunks = [c.id for c in chunks if "crase" in c.text_clean.lower()]
    
    ground_truth = [
        GroundTruthItem(
            question="O que é crase?",
            relevant_chunk_ids=crase_chunks,
        ),
    ]
    
    # Avalia COM filtro de oportunidade (deve funcionar)
    result_com_filtro = evaluate_retrieval(db_session, ground_truth, k=5, opportunity_id=opp.id)
    assert result_com_filtro.total_queries == 1
    assert result_com_filtro.mean_precision_at_k > 0
    
    # Avalia COM filtro de oportunidade ERRADA (não deve encontrar nada)
    result_sem_filtro = evaluate_retrieval(db_session, ground_truth, k=5, opportunity_id=99999)
    assert result_sem_filtro.mean_precision_at_k == 0.0


def test_evaluation_result_to_json():
    """Testa serialização JSON do resultado."""
    from datetime import datetime
    
    per_query = [
        RetrievalMetrics(question="q1", k=5, retrieved_chunk_ids=[1,2,3], relevant_chunk_ids=[1,4]),
    ]
    
    result = EvaluationResult(
        timestamp=datetime.now().isoformat(),
        total_queries=1,
        k=5,
        per_query=per_query,
    )
    
    json_str = result.to_json()
    data = json.loads(json_str)
    
    assert data["total_queries"] == 1
    assert data["k"] == 5
    assert "metrics" in data
    assert "per_query" in data
    assert "config" in data
    assert data["metrics"]["precision_at_k"] > 0


def test_ndcg_calculo():
    """Testa cálculo de NDCG."""
    # Relevantes: [1, 3]
    # Recuperados: [3, 1, 2] -> rel=1 na pos 1, rel=1 na pos 2
    # DCG = 1 + 1/log2(2) = 2
    # IDCG = 1 + 1/log2(2) = 2 (ideal: [1, 3])
    # NDCG = 1.0
    m = RetrievalMetrics(
        question="test",
        k=3,
        retrieved_chunk_ids=[3, 1, 2],
        relevant_chunk_ids=[1, 3],
    )
    
    assert abs(m.ndcg_at_k - 1.0) < 0.001
    
    # Ordem invertida: [1, 3, 2] -> DCG = 1 + 1/log2(2) = 2, NDCG = 1.0
    m2 = RetrievalMetrics(
        question="test",
        k=3,
        retrieved_chunk_ids=[1, 3, 2],
        relevant_chunk_ids=[1, 3],
    )
    assert abs(m2.ndcg_at_k - 1.0) < 0.001
    
    # Relevante só na posição 3: [2, 4, 1] -> DCG = 1/log2(3) ≈ 0.63
    # IDCG = 1 + 1/log2(2) = 2
    m3 = RetrievalMetrics(
        question="test",
        k=3,
        retrieved_chunk_ids=[2, 4, 1],
        relevant_chunk_ids=[1, 3],
    )
    assert m3.ndcg_at_k < 1.0
    assert m3.ndcg_at_k > 0.3