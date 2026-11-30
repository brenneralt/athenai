"""
Integração Knowledge Engine ↔ Planejamento Reverso (GEMINI 14.5).

Conecta o conteúdo ingerido (documentos, leis, apostilas) ao plano de estudos:
- Busca chunks relevantes por disciplina/tópico do edital
- Adiciona referências de material de estudo ao plano semanal
- Futuro: usa conteúdo para refinar domínio (Fase 2+)
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from sqlalchemy import select, func
from sqlalchemy.orm import Session

from athenai.contests.models import Discipline, NoticeVersion, Position, Topic
from athenai.contests.planejamento import (
    DisciplinaPlano,
    PlanoSemanal,
    SemanaPlano,
    _extrair_disciplinas_posicao,
)
from athenai.knowledge.models import Document, DocumentChunk
from athenai.knowledge.search import SearchResult, search_chunks


@dataclass
class MaterialEstudo:
    """Referência a material de estudo para uma disciplina/tópico."""
    disciplina: str
    topico: str | None
    chunk_id: int
    document_id: int
    document_filename: str
    page_start: int
    page_end: int
    snippet: str
    relevance_score: float  # 0-1


@dataclass
class DisciplinaComMaterial(DisciplinaPlano):
    """Disciplina do plano enriquecida com material de estudo."""
    materiais: list[MaterialEstudo] = field(default_factory=list)


@dataclass
class PlanoComConhecimento:
    """Plano semanal enriquecido com referências ao Knowledge Engine.
    
    Composição em vez de herança para evitar problemas de ordem de campos dataclass.
    """
    plano_base: PlanoSemanal
    disciplinas_enriquecidas: list[DisciplinaComMaterial] = field(default_factory=list)
    
    # Propriedades delegadas para compatibilidade
    @property
    def posicao_id(self) -> int:
        return self.plano_base.posicao_id
    
    @property
    def cargo(self) -> str:
        return self.plano_base.cargo
    
    @property
    def data_prova(self):
        return self.plano_base.data_prova
    
    @property
    def hoje(self):
        return self.plano_base.hoje
    
    @property
    def dias_restantes(self) -> int:
        return self.plano_base.dias_restantes
    
    @property
    def horas_liquidas_totais(self) -> float:
        return self.plano_base.horas_liquidas_totais
    
    @property
    def horas_estudo_novo(self) -> float:
        return self.plano_base.horas_estudo_novo
    
    @property
    def horas_revisao(self) -> float:
        return self.plano_base.horas_revisao
    
    @property
    def horas_simulado(self) -> float:
        return self.plano_base.horas_simulado
    
    @property
    def horas_folga(self) -> float:
        return self.plano_base.horas_folga
    
    @property
    def semanas(self):
        return self.plano_base.semanas
    
    @property
    def avisos(self):
        return self.plano_base.avisos
    
    @property
    def parametros(self):
        return self.plano_base.parametros


def _sanitizar_termo_busca(termo: str) -> str:
    """Converte texto natural (nome de disciplina/tópico) em termos FTS5 seguros.

    Nomes de disciplinas e tópicos do edital contêm aspas, hífens, parênteses e
    outros caracteres que o FTS5 interpreta como sintaxe (ex.: `-` = filtro de
    coluna, `"` = frase). Aqui extraímos apenas palavras alfanuméricas simples,
    evitando erros de sintaxe e preservando a relevância da busca.
    """
    # Remove pontuação e mantém apenas letras/números/espaços (inclui acentos)
    limpo = re.sub(r"[^\w\s\u00C0-\u017F]", " ", termo)
    palavras = [p for p in limpo.split() if len(p) > 1]
    return " ".join(palavras)


def buscar_materiais_por_disciplina(
    db: Session,
    disciplina_nome: str,
    topicos: list[str],
    notice_version_id: int | None = None,
    opportunity_id: int | None = None,
    limite_por_topico: int = 3,
) -> list[MaterialEstudo]:
    """
    Busca chunks do Knowledge Engine relevantes para uma disciplina e seus tópicos.
    
    Estratégia: busca por disciplina + cada tópico, combina resultados únicos.
    """
    materiais = []
    seen_chunk_ids = set()
    
    # Termos de busca: disciplina + cada tópico
    termos_busca = [disciplina_nome] + topicos
    
    for termo in termos_busca:
        if not termo or not termo.strip():
            continue

        termo_seguro = _sanitizar_termo_busca(termo)
        if not termo_seguro:
            continue

        results = search_chunks(
            db,
            termo_seguro,
            notice_version_id=notice_version_id,
            opportunity_id=opportunity_id,
            limit=limite_por_topico,
        )
        
        for r in results:
            if r.chunk_id not in seen_chunk_ids:
                seen_chunk_ids.add(r.chunk_id)
                # Score simples baseado na posição nos resultados
                score = 1.0 - (results.index(r) * 0.1)
                materiais.append(MaterialEstudo(
                    disciplina=disciplina_nome,
                    topico=termo if termo != disciplina_nome else None,
                    chunk_id=r.chunk_id,
                    document_id=r.document_id,
                    document_filename=r.document_filename,
                    page_start=r.page_start,
                    page_end=r.page_end,
                    snippet=r.snippet,
                    relevance_score=max(0.1, score),
                ))
    
    # Ordena por relevance_score decrescente
    materiais.sort(key=lambda m: m.relevance_score, reverse=True)
    return materiais


def enriquecer_plano_com_conhecimento(
    db: Session,
    plano: PlanoSemanal,
    notice_version_id: int,
    opportunity_id: int | None = None,
    max_materiais_por_disciplina: int = 5,
) -> PlanoComConhecimento:
    """
    Enriquece um plano semanal com referências ao Knowledge Engine.
    
    Para cada disciplina do plano, busca material de estudo relevante
    e adiciona como referências para o usuário consultar durante a semana.
    """
    # Busca a posição para obter notice_version_id se não fornecido
    pos = db.get(Position, plano.posicao_id)
    if pos and not notice_version_id:
        notice_version_id = pos.notice_version_id
    
    disciplinas_enriquecidas = []
    
    for d in plano.disciplinas:
        materiais = buscar_materiais_por_disciplina(
            db,
            disciplina_nome=d.nome,
            topicos=d.topicos,
            notice_version_id=notice_version_id,
            opportunity_id=opportunity_id,
            limite_por_topico=max_materiais_por_disciplina,
        )
        
        # Limita total por disciplina
        materiais = materiais[:max_materiais_por_disciplina]
        
        disc_com_material = DisciplinaComMaterial(
            nome=d.nome,
            peso=d.peso,
            dominio=d.dominio,
            prioridade=d.prioridade,
            horas_sugeridas=d.horas_sugeridas,
            topicos=d.topicos,
            eliminatoria=d.eliminatoria,
            materiais=materiais,
        )
        disciplinas_enriquecidas.append(disc_com_material)
    
    # Cria novo plano enriquecido (composição)
    return PlanoComConhecimento(
        plano_base=plano,
        disciplinas_enriquecidas=disciplinas_enriquecidas,
    )


def buscar_materiais_para_semana(
    db: Session,
    semana: SemanaPlano,
    disciplinas_enriquecidas: list[DisciplinaComMaterial],
) -> dict[str, list[MaterialEstudo]]:
    """
    Retorna materiais de estudo agrupados por disciplina para uma semana específica.
    """
    resultado = {}
    for nome_disc, horas in semana.disciplinas:
        for d in disciplinas_enriquecidas:
            if d.nome == nome_disc:
                resultado[nome_disc] = d.materiais
                break
    return resultado


def gerar_plano_com_conhecimento(
    db: Session,
    pos: Position,
    notice_version_id: int | None = None,
    opportunity_id: int | None = None,
) -> PlanoComConhecimento:
    """
    Gera plano semanal completo já enriquecido com Knowledge Engine.
    
    Fluxo completo: planejamento reverso + busca de material de estudo.
    """
    from athenai.contests.planejamento import gerar_plano_semanal
    
    # 1. Gera plano base (puro, sem conhecimento)
    plano_base = gerar_plano_semanal(db, pos)
    
    # 2. Enriquece com Knowledge Engine
    if notice_version_id is None:
        notice_version_id = pos.notice_version_id
    
    plano_enriquecido = enriquecer_plano_com_conhecimento(
        db,
        plano_base,
        notice_version_id=notice_version_id,
        opportunity_id=opportunity_id,
    )
    
    return plano_enriquecido


def imprimir_plano_com_conhecimento(
    plano: PlanoComConhecimento, 
    escrever: callable = print,
    mostrar_materiais: bool = True,
) -> None:
    """
    Imprime plano enriquecido com referências de material de estudo.
    """
    from athenai.contests.planejamento import imprimir_plano
    
    # Imprime plano base (usa propriedades delegadas)
    imprimir_plano(plano.plano_base, escrever)
    
    if not mostrar_materiais:
        return
    
    # Adiciona seção de material de estudo
    escrever("\n=== MATERIAL DE ESTUDO (Knowledge Engine) ===")
    
    for d in plano.disciplinas_enriquecidas:
        if not d.materiais:
            continue
            
        escrever(f"\n📚 {d.nome} ({len(d.materiais)} referências):")
        for i, m in enumerate(d.materiais, 1):
            topico_str = f" — Tópico: {m.topico}" if m.topico else ""
            escrever(f"  {i}. {m.document_filename} (Pág. {m.page_start}-{m.page_end}){topico_str}")
            escrever(f"     {m.snippet[:150]}...")


def estatisticas_conhecimento_para_plano(
    db: Session,
    notice_version_id: int,
) -> dict:
    """
    Retorna estatísticas do Knowledge Engine relevantes para um edital.
    Útil para mostrar ao usuário o que está disponível.
    """
    # Conta documentos associados ao edital
    total_docs = db.scalar(
        select(func.count(Document.id)).where(
            Document.notice_version_id == notice_version_id,
            Document.status == "ready"
        )
    ) or 0
    
    # Conta chunks totais
    total_chunks = db.scalar(
        select(func.count(DocumentChunk.id))
        .join(Document)
        .where(
            Document.notice_version_id == notice_version_id,
            Document.status == "ready"
        )
    ) or 0
    
    # Tipos de documento
    tipos = db.execute(
        select(Document.doc_type, func.count(Document.id))
        .where(
            Document.notice_version_id == notice_version_id,
            Document.status == "ready"
        )
        .group_by(Document.doc_type)
    ).all()
    
    return {
        "total_documentos": total_docs,
        "total_chunks": total_chunks,
        "tipos_documento": {str(t): c for t, c in tipos},
        "cobertura_estimada": "alta" if total_chunks > 100 else "média" if total_chunks > 20 else "baixa",
    }