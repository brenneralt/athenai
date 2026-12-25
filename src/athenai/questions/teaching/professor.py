"""Professor adaptativo (Fase 3b/4, GEMINI 10.4, 12).

Escala de assistência, modos de ensino, correção adaptativa,
estimativas de domínio e retenção.

Regra: conteúdo sempre fundamentado com referências verificáveis do Knowledge Engine.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Callable, Literal, Optional

from pydantic import BaseModel, field_validator

from athenai.questions.models import (
    Question,
    Attempt,
    ErrorAnalysis,
    StudyDifficulty,
    NIVEL_ASSISTENCIA,
    NivelAssistencia,
    DiagnosticItem,
    SpacedRepetitionCard,
)
from athenai.questions.tentativas import (
    calcular_desempenho_por_disciplina,
    registrar_revisao,
    obter_revisoes_pendentes,
)
from athenai.contests.planejamento import (
    ParametrosPlanejamento,
    _buscar_dominio_por_disciplina,
)


ModeEnsino = Literal[
    "explicacao_direta",      # explicação direta com fonte
    "pistas_progressivas",    # pistas graduais
    "resolucao_guiada",       # resolução passo a passo
    "tentativa_independente", # tentativa com feedback posterior
    "revisao",                # revisão espacial
    "simulado",               # modos de simulado
]


@dataclass
class ProfessorContext:
    """Contexto para interação do professor adaptativo."""
    edital_chave: str
    disciplinas: list[str] = field(default_factory=list)
    prioridades: dict[str, float] = field(default_factory=dict)  # disciplina -> prioridade (0-1)
    dominio_medido: dict[str, float] = field(default_factory=dict)  # disciplina -> 0-1
    data_atual: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    plano_assunto: str | None = None  # assunto atual no plano
    questao_alvo: Question | None = None
    niveis_assistencia_usados: dict[str, int] = field(default_factory=dict)  # disciplina -> contagem


@dataclass
class RespostaProfessor:
    """Resposta do professor com meta, explicação e referência."""
    mensagem: str
    nivel_assistencia: NivelAssistencia
    fontes: list[dict[str, str]]  # [{"documento": "...", "pagina": "...", "trecho": "..."}]
    proxima_acao: Literal["continuar", "tentar_independente", "marcar_correto", "revisar"]
    sugestao_proxima_questao: Optional[int] = None


@dataclass
class AulaEstruturada:
    """Aula estruturada: teoria + exemplos + prática."""
    disciplina: str
    assunto: str
    teoria: str
    exemplos: list[dict[str, str]]  # [{"enunciado": "...", "gabarito": "...", "explicacao": "..."}]
    exercicios: list[int]  # IDs de questões sugeridas
    fontes: list[dict[str, str]]


@dataclass
class DesafioDeliberado:
    """Desafio deliberado configurável (GEMINI 10.4, 12)."""
    questao_id: int
    tipo: Literal["tentar_antes", "variaçao", "inversao", "sem_pista"]
    descricao: str
    objetivo: str  # ex.: "praticar aplicação sem ajuda", "testar transferência"
    configuravel: bool = True


@dataclass
class DependenciaAjuda:
    """Indicador de dependência de ajuda por habilidade (GEMINI 10.4, 12)."""
    disciplina: str
    assunto: str
    total_tentativas: int
    com_ajuda: int  # níveis 1-4
    sem_ajuda: int  # níveis 5-6
    taxa_sem_ajuda: float
    tendencia: Literal["aumentando", "estavel", "diminuindo"]
    recomendacao: str  # ex.: "reduzir ajuda gradualmente", "manter suporte"


def _encontrar_fontes_para_assunto(
    edital_chave: str,
    disciplina: str,
    assunto: str,
    limite: int = 3,
    buscar_fn: Callable[[str, str, str, int], list] | None = None,
) -> list:
    """Busca fontes verificáveis no Knowledge Engine para um assunto.
    
    Args:
        edital_chave: Chave do edital
        disciplina: Nome da disciplina
        assunto: Nome do assunto
        limite: Número máximo de resultados
        buscar_fn: Função opcional de busca (para injeção de dependência/testes).
                   Se None, NENHUMA busca é feita — o chamador deve informar
                   isso ao usuário (GEMINI 4.7); o CLI do Professor sempre
                   fornece a busca real do Knowledge Engine.
    """
    if buscar_fn is None:
        return []

    return buscar_fn(edital_chave, disciplina, assunto, limite)


def gerar_explicacao(
    contexto: ProfessorContext,
    questao: Question,
    passo: int = 1,
    buscar_fn: Callable[[str, str, str, int], list] | None = None,
) -> RespostaProfessor:
    """Gera explicação direta com fonte verificável (nível 1 - demonstracao)."""
    fontes = _encontrar_fontes_para_assunto(
        contexto.edital_chave,
        questao.disciplina,
        questao.assunto,
        buscar_fn=buscar_fn,
    )
    
    if fontes:
        fontes_formatted = [
            {
                "documento": f.documento,
                "pagina": f.pagina,
                "trecho": f.trecho[:200] + "..." if len(f.trecho) > 200 else f.trecho,
            }
            for f in fontes
        ]
        fonte_str = f"\n\nFonte: {fontes[0].documento}, pág. {fontes[0].pagina}"
    else:
        fontes_formatted = []
        fonte_str = "\n\nNota: sem fonte direta no Knowledge Engine; consulte material complementar."
    
    explicacao = f"""{questao.enunciado}

Gabarito: {questao.gabarito}

Análise da questão:
- Disciplina: {questao.disciplina}
- Assunto: {questao.assunto}
- Tipo de questão: verdadeiro/falso, alternativa múltipla, etc.

Solução passo a passo:
1. Identifique o conceito envolvido
2. Aplique a regra correspondente
3. Verifique a resposta alternativa correta {fonte_str}"""
    
    return RespostaProfessor(
        mensagem=explicacao,
        nivel_assistencia="demonstracao",
        fontes=fontes_formatted,
        proxima_acao="continuar",
    )


def gerar_pista_progresiva(
    contexto: ProfessorContext,
    questao: Question,
    nível: int = 1,
    buscar_fn: Callable[[str, str, str, int], list] | None = None,
) -> RespostaProfessor:
    """Gera pista progressiva (níveis 2-3 da escala de assistência)."""
    fontes = _encontrar_fontes_para_assunto(
        contexto.edital_chave,
        questao.disciplina,
        questao.assunto,
        buscar_fn=buscar_fn,
    )
    
    fontes_formatted = [
        {
            "documento": f.documento,
            "pagina": f.pagina,
            "trecho": f.trecho[:150] + "..." if len(f.trecho) > 150 else f.trecho,
        }
        for f in fontes[:2]
    ]
    
    if nível == 1:
        pista = f"Pista 1: Observe a estrutura do enunciado. A questão envolve **{questao.assunto}** na disciplina de **{questao.disciplina}**."
        proxima_acao = "continuar"
        nivel_assistencia: NivelAssistencia = "pistas"
    elif nível == 2:
        pista = f"Pista 2: Para {questao.disciplina}, foque na aplicação da regra. Verifique se há conceito ou operação matemática envolvido."
        proxima_acao = "continuar"
        nivel_assistencia = "pistas"
    else:
        pista = f"Pista final: O gabarito correto é {questao.gabarito}. Revise o conceito para próximas questões."
        proxima_acao = "marcar_correto"
        nivel_assistencia = "pistas"
    
    fonte_str = ""
    if fontes:
        fonte_str = f"\n\nReferência: {fontes[0].documento}, pág. {fontes[0].pagina}"
    
    return RespostaProfessor(
        mensagem=pista + fonte_str,
        nivel_assistencia=nivel_assistencia,
        fontes=fontes_formatted,
        proxima_acao=proxima_acao,
    )


def corrigir_com_feedback(
    contexto: ProfessorContext,
    questao: Question,
    resposta_usuario: str,
    attempt: Attempt | None = None,
    buscar_fn: Callable[[str, str, str, int], list] | None = None,
) -> RespostaProfessor:
    """Corrige com feedback adaptativo (nível 5-6, independente/avaliacao)."""
    acertou = resposta_usuario.upper() == questao.gabarito
    
    # Atualizar contexto de níveis de assistência usados
    disc = questao.disciplina.lower()
    contexto.niveis_assistencia_usados[disc] = contexto.niveis_assistencia_usados.get(disc, 0) + 1
    
    if acertou:
        mensagem = f"🎉 **Correto!** A resposta {resposta_usuario.upper()} está alinhada ao gabarito."
        proxima_acao = "continuar"
        nivel_assistencia: NivelAssistencia = "independente"
    else:
        # Feedback de erro com análise
        if attempt and attempt.erro:
            causa = attempt.erro.causa
            observacao = f" Categoria de erro: **{causa.replace('_', ' ').title()}**."
        else:
            causa = "desconhecimento"
            observacao = ""
        
        mensagem = f"❌ **Incorreto.** A resposta {resposta_usuario.upper()} não está correta.{observacao} O gabarito é {questao.gabarito}.\\n"
        proxima_acao = "explicacao_direta"
        nivel_assistencia = "independente"
    
    # Fontes sempre buscadas
    fontes = _encontrar_fontes_para_assunto(
        contexto.edital_chave,
        questao.disciplina,
        questao.assunto,
        buscar_fn=buscar_fn,
    )
    
    fontes_formatted = [
        {
            "documento": f.documento,
            "pagina": f.pagina,
            "trecho": f.trecho[:150],
        }
        for f in fontes[:2]
    ]
    
    # Falha honesta (GEMINI 4.7, 10.4): sem fonte recuperada, NUNCA simular
    # documento do Knowledge Engine — o motivo precisa distinguir
    # "nada foi consultado" de "a busca rodou e não achou nada".
    if not fontes_formatted:
        if buscar_fn is None:
            motivo = (
                "Nenhuma busca no Knowledge Engine foi configurada, "
                "então nenhuma fonte foi consultada."
            )
        else:
            motivo = (
                f"A busca no acervo foi executada para "
                f"\"{questao.disciplina} — {questao.assunto}\" e não retornou "
                "nenhum trecho (sem documentos para este assunto ou falha de "
                "consulta — o motivo, se houve, está nos logs). Indexe material "
                "na área de Conhecimento para ter referência verificável."
            )
        mensagem += f"\n\n*Sem fonte direta no Knowledge Engine. {motivo}*"

    return RespostaProfessor(
        mensagem=mensagem,
        nivel_assistencia=nivel_assistencia,
        fontes=fontes_formatted,
        proxima_acao=proxima_acao,
    )


def estimar_dominio_habilidade(
    contexto: ProfessorContext,
    disciplina: str,
    limite_attempt: int = 10,
) -> dict[str, float]:
    """Estimativa de domínio por habilidade (GEXINI 10.3).
    
    Usa taxa de acerto independente recente, ponderada.
    Fase 1: estimativa simples (taxa de acerto).
    Fase 2: pode incluir Bayesian Knowledge Tracing.
    """
    dominios = dict(contexto.dominio_medido)
    
    # Se não tem domínio medido do contexto, buscar do banco
    if not dominios.get(disciplina.lower()):
        # Busca via função do planejamento
        pass
    
    taxa = dominios.get(disciplina.lower(), 0.5)  # default baixo
    
    # Ajuste por número de tentativas (confiança na estimativa)
    # Soma os valores (contagens) para a disciplina, não apenas chaves
    num_tentativas = sum(
        v for k, v in contexto.niveis_assistencia_usados.items() 
        if k == disciplina.lower()
    )
    
    # Se poucas tentativas, confiança baixa
    if num_tentativas < 3:
        confianca = 0.3
    else:
        confianca = min(num_tentativas / 10, 0.9)
    
    return {
        "dominio": taxa,
        "confianca": confianca,
        "num_tentativas": num_tentativas,
    }


# =============================================================================
# Professor avançado — GEMINI 12
# =============================================================================

def gerar_aula_estruturada(
    contexto: ProfessorContext,
    disciplina: str,
    assunto: str,
    buscar_fn: Callable[[str, str, str, int], list] | None = None,
    db: object | None = None,
) -> AulaEstruturada:
    """Gera aula estruturada: teoria + exemplos resolvidos + exercícios sugeridos.
    
    Usa o Knowledge Engine (via buscar_fn) para fundamentar a teoria com fontes.
    Se db for fornecido, busca questões do banco para exemplos/exercícios.
    """
    fontes = _encontrar_fontes_para_assunto(
        contexto.edital_chave,
        disciplina,
        assunto,
        buscar_fn=buscar_fn,
    )
    
    fontes_formatted = [
        {
            "documento": f.documento,
            "pagina": f.pagina,
            "trecho": f.trecho[:200] + "..." if len(f.trecho) > 200 else f.trecho,
        }
        for f in fontes[:3]
    ]
    
    # Teoria baseada nas fontes encontradas
    if fontes:
        teoria = (
            f"# {disciplina} — {assunto}\n\n"
            f"## Conceito fundamental\n"
            f"{fontes[0].trecho[:300]}...\n\n"
            f"## Princípios-chave\n"
            f"1. Identifique o tipo de questão e o conceito envolvido\n"
            f"2. Aplique a regra ou fórmula correspondente\n"
            f"3. Verifique a coerência da resposta\n\n"
            f"**Fonte principal:** {fontes[0].documento}, pág. {fontes[0].pagina}"
        )
    else:
        # Falha honesta (GEMINI 4.7, 10.4): o motivo precisa distinguir
        # "nada foi consultado" de "a busca rodou e não achou nada".
        if buscar_fn is None:
            motivo = (
                "Nenhuma busca no Knowledge Engine foi configurada para esta "
                "aula, então nenhuma fonte foi consultada."
            )
        else:
            motivo = (
                f"A busca no acervo foi executada para \"{disciplina} — {assunto}\" "
                "e não retornou nenhum trecho (sem documentos para este assunto "
                "ou falha de consulta — o motivo, se houve, está nos logs). "
                "Indexe material na área de Conhecimento para ter aula com "
                "referência verificável."
            )
        teoria = (
            f"# {disciplina} — {assunto}\n\n"
            f"## Conceito fundamental\n"
            f"Consulte o material de estudo para a teoria completa.\n\n"
            f"## Princípios-chave\n"
            f"1. Identifique o tipo de questão e o conceito envolvido\n"
            f"2. Aplique a regra ou fórmula correspondente\n"
            f"3. Verifique a coerência da resposta\n\n"
            f"*Sem fonte direta no Knowledge Engine. {motivo}*"
        )
    
    # Buscar questões do banco para exemplos/exercícios se db disponível
    exemplos = []
    exercicios = []
    if db is not None:
        from sqlalchemy import select
        from athenai.questions.models import Question
        
        stmt = select(Question).where(
            Question.disciplina == disciplina,
            Question.assunto == assunto
        ).limit(5)
        questoes = list(db.execute(stmt).scalars())
        
        for i, q in enumerate(questoes):
            if i < 2:
                exemplos.append({
                    "enunciado": q.enunciado[:200],
                    "gabarito": q.gabarito,
                    "explicacao": f"Questão {q.id} ({q.banca}/{q.ano}) - {q.assunto}"
                })
            else:
                exercicios.append(q.id)
    
    return AulaEstruturada(
        disciplina=disciplina,
        assunto=assunto,
        teoria=teoria,
        exemplos=exemplos,
        exercicios=exercicios,
        fontes=fontes_formatted,
    )


def gerar_resolucao_guiada(
    contexto: ProfessorContext,
    questao: Question,
    buscar_fn: Callable[[str, str, str, int], list] | None = None,
) -> RespostaProfessor:
    """Gera resolução guiada passo a passo (nível 4 - tentativa_guiada).
    
    Diferente de explicação direta: guia o aluno a chegar à resposta,
    não dá a resposta pronta. Cada passo é uma micro-pista.
    """
    fontes = _encontrar_fontes_para_assunto(
        contexto.edital_chave,
        questao.disciplina,
        questao.assunto,
        buscar_fn=buscar_fn,
    )
    
    fontes_formatted = [
        {
            "documento": f.documento,
            "pagina": f.pagina,
            "trecho": f.trecho[:150],
        }
        for f in fontes[:2]
    ]
    
    passos = [
        f"Passo 1 — Identifique o assunto: **{questao.assunto}** ({questao.disciplina}).",
        f"Passo 2 — Leia o enunciado e destaque as palavras-chave.",
        f"Passo 3 — Qual conceito ou regra se aplica aqui?",
        f"Passo 4 — Aplique o conceito às alternativas.",
        f"Passo 5 — Confira se a resposta faz sentido no contexto.",
    ]
    
    mensagem = f"""{questao.enunciado}

Resolução guiada (tente resolver antes de ver o gabarito):

{chr(10).join(passos)}

---
Dica: se travou no passo 3, peça uma pista progressiva (nível 2).
Gabarito: {questao.gabarito}"""
    
    if fontes:
        mensagem += f"\n\nReferência: {fontes[0].documento}, pág. {fontes[0].pagina}"
    else:
        # Falha honesta (GEMINI 4.7, 10.4): distinguir "nada foi consultado"
        # de "a busca rodou e não achou nada" — nunca seguir em silêncio.
        if buscar_fn is None:
            motivo = (
                "Nenhuma busca no Knowledge Engine foi configurada para esta "
                "resolução, então nenhuma fonte foi consultada."
            )
        else:
            motivo = (
                f"A busca no acervo foi executada para "
                f"\"{questao.disciplina} — {questao.assunto}\" e não retornou "
                "nenhum trecho (sem documentos para este assunto ou falha de "
                "consulta — o motivo, se houve, está nos logs). Indexe material "
                "na área de Conhecimento para ter referência verificável."
            )
        mensagem += f"\n\n*Sem fonte direta no Knowledge Engine. {motivo}*\n"
    
    return RespostaProfessor(
        mensagem=mensagem,
        nivel_assistencia="tentativa_guiada",
        fontes=fontes_formatted,
        proxima_acao="tentar_independente",
    )


def propor_desafio_deliberado(
    contexto: ProfessorContext,
    questao: Question,
    tipo: Literal["tentar_antes", "variacao", "inversao", "sem_pista"] = "tentar_antes",
    db: object | None = None,
) -> DesafioDeliberado:
    """Propõe desafio deliberado configurável (GEMINI 10.4, 12).
    
    Tipos:
    - tentar_antes: tente resolver antes de ver explicação
    - variacao: questão similar com parâmetros alterados
    - inversao: dado o gabarito, explique por que está correto
    - sem_pista: resolva sem nenhuma assistência
    """
    objetivos = {
        "tentar_antes": "praticar autonomia na resolução inicial",
        "variacao": "testar transferência do conceito para situação similar",
        "inversao": "verificar compreensão profunda via explicação reversa",
        "sem_pista": "avaliar domínio real sem suporte",
    }
    
    descricoes = {
        "tentar_antes": (
            f"Resolva a questão {questao.id} ({questao.assunto}) "
            f"sem pedir explicação ou pistas. Só peça ajuda se travar."
        ),
        "variacao": (
            f"Crie uma variação da questão {questao.id} alterando o contexto "
            f"mas mantendo o mesmo conceito ({questao.assunto})."
        ),
        "inversao": (
            f"O gabarito da questão {questao.id} é {questao.gabarito}. "
            f"Explique passo a passo por que esta é a alternativa correta."
        ),
        "sem_pista": (
            f"Resolva a questão {questao.id} completamente sozinho. "
            f"Sem pistas, sem explicação prévia, sem consulta."
        ),
    }
    
    return DesafioDeliberado(
        questao_id=questao.id,
        tipo=tipo,
        descricao=descricoes[tipo],
        objetivo=objetivos[tipo],
        configuravel=True,
    )


def montar_resumo_historico(
    db: object | None,
    disciplina: str | None = None,
    assunto: str | None = None,
    *,
    max_chars: int = 2400,
) -> str:
    """Resumo SOMENTE-LEITURA do histórico existente, com rótulos epistêmicos.

    Não usa a fundação nova (snapshots/assertivas) nem estimativas legadas
    de domínio: trabalha sobre `Attempt`/`ErrorAnalysis`/cartões/
    dificuldades já registrados, sempre em contagens e datas — nunca em
    percentuais de "domínio". Seções:

    - FATOS REGISTRADOS: contagens por assistência, última atividade,
      sessões com tentativa, cartões vencidos no escopo.
    - PADRÕES OBSERVADOS (HIPÓTESES): causas de erro recorrentes,
      separando inferida de confirmada — linguagem de hipótese a verificar.
    - EVIDÊNCIA INSUFICIENTE: declarado quando há <3 tentativas
      independentes avaliadas no escopo.

    Sem tentativas no escopo (ou sem banco), retorna "" — nunca número
    inventado. Assistência registrada é condição da tentativa, não causa
    do resultado: nenhuma alegação causal é gerada aqui.
    """
    if db is None:
        return ""

    from collections import Counter

    from sqlalchemy import select

    stmt = (
        select(Attempt, Question)
        .join(Question, Attempt.question_id == Question.id)
        .order_by(Attempt.data, Attempt.id)
    )
    if disciplina:
        stmt = stmt.where(Question.disciplina == disciplina)
    if assunto:
        stmt = stmt.where(Question.assunto == assunto)
    linhas_banco = list(db.execute(stmt).all())  # type: ignore[attr-defined]
    if not linhas_banco:
        return ""

    independentes = {"independente", "avaliacao"}
    tentativas = [a for a, _q in linhas_banco]
    indep = [a for a in tentativas if a.nivel_assistencia in independentes]
    indep_avaliadas = [a for a in indep if a.acerto is not None]
    sessoes = {a.study_session_id for a in tentativas if a.study_session_id}

    escopo_parts = []
    if disciplina:
        escopo_parts.append(f"disciplina {disciplina}")
    if assunto:
        escopo_parts.append(f"assunto {assunto}")
    escopo = " / ".join(escopo_parts) if escopo_parts else "histórico geral"

    instrucao = (
        "INSTRUÇÃO SOBRE ESTE HISTÓRICO: cite fatos com contagens; trate "
        "padrões como hipóteses a testar com pergunta diagnóstica; se faltar "
        "evidência, declare; nunca afirme domínio comprovado nem causalidade "
        "(assistência é condição da tentativa, não causa do resultado)."
    )

    saida: list[str] = [
        "HISTÓRICO DE APRENDIZAGEM DO ALUNO (evidências já registradas):",
        "FATOS REGISTRADOS:",
        (
            f"- Escopo ({escopo}): {len(tentativas)} tentativa(s), "
            f"{len(indep)} independente(s)/avaliação e "
            f"{len(tentativas) - len(indep)} assistida(s); independentes "
            f"avaliadas: {sum(1 for a in indep_avaliadas if a.acerto)} acerto(s), "
            f"{sum(1 for a in indep_avaliadas if not a.acerto)} erro(s); "
            f"vinculadas a {len(sessoes)} sessão(ões) de estudo."
        ),
    ]

    ultima = tentativas[-1].data
    if ultima is not None:
        # O SQLite devolve datetime naive; comparar com `datetime.now(tz)` daria
        # TypeError (antes silenciado, fazendo a linha desaparecer). Mesma
        # normalização de `contests/ciclo._como_utc`.
        if ultima.tzinfo is None:
            ultima = ultima.replace(tzinfo=timezone.utc)
        else:
            ultima = ultima.astimezone(timezone.utc)
        dias = max(0, (datetime.now(timezone.utc) - ultima).days)
        saida.append(
            f"- Última tentativa registrada há {dias} dia(s) "
            f"({ultima.date()})."
        )

    if assunto is None:
        por_assunto: Counter = Counter()
        indep_por_assunto: Counter = Counter()
        for a, q in linhas_banco:
            por_assunto[q.assunto] += 1
            if a.nivel_assistencia in independentes and a.acerto is not None:
                indep_por_assunto[q.assunto] += 1
        principais = sorted(por_assunto.items(), key=lambda kv: (-kv[1], kv[0]))[:4]
        if principais:
            detalhe = "; ".join(
                f"{nome}: {total} tentativa(s)"
                for nome, total in principais
            )
            saida.append(f"- Assuntos mais registrados: {detalhe}.")

    # Cartões de revisão vencidos (vencimento registrado ≠ retenção provada).
    stmt_card = (
        select(SpacedRepetitionCard)
        .where(SpacedRepetitionCard.escopo_tipo == "assunto")
        .where(SpacedRepetitionCard.proxima_revisao <= date.today())
    )
    if disciplina and assunto:
        stmt_card = stmt_card.where(
            SpacedRepetitionCard.escopo_chave == f"assunto:{disciplina}:{assunto}"
        )
    elif disciplina:
        stmt_card = stmt_card.where(
            SpacedRepetitionCard.escopo_chave.startswith(f"assunto:{disciplina}:")
        )
    vencidos = len(list(db.execute(stmt_card).scalars()))  # type: ignore[attr-defined]
    if vencidos:
        saida.append(
            f"- Cartões de revisão vencidos no escopo: {vencidos} "
            "(vencimento registrado; não é prova de retenção)."
        )

    # Padrões de erro: hipótese, separando inferida de confirmada.
    stmt_erro = (
        select(ErrorAnalysis.causa, ErrorAnalysis.origem_causa)
        .join(Attempt, ErrorAnalysis.attempt_id == Attempt.id)
        .join(Question, ErrorAnalysis.question_id == Question.id)
    )
    if disciplina:
        stmt_erro = stmt_erro.where(Question.disciplina == disciplina)
    if assunto:
        stmt_erro = stmt_erro.where(Question.assunto == assunto)
    contagens: dict[str, Counter] = {}
    for causa, origem in db.execute(stmt_erro).all():  # type: ignore[attr-defined]
        contagens.setdefault(causa, Counter())[origem] += 1
    padroes = [
        (causa, cont)
        for causa, cont in contagens.items()
        if sum(cont.values()) >= 2
    ]
    if padroes:
        padroes.sort(key=lambda kv: (-sum(kv[1].values()), kv[0]))
        saida.append("PADRÕES OBSERVADOS (HIPÓTESES A VERIFICAR, NÃO DIAGNÓSTICO):")
        for causa, cont in padroes[:3]:
            partes = ", ".join(
                f"{cont[origem]} {origem}(s)"
                for origem in ("inferida", "confirmada")
                if cont.get(origem)
            ) + (
                f", {sum(cont.values()) - cont.get('inferida', 0) - cont.get('confirmada', 0)} sem origem"
                if sum(cont.values()) - cont.get("inferida", 0) - cont.get("confirmada", 0)
                else ""
            )
            saida.append(
                f"- Erros com causa provável {causa}: {sum(cont.values())} "
                f"({partes}) — hipótese a verificar, não diagnóstico."
            )

    # Dificuldades relatadas em sessão (texto do estudante/registro, não conclusão).
    stmt_dif = select(StudyDifficulty.motivo).order_by(
        StudyDifficulty.criado_em.desc(), StudyDifficulty.id.desc()
    )
    if disciplina:
        stmt_dif = stmt_dif.where(StudyDifficulty.disciplina_nome == disciplina)
    if assunto:
        stmt_dif = stmt_dif.where(StudyDifficulty.topico_texto == assunto)
    dificuldades = [
        " ".join(str(m).split())[:160]
        for (m,) in db.execute(stmt_dif.limit(3)).all()  # type: ignore[attr-defined]
        if str(m).strip()
    ]
    if dificuldades:
        saida.append("DIFICULDADES REGISTRADAS EM SESSÃO (relato, não diagnóstico):")
        saida.extend(f"- {d}" for d in dificuldades)

    # Fase 1 (fundação 0030): interpretação atual por competência, lida do
    # snapshot mais recente — rótulo explícito de interpretação revisável,
    # nunca misturada aos fatos acima. Sem tabelas/snapshots, nada entra.
    try:
        from athenai.questions.integracao_memoria import linhas_interpretacao

        assuntos_escopo = {q.assunto for _a, q in linhas_banco if q.assunto}
        interpretacao = linhas_interpretacao(db, assuntos_escopo)  # type: ignore[arg-type]
    except Exception:
        interpretacao = []
    if interpretacao:
        saida.append(
            "INTERPRETAÇÃO ATUAL POR COMPETÊNCIA (snapshots — interpretação revisável, não fato):"
        )
        saida.extend(interpretacao)

    if len(indep_avaliadas) < 3:
        saida.append(
            "EVIDÊNCIA INSUFICIENTE: menos de 3 tentativas independentes "
            f"avaliadas no escopo ({len(indep_avaliadas)}) — não afirme domínio "
            "nem dificuldade consolidada neste assunto."
        )

    # Truncamento com prioridade: NUNCA remover a declaração de evidência
    # insuficiente nem a instrução (senão um "não há dados" poderia virar
    # afirmação categórica de domínio só por corte de texto). Detalhes
    # opcionais (padrões/dificuldades) saem primeiro, em blocos inteiros.
    insuficiente = next(
        (linha for linha in saida if linha.startswith("EVIDÊNCIA INSUFICIENTE:")),
        None,
    )
    essenciais = [saida[0], saida[1]] + [
        linha
        for linha in saida[2:]
        if linha.startswith("- Escopo") or linha.startswith("- Última tentativa")
    ]
    opcionais = [
        linha
        for linha in saida[2:]
        if linha not in essenciais
        and not linha.startswith("EVIDÊNCIA INSUFICIENTE:")
        and linha != insuficiente
    ]
    blocos: list[list[str]] = []
    atual: list[str] | None = None
    for linha in opcionais:
        if (
            linha.startswith("PADRÕES OBSERVADOS")
            or linha.startswith("DIFICULDADES REGISTRADAS")
            or linha.startswith("INTERPRETAÇÃO ATUAL")
        ):
            atual = [linha]
            blocos.append(atual)
        elif linha.startswith("- ") and atual is not None and not atual[0].startswith("- "):
            atual.append(linha)
        else:
            blocos.append([linha])
            atual = None

    def _montar(selecionados: list[list[str]]) -> str:
        linhas = list(essenciais)
        if insuficiente:
            linhas.append(insuficiente)
        for bloco in selecionados:
            linhas.extend(bloco)
        linhas.append(instrucao)
        return "\n".join(linhas)

    selecionados: list[list[str]] = []
    for bloco in blocos:
        tentativa = selecionados + [bloco]
        if len(_montar(tentativa)) <= max_chars:
            selecionados = tentativa
    texto = _montar(selecionados)
    if len(texto) > max_chars:
        # Caso extremo: só os essenciais já excedem o limite. Encurta as
        # linhas de fatos, preservando íntegras a insuficiência e a instrução.
        fixos = ([insuficiente] if insuficiente else []) + [instrucao]
        espaco = max_chars - len("\n".join([saida[0], saida[1]] + fixos))
        fatos: list[str] = []
        for linha in essenciais[2:]:
            reste = espaco - sum(len(f) + 1 for f in fatos)
            if reste > 8:
                fatos.append(linha[: max(0, reste - 7)].rstrip() + " [...]")
        texto = "\n".join([saida[0], saida[1]] + fatos + fixos)
    return texto


def calcular_dependencia_ajuda(
    contexto: ProfessorContext,
    disciplina: str,
    assunto: str,
    db: object | None = None,
) -> DependenciaAjuda:
    """Calcula indicador de dependência de ajuda por habilidade (GEMINI 10.4, 12).
    
    Não é um índice universal: é por (disciplina, assunto).
    Serve para ajustar a ajuda, não para julgar o usuário.
    """
    # Buscar tentativas do banco se db disponível
    if db is not None:
        from sqlalchemy import select, func
        from athenai.questions.models import Attempt, Question
        
        stmt = (
            select(Attempt)
            .join(Question)
            .where(
                Question.disciplina == disciplina,
                Question.assunto == assunto,
                Attempt.nivel_assistencia.is_not(None),
            )
            .order_by(Attempt.data, Attempt.id)
        )
        tentativas = list(db.execute(stmt).scalars())
        
        total = len(tentativas)
        if total == 0:
            return DependenciaAjuda(
                disciplina=disciplina,
                assunto=assunto,
                total_tentativas=0,
                com_ajuda=0,
                sem_ajuda=0,
                taxa_sem_ajuda=0.0,
                tendencia="estavel",
                recomendacao="sem dados suficientes",
            )
        
        # Níveis 1-4 = com ajuda; 5-6 = sem ajuda
        com_ajuda = sum(1 for t in tentativas if t.nivel_assistencia in 
                       ["demonstracao", "explicacao", "pistas", "tentativa_guiada"])
        sem_ajuda = sum(1 for t in tentativas if t.nivel_assistencia in 
                       ["independente", "avaliacao"])
        taxa_sem_ajuda = sem_ajuda / total if total > 0 else 0.0
        
        # Tendência: comparar primeira vs segunda metade
        if total >= 6:
            primeira_metade = tentativas[:total//2]
            segunda_metade = tentativas[total//2:]
            taxa_primeira = sum(1 for t in primeira_metade if t.nivel_assistencia in 
                              ["independente", "avaliacao"]) / len(primeira_metade)
            taxa_segunda = sum(1 for t in segunda_metade if t.nivel_assistencia in 
                              ["independente", "avaliacao"]) / len(segunda_metade)
            if taxa_segunda > taxa_primeira + 0.1:
                tendencia = "diminuindo"  # dependência diminuindo = bom
            elif taxa_segunda < taxa_primeira - 0.1:
                tendencia = "aumentando"
            else:
                tendencia = "estavel"
        else:
            tendencia = "estavel"
        
        # Recomendação baseada na taxa e tendência
        if taxa_sem_ajuda >= 0.7 and tendencia != "aumentando":
            recomendacao = "reduzir ajuda gradualmente"
        elif taxa_sem_ajuda < 0.3:
            recomendacao = "manter suporte estruturado"
        elif tendencia == "aumentando":
            recomendacao = "reforçar fundamentos antes de reduzir ajuda"
        else:
            recomendacao = "transição gradual para independência"
        
        return DependenciaAjuda(
            disciplina=disciplina,
            assunto=assunto,
            total_tentativas=total,
            com_ajuda=com_ajuda,
            sem_ajuda=sem_ajuda,
            taxa_sem_ajuda=round(taxa_sem_ajuda, 2),
            tendencia=tendencia,
            recomendacao=recomendacao,
        )
    
    # Fallback sem db: usar contexto
    disc_key = disciplina.lower()
    num_tentativas = contexto.niveis_assistencia_usados.get(disc_key, 0)
    
    return DependenciaAjuda(
        disciplina=disciplina,
        assunto=assunto,
        total_tentativas=num_tentativas,
        com_ajuda=0,
        sem_ajuda=num_tentativas,
        taxa_sem_ajuda=1.0 if num_tentativas > 0 else 0.0,
        tendencia="estavel",
        recomendacao="dados limitados — usar contexto",
    )


def gerar_revisao_sm2(
    contexto: ProfessorContext,
    db: object,
    disciplina: str | None = None,
    assunto: str | None = None,
    limite: int = 10,
) -> list[dict]:
    """Gera sessão de revisão integrada com SM-2 (GEMINI 10.4, 12).
    
    Usa os cartões pendentes do SpacedRepetitionCard e aplica
    a regra: revisão conta como nível 'revisao' (não independente).
    """
    pendentes = obter_revisoes_pendentes(db)
    
    if disciplina:
        pendentes = [c for c in pendentes if c.escopo_tipo == "assunto" 
                    and c.escopo_chave.startswith(f"assunto:{disciplina}:")]
    if assunto:
        pendentes = [c for c in pendentes if c.escopo_chave.endswith(f":{assunto}")]
    
    pendentes = pendentes[:limite]
    
    sessao = []
    for card in pendentes:
        # Extrair assunto da chave: "assunto:Disciplina:Assunto"
        partes = card.escopo_chave.split(":")
        disc = partes[1] if len(partes) > 1 else "Desconhecido"
        ass = partes[2] if len(partes) > 2 else "Desconhecido"
        
        sessao.append({
            "card_id": card.id,
            "disciplina": disc,
            "assunto": ass,
            "intervalo_dias": card.intervalo_dias,
            "repeticoes": card.repeticoes,
            "facilidade": card.facilidade,
            "proxima_revisao": card.proxima_revisao.isoformat() if card.proxima_revisao else None,
            "nivel_assistencia_sugerido": "revisao",
        })

    return sessao


# =============================================================================
# Questão isomórfica (Fase 3.3) — mesma habilidade, problema novo
# =============================================================================


class QuestaoIsomorficaGerada(BaseModel):
    """Saída estruturada validada da geração isomórfica (GEMINI 4.3)."""

    enunciado: str
    alternativas: dict[str, str]
    gabarito: str
    justificativa: str

    @field_validator("enunciado")
    @classmethod
    def _enunciado_nao_vazio(cls, v: str) -> str:
        if not v or len(v.strip()) < 20:
            raise ValueError("enunciado muito curto para uma questão")
        return v.strip()

    @field_validator("alternativas")
    @classmethod
    def _alternativas_validas(cls, v: dict[str, str]) -> dict[str, str]:
        chaves = {str(k).strip().upper(): str(val).strip() for k, val in (v or {}).items()}
        if len(chaves) < 4:
            raise ValueError("alternativas devem ter ao menos 4 itens")
        if set(chaves) - set("ABCDE"):
            raise ValueError("alternativas devem usar apenas letras A-E")
        if not all(chaves.values()):
            raise ValueError("alternativa vazia não é válida")
        return chaves

    @field_validator("gabarito")
    @classmethod
    def _gabarito_letra(cls, v: str) -> str:
        g = str(v).strip().upper()
        if g not in set("ABCDE"):
            raise ValueError("gabarito deve ser uma letra A-E")
        return g

    @field_validator("justificativa")
    @classmethod
    def _justificativa_nao_vazia(cls, v: str) -> str:
        if not v or not v.strip():
            raise ValueError("justificativa é obrigatória (revisão humana precisa dela)")
        return v.strip()


def gerar_questao_isomorfica(questao: Question, gateway):
    """Gera uma questão isomórfica: mesmo princípio, números/contexto novos.

    Não salva nada — quem chama decide salvar após revisar a candidata
    (o gabarito gerado pode estar errado; salvar sem revisão seria
    ensinar erro). Retorna a candidata validada pelo schema.
    """
    alternativas_txt = ""
    if isinstance(questao.alternativas, dict) and questao.alternativas:
        alternativas_txt = "\n".join(
            f"{k}) {v}" for k, v in sorted(questao.alternativas.items())
        )
    prompt = (
        "Gere UMA questão de múltipla escolha ISOMÓRFICA à questão abaixo: "
        "mesma habilidade/princípio cobrado, mas enunciado novo, com "
        "números e/ou contexto diferentes (não copie o enunciado nem as "
        "alternativas). Mantenha o mesmo número de alternativas da base "
        "(sem alternativas na base: use A-E). O gabarito deve ser a "
        "alternativa correta da SUA questão nova. Inclua uma justificativa "
        "curta do raciocínio que leva ao gabarito.\n\n"
        f"Disciplina: {questao.disciplina}\nAssunto: {questao.assunto}\n"
        f"Enunciado-base:\n{questao.enunciado}\n"
        + (f"Alternativas-base:\n{alternativas_txt}\n" if alternativas_txt else "")
        + f"Gabarito-base: {questao.gabarito}\n\n"
        "Responda somente com o JSON no esquema pedido, sem texto fora dele."
    )
    gerada, _resposta = gateway.gerar_estruturado(
        tarefa="professor",
        prompt=prompt,
        schema=QuestaoIsomorficaGerada,
        sistema=(
            "Você é um gerador de questões de concurso. Gere apenas a "
            "questão isomórfica pedida, em JSON válido, sem comentários."
        ),
    )
    if gerada.gabarito not in gerada.alternativas:
        raise ValueError("gabarito gerado não está entre as alternativas")
    normalizado_base = " ".join((questao.enunciado or "").split()).casefold()
    normalizado_nova = " ".join(gerada.enunciado.split()).casefold()
    if normalizado_base == normalizado_nova:
        raise ValueError("a questão gerada é idêntica à base — não é isomórfica")
    return gerada


def salvar_questao_isomorfica(db, questao_base: Question, gerada: QuestaoIsomorficaGerada):
    """Salva a candidata revisada como questão `gerado_ia` (nunca `oficial`).

    Banca/órgão/cargo/ano ficam None (migration 0031); a proveniência
    fica em `fonte_arquivo` (`isomorfica:questao-<id-base>`). O chamador
    comita. Recusa enunciado idêntico ao da base.
    """
    normalizado_base = " ".join((questao_base.enunciado or "").split()).casefold()
    if normalizado_base == " ".join(gerada.enunciado.split()).casefold():
        raise ValueError("enunciado idêntico ao da questão-base — recusa de salvamento")
    nova = Question(
        banca=None,
        ano=None,
        orgao=None,
        cargo=None,
        disciplina=questao_base.disciplina,
        assunto=questao_base.assunto,
        enunciado=gerada.enunciado,
        gabarito=gerada.gabarito,
        anulada=False,
        alternativas=dict(gerada.alternativas),
        texto_apoio=questao_base.texto_apoio,
        origem="gerado_ia",
        fonte_arquivo=f"isomorfica:questao-{questao_base.id}",
    )
    db.add(nova)
    db.flush()
    return nova