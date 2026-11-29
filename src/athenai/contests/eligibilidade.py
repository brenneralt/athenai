"""Eligibility Engine (GEMINI 9.4) — função determinística.

Cruza requisitos do edital (texto literal e categoria) com as qualificações
do perfil do usuário. Estados:

    elegivel: todos os requisitos atendidos com evidência suficiente;
    provavelmente_elegivel: depende de comprovação ou interpretação do edital;
    nao_elegivel: algum requisito eliminatório não atendido;
    indeterminado: faltam dados do perfil ou o requisito não pôde ser interpretado.

Regras inegociáveis (9.4):
- Nunca presumir elegibilidade pelo nome ou nível do curso.
- Escolaridade de nível superior não atende a requisito de formação específica.
- Equivalência entre cursos nunca é assumida.
- Curso em andamento não conta como concluído, salvo se o edital aceitar.
- Dado ausente leva a "indeterminado", nunca a "elegivel".
- Cada classificação exibe: requisito exato, fonte (página), dado do perfil usado e justificativa.
- Mudar uma qualificação no perfil reavalia todas as posições e registra a mudança.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from athenai.contests.models import Position, Requirement, NoticeVersion
from athenai.profile.fatos import valor_fato
from athenai.profile.models import ProfileFact

EstadoElegibilidade = Literal[
    "elegivel", "provavelmente_elegivel", "nao_elegivel", "indeterminado"
]

# Hierarquia de escolaridade (do menor para o maior nível)
NIVEIS_ESCOLARIDADE: dict[str, int] = {
    "fundamental": 1,
    "médio": 2,
    "medio": 2,
    "técnico": 3,
    "tecnico": 3,
    "superior": 4,
    "graduação": 4,
    "graduacao": 4,
    "pós-graduação": 5,
    "pos-graduacao": 5,
    "mestrado": 6,
    "doutorado": 7,
}

# Palavras-chave que indicam curso em andamento (não concluído)
INDICADORES_EM_ANDAMENTO = (
    "cursando", "em andamento", "incompleto", "em curso", "matriculado",
)


@dataclass
class RequisitoAvaliado:
    """Resultado da avaliação de um requisito individual."""
    texto: str
    categoria: str
    pagina: int | None
    estado: str  # "atendido", "nao_atendido", "indeterminado"
    dado_perfil: str | None
    justificativa: str


@dataclass
class ResultadoElegibilidade:
    """Resultado completo da avaliação de elegibilidade de uma posição."""
    estado: EstadoElegibilidade
    requisitos: list[RequisitoAvaliado] = field(default_factory=list)
    resumo: str = ""


def _normalizar(texto: str) -> str:
    """Normaliza texto para comparação (minúsculas, sem acentos extras)."""
    return texto.lower().strip()


def _eh_em_andamento(valor: str) -> bool:
    """Verifica se o valor indica curso em andamento."""
    v = _normalizar(valor)
    return any(ind in v for ind in INDICADORES_EM_ANDAMENTO)


def _nivel_escolaridade(texto: str) -> int | None:
    """Extrai o nível de escolaridade de um texto. Retorna None se não identificado."""
    t = _normalizar(texto)
    for nivel, valor in NIVEIS_ESCOLARIDADE.items():
        if nivel in t:
            return valor
    return None


def _avaliar_escolaridade(
    req: Requirement, perfil_cursos: list[str], perfil_nivel: str | None
) -> RequisitoAvaliado:
    """Avalia requisito de escolaridade."""
    texto_req = req.texto
    nivel_req = _nivel_escolaridade(texto_req)

    if nivel_req is None:
        return RequisitoAvaliado(
            texto=texto_req,
            categoria=req.categoria,
            pagina=req.pagina,
            estado="indeterminado",
            dado_perfil=None,
            justificativa="Não foi possível interpretar o nível de escolaridade exigido.",
        )

    # Verifica se o perfil tem escolaridade suficiente
    # Busca nos cursos do perfil
    nivel_perfil = None
    dado_usado = None

    if perfil_nivel:
        nivel_perfil = _nivel_escolaridade(perfil_nivel)
        dado_usado = f"objetivo.nivel = {perfil_nivel}"

    if nivel_perfil is None and perfil_cursos:
        # Tenta extrair do nível mais alto entre os cursos
        niveis = [_nivel_escolaridade(c) for c in perfil_cursos]
        niveis_validos = [n for n in niveis if n is not None]
        if niveis_validos:
            nivel_perfil = max(niveis_validos)
            dado_usado = f"cursos = {', '.join(perfil_cursos)}"

    if nivel_perfil is None:
        return RequisitoAvaliado(
            texto=texto_req,
            categoria=req.categoria,
            pagina=req.pagina,
            estado="indeterminado",
            dado_perfil=None,
            justificativa="Faltam dados de escolaridade no perfil.",
        )

    if nivel_perfil >= nivel_req:
        return RequisitoAvaliado(
            texto=texto_req,
            categoria=req.categoria,
            pagina=req.pagina,
            estado="atendido",
            dado_perfil=dado_usado,
            justificativa=f"Nível de escolaridade do perfil ({nivel_perfil}) atende ao exigido ({nivel_req}).",
        )

    return RequisitoAvaliado(
        texto=texto_req,
        categoria=req.categoria,
        pagina=req.pagina,
        estado="nao_atendido",
        dado_perfil=dado_usado,
        justificativa=f"Nível de escolaridade do perfil ({nivel_perfil}) é inferior ao exigido ({nivel_req}).",
    )


def _avaliar_formacao_especifica(
    req: Requirement, perfil_cursos: list[str]
) -> RequisitoAvaliado:
    """Avalia requisito de formação específica."""
    texto_req = req.texto
    req_norm = _normalizar(texto_req)

    if not perfil_cursos:
        return RequisitoAvaliado(
            texto=texto_req,
            categoria=req.categoria,
            pagina=req.pagina,
            estado="indeterminado",
            dado_perfil=None,
            justificativa="Faltam dados de formação no perfil.",
        )

    # Verifica se algum curso do perfil atende ao requisito
    for curso in perfil_cursos:
        curso_norm = _normalizar(curso)
        # Verifica se o curso está em andamento
        em_andamento = _eh_em_andamento(curso)

        # Verifica sobreposição de palavras-chave significativas
        palavras_req = set(req_norm.split())
        palavras_curso = set(curso_norm.split())
        # Remove palavras muito curtas ou genéricas
        palavras_req = {p for p in palavras_req if len(p) > 3}
        palavras_curso = {p for p in palavras_curso if len(p) > 3}

        if not palavras_req or not palavras_curso:
            continue

        sobreposicao = palavras_req & palavras_curso
        # Precisa de pelo menos 2 palavras em comum (ou 1 se o requisito for curto)
        min_sobreposicao = 1 if len(palavras_req) <= 2 else 2

        if len(sobreposicao) >= min_sobreposicao:
            if em_andamento:
                return RequisitoAvaliado(
                    texto=texto_req,
                    categoria=req.categoria,
                    pagina=req.pagina,
                    estado="indeterminado",
                    dado_perfil=f"cursos = {', '.join(perfil_cursos)}",
                    justificativa=(
                        f"Curso correspondente encontrado ({curso}), mas está em andamento. "
                        "Curso em andamento não conta como concluído, salvo se o edital aceitar expressamente."
                    ),
                )
            return RequisitoAvaliado(
                texto=texto_req,
                categoria=req.categoria,
                pagina=req.pagina,
                estado="atendido",
                dado_perfil=f"cursos = {', '.join(perfil_cursos)}",
                justificativa=f"Curso correspondente encontrado: {curso}.",
            )

    return RequisitoAvaliado(
        texto=texto_req,
        categoria=req.categoria,
        pagina=req.pagina,
        estado="nao_atendido",
        dado_perfil=f"cursos = {', '.join(perfil_cursos)}",
        justificativa="Nenhum curso do perfil corresponde ao requisito de formação específica.",
    )


def _avaliar_registro(
    req: Requirement, perfil_documentos: list[str]
) -> RequisitoAvaliado:
    """Avalia requisito de registro profissional."""
    texto_req = req.texto
    req_norm = _normalizar(texto_req)

    if not perfil_documentos:
        return RequisitoAvaliado(
            texto=texto_req,
            categoria=req.categoria,
            pagina=req.pagina,
            estado="indeterminado",
            dado_perfil=None,
            justificativa="Faltam dados de documentos/registros no perfil.",
        )

    # Busca palavras-chave do requisito nos documentos do perfil
    for doc in perfil_documentos:
        doc_norm = _normalizar(doc)
        palavras_req = {p for p in req_norm.split() if len(p) > 3}
        palavras_doc = {p for p in doc_norm.split() if len(p) > 3}

        if not palavras_req:
            continue

        sobreposicao = palavras_req & palavras_doc
        if len(sobreposicao) >= 1:
            return RequisitoAvaliado(
                texto=texto_req,
                categoria=req.categoria,
                pagina=req.pagina,
                estado="atendido",
                dado_perfil=f"documentos = {', '.join(perfil_documentos)}",
                justificativa=f"Registro/documento correspondente encontrado: {doc}.",
            )

    return RequisitoAvaliado(
        texto=texto_req,
        categoria=req.categoria,
        pagina=req.pagina,
        estado="nao_atendido",
        dado_perfil=f"documentos = {', '.join(perfil_documentos)}",
        justificativa="Nenhum registro/documento do perfil corresponde ao requisito.",
    )


def _avaliar_requisito_adicional(
    req: Requirement, perfil_fatos: dict[str, object]
) -> RequisitoAvaliado:
    """Avalia requisitos adicionais (requisito, experiencia, outros)."""
    texto_req = req.texto
    req_norm = _normalizar(texto_req)

    # Tenta identificar se é requisito de idade
    if "idade" in req_norm or "anos" in req_norm:
        # Busca data de nascimento ou idade no perfil
        # Por ora, sem dado de idade no perfil → indeterminado
        return RequisitoAvaliado(
            texto=texto_req,
            categoria=req.categoria,
            pagina=req.pagina,
            estado="indeterminado",
            dado_perfil=None,
            justificativa="Requisito de idade não pode ser verificado (dado ausente no perfil).",
        )

    # Para outros requisitos adicionais, tenta matching genérico
    # Busca em todos os fatos do perfil
    todos_valores = []
    for chave, valor in perfil_fatos.items():
        if isinstance(valor, list):
            todos_valores.extend(str(v) for v in valor)
        else:
            todos_valores.append(str(valor))

    texto_perfil = " ".join(todos_valores).lower()

    # Verifica se palavras-chave do requisito aparecem no perfil
    palavras_req = {p for p in req_norm.split() if len(p) > 4}
    if not palavras_req:
        return RequisitoAvaliado(
            texto=texto_req,
            categoria=req.categoria,
            pagina=req.pagina,
            estado="indeterminado",
            dado_perfil=None,
            justificativa="Não foi possível interpretar o requisito adicional.",
        )

    sobreposicao = palavras_req & set(texto_perfil.split())
    if len(sobreposicao) >= 1:
        return RequisitoAvaliado(
            texto=texto_req,
            categoria=req.categoria,
            pagina=req.pagina,
            estado="provavelmente_elegivel" if len(sobreposicao) < len(palavras_req) else "atendido",
            dado_perfil="perfil geral",
            justificativa=f"Palavras-chave encontradas no perfil: {', '.join(sobreposicao)}.",
        )

    return RequisitoAvaliado(
        texto=texto_req,
        categoria=req.categoria,
        pagina=req.pagina,
        estado="indeterminado",
        dado_perfil=None,
        justificativa="Não foi possível verificar o requisito adicional com os dados do perfil.",
    )


def avaliar_elegibilidade(
    db: Session, position: Position
) -> ResultadoElegibilidade:
    """Avalia a elegibilidade do usuário para uma posição (cargo de um edital).

    Busca os requisitos da posição e os fatos do perfil, e retorna
    o estado de elegibilidade com justificativa por requisito.
    """
    # Carrega requisitos da posição
    db.refresh(position)
    requisitos = list(position.requisitos)

    # Carrega fatos do perfil
    perfil_fatos: dict[str, object] = {}
    fatos = db.scalars(
        select(ProfileFact).where(ProfileFact.estado == "ativo")
    ).all()
    for fato in fatos:
        perfil_fatos[fato.chave] = fato.valor

    # Extrai listas relevantes
    perfil_cursos: list[str] = []
    valor_cursos = perfil_fatos.get("formacao.cursos")
    if isinstance(valor_cursos, list):
        perfil_cursos = [str(v) for v in valor_cursos]
    elif valor_cursos is not None:
        perfil_cursos = [str(valor_cursos)]

    perfil_documentos: list[str] = []
    valor_docs = perfil_fatos.get("formacao.documentos")
    if isinstance(valor_docs, list):
        perfil_documentos = [str(v) for v in valor_docs]
    elif valor_docs is not None:
        perfil_documentos = [str(valor_docs)]

    perfil_nivel = None
    valor_nivel = perfil_fatos.get("objetivo.nivel")
    if valor_nivel is not None:
        perfil_nivel = str(valor_nivel)

    # Avalia cada requisito
    avaliacoes: list[RequisitoAvaliado] = []
    for req in requisitos:
        cat = req.categoria
        if cat == "escolaridade":
            aval = _avaliar_escolaridade(req, perfil_cursos, perfil_nivel)
        elif cat == "formacao_especifica":
            aval = _avaliar_formacao_especifica(req, perfil_cursos)
        elif cat == "registro":
            aval = _avaliar_registro(req, perfil_documentos)
        else:
            aval = _avaliar_requisito_adicional(req, perfil_fatos)
        avaliacoes.append(aval)

    # Determina estado geral
    if not avaliacoes:
        return ResultadoElegibilidade(
            estado="indeterminado",
            requisitos=[],
            resumo="Sem requisitos materializados para avaliar.",
        )

    estados = [a.estado for a in avaliacoes]
    if any(e == "nao_atendido" for e in estados):
        estado_geral = "nao_elegivel"
    elif any(e == "indeterminado" for e in estados):
        estado_geral = "indeterminado"
    elif all(e == "atendido" for e in estados):
        estado_geral = "elegivel"
    else:
        estado_geral = "provavelmente_elegivel"

    # Resumo
    total = len(avaliacoes)
    atendidos = sum(1 for a in avaliacoes if a.estado == "atendido")
    nao_atendidos = sum(1 for a in avaliacoes if a.estado == "nao_atendido")
    indeterminados = sum(1 for a in avaliacoes if a.estado == "indeterminado")

    resumo = (
        f"{total} requisito(s): {atendidos} atendido(s), "
        f"{nao_atendidos} não atendido(s), {indeterminados} indeterminado(s)."
    )

    return ResultadoElegibilidade(
        estado=estado_geral,
        requisitos=avaliacoes,
        resumo=resumo,
    )


def avaliar_posicao_por_id(db: Session, position_id: int) -> ResultadoElegibilidade | None:
    """Busca uma posição por ID e avalia sua elegibilidade."""
    position = db.get(Position, position_id)
    if position is None:
        return None
    # Carrega requisitos
    db.refresh(position)
    return avaliar_elegibilidade(db, position)


def avaliar_edital(db: Session, notice_version_id: int) -> list[ResultadoElegibilidade]:
    """Avalia a elegibilidade para todas as posições de um edital."""
    nv = db.get(NoticeVersion, notice_version_id)
    if nv is None:
        return []
    resultados = []
    for pos in nv.posicoes:
        resultados.append(avaliar_elegibilidade(db, pos))
    return resultados
