"""
Busca híbrida no Knowledge Engine (Fase 3).

Implementa busca FTS5 nativa do SQLite com:
- Busca por termos (com operadores FTS5: AND, OR, NOT, phrase, prefix)
- Busca por proximidade (NEAR)
- Filtros por documento, página, opportunity, edital
- Ranking por relevância (BM25 nativo do FTS5)
- Destaque de trechos (snippet)
"""

from dataclasses import dataclass
import re
from typing import Optional

from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from athenai.knowledge.models import Document, DocumentChunk


# Operadores FTS5 (maiúsculas = sintaxe; soltos no início/fim são erro de
# sintaxe e derrubavam a busca inteira — "concurso AND", "NOT termo").
OPERADORES_FTS5 = {"AND", "OR", "NOT", "NEAR"}

# Stopwords em português que devem ser removidas da query.
# FTS5 unicode61 tokenizer já ignora algumas, mas removemos explicitamente
# para melhorar a precisão.
STOPWORDS_PT = {
    'a', 'o', 'e', 'é', 'de', 'do', 'da', 'dos', 'das', 'em', 'no', 'na', 'nos', 'nas',
    'um', 'uma', 'uns', 'umas', 'que', 'qual', 'quais', 'como', 'onde', 'quando', 'porque',
    'para', 'com', 'sem', 'sob', 'sobre', 'entre', 'até', 'após', 'desde', 'durante',
    'ser', 'estar', 'ter', 'haver', 'fazer', 'ir', 'vir', 'ver', 'dar', 'dizer',
    'sou', 'és', 'é', 'somos', 'sois', 'são', 'era', 'eras', 'éramos', 'éreis', 'eram',
    'estou', 'estás', 'está', 'estamos', 'estais', 'estão', 'tenho', 'tens', 'temos', 'tendes', 'têm',
    'meu', 'minha', 'meus', 'minhas', 'teu', 'tua', 'teus', 'tuas', 'seu', 'sua', 'seus', 'suas',
    'nosso', 'nossa', 'nossos', 'nossas', 'vosso', 'vossa', 'vossos', 'vossas',
    'este', 'esta', 'estes', 'estas', 'esse', 'essa', 'esses', 'essas', 'aquele', 'aquela', 'aqueles', 'aquelas',
    'isto', 'isso', 'aquilo', 'aqui', 'ali', 'lá', 'cá',
    'muito', 'muita', 'muitos', 'muitas', 'pouco', 'pouca', 'poucos', 'poucas',
    'todo', 'toda', 'todos', 'todas', 'outro', 'outra', 'outros', 'outras',
    'mesmo', 'mesma', 'mesmos', 'mesmas', 'tal', 'tais', 'qual', 'quais',
    'me', 'te', 'se', 'nos', 'vos', 'lhe', 'lhes', 'o', 'a', 'os', 'as',
    'mim', 'ti', 'si', 'conosco', 'convosco',
    'eu', 'tu', 'ele', 'ela', 'nós', 'vós', 'eles', 'elas',
    'meu', 'minha', 'teu', 'tua', 'nosso', 'nossa', 'vosso', 'vossa',
    # Verbos imperativos/infinitivos comuns em perguntas
    'explique', 'explica', 'explique', 'descreva', 'descreve', 'defina', 'definir',
    'diga', 'dizer', 'fale', 'falar', 'mostre', 'mostrar', 'liste', 'listar',
    'cite', 'citar', 'resuma', 'resumir', 'explique', 'explique-me', 'me', 'diga-me',
}


@dataclass
class SearchResult:
    """Resultado de busca com metadados e snippet."""
    chunk_id: int
    document_id: int
    document_filename: str
    chunk_index: int
    page_start: int
    page_end: int
    snippet: str
    rank: float  # score BM25 (menor = mais relevante no SQLite FTS5)
    text_clean: str  # texto completo do chunk (para uso em Q&A)


def build_fts5_query(query: str) -> str:
    """
    Constrói query FTS5 a partir de string do usuário.
    Suporta:
    - "termo1 termo2" -> AND implícito (padrão do FTS5)
    - "termo1 OR termo2"
    - '"frase exata"'
    - "prefixo*"
    - "termo1 NEAR termo2" (proximidade)
    - "-termo" (NOT)

    A consulta devolvida é sempre parseável pelo FTS5: aspas desequilibradas
    caem no caminho natural, operadores pendentes no início/fim são removidos
    e palavras que seriam lidas como operador são descartadas.
    """
    query = query.strip()
    if not query:
        return '""'

    # Frase explícita só com aspas equilibradas: aspas soltas (digitadas por
    # engano, ex.: 'o que é "cota') são ruído e caem no caminho natural.
    has_phrase = '"' in query and query.count('"') % 2 == 0

    # Converte "-termo" para "NOT termo" (FTS5 usa NOT ou ! para negação, - é filtro de coluna)
    query = re.sub(r'\s-(\w+)', r' NOT \1', query)
    # "-termo" no início: FTS5 não aceita NOT unário ("NOT eleitoral" é erro
    # de sintaxe), então a negação inicial é descartada e só o termo fica.
    query = re.sub(r'^-\s*(\w+)', r'\1', query)

    # Re-check operators after conversion
    has_operators = any(op in query.upper() for op in [' AND ', ' OR ', ' NOT ', ' NEAR ', '*'])

    if has_phrase:
        return _sem_operador_pendente(query)

    if not has_operators:
        # Sem operadores explícitos: processa query natural
        # Remove pontuação, mantém alfanuméricos e acentos
        query = re.sub(r'[^\w\s\u00C0-\u017F]', ' ', query)
        # Normaliza espaços
        query = re.sub(r'\s+', ' ', query).strip()

        palavras = query.split()
        # Palavras que o FTS5 leria como operador (só maiúsculas têm efeito;
        # soltas, derrubam a consulta — "concurso AND")
        pesquisaveis = [w for w in palavras if w.upper() not in OPERADORES_FTS5]
        if not pesquisaveis:
            # Só operadores/ruído: nada pesquisável
            return '""'

        # Remove stopwords
        filtered = [w for w in pesquisaveis if w.lower() not in STOPWORDS_PT and len(w) > 1]

        if filtered:
            return ' '.join(filtered)
        # Se tudo era stopword, usa query original limpa (sem operadores)
        return ' '.join(pesquisaveis)

    # Caminho com operadores explícitos: remove operadores pendentes no
    # início/fim, que são erro de sintaxe ("concurso AND", "NOT termo").
    return _sem_operador_pendente(query)


def _sem_operador_pendente(query: str) -> str:
    """Remove operadores FTS5 soltos no início ou no fim da consulta.

    "concurso AND" e "NOT eleitoral" são erro de sintaxe no FTS5; sem este
    passo a busca inteira falhava por causa de uma palavra.
    """
    consulta = query.strip()
    if consulta.upper() in OPERADORES_FTS5:
        return '""'
    consulta = re.sub(r'^(?:AND|OR|NOT|NEAR)\s+', '', consulta, flags=re.IGNORECASE)
    consulta = re.sub(r'\s+(?:AND|OR|NOT|NEAR)$', '', consulta, flags=re.IGNORECASE)
    return consulta.strip() or '""'


def _consulta_segura(query: str) -> str:
    """Forma sempre parseável pelo FTS5: termos como frases unidos por OR.

    Usada como último recurso quando a consulta montada a partir do texto do
    usuário derruba o parser do FTS5 (aspas abertas, operadores no meio etc.).
    Cada termo vai entre aspas — assim até a palavra "AND" é frase, não
    operador — e stopwords/operadores são descartados para não disparar
    resultado genérico. String vazia quando não há termo utilizável.
    """
    termos = re.findall(r'[\wÀ-ÿ]+', query or '', flags=re.UNICODE)
    utilizaveis = [
        t for t in termos
        if len(t) > 1 and t.upper() not in OPERADORES_FTS5 and t.lower() not in STOPWORDS_PT
    ]
    if not utilizaveis:
        utilizaveis = [t for t in termos if len(t) > 1 and t.upper() not in OPERADORES_FTS5]
    # preserva a ordem e elimina repetição
    unicos = list(dict.fromkeys(utilizaveis))[:20]
    return " OR ".join(f'"{t}"' for t in unicos)


def _erro_de_sintaxe_fts5(erro: OperationalError) -> bool:
    """Distingue erro de sintaxe da consulta de falha de infraestrutura.

    Sintaxe ("fts5: syntax error", "unterminated string") é problema da
    consulta e deve cair no fallback; "no such table" é problema real e
    precisa propagar para o chamador reportar.
    """
    texto = str(erro).lower()
    return "fts5:" in texto or "unterminated" in texto


def search_chunks(
    db: Session,
    query: str,
    opportunity_id: Optional[int] = None,
    notice_version_id: Optional[int] = None,
    document_ids: Optional[list[int]] = None,
    page_start: Optional[int] = None,
    page_end: Optional[int] = None,
    limit: int = 10,
    offset: int = 0,
) -> list[SearchResult]:
    """
    Busca chunks usando FTS5 com filtros opcionais.
    Retorna resultados ordenados por relevância (BM25).
    """
    # Candidatos em ordem de preferência: a consulta montada do texto do
    # usuário e, se o FTS5 recusar a sintaxe, a forma segura (termos como
    # frases unidos por OR). Falha de infraestrutura (tabela FTS ausente)
    # não é erro de consulta e propaga normalmente.
    candidatos = [build_fts5_query(query)]
    seguro = _consulta_segura(query)
    if seguro and seguro not in candidatos:
        candidatos.append(seguro)

    # Constrói os filtros dinâmicos (sem o MATCH, que varia por candidato)
    # FTS5 MATCH não aceita parâmetros bindados, precisamos injetar a query no SQL
    filtros: list[str] = []
    params = {"limit": limit, "offset": offset}

    if opportunity_id is not None:
        filtros.append("d.opportunity_id = :opportunity_id")
        params["opportunity_id"] = opportunity_id

    if notice_version_id is not None:
        filtros.append("d.notice_version_id = :notice_version_id")
        params["notice_version_id"] = notice_version_id

    # ADR-006 item 5: document_ids é um filtro de escopo explícito.
    # None = busca global; [] (lista vazia) = seleção vazia → nenhum resultado,
    # nunca fallback ao acervo global.
    # `text()` do SQLAlchemy não expande tuplas em `IN`, então os IDs entram
    # como parâmetros nomeados individuais.
    if document_ids is not None:
        if not document_ids:
            return []
        placeholders = ", ".join(f":doc_id_{i}" for i in range(len(document_ids)))
        filtros.append(f"dc.document_id IN ({placeholders})")
        for i, doc_id in enumerate(document_ids):
            params[f"doc_id_{i}"] = int(doc_id)

    if page_start is not None:
        filtros.append("dc.page_end >= :page_start")
        params["page_start"] = page_start

    if page_end is not None:
        filtros.append("dc.page_start <= :page_end")
        params["page_end"] = page_end

    resto = " AND ".join(filtros)

    results = None
    for indice, fts_query in enumerate(candidatos):
        match = f"document_chunk_fts MATCH '{fts_query.replace("'", "''")}'"
        where_clause = match + (f" AND {resto}" if resto else "")
        sql = f"""
            SELECT
                dc.id as chunk_id,
                dc.document_id,
                d.filename as document_filename,
                dc.chunk_index,
                dc.page_start,
                dc.page_end,
                dc.text_clean,
                snippet(document_chunk_fts, 5, '<mark>', '</mark>', '...', 32) as snippet,
                bm25(document_chunk_fts) as rank
            FROM document_chunk_fts
            JOIN document_chunk dc ON dc.id = document_chunk_fts.chunk_id
            JOIN document d ON d.id = dc.document_id
            WHERE {where_clause}
            ORDER BY rank ASC
            LIMIT :limit OFFSET :offset
        """
        try:
            results = db.execute(text(sql), params).fetchall()
            break
        except OperationalError as erro:
            if not _erro_de_sintaxe_fts5(erro):
                raise  # infraestrutura (ex.: tabela FTS ausente): reportar
            if indice == len(candidatos) - 1:
                # nem a forma segura passou: sem resultados, nunca exceção
                return []

    return [
        SearchResult(
            chunk_id=r.chunk_id,
            document_id=r.document_id,
            document_filename=r.document_filename,
            chunk_index=r.chunk_index,
            page_start=r.page_start,
            page_end=r.page_end,
            snippet=r.snippet,
            rank=r.rank,
            text_clean=r.text_clean,
        )
        for r in results
    ]


def search_chunks_simple(
    db: Session,
    query: str,
    limit: int = 10,
) -> list[SearchResult]:
    """Busca simples sem filtros, para uso rápido."""
    return search_chunks(db, query, limit=limit)


def consulta_relaxada(query: str, max_termos: int = 10) -> str:
    """Consulta alternativa em OR para quando o AND implícito não achou nada.

    `build_fts5_query` remove stopwords e pontuação e devolve os termos com
    AND implícito — preciso para busca dirigida, mas frágil para pergunta
    natural ("O que diz o conteúdo programático...?" exige que **todas** as
    palavras estejam no mesmo chunk, e um verbo comum como "diz" zera o
    resultado). Devolve os mesmos termos unidos por `OR`; string vazia quando
    não há o que relaxar (frase entre aspas, operador explícito ou um único
    termo), casos em que o AND original é a escolha correta.
    """
    natural = (query or "").strip()
    if not natural:
        return ""
    # Frase real (aspas equilibradas) preserva a semântica: não se relaxa.
    # Aspas desequilibradas são ruído — `build_fts5_query` já as trata como
    # termos naturais, então dá para relaxar normalmente.
    if '"' in natural and natural.count('"') % 2 == 0:
        return ""

    termos = build_fts5_query(natural).split()
    if len(termos) < 2:
        return ""
    return " OR ".join(termos[:max_termos])


def get_chunk_context(
    db: Session,
    chunk_id: int,
    before: int = 1,
    after: int = 1,
) -> list[DocumentChunk]:
    """
    Recupera chunks adjacentes para contexto (chunks antes e depois do mesmo documento).
    """
    chunk = db.query(DocumentChunk).filter(DocumentChunk.id == chunk_id).first()
    if not chunk:
        return []

    chunks = db.query(DocumentChunk).filter(
        DocumentChunk.document_id == chunk.document_id,
        DocumentChunk.chunk_index.between(chunk.chunk_index - before, chunk.chunk_index + after),
    ).order_by(DocumentChunk.chunk_index).all()

    return chunks


def get_document_chunks(
    db: Session,
    document_id: int,
) -> list[DocumentChunk]:
    """Recupera todos os chunks de um documento em ordem."""
    return db.query(DocumentChunk).filter(
        DocumentChunk.document_id == document_id
    ).order_by(DocumentChunk.chunk_index).all()


def get_chunks_by_page(
    db: Session,
    document_id: int,
    page: int,
) -> list[DocumentChunk]:
    """Recupera chunks que intersectam uma página específica."""
    return db.query(DocumentChunk).filter(
        DocumentChunk.document_id == document_id,
        DocumentChunk.page_start <= page,
        DocumentChunk.page_end >= page,
    ).order_by(DocumentChunk.chunk_index).all()


def count_search_results(
    db: Session,
    query: str,
    opportunity_id: Optional[int] = None,
    notice_version_id: Optional[int] = None,
) -> int:
    """Conta total de resultados para paginação.

    Mesma rede de segurança de `search_chunks`: se o FTS5 recusar a
    sintaxe da consulta montada, conta com a forma segura; falha de
    infraestrutura propaga.
    """
    candidatos = [build_fts5_query(query)]
    seguro = _consulta_segura(query)
    if seguro and seguro not in candidatos:
        candidatos.append(seguro)

    filtros: list[str] = []
    params = {}

    if opportunity_id is not None:
        filtros.append("d.opportunity_id = :opportunity_id")
        params["opportunity_id"] = opportunity_id

    if notice_version_id is not None:
        filtros.append("d.notice_version_id = :notice_version_id")
        params["notice_version_id"] = notice_version_id

    resto = " AND ".join(filtros)

    for indice, fts_query in enumerate(candidatos):
        match = f"document_chunk_fts MATCH '{fts_query.replace("'", "''")}'"
        where_clause = match + (f" AND {resto}" if resto else "")
        sql = f"""
            SELECT COUNT(*)
            FROM document_chunk_fts
            JOIN document_chunk dc ON dc.id = document_chunk_fts.chunk_id
            JOIN document d ON d.id = dc.document_id
            WHERE {where_clause}
        """
        try:
            return db.execute(text(sql), params).scalar() or 0
        except OperationalError as erro:
            if not _erro_de_sintaxe_fts5(erro):
                raise
            if indice == len(candidatos) - 1:
                return 0

    return 0