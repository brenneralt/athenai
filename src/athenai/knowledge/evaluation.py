"""
Avaliação de recuperação (Retrieval Evaluation) para o Knowledge Engine (Fase 3).

Métricas implementadas:
- Precision@K: de K recuperados, quantos são relevantes
- Recall@K: dos relevantes totais, quantos estão no top-K
- F1@K: média harmônica de Precision@K e Recall@K
- MAP (Mean Average Precision): média das precision médias por query
- NDCG@K (Normalized Discounted Cumulative Gain): considera ranking
- MRR (Mean Reciprocal Rank): posição do primeiro resultado relevante

Ground truth: pares (pergunta, chunk_ids_relevantes) armazenados em JSON.
"""

import json
import math
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

from sqlalchemy.orm import Session

from athenai.knowledge.search import SearchResult, search_chunks


@dataclass
class GroundTruthItem:
    """Item de ground truth: pergunta + chunks relevantes esperados."""
    question: str
    relevant_chunk_ids: list[int]
    # Metadados opcionais
    category: Optional[str] = None
    difficulty: Optional[str] = None
    notes: Optional[str] = None


@dataclass
class RetrievalMetrics:
    """Métricas de recuperação para uma única query."""
    question: str
    k: int
    retrieved_chunk_ids: list[int]
    relevant_chunk_ids: list[int]
    
    precision_at_k: float = 0.0
    recall_at_k: float = 0.0
    f1_at_k: float = 0.0
    avg_precision: float = 0.0  # AP para esta query
    ndcg_at_k: float = 0.0
    reciprocal_rank: float = 0.0  # 1/rank do primeiro relevante (0 se nenhum)
    
    def __post_init__(self):
        self._compute()
    
    def _compute(self):
        relevant_set = set(self.relevant_chunk_ids)
        retrieved = self.retrieved_chunk_ids[:self.k]
        
        # Precision@K
        relevant_retrieved = sum(1 for cid in retrieved if cid in relevant_set)
        self.precision_at_k = relevant_retrieved / len(retrieved) if retrieved else 0.0
        
        # Recall@K
        self.recall_at_k = relevant_retrieved / len(relevant_set) if relevant_set else 0.0
        
        # F1@K
        if self.precision_at_k + self.recall_at_k > 0:
            self.f1_at_k = 2 * self.precision_at_k * self.recall_at_k / (self.precision_at_k + self.recall_at_k)
        
        # Average Precision (AP) para esta query
        self.avg_precision = self._compute_ap(relevant_set)
        
        # NDCG@K
        self.ndcg_at_k = self._compute_ndcg(relevant_set)
        
        # Reciprocal Rank (MRR component)
        for i, cid in enumerate(retrieved, 1):
            if cid in relevant_set:
                self.reciprocal_rank = 1.0 / i
                break
    
    def _compute_ap(self, relevant_set: set[int]) -> float:
        """Average Precision para uma query."""
        if not relevant_set:
            return 0.0
        
        retrieved = self.retrieved_chunk_ids[:self.k]
        relevant_count = 0
        ap_sum = 0.0
        
        for i, cid in enumerate(retrieved, 1):
            if cid in relevant_set:
                relevant_count += 1
                precision_at_i = relevant_count / i
                ap_sum += precision_at_i
        
        return ap_sum / len(relevant_set)
    
    def _compute_ndcg(self, relevant_set: set[int]) -> float:
        """NDCG@K - Normalized Discounted Cumulative Gain."""
        if not relevant_set:
            return 0.0
        
        retrieved = self.retrieved_chunk_ids[:self.k]
        
        # DCG
        dcg = 0.0
        for i, cid in enumerate(retrieved, 1):
            rel = 1.0 if cid in relevant_set else 0.0
            if i == 1:
                dcg += rel
            else:
                dcg += rel / math.log2(i)
        
        # IDCG (ideal: todos os relevantes no topo)
        ideal_rels = [1.0] * min(len(relevant_set), self.k)
        idcg = 0.0
        for i, rel in enumerate(ideal_rels, 1):
            if i == 1:
                idcg += rel
            else:
                idcg += rel / math.log2(i)
        
        return dcg / idcg if idcg > 0 else 0.0


@dataclass
class EvaluationResult:
    """Resultado agregado de uma avaliação completa."""
    timestamp: str
    total_queries: int
    k: int
    
    # Médias macro (média das métricas por query)
    mean_precision_at_k: float = 0.0
    mean_recall_at_k: float = 0.0
    mean_f1_at_k: float = 0.0
    map_score: float = 0.0  # Mean Average Precision
    mean_ndcg_at_k: float = 0.0
    mrr: float = 0.0  # Mean Reciprocal Rank
    
    # Por query
    per_query: list[RetrievalMetrics] = field(default_factory=list)
    
    # Configuração usada
    config: dict = field(default_factory=dict)
    
    def __post_init__(self):
        if self.per_query:
            self._compute_aggregates()
    
    def _compute_aggregates(self):
        n = len(self.per_query)
        self.mean_precision_at_k = sum(m.precision_at_k for m in self.per_query) / n
        self.mean_recall_at_k = sum(m.recall_at_k for m in self.per_query) / n
        self.mean_f1_at_k = sum(m.f1_at_k for m in self.per_query) / n
        self.map_score = sum(m.avg_precision for m in self.per_query) / n
        self.mean_ndcg_at_k = sum(m.ndcg_at_k for m in self.per_query) / n
        self.mrr = sum(m.reciprocal_rank for m in self.per_query) / n
    
    def to_dict(self) -> dict:
        return {
            "timestamp": self.timestamp,
            "total_queries": self.total_queries,
            "k": self.k,
            "metrics": {
                "precision_at_k": round(self.mean_precision_at_k, 4),
                "recall_at_k": round(self.mean_recall_at_k, 4),
                "f1_at_k": round(self.mean_f1_at_k, 4),
                "map": round(self.map_score, 4),
                "ndcg_at_k": round(self.mean_ndcg_at_k, 4),
                "mrr": round(self.mrr, 4),
            },
            "per_query": [
                {
                    "question": m.question,
                    "precision_at_k": round(m.precision_at_k, 4),
                    "recall_at_k": round(m.recall_at_k, 4),
                    "f1_at_k": round(m.f1_at_k, 4),
                    "avg_precision": round(m.avg_precision, 4),
                    "ndcg_at_k": round(m.ndcg_at_k, 4),
                    "reciprocal_rank": round(m.reciprocal_rank, 4),
                    "retrieved_count": len(m.retrieved_chunk_ids),
                    "relevant_count": len(m.relevant_chunk_ids),
                }
                for m in self.per_query
            ],
            "config": self.config,
        }
    
    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent)


def load_ground_truth(path: Path) -> list[GroundTruthItem]:
    """Carrega ground truth de arquivo JSON."""
    if not path.exists():
        return []
    
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    
    items = []
    for item in data:
        items.append(GroundTruthItem(
            question=item["question"],
            relevant_chunk_ids=item["relevant_chunk_ids"],
            category=item.get("category"),
            difficulty=item.get("difficulty"),
            notes=item.get("notes"),
        ))
    return items


def save_ground_truth(path: Path, items: list[GroundTruthItem]) -> None:
    """Salva ground truth em arquivo JSON."""
    data = []
    for item in items:
        data.append({
            "question": item.question,
            "relevant_chunk_ids": item.relevant_chunk_ids,
            "category": item.category,
            "difficulty": item.difficulty,
            "notes": item.notes,
        })
    
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def create_ground_truth_template(path: Path, questions: list[str]) -> None:
    """Cria template de ground truth para o usuário preencher."""
    items = []
    for q in questions:
        items.append({
            "question": q,
            "relevant_chunk_ids": [],  # Usuário preenche com IDs dos chunks relevantes
            "category": "",
            "difficulty": "",
            "notes": "",
        })
    
    with open(path, "w", encoding="utf-8") as f:
        json.dump(items, f, ensure_ascii=False, indent=2)


def evaluate_retrieval(
    db: Session,
    ground_truth: list[GroundTruthItem],
    k: int = 10,
    opportunity_id: Optional[int] = None,
    notice_version_id: Optional[int] = None,
    document_ids: Optional[list[int]] = None,
) -> EvaluationResult:
    """
    Executa avaliação de recuperação completa.
    
    Para cada pergunta no ground truth:
    1. Busca top-K chunks via FTS5
    2. Compara com chunks relevantes esperados
    3. Computa métricas
    """
    per_query = []
    
    for gt in ground_truth:
        # Busca no Knowledge Engine
        results = search_chunks(
            db,
            gt.question,
            opportunity_id=opportunity_id,
            notice_version_id=notice_version_id,
            document_ids=document_ids,
            limit=k,
        )
        
        retrieved_ids = [r.chunk_id for r in results]
        
        metrics = RetrievalMetrics(
            question=gt.question,
            k=k,
            retrieved_chunk_ids=retrieved_ids,
            relevant_chunk_ids=gt.relevant_chunk_ids,
        )
        per_query.append(metrics)
    
    return EvaluationResult(
        timestamp=datetime.now().isoformat(),
        total_queries=len(ground_truth),
        k=k,
        per_query=per_query,
        config={
            "k": k,
            "opportunity_id": opportunity_id,
            "notice_version_id": notice_version_id,
            "document_ids": document_ids,
        },
    )


def print_evaluation_summary(result: EvaluationResult) -> None:
    """Imprime resumo legível da avaliação."""
    m = result.to_dict()["metrics"]
    print(f"\n{'='*60}")
    print(f"AVALIAÇÃO DE RECUPERAÇÃO (k={result.k}, {result.total_queries} queries)")
    print(f"{'='*60}")
    print(f"Precision@{result.k}:  {m['precision_at_k']:.4f}")
    print(f"Recall@{result.k}:     {m['recall_at_k']:.4f}")
    print(f"F1@{result.k}:         {m['f1_at_k']:.4f}")
    print(f"MAP:                   {m['map']:.4f}")
    print(f"NDCG@{result.k}:       {m['ndcg_at_k']:.4f}")
    print(f"MRR:                   {m['mrr']:.4f}")
    print(f"{'='*60}")
    
    # Detalhes por query (opcional - mostrar as piores)
    worst = sorted(result.per_query, key=lambda x: x.f1_at_k)[:3]
    if worst:
        print("\nPiores queries (por F1):")
        for i, w in enumerate(worst, 1):
            print(f"  {i}. F1={w.f1_at_k:.3f} | P={w.precision_at_k:.3f} R={w.recall_at_k:.3f} | '{w.question[:60]}...'")