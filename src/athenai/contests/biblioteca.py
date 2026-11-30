"""Biblioteca de editais históricos (para comparação e validação).

GEMINI 14.2.4: "Manter histórico de editais antigos para comparação de requisitos,
cargos e pontuação mínima entre concursos similares."

Estrutura:
- storage/biblioteca_editais/ (fora do Git → .gitignore)
  - CONCURSO_CHAVE/
    - edital.pdf (opcional)
    - extracao.json (extração via PyMuPDF + LLM, validada)
    - versoes.json (metadados de versão, hash, data)
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from athenai.core.config import Settings

# Diretório da biblioteca de editais históricos (via Settings para caminho relativo)
BIBLIOTECA_DIR: Path


def _inicializar_biblioteca_dir() -> Path:
    """Inicializa o diretório da biblioteca usando Settings."""
    settings = Settings.from_env()
    # Usa o mesmo diretório base do DB para storage/biblioteca_editais/
    biblioteca_dir = settings.db_path.parent / "biblioteca_editais"
    return biblioteca_dir.resolve()


# Inicializa na primeira importação
BIBLIOTECA_DIR = _inicializar_biblioteca_dir()


def calcular_hash_arquivo(caminho: Path) -> str:
    """SHA-256 do conteúdo do arquivo (PyMuPDF usa o mesmo padrão)."""
    sha256 = hashlib.sha256()
    with open(caminho, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            sha256.update(chunk)
    return sha256.hexdigest()


def listar_concursos() -> list[dict[str, Any]]:
    """Lista todos os concursos com editais armazenados."""
    if not BIBLIOTECA_DIR.exists():
        return []
    concursos = []
    for concurso_dir in sorted(BIBLIOTECA_DIR.iterdir(), key=lambda x: x.name):
        if concurso_dir.is_dir():
            versoes_file = concurso_dir / "versoes.json"
            if versoes_file.exists():
                versoes = json.loads(versoes_file.read_text())
                # Tenta carregar a extração se existir
                extracao_file = concurso_dir / "extracao.json"
                extracao = None
                if extracao_file.exists():
                    try:
                        extracao = json.loads(extracao_file.read_text())
                    except Exception:
                        pass
                
                # Extrai informações úteis da extração
                info_extraida = {}
                if extracao:
                    edital = extracao.get("edital", {})
                    info_extraida = {
                        "orgao": edital.get("orgao", {}).get("valor"),
                        "numero": edital.get("numero", {}).get("valor"),
                        "ano": edital.get("ano", {}).get("valor"),
                        "banca": edital.get("banca", {}).get("valor"),
                        "data_publicacao": edital.get("data_publicacao", {}).get("valor"),
                        "cargos": [c.get("nome", {}).get("valor") for c in extracao.get("cargo", []) if c.get("nome", {}).get("valor")],
                        "data_prova": extracao.get("datas", {}).get("prova_objetiva", {}).get("valor"),
                    }
                
                concursos.append({
                    "chave": concurso_dir.name,
                    "pdf": concurso_dir / "edital.pdf" if (concurso_dir / "edital.pdf").exists() else None,
                    "ultima": versoes.get("ultima"),
                    "versoes": versoes.get("historico", []),
                    "hash": versoes.get("hash_sha256", ""),
                    "extracao": info_extraida,
                })
    return concursos


def registrar_edital(
    chave_concurso: str,
    caminho_pdf: Path | None = None,
    extracao: dict | None = None,
    observacao: str = "",
) -> dict[str, Any]:
    """Registra um edital na biblioteca (para comparação futura).

    - Cria diretório CONCURSO_CHAVE/storage/biblioteca_editais/
    - Copia PDF com hash SHA-256 no nome (se fornecido)
    - Salva extracao.json se fornecido
    - Atualiza versoes.json com histórico
    """
    BIBLIOTECA_DIR.mkdir(parents=True, exist_ok=True)
    concurso_dir = BIBLIOTECA_DIR / chave_concurso
    concurso_dir.mkdir(exist_ok=True)

    hash_sha256 = ""
    # Copia PDF com hash no nome (opcional)
    if caminho_pdf and caminho_pdf.exists():
        hash_sha256 = calcular_hash_arquivo(caminho_pdf)
        pdf_destino = concurso_dir / f"edital_{hash_sha256[:8]}.pdf"
        if not pdf_destino.exists():
            pdf_destino.write_bytes(caminho_pdf.read_bytes())
    else:
        # Gera hash temporário para referência
        hash_sha256 = "sem-pdf-" + chave_concurso.replace("-", "_")

    # Salva extração se fornecida
    if extracao:
        extracao_file = concurso_dir / "extracao.json"
        extracao_file.write_text(json.dumps(extracao, ensure_ascii=False, indent=2))

    # Atualiza versões
    versoes_file = concurso_dir / "versoes.json"
    if versoes_file.exists():
        versoes = json.loads(versoes_file.read_text())
    else:
        versoes = {"historico": [], "ultima": None}

    nova_entrada = {
        "data": datetime.now().isoformat(),
        "hash_sha256": hash_sha256,
        "observacao": observacao,
        "pdf": None,  # PDF opcional na biblioteca
    }

    versoes["historico"].append(nova_entrada)
    versoes["ultima"] = nova_entrada

    versoes_file.write_text(json.dumps(versoes, ensure_ascii=False, indent=2))

    return {"chave": chave_concurso, "hash_sha256": hash_sha256, "versoes": versoes.get("historico", [])}


def buscar_edital(chave_concurso: str) -> dict[str, Any] | None:
    """Busca dados do edital histórico."""
    concurso = listar_concursos()
    for c in concurso:
        if c["chave"] == chave_concurso:
            return c
    return None