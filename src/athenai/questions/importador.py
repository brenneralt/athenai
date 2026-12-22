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
import logging
import re
from pathlib import Path
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from athenai.questions.models import (
    Question,
    ORIGEM_QUESTAO,
    OrigemQuestao,
)

logger = logging.getLogger(__name__)

# Exceção de banco carrega SQL/constraint cru — não é o que a pessoa
# precisa ler para corrigir o arquivo (ADR-013 P0-2).
_MARCADORES_TECNICOS = (
    "traceback",
    "no such table",
    "sqlalchemy",
    "sqlite",
    "constraint",
    "operationalerror",
    "fts5",
)


def _texto_erro_questao(exc: Exception) -> str:
    """Texto de erro por questão em linguagem de uso.

    Mensagem de validação do próprio arquivo passa intacta (é a instrução
    de correção); erro técnico (SQL, constraint) vira frase de uso e o
    original vai para o log do processo.
    """
    texto = str(exc)
    if any(marcador in texto.lower() for marcador in _MARCADORES_TECNICOS):
        logger.warning(
            "Erro técnico ao importar questão: %s", texto[:300]
        )
        return "não foi possível salvar os dados desta questão (detalhe no log)"
    return texto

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
    academica: bool = False,
) -> dict:
    """Importa questões de um arquivo JSON.

    Campos opcionais conforme o contrato (ver docstring do módulo):
    ``gabarito`` (None se ausente), ``alternativas`` (dict ou None) e
    ``id_externo`` (``id_externo`` > ``external_id`` > ``id``).

    Modo acadêmico (Fase 2, ADR-014 Decisão 2): com ``academica=True``
    (ou ``"academica": true`` no envelope), banca/ano/órgão/cargo NÃO
    são exigidos (gravados como None quando ausentes) e a origem
    gravada é ``"academica"`` — lista de faculdade se identifica por
    disciplina/assunto. Sem o modo, o comportamento é o de sempre:
    os quatro campos são obrigatórios.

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
        academica = academica or bool(dados.get("academica"))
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

            if academica:
                # Sem prova de banca: ausente/vazio vira None (migration
                # 0031); o que foi informado é preservado.
                banca = banca or None
                ano = ano or None
                orgao = orgao or None
                cargo = cargo or None

            faltando = []
            if not enunciado:
                faltando.append("enunciado")
            if not disciplina:
                faltando.append("disciplina")
            if not assunto:
                faltando.append("assunto")
            if not academica:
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
                origem=(
                    "academica"
                    if academica and origem_validada == "importado"
                    else origem_validada
                ),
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
            erros.append(f"Questão #{i}: {_texto_erro_questao(e)}")

    if importadas > 0 or atualizadas > 0:
        db.flush()

    return {
        "importadas": importadas,
        "ignoradas_duplicadas": ignoradas,
        "atualizadas": atualizadas,
        "erros": erros,
    }


# ---------------------------------------------------------------------------
# Extração de questões de PDF (ADR-013, P0-1)
# ---------------------------------------------------------------------------
# Formatos comuns em provas de concurso:
#   "1. Enunciado..." / "1) Enunciado..." / "1 - Enunciado..."
#   Alternativas: "A) texto" / "A. texto" / "A - texto" / "A texto"
# O gabarito NÃO é extraído do PDF do enunciado (fica em documento separado);
# questão sem gabarito grava None (contrato do módulo).

# Padrão de início de questão: número seguido de . ) - ou espaço
_RE_QUESTAO = re.compile(
    r"^(\d{1,3})\s*[.\)\-–—]\s*(.+)", re.MULTILINE
)
# Padrão de alternativa: letra A-E seguida de ) . - ou espaço
_RE_ALTERNATIVA = re.compile(
    r"^([A-Ea-e])\s*[.\)\-–—]\s*(.+)", re.MULTILINE
)


def extrair_questoes_pdf(
    caminho: Path,
    *,
    disciplina: str = "Não especificada",
    assunto: str = "Não especificado",
    banca: str | None = None,
    ano: int | None = None,
    orgao: str | None = None,
    cargo: str | None = None,
) -> list[dict]:
    """Extrai questões de um PDF de enunciados (sem gabarito).

    Lê o texto do PDF, identifica questões numeradas e alternativas A–E,
    e retorna lista de dicts no formato aceito por ``importar_questoes_json``.
    Gabarito é sempre ``None`` (documento de enunciados não tem resposta).

    Campos ``disciplina``/``assunto`` são obrigatórios no modelo — use os
    parâmetros para definir a classificação de todas as questões extraídas.

    Retorna: lista de dicts com chaves ``enunciado``, ``disciplina``,
    ``assunto``, ``banca``, ``ano``, ``orgao``, ``cargo``, ``alternativas``,
    ``gabarito`` (None), ``questao_numero``, ``pagina_fonte``.
    """
    try:
        import pymupdf
    except ImportError:
        raise ErroImportacao(
            "Biblioteca pymupdf não disponível para leitura de PDF. "
            "Instale com: uv add pymupdf"
        )

    try:
        doc = pymupdf.open(str(caminho))
    except Exception as e:
        raise ErroImportacao(f"Não foi possível abrir o PDF: {e}")

    questoes: list[dict] = []
    pagina_atual = 0

    for pagina in doc:
        pagina_atual += 1
        texto = pagina.get_text("text")
        if not texto.strip():
            continue

        # Divide o texto da página em blocos por questão.
        # Número 0 não é questão: linhas como "0)." são continuação de uma
        # questão anterior quebrada pelo PDF (auditoria 19/12/2026). Sem o
        # filtro, virava uma "questão 0" vazia e truncava o enunciado anterior.
        matches = [
            m for m in _RE_QUESTAO.finditer(texto) if int(m.group(1)) >= 1
        ]
        if not matches:
            continue

        for idx, match in enumerate(matches):
            numero = int(match.group(1))
            # O enunciado começa em start(2) — match.end() já o consumiu
            inicio = match.start(2)

            # Fim do bloco: início da próxima questão ou fim do texto
            if idx + 1 < len(matches):
                fim = matches[idx + 1].start()
            else:
                fim = len(texto)

            bloco = texto[inicio:fim].strip()

            # Separa enunciado das alternativas
            alt_matches = list(_RE_ALTERNATIVA.finditer(bloco))
            if alt_matches:
                enunciado = bloco[: alt_matches[0].start()].strip()
                alternativas: dict[str, str] = {}
                for a_idx, a_match in enumerate(alt_matches):
                    letra = a_match.group(1).upper()
                    # Corta do início do texto até a próxima alternativa
                    # (ou fim do bloco) — cobre alternativas multilinha
                    if a_idx + 1 < len(alt_matches):
                        fim_alt = alt_matches[a_idx + 1].start()
                    else:
                        fim_alt = len(bloco)
                    texto_alt = bloco[a_match.start(2) : fim_alt].strip()
                    alternativas[letra] = texto_alt
            else:
                enunciado = bloco
                alternativas = None  # type: ignore[assignment]

            if not enunciado:
                continue

            questao = {
                "enunciado": enunciado,
                "disciplina": disciplina,
                "assunto": assunto,
                "banca": banca,
                "ano": ano,
                "orgao": orgao,
                "cargo": cargo,
                "alternativas": alternativas,
                "gabarito": None,  # PDF de enunciados não tem gabarito
                "questao_numero": numero,
                "pagina_fonte": pagina_atual,
                "fonte_arquivo": str(caminho),
            }
            questoes.append(questao)

    doc.close()

    if not questoes:
        raise ErroImportacao(
            "Nenhuma questão identificada no PDF. Verifique se o arquivo "
            "contém questões numeradas (ex.: '1. Enunciado...') com "
            "alternativas 'A) ...' ou 'A. ...'."
        )

    return questoes


def importar_questoes_pdf(
    db: Session,
    caminho: Path,
    *,
    disciplina: str = "Não especificada",
    assunto: str = "Não especificado",
    banca: str | None = None,
    ano: int | None = None,
    orgao: str | None = None,
    cargo: str | None = None,
) -> dict:
    """Extrai questões de PDF e importa no banco (ADR-013, P0-1).

    Fluxo: ``extrair_questoes_pdf`` → lista de dicts → grava direto
    (sem passar por JSON em disco). Retorna mesmo contrato de
    ``importar_questoes_json``.
    """
    questoes = extrair_questoes_pdf(
        caminho,
        disciplina=disciplina,
        assunto=assunto,
        banca=banca,
        ano=ano,
        orgao=orgao,
        cargo=cargo,
    )

    origem_validada = validar_origem("importado")
    importadas = 0
    ignoradas = 0
    erros: list[str] = []
    ids_nesta_importacao: set[str] = set()

    for i, item in enumerate(questoes):
        try:
            enunciado = item["enunciado"]
            disciplina_q = item["disciplina"]
            assunto_q = item["assunto"]
            banca_q = item.get("banca") or "Não especificada"
            ano_q = item.get("ano") or 0
            orgao_q = item.get("orgao") or "Não especificado"
            cargo_q = item.get("cargo") or "Não especificado"
            alternativas = item.get("alternativas")
            gabarito = item.get("gabarito")  # sempre None para PDF
            questao_numero = item.get("questao_numero")
            pagina_fonte = item.get("pagina_fonte")
            fonte_arquivo = item.get("fonte_arquivo")

            # Dedup por constraint uq_questao_prova (sem id_externo no PDF)
            existente = db.execute(
                select(Question).where(
                    Question.banca == banca_q,
                    Question.ano == ano_q,
                    Question.orgao == orgao_q,
                    Question.cargo == cargo_q,
                    Question.disciplina == disciplina_q,
                    Question.assunto == assunto_q,
                    Question.enunciado == enunciado,
                )
            ).scalar_one_or_none()

            if existente:
                ignoradas += 1
                continue

            q = Question(
                banca=banca_q,
                ano=ano_q,
                orgao=orgao_q,
                cargo=cargo_q,
                disciplina=disciplina_q,
                assunto=assunto_q,
                enunciado=enunciado,
                gabarito=gabarito,
                anulada=False,
                alternativas=alternativas,
                texto_apoio=None,
                origem=origem_validada,
                fonte_arquivo=fonte_arquivo,
                pagina_fonte=pagina_fonte,
                questao_numero=questao_numero,
                id_externo=None,
            )
            db.add(q)
            importadas += 1

        except Exception as e:
            erros.append(f"Questão #{i}: {_texto_erro_questao(e)}")

    if importadas > 0:
        db.flush()

    return {
        "importadas": importadas,
        "ignoradas_duplicadas": ignoradas,
        "atualizadas": 0,
        "erros": erros,
    }


# ---------------------------------------------------------------------------
# Template JSON de exemplo (ADR-013, P0-1)
# ---------------------------------------------------------------------------

TEMPLATE_QUESTOES_JSON = """{
  "banca": "Cebraspe",
  "ano": 2026,
  "orgao": "IBGE",
  "cargo": "Recenseador",
  "questoes": [
    {
      "enunciado": "Assinale a alternativa correta de acordo com o texto.",
      "disciplina": "Língua Portuguesa",
      "assunto": "Compreensão de texto",
      "alternativas": {
        "A": "Primeira alternativa",
        "B": "Segunda alternativa",
        "C": "Terceira alternativa",
        "D": "Quarta alternativa",
        "E": "Quinta alternativa"
      },
      "gabarito": "A",
      "id_externo": "exemplo-001"
    },
    {
      "enunciado": "Qual é o resultado de 2 + 2?",
      "disciplina": "Raciocínio Lógico-Matemático",
      "assunto": "Aritmética",
      "alternativas": {
        "A": "3",
        "B": "4",
        "C": "5",
        "D": "6",
        "E": "7"
      },
      "gabarito": "B",
      "id_externo": "exemplo-002"
    }
  ]
}
"""


def obter_template_questoes() -> str:
    """Retorna JSON de exemplo para download/edição (ADR-013, P0-1)."""
    return TEMPLATE_QUESTOES_JSON