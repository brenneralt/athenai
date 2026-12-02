"""Testes do upload seguro de PDF (ADR-006, seção 2.1).

Determinístico e sem rede: os "PDFs" são bytes montados na hora. Nenhum
teste toca `storage/` real — o diretório é sempre `tmp_path`.
"""

from __future__ import annotations

import io
from pathlib import Path

import pytest

from athenai.editais.storage import (
    ArquivoSalvo,
    ErroUpload,
    diretorio_editais,
    limite_upload_bytes,
    nome_de_exibicao,
    remover_pdf,
    salvar_pdf,
)

PDF_MINIMO = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"


def _escrever_pdf(caminho: Path, conteudo: bytes = PDF_MINIMO) -> Path:
    caminho.write_bytes(conteudo)
    return caminho


class LeitorQuebrado(io.RawIOBase):
    """Simula falha de gravação/leitura no meio do streaming."""

    def __init__(self, blocos: list[bytes]) -> None:
        self._blocos = list(blocos)

    def readable(self) -> bool:
        return True

    def read(self, tamanho: int = -1) -> bytes:  # type: ignore[override]
        if not self._blocos:
            return b""
        if self._blocos[0] == b"QUEBRA":
            raise OSError("disco cheio (simulado)")
        bloco = self._blocos.pop(0)
        return bloco[:tamanho] if tamanho and tamanho > 0 else bloco


# ===== caminho e nome =====


def test_diretorio_deriva_do_banco_e_fica_fora_do_git(tmp_path, monkeypatch):
    monkeypatch.setenv("ATHENAI_DB_PATH", str(tmp_path / "storage" / "athenai.db"))
    assert diretorio_editais() == tmp_path / "storage" / "editais"


def test_limite_padrao_e_50mb_e_configuravel(monkeypatch):
    monkeypatch.delenv("ATHENAI_UPLOAD_MAX_MB", raising=False)
    assert limite_upload_bytes() == 50 * 1024 * 1024
    monkeypatch.setenv("ATHENAI_UPLOAD_MAX_MB", "7")
    assert limite_upload_bytes() == 7 * 1024 * 1024
    monkeypatch.setenv("ATHENAI_UPLOAD_MAX_MB", "nao-numero")
    assert limite_upload_bytes() == 50 * 1024 * 1024


def test_nome_de_exibicao_remove_path_traversal():
    assert nome_de_exibicao("../../../etc/passwd.pdf") == "passwd.pdf"
    assert nome_de_exibicao("..\\..\\windows\\system32\\edital.pdf") == "edital.pdf"
    assert nome_de_exibicao("/tmp/editais/edital 03 2026.pdf") == "edital 03 2026.pdf"
    # barra no nome vira separador: só o último componente é exibido
    assert nome_de_exibicao("edital 03/2026.pdf") == "2026.pdf"
    assert nome_de_exibicao("  edital  03  2026.pdf ") == "edital 03 2026.pdf"


def test_nome_de_exibicao_rejeita_vazio():
    with pytest.raises(ErroUpload):
        nome_de_exibicao("   ")
    with pytest.raises(ErroUpload):
        nome_de_exibicao(".../")


# ===== validação =====


def test_pdf_valido_e_gravado_com_nome_interno_por_hash(tmp_path):
    origem = _escrever_pdf(tmp_path / "edital.pdf")
    salvo = salvar_pdf(origem, "Edital IBGE 2026.pdf", diretorio=tmp_path / "saida")

    assert isinstance(salvo, ArquivoSalvo)
    assert salvo.caminho.parent == tmp_path / "saida"
    assert salvo.caminho.name == f"{salvo.hash_sha256}.pdf"
    assert salvo.nome_original == "Edital IBGE 2026.pdf"
    assert salvo.caminho.read_bytes() == PDF_MINIMO
    # nenhum arquivo parcial sobra
    assert list((tmp_path / "saida").glob(".parcial-*")) == []


def test_extensao_nao_pdf_e_rejeitada(tmp_path):
    origem = _escrever_pdf(tmp_path / "edital.pdf")
    with pytest.raises(ErroUpload, match="extensão"):
        salvar_pdf(origem, "edital.txt", diretorio=tmp_path / "saida")


def test_mime_incompativel_explicito_e_rejeitado(tmp_path):
    origem = _escrever_pdf(tmp_path / "edital.pdf")
    with pytest.raises(ErroUpload, match="tipo de arquivo"):
        salvar_pdf(origem, "edital.pdf", content_type="text/html", diretorio=tmp_path / "s")


def test_conteudo_sem_assinatura_pdf_e_rejeitado(tmp_path):
    origem = tmp_path / "falso.pdf"
    origem.write_bytes(b"<html><body>nao sou pdf</body></html>")
    with pytest.raises(ErroUpload, match="%PDF-"):
        salvar_pdf(origem, "falso.pdf", diretorio=tmp_path / "saida")


def test_arquivo_vazio_e_rejeitado(tmp_path):
    origem = tmp_path / "vazio.pdf"
    origem.write_bytes(b"")
    with pytest.raises(ErroUpload, match="vazio"):
        salvar_pdf(origem, "vazio.pdf", diretorio=tmp_path / "saida")


def test_acima_do_limite_e_rejeitado_sem_deixar_arquivo(tmp_path):
    conteudo = b"%PDF-1.4\n" + b"x" * 4096
    origem = _escrever_pdf(tmp_path / "grande.pdf", conteudo)
    alvo = tmp_path / "saida"

    with pytest.raises(ErroUpload, match="limite"):
        salvar_pdf(origem, "grande.pdf", limite_bytes=1024, diretorio=alvo)

    assert list(alvo.iterdir()) == []


def test_path_traversal_no_nome_nao_escapa_do_diretorio(tmp_path):
    origem = _escrever_pdf(tmp_path / "edital.pdf")
    salvo = salvar_pdf(origem, "../../../../etc/cron.d/edital.pdf", diretorio=tmp_path / "s")
    assert salvo.caminho.parent == tmp_path / "s"
    assert salvo.nome_original == "edital.pdf"
    assert salvo.caminho.name.endswith(".pdf")
    assert "/" not in salvo.caminho.name


# ===== idempotência =====


def test_reenvio_do_mesmo_pdf_e_idempotente(tmp_path):
    origem = _escrever_pdf(tmp_path / "edital.pdf")
    alvo = tmp_path / "saida"
    primeiro = salvar_pdf(origem, "edital.pdf", diretorio=alvo)
    segundo = salvar_pdf(origem, "outra copia.pdf", diretorio=alvo)

    assert primeiro.hash_sha256 == segundo.hash_sha256
    assert primeiro.caminho == segundo.caminho
    assert len(list(alvo.glob("*.pdf"))) == 1
    # o nome de exibição é metadado: pode mudar sem duplicar arquivo
    assert segundo.nome_original == "outra copia.pdf"


def test_conteudo_diferente_gera_arquivo_diferente(tmp_path):
    alvo = tmp_path / "saida"
    a = salvar_pdf(_escrever_pdf(tmp_path / "a.pdf"), "a.pdf", diretorio=alvo)
    b = salvar_pdf(
        _escrever_pdf(tmp_path / "b.pdf", PDF_MINIMO + b"\n% outro"),
        "b.pdf",
        diretorio=alvo,
    )
    assert a.hash_sha256 != b.hash_sha256
    assert len(list(alvo.glob("*.pdf"))) == 2


# ===== falhas =====


def test_falha_de_leitura_remove_o_temporario(tmp_path):
    alvo = tmp_path / "saida"
    leitor = LeitorQuebrado([b"%PDF-1.4\nconteudo", b"QUEBRA"])

    with pytest.raises(OSError, match="disco cheio"):
        salvar_pdf(leitor, "edital.pdf", diretorio=alvo)

    assert not alvo.exists() or list(alvo.iterdir()) == []


def test_remover_pdf_rejeita_hash_invalido():
    with pytest.raises(ErroUpload, match="hash inválido"):
        remover_pdf("../../etc/passwd")


def test_remover_pdf_devolve_false_quando_nao_existe(tmp_path, monkeypatch):
    monkeypatch.setenv("ATHENAI_DB_PATH", str(tmp_path / "storage" / "athenai.db"))
    hash_valido = "a" * 64
    assert remover_pdf(hash_valido) is False
