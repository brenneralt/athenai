"""Conversa com o Professor — tutor conversacional (GEMINI 10.4, 12).

Conecta a interface ao Model Gateway e ao Knowledge Engine que já existem.
Não cria gateway, busca ou mecanismo de chat paralelo:

- a busca usa `athenai.knowledge.search.search_chunks` (FTS5);
- a geração usa `athenai.llm.gateway.ModelGateway` (4.2);
- o consumo é gravado em `llm_usage` (GEMINI 8).

Honestidade epistêmica (4.7):
- havendo documentos, responde com base neles e cita só o que consultou;
- não havendo, responde como tutor geral e avisa que nenhum documento
  foi consultado — nunca inventa citação;
- provedor ausente ou indisponível vira mensagem compreensível.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Callable, Literal, Optional

from sqlalchemy.orm import Session

from athenai.knowledge.qa import build_context
from athenai.knowledge.search import consulta_relaxada, search_chunks
from athenai.llm.erros import ErroGateway, ErroIndisponibilidade, ErroProvedor
from athenai.llm.gateway import ModelGateway
from athenai.llm.provedores import criar_provedores_padrao
from athenai.llm.registro import gravar_llm_usage

StatusConversa = Literal["ok", "sem_documentos", "sem_provedor", "erro"]

# Motivos de falha vão para os logs (GEMINI 6.4), nunca só para a tela.
logger = logging.getLogger(__name__)

# Orçamento do CONTEXTO enviado ao modelo, em caracteres. É separado do
# `max_tokens` do professor (que limita a resposta, não a entrada): no
# histórico do projeto os dois estavam trocados — 3000 "tokens" viravam
# 3000 chars de contexto (≈750 tokens), pouco para 5 trechos de edital.
# 1 token ≈ 4 chars; piso e teto evitam contexto minúsculo ou gigante.
CHARS_POR_TOKEN = 4
CHARS_CONTEXTO_MIN = 4000
CHARS_CONTEXTO_MAX = 16000


def _orcamento_contexto(max_tokens: int) -> int:
    """Converte o limite do professor (tokens) em chars de contexto."""
    return min(CHARS_CONTEXTO_MAX, max(CHARS_CONTEXTO_MIN, int(max_tokens) * CHARS_POR_TOKEN))


def _carregar_professor(db: Session, professor_id: int) -> Optional[dict]:
    """Carrega professor ativo por ID, retorna dict com campos relevantes.

    Inclui `document_ids`: os documentos vinculados ao professor. Esse é o
    escopo padrão de recuperação quando o professor está ativo (ADR-007,
    Opção A — menções cumulativas e restritivas).
    """
    from sqlalchemy import select

    from athenai.knowledge.models import Professor, ProfessorDocument

    prof = db.get(Professor, professor_id)
    if prof is None or not prof.ativo:
        return None
    vinculados = db.scalars(
        select(ProfessorDocument.document_id).where(
            ProfessorDocument.professor_id == prof.id
        )
    ).all()
    return {
        "id": prof.id,
        "nome": prof.nome,
        "materia": prof.materia,
        "instrucoes_pedagogicas": prof.instrucoes_pedagogicas,
        "profundidade": prof.profundidade,
        "estilo_explicacao": prof.estilo_explicacao,
        "limit_chunks": prof.limit_chunks,
        "max_tokens": prof.max_tokens,
        "document_ids": sorted(vinculados),
    }


# Prompt do tutor: pedagogia primeiro, fontes quando existirem.
PROMPT_TUTOR = """Você é o Professor do AthenAI, tutor de estudos para concursos públicos.

COMO ENSINAR (comportamento pedagógico):
1. Explique de forma didática e progressiva, do conceito básico ao detalhe.
2. Use exemplos concretos relacionados ao conteúdo.
3. Identifique a dúvida por trás da pergunta e responda a ela também.
4. Termine com uma pergunta curta de verificação da compreensão, quando fizer sentido.
5. Em exercícios, dê pistas graduais antes da resposta e incentive a tentativa
   independente; só explique a solução por completo quando for solicitado ou
   quando o aluno já tentou.
6. Seja direto e objetivo. Não use markdown pesado; listas curtas são bem-vindas.

CONTEXTO DO ALUNO (pode estar vazio — não invente dados que não estejam aqui):
{contexto}

REGRAS:
- Responda sempre em português do Brasil.
- Se houver trechos de documentos abaixo, use-os como base e cite cada fonte
  no formato [Doc: nome, Pág: X-Y] depois da afirmação correspondente.
- Se os trechos não responderem à pergunta, diga claramente que a informação
  não está nos documentos fornecidos e só então complemente com conhecimento
  geral, marcando essa parte como "fora dos documentos".
- Se NÃO houver trechos, responda como tutor geral e comece avisando que
  nenhum documento do seu acervo foi consultado.
- Nunca invente citação, página, documento ou número de questão.
- Nunca peça nem sugira o envio de dados pessoais, de saúde, diário ou
  financeiros: apenas conteúdo público de estudo.

{trechos}"""


@dataclass(frozen=True)
class FonteConsulta:
    """Fonte realmente consultada numa resposta (não é estimativa)."""

    documento: str
    pagina_inicio: int
    pagina_fim: int
    trecho: str


@dataclass
class RespostaConversa:
    """Resultado de uma interação com o Professor."""

    pergunta: str
    resposta: str
    status: StatusConversa = "ok"
    fontes: list[FonteConsulta] = field(default_factory=list)
    consultou_documentos: bool = False
    detalhe: str | None = None
    provedor: str | None = None
    modelo: str | None = None
    tokens: int = 0
    latencia_ms: int = 0


def _montar_contexto(
    *,
    disciplina: str | None,
    assunto: str | None,
    edital_chave: str | None,
    questao_texto: str | None,
) -> str:
    """Linha única com o contexto declarado; omitido o que estiver vazio."""
    partes = []
    if edital_chave:
        partes.append(f"Concurso/edital: {edital_chave}")
    if disciplina:
        partes.append(f"Disciplina: {disciplina}")
    if assunto:
        partes.append(f"Assunto: {assunto}")
    if questao_texto:
        partes.append(f"Questão em foco: {questao_texto}")
    return "; ".join(partes) if partes else "(nenhum contexto informado)"


def _deduplicar_chunks(chunks: list) -> list:
    """Remove trechos repetidos preservando a ordem de relevância.

    O acervo pode conter o mesmo PDF indexado mais de uma vez (ex.: cópia
    importada como edital duplicado) — sem dedupe, metade do orçamento de
    contexto ia para o mesmo texto e a resposta citava fonte repetida.
    """
    vistos: set[str] = set()
    unicos: list = []
    for chunk in chunks:
        chave = " ".join((chunk.text_clean or chunk.snippet or "").split()).lower()
        if not chave:
            continue
        if chave in vistos:
            continue
        vistos.add(chave)
        unicos.append(chunk)
    return unicos


def _montar_trechos(chunks, max_chars: int = 8000) -> tuple[str, list[FonteConsulta]]:
    """Formata os chunks para o prompt e devolve as fontes correspondentes."""
    if not chunks:
        return (
            "TRECHOS DO ACERVO:\n(nenhum documento recuperado para esta pergunta)",
            [],
        )

    contexto, citations = build_context(chunks, max_chars=max_chars)
    fontes = [
        FonteConsulta(
            documento=c.document_filename,
            pagina_inicio=c.page_start,
            pagina_fim=c.page_end,
            trecho=c.text_excerpt,
        )
        for c in citations
    ]
    return f"TRECHOS DO ACERVO:\n{contexto}\n--- FIM DOS TRECHOS ---", fontes


def _montar_historico(historico: list[dict] | None) -> str:
    """Transcrição das rodadas anteriores, só como contexto da conversa.

    Entra no prompt do modelo, nunca na busca: a recuperação usa somente a
    pergunta atual (FTS5), para não poluir a consulta com a conversa.
    """
    if not historico:
        return ""
    linhas: list[str] = []
    for item in historico[-12:]:
        if not isinstance(item, dict):
            continue
        papel = "Aluno" if item.get("papel") == "aluno" else "Professor"
        texto = str(item.get("texto", "")).strip()[:600]
        if texto:
            linhas.append(f"{papel}: {texto}")
    if not linhas:
        return ""
    return (
        "CONVERSA ANTERIOR (apenas contexto da fala; não repita, não cite como fonte):\n"
        + "\n".join(linhas)
        + "\n\n"
    )


def _classificar_falha(erro: Exception) -> tuple[StatusConversa, str]:
    """Distingue "nenhum provedor configurado" de falha de execução."""
    texto = str(erro)
    falhas = [f.strip() for f in texto.split(" | ") if f.strip()] or [texto]
    sem_chave = [
        f
        for f in falhas
        if "não configurada" in f or "não configurado" in f
    ]

    if len(sem_chave) == len(falhas):
        return (
            "sem_provedor",
            "Nenhum provedor de IA está configurado. Adicione a chave em "
            "`GEMINI_API_KEY` ou `FREELLM_API_KEY` no arquivo `.env` do projeto "
            "e reinicie a interface.",
        )
    return (
        "erro",
        f"Não foi possível gerar a resposta agora: {texto}",
    )


def _tem_documentos_no_escopo(
    db: Session,
    document_ids: list[int] | None,
    professor: dict | None,
) -> bool:
    """Verifica se há documentos **indexados** no escopo atual.

    Returns True se houver, dentro do escopo de busca (document_ids
    explícitos ou documentos vinculados ao professor), ao menos um
    documento `READY` com chunks — os únicos presentes no índice FTS.
    Documento pendente/falho (`PENDING`/`ERROR`) ou sem chunks não conta:
    dizer "há materiais indexados" sobre ele seria mentira
    (ADR-006 item 5: honestidade epistêmica).

    Escopo: `document_ids` (explícito, já intersecionado com o professor
    em `conversar`) prevalece; sem ele, os `document_ids` do professor;
    sem nenhum dos dois, busca global.
    """
    from sqlalchemy import select, func

    from athenai.knowledge.models import Document, DocumentStatus

    ids = document_ids
    if ids is None and professor is not None:
        ids = list(professor.get("document_ids") or [])

    # Só READY com chunks: fora isso o documento não está no índice FTS.
    indexado = (Document.status == DocumentStatus.READY) & (Document.total_chunks > 0)

    if ids is not None:
        # Lista vazia já é tratada antes (document_ids sem documento),
        # mas garante segurança aqui também.
        if not ids:
            return False
        stmt = select(func.count(Document.id)).where(indexado, Document.id.in_(ids))
    else:
        stmt = select(func.count(Document.id)).where(indexado)

    total = db.execute(stmt).scalar() or 0
    return total > 0


def conversar(
    db: Session,
    pergunta: str,
    *,
    disciplina: str | None = None,
    assunto: str | None = None,
    edital_chave: str | None = None,
    questao_id: int | None = None,
    top_k: int = 5,
    historico: list[dict] | None = None,
    gateway_factory: Callable[[], ModelGateway] | None = None,
    document_ids: list[int] | None = None,
    professor_id: int | None = None,
) -> RespostaConversa:
    """Tira uma dúvida com o Professor.

    Consulta o Knowledge Engine, gera a resposta pelo Model Gateway e grava
    o consumo em `llm_usage`. A sessão **não** é commitada aqui.

    Semântica de escopo (ADR-007, Opção A — cumulativa e restritiva):

    - `professor_id` ativo: os documentos vinculados ao professor são o
      escopo padrão da busca — nunca há busca global com professor ativo;
    - `professor_id` informado mas inexistente/inativo: erro explícito
      (`professor_invalido`), nada é consultado — nunca busca global
      silenciosa com outro prompt (prompt 01, lote 5);
    - `document_ids` (menções `@`): restringem ainda mais; o conjunto
      final é `document_ids ∩ documentos_do_professor`;
    - interseção vazia responde `sem_documentos` com motivo explícito —
      **não** cai para busca global;
    - sem professor e sem `document_ids`: busca global (retrocompatível);
    - professor sem documentos vinculados: `sem_documentos`, sem busca.

    Se a busca não retornar trechos dentro do escopo, a resposta é status
    `sem_documentos` com mensagem explícita (honestidade epistêmica:
    ADR-006 item 5).

    Se `professor_id` for informado, usa o template pedagógico, profundidade,
    estilo, limit_chunks e max_tokens do professor configurado.
    """
    pergunta = (pergunta or "").strip()
    if not pergunta:
        return RespostaConversa(
            pergunta="",
            resposta="Escreva uma pergunta para começar.",
            status="sem_documentos",
            detalhe="pergunta vazia",
        )

    # Carregar professor se informado
    professor = None
    if professor_id is not None:
        professor = _carregar_professor(db, professor_id)
        if professor is None:
            # ID informado mas inexistente/inativo: falha honesta, sem
            # busca e sem LLM. Cair para o comportamento padrão faria uma
            # busca global com o prompt genérico — escopo que o usuário
            # nunca autorizou (prompt 01, lote 5).
            return RespostaConversa(
                pergunta=pergunta,
                resposta=(
                    f"O professor #{professor_id} não foi encontrado ou está "
                    "inativo — nada foi consultado. Selecione um professor "
                    "ativo ou remova a seleção para perguntar sem professor."
                ),
                status="sem_documentos",
                detalhe="professor_invalido",
            )

    # Usar configurações do professor se disponível
    limit_chunks = professor["limit_chunks"] if professor else top_k
    max_tokens = professor["max_tokens"] if professor else 3000

    questao_texto = None
    if questao_id is not None:
        from athenai.questions.models import Question

        questao = db.get(Question, questao_id)
        if questao is not None:
            questao_texto = (
                f"[{questao.id}] {questao.disciplina} — {questao.assunto}: "
                f"{questao.enunciado[:400]}"
            )

    # ADR-006 item 5: seleção de fontes que resolve para nenhum documento
    # responde explicitamente, sem LLM e sem cair para o acervo global.
    if document_ids is not None and not document_ids:
        return RespostaConversa(
            pergunta=pergunta,
            resposta=(
                "Sem trechos na seleção: as fontes mencionadas não possuem "
                "documentos indexados no acervo. Confira os IDs das fontes "
                "mencionadas ou remova a seleção para buscar no acervo do "
                "professor ativo."
            ),
            status="sem_documentos",
            detalhe="fontes_selecionadas_sem_documentos",
        )

    # Escopo do professor (ADR-007, Opção A — interseção restritiva):
    # com professor ativo, os documentos vinculados são o escopo padrão da
    # busca. Menções explícitas (document_ids) restringem ainda mais —
    # nunca ampliam. Interseção vazia responde sem fallback global.
    escopo_professor = False
    if professor is not None:
        prof_docs: list[int] = professor["document_ids"]
        if document_ids is None:
            if not prof_docs:
                return RespostaConversa(
                    pergunta=pergunta,
                    resposta=(
                        f"O professor {professor['nome']} não possui documentos "
                        "vinculados, então não há acervo dele para consultar. "
                        "Vincule materiais ao professor na área de Professores."
                    ),
                    status="sem_documentos",
                    detalhe="professor_sem_documentos",
                )
            document_ids = prof_docs
            escopo_professor = True
        else:
            interseccao = sorted(set(document_ids) & set(prof_docs))
            if not interseccao:
                return RespostaConversa(
                    pergunta=pergunta,
                    resposta=(
                        "As fontes mencionadas não possuem documentos em comum "
                        f"com o acervo do professor {professor['nome']}. Nada "
                        "foi consultado — mencione fontes compatíveis com este "
                        "professor."
                    ),
                    status="sem_documentos",
                    detalhe="escopos_incompativeis",
                )
            document_ids = interseccao
            escopo_professor = True

    try:
        chunks = search_chunks(db, pergunta, limit=max(1, limit_chunks), document_ids=document_ids)
        if not chunks:
            # Consulta relaxada (OR) melhora o recall de pergunta natural.
            # Com seleção de fontes (document_ids informado), a segunda
            # tentativa continua restrita a elas (ADR-006 item 5) — o escopo
            # não muda; nunca há fallback ao acervo global.
            alternativa = consulta_relaxada(pergunta)
            if alternativa:
                chunks = search_chunks(
                    db, alternativa, limit=max(1, limit_chunks), document_ids=document_ids
                )
        if not chunks and (disciplina or assunto):
            # Última tentativa: inclui a disciplina/assunto informados na
            # consulta relaxada — cobre pergunta que cita mais de uma
            # disciplina ("Português e Matemática") ou não cita a disciplina
            # escolhida. Continua no MESMO escopo (document_ids).
            base = " ".join(t for t in (pergunta, disciplina, assunto) if t)
            alternativa = consulta_relaxada(base)
            if alternativa:
                chunks = search_chunks(
                    db, alternativa, limit=max(1, limit_chunks), document_ids=document_ids
                )
        # Dedupe depois da busca: o limite de `limit_chunks` vale para
        # trechos distintos que entram no prompt.
        chunks = _deduplicar_chunks(chunks)
    except Exception as erro:  # banco sem tabela de FTS, falha de infraestrutura
        # Motivo nos logs (requisito de falha honesta); para o usuário, o
        # texto vira mensagem amigável com a etapa indicada lá embaixo.
        logger.warning("busca no acervo falhou (etapa: busca FTS5): %s", erro)
        chunks = []
        busca_falhou = True
    else:
        busca_falhou = False

    # Orçamento de contexto do professor (separado de `max_tokens`, que
    # limita a resposta):5 trechos precisam de espaço real para caber.
    trechos, fontes = _montar_trechos(chunks, max_chars=_orcamento_contexto(max_tokens))
    if busca_falhou and not chunks:
        trechos = f"{trechos}\n(a busca no acervo falhou — motivo nos logs)"
    try:
        from athenai.questions.teaching.professor import montar_resumo_historico

        resumo_historico = montar_resumo_historico(db, disciplina, assunto)
    except Exception:  # histórico é contexto extra: nunca derruba a conversa
        logger.warning("resumo histórico do aluno falhou", exc_info=True)
        resumo_historico = ""
    contexto = _montar_contexto(
        disciplina=disciplina,
        assunto=assunto,
        edital_chave=edital_chave,
        questao_texto=questao_texto,
    )
    if resumo_historico:
        contexto = (
            f"{contexto}\n{resumo_historico}"
            if contexto != "(nenhum contexto informado)"
            else resumo_historico
        )

    # Construir system prompt com template do professor se disponível
    if professor and professor.get("instrucoes_pedagogicas"):
        # Template customizado do professor
        instr = professor["instrucoes_pedagogicas"]
        if isinstance(instr, dict):
            system_prompt = instr.get("system_prompt", PROMPT_TUTOR)
            regras = instr.get("regras", [])
            regras_texto = "\n".join(f"- {r}" for r in regras) if regras else ""
            # Renderizar template com variáveis do professor
            system_prompt = system_prompt.format(
                materia=professor["materia"],
                profundidade=professor["profundidade"],
                estilo_explicacao=professor["estilo_explicacao"],
            )
            if regras_texto:
                system_prompt += f"\n\nREGRAS DO PROFESSOR:\n{regras_texto}"
            sistema = system_prompt.format(
                contexto=contexto + _montar_historico(historico),
                trechos=trechos,
            )
        else:
            # Fallback para prompt padrão com variáveis do professor
            sistema = PROMPT_TUTOR.format(
                contexto=contexto + _montar_historico(historico),
                trechos=trechos,
            )
    else:
        # Prompt padrão
        sistema = PROMPT_TUTOR.format(
            contexto=contexto + _montar_historico(historico),
            trechos=trechos,
        )

    # Adicionar info do professor ativo no contexto se houver
    if professor:
        info_prof = (
            f"\n[Professor ativo: {professor['nome']} — {professor['materia']} "
            f"({professor['profundidade']}, {professor['estilo_explicacao']})]"
        )
        sistema = sistema.replace("CONTEXTO DO ALUNO", f"{info_prof}\nCONTEXTO DO ALUNO")

    if gateway_factory is not None:
        gateway = gateway_factory()
    else:
        gateway = ModelGateway(
            provedores=criar_provedores_padrao(),
            registrar_uso=lambda uso: gravar_llm_usage(db, uso),
        )

    try:
        resposta = gateway.gerar(tarefa="professor", prompt=pergunta, sistema=sistema)
    except (ErroIndisponibilidade, ErroProvedor, ErroGateway) as erro:
        # Motivo nos logs (requisito de falha honesta); para o usuário, a
        # mensagem amigável em _mensagem_de_falha traz etapa e ação.
        logger.warning("geração da resposta falhou (etapa: geração do Professor): %s", erro)
        status, detalhe = _classificar_falha(erro)
        return RespostaConversa(
            pergunta=pergunta,
            resposta=_mensagem_de_falha(status, detalhe),
            status=status,
            fontes=fontes,
            consultou_documentos=bool(fontes),
            detalhe=detalhe,
        )

    consultou = bool(fontes)
    if not consultou:
        # Aviso explícito: nenhuma fonte do acervo entrou na resposta. Com
        # escopo restrito (professor ou seleção de fontes), a mensagem diz
        # de onde veio a restrição — nunca sugere que o acervo foi varrido
        # (ADR-006 item 5: honestidade epistêmica; ADR-007: sem fallback
        # global). Toda variante traz motivo + ação de recuperação.
        # R6 (pós-freeze 20/12/2026): se o índice FTS tem documentos, não
        # declarar "fora dos documentos". Usar _tem_documentos_no_escopo para
        # distinguir "nenhum documento indexado" de "query não corresponde".
        if busca_falhou:
            # Etapa falhou (busca no acervo): motivo nos logs; aqui, só a
            # mensagem amigável com o que o aluno pode fazer.
            texto = (
                "Não consegui consultar o acervo agora — a falha foi na "
                "etapa de busca (o motivo está nos logs). Tente novamente "
                "em instantes ou reformule a pergunta.\n\n"
                f"{resposta.texto}"
            )
        elif escopo_professor:
            texto = (
                "Os materiais do professor ativo não retornaram trechos para "
                "esta pergunta; a resposta abaixo vem do modelo, sem citação "
                "de fonte. Reformule a pergunta com outras palavras ou "
                "vincule mais materiais ao professor na área de Professores."
                f"\n\n{resposta.texto}"
            )
        elif document_ids is not None:
            # As fontes foram selecionadas mas não retornaram trechos.
            # R6: se há documentos no índice (mesmo que esta query não
            # tenha correspondido), indicar que materiais existem.
            if _tem_documentos_no_escopo(db, document_ids, professor):
                texto = (
                    "A busca não retornou trechos para esta pergunta no "
                    "acervo atual — há materiais indexados, mas a consulta "
                    "não encontrou correspondência. Reformule a pergunta "
                    "com outras palavras ou ajuste os filtros de busca.\n\n"
                    f"{resposta.texto}"
                )
            else:
                texto = (
                    "Sem trechos na seleção: as fontes mencionadas não possuem "
                    "documentos indexados no acervo. Confira os IDs das fontes "
                    "mencionadas ou remova a seleção para buscar no acervo do "
                    "professor ativo.\n\n"
                    f"{resposta.texto}"
                )
        elif not _tem_documentos_no_escopo(db, document_ids, professor):
            # Nenhum documento no escopo global: mensagem honesta de
            # ausência de acervo.
            texto = (
                "Nenhum documento do seu acervo foi recuperado para esta pergunta; "
                "a resposta abaixo vem do modelo, sem citação de fonte. "
                "Reformule a pergunta com outras palavras ou indexe mais "
                "documentos na área de Conhecimento.\n\n"
                f"{resposta.texto}"
            )
        else:
            # Há documentos no escopo global, mas a query não correspondeu.
            # R6: não declare "fora dos documentos". Indique que materiais
            # existem mas a correspondência não foi encontrada.
            texto = (
                "A busca não retornou trechos para esta pergunta no "
                "acervo atual — há materiais indexados, mas a consulta "
                "não encontrou correspondência. Reformule a pergunta "
                "com outras palavras ou ajuste os filtros de busca.\n\n"
                f"{resposta.texto}"
            )
        status: StatusConversa = "sem_documentos"
    else:
        texto = resposta.texto
        status = "ok"

    return RespostaConversa(
        pergunta=pergunta,
        resposta=texto,
        status=status,
        fontes=fontes,
        consultou_documentos=consultou,
        provedor=resposta.provedor,
        modelo=resposta.modelo,
        tokens=(resposta.tokens_entrada or 0) + (resposta.tokens_saida or 0),
        latencia_ms=resposta.latencia_ms,
    )


def _mensagem_de_falha(status: StatusConversa, detalhe: str) -> str:
    """Texto exibido ao aluno quando a geração não aconteceu."""
    if status == "sem_provedor":
        return (
            "O Professor está sem provedor de IA configurado, então não posso "
            "gerar uma resposta agora.\n\n"
            f"{detalhe}"
        )
    return (
        "Não consegui responder agora — a falha foi na etapa de geração "
        "(o motivo está nos logs). Tente novamente em instantes; se persistir, "
        "confira a configuração de provedores no `.env` (adicione a chave que "
        f"faltar) e reinicie a interface.\n\n{detalhe}"
    )


def resposta_para_json(resposta: RespostaConversa) -> dict:
    """Serialização usada pelo CLI (`--json`) e pela interface."""
    return {
        "pergunta": resposta.pergunta,
        "resposta": resposta.resposta,
        "status": resposta.status,
        "consultou_documentos": resposta.consultou_documentos,
        "detalhe": resposta.detalhe,
        "provedor": resposta.provedor,
        "modelo": resposta.modelo,
        "tokens": resposta.tokens,
        "latencia_ms": resposta.latencia_ms,
        "fontes": [
            {
                "documento": f.documento,
                "pagina_inicio": f.pagina_inicio,
                "pagina_fim": f.pagina_fim,
                "trecho": f.trecho,
            }
            for f in resposta.fontes
        ],
    }
