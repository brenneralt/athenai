"""Armazenamento seguro de PDFs enviados pela GUI (ADR-006).

Regras:
- o nome original NUNCA é usado como caminho (path traversal): o arquivo
  gravado recebe o nome interno `{sha256}.pdf` no diretório do próprio
  projeto (`storage/editais/`, derivado de `Settings.db_path`, fora do Git);
- validação antes de persistir: extensão `.pdf`, MIME declarado compatível
  e assinatura `%PDF-` nos primeiros 1024 bytes;
- limite configurável `ATHENAI_UPLOAD_MAX_MB` (padrão 50 MB);
- gravação em temporário no mesmo diretório e `os.replace` atômico — o
  arquivo só aparece completo; temporários são removidos em qualquer falha;
- o nome original é preservado apenas como metadado de exibição.

Nada aqui interpreta o conteúdo do PDF: é dado não confiável (GEMINI 12.1).
"""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from athenai.core.config import Settings

# Nome interno: somente hexaúsculo — nunca contém separador de diretório.
NOME_INTERNO_RE = re.compile(r"^[0-9a-f]{64}\.pdf$")
PREFIXO_PDF = b"%PDF-"
TAMANHO_BLOCO = 1 << 20          # 1 MiB por bloco (streaming: 8 GB de RAM)
JANELA_ASSINATURA = 1024         # onde a assinatura %PDF- é procurada
LIMITE_PADRAO_MB = 50
LIMITE_NOME_EXIBICAO = 255
MIMES_ACEITOS = ("application/pdf", "application/x-pdf", "application/octet-stream")


class ErroUpload(Exception):
    """Arquivo rejeitado na validação ou na gravação."""


@dataclass(frozen=True)
class ArquivoSalvo:
    """Resultado de um upload validado e gravado."""

    caminho: Path            # storage/editais/<sha256>.pdf
    hash_sha256: str
    nome_original: str       # metadado de exibição (não é caminho)
    tamanho: int


def diretorio_editais() -> Path:
    """Diretório persistente de editais, ao lado do banco (`storage/editais`)."""
    return Settings.from_env().db_path.parent / "editais"


def limite_upload_bytes() -> int:
    """Limite em bytes, configurável por `ATHENAI_UPLOAD_MAX_MB` (padrão 50)."""
    bruto = os.environ.get("ATHENAI_UPLOAD_MAX_MB", "").strip()
    try:
        mb = int(bruto) if bruto else LIMITE_PADRAO_MB
    except ValueError:
        mb = LIMITE_PADRAO_MB
    return max(1, mb) * 1024 * 1024


def nome_de_exibicao(nome: str) -> str:
    """Normaliza o nome enviado pelo usuário para exibição (nunca para caminho).

    Remove qualquer componente de diretório (`../x`, `/etc/passwd` → `x`),
    caracteres de controle e excesso de tamanho.
    """
    candidato = Path((nome or "").replace("\\", "/")).name.strip()
    candidato = "".join(c for c in candidato if ord(c) >= 32 and c not in "\r\n\t")
    candidato = re.sub(r"\s+", " ", candidato).strip(" .")
    if not candidato:
        raise ErroUpload("nome do arquivo vazio")
    return candidato[:LIMITE_NOME_EXIBICAO]


def _validar_extensao_e_mime(nome_original: str, content_type: str | None) -> None:
    if not nome_original.lower().endswith(".pdf"):
        raise ErroUpload(
            f"extensão não suportada: {nome_original!r} — envie um PDF (.pdf)"
        )
    mime = (content_type or "").split(";")[0].strip().lower()
    # O navegador pode omitir o MIME ou mandar `application/octet-stream`;
    # a assinatura do arquivo é a prova real, então só rejeitamos quando o
    # cliente declara explicitamente um tipo incompatível.
    if mime and mime not in MIMES_ACEITOS:
        raise ErroUpload(f"tipo de arquivo não suportado: {mime}")


def _assinatura_pdf(janela: bytes) -> bool:
    return PREFIXO_PDF in janela[:JANELA_ASSINATURA]


def salvar_pdf(
    origem: Path | str | IO[bytes],
    nome_original: str,
    *,
    content_type: str | None = None,
    limite_bytes: int | None = None,
    diretorio: Path | None = None,
) -> ArquivoSalvo:
    """Valida e grava o PDF de forma atômica; devolve hash e nome de exibição.

    `origem` pode ser um caminho ou um objeto de bytes (ex.: `UploadFile`
    da GUI). `content_type` é o MIME declarado pelo cliente — verificação
    auxiliar, nunca única.
    """
    nome = nome_de_exibicao(nome_original)
    _validar_extensao_e_mime(nome, content_type)
    alvo_dir = diretorio or diretorio_editais()
    limite = limite_bytes if limite_bytes is not None else limite_upload_bytes()

    if isinstance(origem, (str, Path)):
        caminho_origem = Path(origem)
        if not caminho_origem.is_file():
            raise ErroUpload(f"arquivo não encontrado: {caminho_origem}")
        leitor: IO[bytes] = open(caminho_origem, "rb")
        fechar = True
    else:
        leitor = origem
        fechar = False

    alvo_dir.mkdir(parents=True, exist_ok=True)
    descritor, caminho_tmp = tempfile.mkstemp(
        prefix=".parcial-", suffix=".pdf", dir=str(alvo_dir)
    )
    resumo = hashlib.sha256()
    total = 0
    janela = b""
    assinatura_ok = False

    try:
        with os.fdopen(descritor, "wb") as saida:
            while True:
                bloco = leitor.read(TAMANHO_BLOCO)
                if not bloco:
                    break
                total += len(bloco)
                if total > limite:
                    raise ErroUpload(
                        f"arquivo acima do limite de {limite // (1024 * 1024)} MB"
                    )
                if not assinatura_ok:
                    janela += bloco
                    if len(janela) >= JANELA_ASSINATURA:
                        if not _assinatura_pdf(janela):
                            raise ErroUpload(
                                "o conteúdo não é um PDF válido "
                                "(assinatura %PDF- ausente)"
                            )
                        assinatura_ok = True
                        janela = b""
                resumo.update(bloco)
                saida.write(bloco)

            if total == 0:
                raise ErroUpload("arquivo vazio")
            if not assinatura_ok and not _assinatura_pdf(janela):
                raise ErroUpload(
                    "o conteúdo não é um PDF válido (assinatura %PDF- ausente)"
                )
    except BaseException:
        # Qualquer falha remove o temporário — nunca fica arquivo parcial.
        try:
            os.unlink(caminho_tmp)
        except OSError:
            pass
        raise
    finally:
        if fechar:
            leitor.close()

    hash_sha256 = resumo.hexdigest()
    destino = alvo_dir / f"{hash_sha256}.pdf"
    os.replace(caminho_tmp, destino)   # atômico no mesmo filesystem
    return ArquivoSalvo(
        caminho=destino,
        hash_sha256=hash_sha256,
        nome_original=nome,
        tamanho=total,
    )


def remover_pdf(hash_sha256: str) -> bool:
    """Remove o PDF interno pelo hash. Devolve True se algo foi removido."""
    if not NOME_INTERNO_RE.match(f"{hash_sha256}.pdf"):
        raise ErroUpload("hash inválido")
    alvo = diretorio_editais() / f"{hash_sha256}.pdf"
    if not alvo.is_file():
        return False
    alvo.unlink()
    return True
