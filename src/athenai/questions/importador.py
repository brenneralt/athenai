"""Importação de questões por arquivo (GEMINI 10.1, ADR-003).

Importa JSON de provas oficiais ou do Concursando.
Formato aceito: lista de objetos com campos da questão.

Contrato de campos (Lote B — só importação por arquivo; sincronização por URL
não existe e não é implementada aqui por causa do ADR-003):

- `gabarito` é OPCIONAL: ausente ou vazio grava ``None`` (sem gabarito
  divulgado; anulada é o campo separado `anulada`, booleano — nunca os
  confundir). As demais obrigatoriedades (enunciado, disciplina,
  assunto, banca, ano, órgão, cargo) permanecem.
- `alternativas`: objeto ``{"A": "texto", ...}`` ou ``None``. Qualquer outro
  tipo invalida a questão (entra em ``erros``).
- `id_externo`: ID estável no sistema de origem (ex.: ID do catálogo
  Concursando). Campos aceitos, por ordem de precedência: ``id_externo``,
  ``external_id`` e ``id``. É a chave de dedup primária.

Política de reimportação (saneamento prompt 01, decisão registrada):
reimportar **nunca** sobrescreve enunciado, alternativas ou gabarito já
gravados — o histórico de tentativas foi feito sobre aquele texto. A
única atualização admitida é `anulada`, e só quando há `id_externo`
estável coincidente (identidade certa): se o arquivo atualizado marca
a questão como anulada (ou desmarca), o campo é sincronizado e contado
em ``atualizadas``. Sem `id_externo`, dedup continua insert-only
(duplicata ignorada), porque casamento por texto não é identidade certa.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from athenai.questions.models import (
    Question,
    ORIGEM_QUESTAO,
    OrigemQuestao,
)

class ErroImportacao(Exception):
    pass


# Ordem de precedência dos campos de ID externo aceitos no JSON.
CHAVES_ID_EXTERNO: tuple[str, ...] = ("id_externo", "external_id", "id")


def _extrair_id_externo(item: dict) -> str | None:
    """Lê o ID externo do item: ``id_externo`` > ``external_id`` > ``id``."""
    for chave in CHAVES_ID_EXTERNO:
        valor = item.get(chave)
        if valor is None:
            continue
        valor = str(valor).strip()
        if valor:
            return valor
    return None


def _normalizar_gabarito(valor: object) -> str | None:
    """Gabarito vira texto maiúsculo normalizado; ausente/vazio vira ``None``."""
    if valor is None:
        return None
    if not isinstance(valor, str):
        raise ValueError('gabarito deve ser texto (ex.: "A") ou nulo')
    return valor.strip().upper() or None


def _validar_alternativas(valor: object) -> dict | None:
    """Alternativas: objeto dict ou ``None``; qualquer outro tipo é rejeitado."""
    if valor is None:
        return None
    if isinstance(valor, dict):
        return valor
    raise ValueError('alternativas deve ser um objeto {"A": "texto"} ou nulo')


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

    Campos opcionais conforme o contrato (ver docstring do módulo):
    ``gabarito`` (None se ausente), ``alternativas`` (dict ou None) e
    ``id_externo`` (``id_externo`` > ``external_id`` > ``id``).

    Dedup: com ``id_externo`` a chave é o ID externo (mesmo ID = mesma
    questão); sem ele vale a lógica de sempre (constraint da prova). A
    checagem por constraint roda nos dois casos — ela também pega questão
    importada antes de existir ``id_externo`` e evita IntegrityError no
    flush final.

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
    atualizadas = 0
    erros = []
    # IDs externos já aceitos NESTA execução (o Session tem autoflush
    # desligado — a query não veria o que acabou de ser `db.add`).
    ids_nesta_importacao: set[str] = set()

    for i, item in enumerate(dados):
        try:
            # Campos obrigatórios
            enunciado = item.get("enunciado")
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

            # Campos do contrato (Lote B): opcionais, mas validados
            try:
                gabarito = _normalizar_gabarito(item.get("gabarito"))
                alternativas = _validar_alternativas(item.get("alternativas"))
                # anulada é distinta de sem-gabarito (prompt 01, lote 2.2):
                # só aceita booleano JSON; ausente = False
                anulada = item.get("anulada", False)
                if not isinstance(anulada, bool):
                    raise ValueError("anulada deve ser booleano (true/false)")
            except ValueError as exc:
                erros.append(f"Questão #{i}: {exc}")
                continue
            id_externo = _extrair_id_externo(item)

            faltando = []
            if not enunciado:
                faltando.append("enunciado")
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

            # Dedup por id_externo (Lote B): mesmo ID = mesma questão.
            # Saneamento (prompt 01): com identidade estável, a reimportação
            # sincroniza SOMENTE `anulada` quando ela diverge (a banca pode
            # anular depois da 1ª importação); enunciado/alternativas/
            # gabarito gravados nunca são sobrescritos — o histórico de
            # tentativas pertence àquele texto. Sem divergência, é duplicata.
            if id_externo is not None:
                if id_externo in ids_nesta_importacao:
                    ignoradas += 1
                    continue
                existente_ext = db.execute(
                    select(Question).where(Question.id_externo == id_externo)
                ).scalars().first()
                if existente_ext is not None:
                    if bool(existente_ext.anulada) != bool(anulada):
                        existente_ext.anulada = anulada
                        atualizadas += 1
                    else:
                        ignoradas += 1
                    continue

            # Dedup pela constraint da prova — vale nos dois casos (ver
            # docstring): cobre importação anterior sem id_externo.
            # Sem questao_numero (ex.: fixture do IBGE), a constraint não
            # distingue nada: comparar por questao_numero IS NULL casava
            # com TODAS as questões da prova e estourava "Multiple rows"
            # em vez de ignorar duplicatas (prompt 01, lote 2.4) — nesse
            # caso o fallback é enunciado+gabarito+disciplina+assunto.
            if questao_numero is not None:
                stmt = select(Question).where(
                    Question.banca == banca,
                    Question.ano == ano,
                    Question.orgao == orgao,
                    Question.cargo == cargo,
                    Question.questao_numero == questao_numero,
                )
            else:
                stmt = select(Question).where(
                    Question.banca == banca,
                    Question.ano == ano,
                    Question.orgao == orgao,
                    Question.cargo == cargo,
                    Question.enunciado == enunciado,
                    Question.gabarito == gabarito,
                    Question.disciplina == disciplina,
                    Question.assunto == assunto,
                )
            # first() (não scalar_one_or_none): duplicatas legadas no banco
            # não podem virar erro por item numa reimportação.
            existente = db.execute(stmt).scalars().first()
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
                gabarito=gabarito,
                anulada=anulada,
                alternativas=alternativas,
                texto_apoio=texto_apoio,
                origem=origem_validada,
                fonte_arquivo=fonte_arquivo or str(caminho),
                pagina_fonte=pagina_fonte,
                questao_numero=questao_numero,
                id_externo=id_externo,
            )
            db.add(q)
            if id_externo is not None:
                ids_nesta_importacao.add(id_externo)
            importadas += 1

        except Exception as e:
            erros.append(f"Questão #{i}: {e}")

    if importadas > 0 or atualizadas > 0:
        db.flush()

    return {
        "importadas": importadas,
        "ignoradas_duplicadas": ignoradas,
        "atualizadas": atualizadas,
        "erros": erros,
    }