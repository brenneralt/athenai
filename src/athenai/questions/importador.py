"""Importação de questões por arquivo (GEMINI 10.1, ADR-003).

Importa JSON de provas oficiais ou do Concursando.
Formato aceito: lista de objetos com campos da questão.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from sqlalchemy.orm import Session

from athenai.questions.models import (
    Question,
    ORIGEM_QUESTAO,
    OrigemQuestao,
)

class ErroImportacao(Exception):
    pass


def validar_origem(origem: str) -> OrigemQuestao:
    if origem not in ORIGEM_QUESTAO:
        raise ErroImportacao(f"Origem inválida: {origem}. Válidas: {ORIGEM_QUESTAO}")
    return origem  # type: ignore


def importar_questoes_json(
    db: Session,
    caminho: Path,
    origem: str = "importado",
    *,
    banca_default: str | None = None,
    ano_default: int | None = None,
    orgao_default: str | None = None,
    cargo_default: str | None = None,
) -> dict:
    """Importa questões de um arquivo JSON.

    Retorna: {"importadas": int, "ignoradas_duplicadas": int, "erros": list[str]}
    """
    origem_validada = validar_origem(origem)

    texto = caminho.read_text(encoding="utf-8")
    try:
        dados = json.loads(texto)
    except json.JSONDecodeError as e:
        raise ErroImportacao(f"JSON inválido: {e}")

    if isinstance(dados, dict):
        # Envelope com metadados (ex.: fixture do IBGE usada como padrão na GUI):
        # {"banca": ..., "ano": ..., "questoes": [...]} — os metadados do topo
        # viram padrão para as questões que não os declaram individualmente.
        lista = dados.get("questoes")
        if not isinstance(lista, list):
            raise ErroImportacao(
                "JSON deve ser uma lista de questões (ou objeto com a chave 'questoes')"
            )
        banca_default = banca_default or dados.get("banca")
        ano_default = ano_default or dados.get("ano")
        orgao_default = orgao_default or dados.get("orgao")
        cargo_default = cargo_default or dados.get("cargo")
        dados = lista

    if not isinstance(dados, list):
        raise ErroImportacao("JSON deve ser uma lista de questões")

    importadas = 0
    ignoradas = 0
    erros = []

    for i, item in enumerate(dados):
        try:
            # Campos obrigatórios
            enunciado = item.get("enunciado")
            gabarito = item.get("gabarito")
            disciplina = item.get("disciplina")
            assunto = item.get("assunto")
            banca = item.get("banca", banca_default)
            ano = item.get("ano", ano_default)
            orgao = item.get("orgao", orgao_default)
            cargo = item.get("cargo", cargo_default)
            questao_numero = item.get("questao_numero")
            texto_apoio = item.get("texto_apoio")
            fonte_arquivo = item.get("fonte_arquivo")
            pagina_fonte = item.get("pagina_fonte")

            faltando = []
            if not enunciado:
                faltando.append("enunciado")
            if not gabarito:
                faltando.append("gabarito")
            if not disciplina:
                faltando.append("disciplina")
            if not assunto:
                faltando.append("assunto")
            if not banca:
                faltando.append("banca")
            if not ano:
                faltando.append("ano")
            if not orgao:
                faltando.append("orgao")
            if not cargo:
                faltando.append("cargo")

            if faltando:
                erros.append(f"Questão #{i}: campos obrigatórios ausentes: {', '.join(faltando)}")
                continue

            # Verificar duplicata pela constraint única
            from sqlalchemy import select
            stmt = select(Question).where(
                Question.banca == banca,
                Question.ano == ano,
                Question.orgao == orgao,
                Question.cargo == cargo,
                Question.questao_numero == questao_numero,
            )
            existente = db.execute(stmt).scalar_one_or_none()
            if existente:
                ignoradas += 1
                continue

            q = Question(
                banca=banca,
                ano=ano,
                orgao=orgao,
                cargo=cargo,
                disciplina=disciplina,
                assunto=assunto,
                enunciado=enunciado,
                gabarito=gabarito.upper().strip(),
                texto_apoio=texto_apoio,
                origem=origem_validada,
                fonte_arquivo=fonte_arquivo or str(caminho),
                pagina_fonte=pagina_fonte,
                questao_numero=questao_numero,
            )
            db.add(q)
            importadas += 1

        except Exception as e:
            erros.append(f"Questão #{i}: {e}")

    if importadas > 0:
        db.flush()

    return {
        "importadas": importadas,
        "ignoradas_duplicadas": ignoradas,
        "erros": erros,
    }