"""
Importação de exportações do Telegram Desktop para o Knowledge Engine (ADR-008).

Fluxo seguro (sem MTProto, sem login automático, sem risco de ban):
1. O usuário exporta os dados no Telegram Desktop
   (Configurações → Avançado → Exportar dados do Telegram → JSON, com mídia).
2. `athenai conhecimento importar-telegram <pasta>` lê o `result.json`:
   - Canais e supergrupos públicos viram um Document TXT cada (corpus das
     mensagens), atualizado por re-importação (upsert pelo caminho estável).
   - Arquivos de mídia (PDF/TXT/MD) incluídos na exportação entram pelo
     pipeline normal (`ingest_file`, dedup por hash SHA-256).
   - Links `t.me/...` são apenas **coletados e listados** — nunca seguidos
     automaticamente (decisão do usuário: zero risco de ban).

A re-importação é incremental na prática: o corpus do chat é reescrito a
partir do export completo e o documento correspondente é reprocessado
(chunks antigos removidos antes de reindexar). Rodar de novo não duplica
nem deixa lixo: mesmo caminho, mesmo documento.
"""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from sqlalchemy.orm import Session

from athenai.core.config import Settings
from athenai.knowledge.ingestion import (
    calculate_file_hash,
    ingest_file,
    process_document,
    remove_document_fts5,
)
from athenai.knowledge.models import Document, DocumentChunk, DocumentStatus, DocumentType

# Tipos de chat da exportação do Telegram Desktop.
# Públicos por padrão (canais + supergrupos públicos); privados só com flag.
# "channel" aparece em exports antigos (ex.: Kotatogram); o Telegram Desktop
# oficial rotula canais públicos como "public_channel" e canais privados como
# "private_channel" (Lote 2 — consolidar o re-export oficial).
TIPOS_PUBLICOS = ("channel", "public_supergroup", "public_channel")
TIPOS_PRIVADOS = ("private_supergroup", "private_group", "private_channel")

# Extensões de mídia indexáveis dentro da pasta da exportação.
EXTENSOES_ARQUIVO = (".pdf", ".txt", ".md", ".markdown")

# Regex de links do Telegram em texto de mensagem:
# t.me/..., telegram.me/..., com ou sem https://, incluindo
# t.me/+convite, t.me/joinchat/convite e t.me/c/<chat>/<msg>.
# O lookbehind evita casar "t.me" no caminho de outro domínio
# (ex.: https://example.com/t.me/falso) ou colado a palavras (@, letras, pontos).
REGEX_LINK_TELEGRAM = re.compile(
    r"(?<![\w./@])(?:https?://)?(?:t|telegram)\.me/[^\s\"'<>]+",
    re.IGNORECASE,
)

# Pontuação que pode colar no fim de um link dentro de uma frase.
_PONTUACAO_FIM = ".,;:!?)\u201d\u2019\"'"


def extrair_texto_mensagem(mensagem: dict) -> str:
    """
    Extrai o texto de uma mensagem do export do Telegram Desktop.

    O campo `text` pode ser string simples ou lista mista de strings e
    objetos (ex.: {"type": "link", "text": "https://..."}). Monta o texto
    concatenando as partes na ordem original.
    """
    texto = mensagem.get("text", "")
    if isinstance(texto, str):
        return texto
    if not isinstance(texto, list):
        return ""
    partes: list[str] = []
    for parte in texto:
        if isinstance(parte, str):
            partes.append(parte)
        elif isinstance(parte, dict):
            partes.append(str(parte.get("text", "")))
    return "".join(partes)


def extrair_links_telegram(texto: str) -> list[str]:
    """Extrai links t.me/telegram.me únicos de um texto (sem segui-los)."""
    encontrados: set[str] = set()
    for m in REGEX_LINK_TELEGRAM.finditer(texto or ""):
        link = m.group(0).rstrip(_PONTUACAO_FIM).rstrip("/")
        if len(link) > len("t.me/"):
            encontrados.add(link)
    return sorted(encontrados)


def filtrar_por_termos(texto: str, termos: Optional[list[str]]) -> bool:
    """
    True se a mensagem deve ser indexada. Sem termos → sempre True.
    Com termos → exige ao menos um deles no texto (case-insensitive).
    """
    if not termos:
        return True
    minusculo = (texto or "").lower()
    return any(t.lower() in minusculo for t in termos)


def montar_corpus_chat(
    chat: dict, termos: Optional[list[str]] = None
) -> tuple[str, int, list[str]]:
    """
    Constrói o corpus textual de um chat (canal/grupo) para indexação.

    Retorna (corpus, mensagens_indexadas, links_unicos).
    Mensagens de serviço (entrada/saída, pin, criação de grupo etc.) e
    mensagens sem texto são puladas. O filtro de termos vale só para a
    indexação; os links são coletados de toda mensagem com texto.
    """
    linhas: list[str] = []
    indexadas = 0
    links: set[str] = set()

    for msg in chat.get("messages", []):
        if msg.get("type") != "message":
            continue  # service: entrada, saída, pin, criação de grupo...
        texto = extrair_texto_mensagem(msg).strip()
        # Prévia de link (link preview) também carrega a URL
        previa = str(msg.get("link") or "").strip()
        if previa:
            texto = f"{texto}\n{previa}".strip()
        if not texto:
            continue
        links.update(extrair_links_telegram(texto))
        if not filtrar_por_termos(texto, termos):
            continue

        autor = str(msg.get("actor") or msg.get("from") or "canal")
        data = str(msg.get("date") or "")
        linhas.append(f"[{data}] {autor}:\n{texto}")
        indexadas += 1

    corpus = f"# Canal: {chat.get('name', 'sem nome')}\n\n" + "\n\n".join(linhas)
    return corpus, indexadas, sorted(links)


def _pasta_corpora(db_settings: Settings) -> Path:
    """Pasta estável para os corpora dos chats (ao lado do banco)."""
    db_path = Path(db_settings.db_path)
    # Banco em memória (testes): usa pasta temporária sob /tmp
    if str(db_path) == ":memory:":
        pasta = Path("/tmp/opencode/athenai-telegram")
    else:
        pasta = db_path.parent / "telegram"
    pasta.mkdir(parents=True, exist_ok=True)
    return pasta


def _upsert_documento_texto(
    db: Session,
    caminho_txt: Path,
    opportunity_id: Optional[int],
    notice_version_id: Optional[int],
    chunk_size: int,
    chunk_overlap: int,
) -> tuple[Document, int]:
    """
    Cria ou atualiza o Document do corpus de um chat e reprocessa.

    Upsert pelo caminho estável (…/telegram/<chat_id>_<nome>.txt): na
    re-importação, chunks antigos e índice FTS5 são removidos antes de
    reprocessar (process_document não limpa chunks existentes).
    """
    caminho_str = str(caminho_txt.resolve())
    doc = db.query(Document).filter(Document.original_path == caminho_str).first()

    if doc is None:
        doc = Document(
            opportunity_id=opportunity_id,
            notice_version_id=notice_version_id,
            filename=caminho_txt.name,
            original_path=caminho_str,
            file_hash=calculate_file_hash(caminho_str),
            file_size=caminho_txt.stat().st_size,
            mime_type="text/plain",
            doc_type=DocumentType.TXT,
            status=DocumentStatus.PENDING,
        )
        db.add(doc)
        db.flush()
    else:
        # Re-importação: limpa chunks + FTS5 antes de reprocessar
        remove_document_fts5(db, doc.id)
        db.query(DocumentChunk).filter(DocumentChunk.document_id == doc.id).delete()
        doc.file_hash = calculate_file_hash(caminho_str)
        doc.file_size = caminho_txt.stat().st_size
        doc.total_chunks = 0
        doc.total_chars = 0
        doc.status = DocumentStatus.PENDING
        doc.error_message = None
        db.flush()

    criados = process_document(
        db, doc, chunk_size=chunk_size, chunk_overlap=chunk_overlap
    )
    return doc, criados


def importar_telegram_json(
    db: Session,
    caminho_export: str | Path,
    db_settings: Settings,
    opportunity_id: Optional[int] = None,
    notice_version_id: Optional[int] = None,
    incluir_privados: bool = False,
    termos: Optional[list[str]] = None,
    importar_arquivos: bool = True,
    chunk_size: int = 1000,
    chunk_overlap: int = 200,
) -> "RelatorioImportacao":
    """
    Importa uma exportação do Telegram Desktop para o Knowledge Engine.

    `caminho_export` aponta para a pasta da exportação (contendo
    `result.json`) ou para o próprio `result.json`.
    Retorna um RelatorioImportacao; erros por chat/arquivo viram avisos,
    não abortam a importação.
    """
    caminho = Path(caminho_export)
    if caminho.is_dir():
        caminho = caminho / "result.json"
    if not caminho.is_file():
        raise FileNotFoundError(f"result.json não encontrado em: {caminho}")

    try:
        dados = json.loads(caminho.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        raise ValueError(f"result.json inválido: {e}") from e

    chats = (dados.get("chats") or {}).get("list") or []
    tipos_aceitos = TIPOS_PUBLICOS + (TIPOS_PRIVADOS if incluir_privados else ())
    pasta_telegram = _pasta_corpora(db_settings)

    relatorio = RelatorioImportacao()
    vistos: set[str] = set()

    for indice, chat in enumerate(chats):
        tipo = str(chat.get("type") or "")
        if tipo not in tipos_aceitos:
            continue
        chave_chat = str(chat.get("id") if chat.get("id") is not None else f"idx{indice}")
        if chave_chat in vistos:
            continue
        vistos.add(chave_chat)

        corpus, mensagens, links = montar_corpus_chat(chat, termos)
        relatorio.links_telegram.extend(links)
        if mensagens == 0:
            continue

        nome = re.sub(r"[^\w\-]+", "_", str(chat.get("name") or f"chat_{chave_chat}"))
        caminho_txt = pasta_telegram / f"{chave_chat}_{nome}.txt"
        caminho_txt.write_text(corpus, encoding="utf-8")

        try:
            _doc, criados = _upsert_documento_texto(
                db,
                caminho_txt,
                opportunity_id,
                notice_version_id,
                chunk_size,
                chunk_overlap,
            )
            db.commit()  # commit por chat: rollback em erro não desfaz os anteriores
        except Exception as erro:
            db.rollback()
            relatorio.avisos.append(f"chat '{chat.get('name')}': {erro}")
            continue

        relatorio.chats_importados.append(str(chat.get("name") or chave_chat))
        relatorio.mensagens_indexadas += mensagens
        relatorio.chunks_totais += criados

    # Arquivos de mídia (PDF/TXT/MD) incluídos na exportação.
    # Dedup por hash: só conta como novo quando o hash não estava no banco.
    if importar_arquivos:
        for arquivo in sorted(caminho.parent.rglob("*")):
            if not arquivo.is_file():
                continue
            if arquivo.suffix.lower() not in EXTENSOES_ARQUIVO:
                continue
            if arquivo.name == "result.json":
                continue
            try:
                file_hash = calculate_file_hash(str(arquivo))
                novo = (
                    db.query(Document.id)
                    .filter(Document.file_hash == file_hash)
                    .first()
                    is None
                )
                doc = ingest_file(
                    db,
                    str(arquivo),
                    opportunity_id=opportunity_id,
                    notice_version_id=notice_version_id,
                    chunk_size=chunk_size,
                    chunk_overlap=chunk_overlap,
                )
                if novo and doc.status == DocumentStatus.READY:
                    relatorio.documentos_arquivo += 1
                    relatorio.chunks_totais += doc.total_chunks or 0
            except Exception as erro:
                db.rollback()
                relatorio.avisos.append(f"arquivo '{arquivo.name}': {erro}")

    relatorio.links_telegram = sorted(set(relatorio.links_telegram))
    return relatorio


@dataclass
class RelatorioImportacao:
    """Resultado de uma importação de exportação do Telegram."""

    chats_importados: list[str] = field(default_factory=list)
    mensagens_indexadas: int = 0
    documentos_arquivo: int = 0          # PDFs/TXT/MD novos da pasta de mídia
    chunks_totais: int = 0
    links_telegram: list[str] = field(default_factory=list)  # únicos, sem seguir
    avisos: list[str] = field(default_factory=list)


def imprimir_relatorio(relatorio: RelatorioImportacao) -> None:
    """Imprime o relatório da importação no terminal."""
    print("\n=== Importação do Telegram concluída ===")
    print(f"Chats importados:        {len(relatorio.chats_importados)}")
    print(f"Mensagens indexadas:     {relatorio.mensagens_indexadas}")
    print(f"Documentos de mídia:     {relatorio.documentos_arquivo}")
    print(f"Chunks totais no FTS5:   {relatorio.chunks_totais}")
    if relatorio.chats_importados:
        print("\nChats:")
        for nome in relatorio.chats_importados:
            print(f"  - {nome}")
    if relatorio.links_telegram:
        print(
            f"\nLinks do Telegram coletados ({len(relatorio.links_telegram)}) — não seguidos:"
        )
        for link in relatorio.links_telegram[:20]:
            print(f"  - {link}")
        if len(relatorio.links_telegram) > 20:
            print(f"  ... e mais {len(relatorio.links_telegram) - 20}")
    if relatorio.avisos:
        print("\nAvisos:")
        for aviso in relatorio.avisos:
            print(f"  ! {aviso}")
    print()
