"""Importação de edital em PDF (GEMINI 9.2; 6.1: "PyMuPDF primeiro").

Regras desta camada:
- hash SHA-256 do arquivo garante idempotência: reimportar o mesmo arquivo
  não cria linha nova;
- retificação (arquivo diferente, mesma `chave`) cria nova versão e preserva
  a anterior (9.2);
- média de caracteres por página abaixo do limiar marca `escaneado=True`
  (sinalização de baixa confiança, 9.2) — OCR em lote só entra quando um
  edital escaneado real exigir (6.1: "Docling e OCR apenas quando ...");
- o PDF é dado não confiável (12.1): aqui só extraímos texto por página,
  nada é interpretado como instrução.

Funções não commitam — quem chama decide a transação (como no resto).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

import pymupdf
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from athenai.core.audit import registrar_auditoria
from athenai.contests.models import NoticeVersion

# média mínima de caracteres por página para considerar o PDF com texto
# (abaixo disso é escaneado/imagem — limiar determinístico, testado)
LIMIAR_ESCANEADO_CHARS = 100


class ErroEdital(Exception):
    """Arquivo inválido ou não importável."""


@dataclass(frozen=True)
class PaginaEdital:
    """Uma página processada (texto literal, sem interpretação)."""

    numero: int
    texto: str


@dataclass(frozen=True)
class ResultadoImportacao:
    """Resultado da importação; `ja_conhecido` indica idempotência por hash."""

    versao: NoticeVersion
    ja_conhecido: bool


def hash_do_arquivo(caminho: Path) -> str:
    """SHA-256 do arquivo, lido em blocos (sem carregar o arquivo inteiro)."""
    resumo = hashlib.sha256()
    with open(caminho, "rb") as arquivo:
        for bloco in iter(lambda: arquivo.read(1 << 20), b""):
            resumo.update(bloco)
    return resumo.hexdigest()


def ler_paginas(caminho: Path) -> list[PaginaEdital]:
    """Extrai o texto de cada página com PyMuPDF, página a página (6.1/6.3)."""
    try:
        documento = pymupdf.open(caminho)
    except Exception as erro:  # pymupdf levanta várias exceções por arquivo corrompido
        raise ErroEdital(f"não foi possível abrir como PDF: {erro}") from erro
    try:
        if documento.page_count == 0:
            raise ErroEdital("PDF sem páginas")
        paginas = []
        for indice in range(documento.page_count):
            texto = documento.load_page(indice).get_text("text") or ""
            paginas.append(PaginaEdital(numero=indice + 1, texto=texto))
        return paginas
    finally:
        documento.close()


def eh_escaneado(paginas: list[PaginaEdital]) -> bool:
    """True quando a média de caracteres por página está abaixo do limiar."""
    if not paginas:
        return True
    media = sum(len(p.texto.strip()) for p in paginas) / len(paginas)
    return media < LIMIAR_ESCANEADO_CHARS


def importar_edital(
    db: Session, caminho: Path | str, *, chave: str
) -> ResultadoImportacao:
    """Importa o PDF como nova versão do edital identificado por `chave`.

    - mesmo hash → devolve a linha existente (idempotente, sem duplicar);
    - hash novo com a mesma chave → nova versão; a anterior permanece;
    - auditoria registra cada importação (12.2).
    """
    caminho = Path(caminho)
    if not caminho.is_file():
        raise ErroEdital(f"arquivo não encontrado: {caminho}")
    if not chave.strip():
        raise ErroEdital("chave do edital é obrigatória (ex.: ibge-03-2026)")

    hash_arquivo = hash_do_arquivo(caminho)
    existente = db.scalars(
        select(NoticeVersion).where(NoticeVersion.hash_sha256 == hash_arquivo)
    ).first()
    if existente is not None:
        return ResultadoImportacao(versao=existente, ja_conhecido=True)

    paginas = ler_paginas(caminho)
    escaneado = eh_escaneado(paginas)

    ultima = db.scalar(
        select(func.max(NoticeVersion.versao)).where(NoticeVersion.chave == chave)
    )
    versao = NoticeVersion(
        chave=chave.strip(),
        arquivo=caminho.name,
        hash_sha256=hash_arquivo,
        versao=(ultima or 0) + 1,
        escaneado=escaneado,
        texto_por_pagina=[{"pagina": p.numero, "texto": p.texto} for p in paginas],
        extracao_estado="pendente",
    )
    db.add(versao)
    db.flush()
    registrar_auditoria(
        db, ator="usuario", acao="edital_importado",
        entrada={
            "chave": versao.chave,
            "versao": versao.versao,
            "arquivo": versao.arquivo,
            "hash_sha256": hash_arquivo,
            "paginas": len(paginas),
            "escaneado": escaneado,
        },
        reversivel=True,
    )
    return ResultadoImportacao(versao=versao, ja_conhecido=False)


def listar_editais(db: Session) -> list[NoticeVersion]:
    """Todas as versões, da mais recente para a mais antiga (chave, versão)."""
    return list(
        db.scalars(
            select(NoticeVersion).order_by(
                NoticeVersion.chave, NoticeVersion.versao.desc()
            )
        ).all()
    )


def buscar_edital(db: Session, chave: str, *, versao: int | None = None) -> NoticeVersion | None:
    """Versão mais recente da chave (ou a versão exata, se informada)."""
    consulta = select(NoticeVersion).where(NoticeVersion.chave == chave)
    if versao is not None:
        consulta = consulta.where(NoticeVersion.versao == versao)
    else:
        consulta = consulta.order_by(NoticeVersion.versao.desc())
    return db.scalars(consulta).first()
