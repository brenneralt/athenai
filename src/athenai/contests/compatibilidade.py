"""Compatibility Engine (GEMINI 9.5) — três indicadores separados.

1. Índice de adequação (0 a 100): quanto o concurso combina com perfil e objetivos.
2. Prontidão: quanto o candidato já está preparado, medido por desempenho
   independente nas disciplinas do edital.
3. Estimativa de probabilidade de aprovação: qualitativa sem base estatística.

NUNCA misture os três indicadores. Cada um mostra seus fatores.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from athenai.contests.eligibilidade import ResultadoElegibilidade, avaliar_elegibilidade
from athenai.contests.models import Discipline, NoticeVersion, Position, Requirement, Topic
from athenai.profile.fatos import valor_fato
from athenai.profile.models import ProfileFact

EstadoProbabilidade = Literal["alta", "media", "baixa", "sem_base_estatistica"]


@dataclass
class FatorAdequacao:
    """Um fator que afeta o índice de adequação."""
    nome: str
    valor: float  # -100 a +100
    descricao: str


@dataclass
class IndiceAdequacao:
    """Resultado do índice de adequação (0 a 100)."""
    valor: float  # 0 a 100
    fatores_positivos: list[FatorAdequacao] = field(default_factory=list)
    fatores_negativos: list[FatorAdequacao] = field(default_factory=list)
    peso_versionado: str = "v1"


@dataclass
class Prontidao:
    """Resultado da prontidão (0 a 100, ou None se sem diagnóstico)."""
    valor: float | None  # 0 a 100, ou None
    detalhes_por_disciplina: list[dict] = field(default_factory=list)
    tamanho_amostra: int = 0


@dataclass
class ProbabilidadeAprovacao:
    """Estimativa de probabilidade de aprovação."""
    estado: EstadoProbabilidade
    justificativa: str
    base_estatistica: dict = field(default_factory=dict)


@dataclass
class ResultadoCompatibilidade:
    """Resultado completo da compatibilidade para uma posição."""
    posicao_id: int
    cargo: str
    indice_adequacao: IndiceAdequacao
    prontidao: Prontidao
    probabilidade: ProbabilidadeAprovacao
    elegibilidade: ResultadoElegibilidade


# Pesos padrão versionados para o índice de adequação
PESOS_ADEQUACAO_V1 = {
    "elegibilidade": 30,
    "escolaridade": 10,
    "regiao": 15,
    "remuneracao": 10,
    "preferencias": 10,
    "disciplinas": 10,
    "conhecimentos_medidos": 5,
    "tempo_prova": 5,
    "historico_banca": 5,
    "vagas": 5,
    "exigencias_adicionais": -5,  # penalidade se houver
}

# Fatores que elevam/baixam a adequação
FAIXA_TEMPO_DIAS = {
    "ate_30": -20,
    "31_60": -10,
    "61_90": 0,
    "91_180": 5,
    "acima_180": 10,
}


def _normalizar(texto: str) -> str:
    return texto.lower().strip()


def _buscar_fatos_perfil(db: Session) -> dict[str, object]:
    """Busca todos os fatos ativos do perfil."""
    fatos = db.scalars(
        select(ProfileFact).where(ProfileFact.estado == "ativo")
    ).all()
    return {f.chave: f.valor for f in fatos}


def _avaliar_elegibilidade_para_adequacao(resultado: ResultadoElegibilidade) -> float:
    """Converte elegibilidade em score 0-100."""
    if resultado.estado == "elegivel":
        return 100
    elif resultado.estado == "provavelmente_elegivel":
        return 70
    elif resultado.estado == "indeterminado":
        return 40
    else:  # nao_elegivel
        return 0


def _avaliar_escolaridade(
    pos: Position, perfil_fatos: dict
) -> tuple[float, str]:
    """Avalia match de escolaridade. Retorna (score -100 a 100, descricao)."""
    # Escolaridade exigida no edital
    escolaridade_req = pos.escolaridade_exigida or ""
    nivel_req = _normalizar(escolaridade_req)

    # Escolaridade do perfil
    nivel_perfil = perfil_fatos.get("objetivo.nivel")
    if isinstance(nivel_perfil, list):
        nivel_perfil = nivel_perfil[0] if nivel_perfil else None
    nivel_perfil = _normalizar(str(nivel_perfil)) if nivel_perfil else ""

    # Mapeamento simples de níveis
    niveis = {"fundamental": 1, "médio": 2, "medio": 2, "técnico": 3, "tecnico": 3, "superior": 4}
    v_req = None
    for n, v in niveis.items():
        if n in nivel_req:
            v_req = v
            break
    v_perfil = None
    for n, v in niveis.items():
        if n in nivel_perfil:
            v_perfil = v
            break

    if v_req is None or v_perfil is None:
        return (0, "Escolaridade não identificada no edital ou perfil")

    if v_perfil >= v_req:
        return (20, f"Escolaridade do perfil ({v_perfil}) atende/excede a exigida ({v_req})")
    else:
        return (-20, f"Escolaridade do perfil ({v_perfil}) inferior à exigida ({v_req})")


def _avaliar_regiao(pos: Position, perfil_fatos: dict) -> tuple[float, str]:
    """Avalia match de região/localidade."""
    localidade = (pos.localidade or "").lower()
    regioes_perfil = perfil_fatos.get("objetivo.regioes")
    if isinstance(regioes_perfil, list):
        regioes_texto = " ".join(str(r) for r in regioes_perfil).lower()
    elif regioes_perfil:
        regioes_texto = str(regioes_perfil).lower()
    else:
        regioes_texto = ""

    if not localidade or not regioes_texto:
        return (0, "Região não informada no edital ou perfil")

    # Verifica se a localidade do edital está nas regiões aceitas
    # Aceita separadores vírgula, espaço ou ponto-e-vírgula
    import re
    regioes = re.split(r"[,\s;]+", regioes_texto)
    for r in regioes:
        r = r.strip()
        if r and (r in localidade or localidade in r):
            return (20, f"Localidade ({pos.localidade}) dentro das regiões aceitas")
    return (-15, f"Localidade ({pos.localidade}) fora das regiões preferidas")


def _avaliar_remuneracao(pos: Position, perfil_fatos: dict) -> tuple[float, str]:
    """Avalia match de remuneração (simplificado)."""
    rem = pos.remuneracao or ""
    prioridade = perfil_fatos.get("objetivo.prioridades")
    if isinstance(prioridade, list):
        prioridade = " ".join(str(p) for p in prioridade)
    prioridade = str(prioridade).lower() if prioridade else ""

    if not rem:
        return (0, "Remuneração não informada no edital")

    if "salário" in prioridade or "salario" in prioridade or "remuneração" in prioridade:
        return (15, "Remuneração é prioridade declarada")
    return (5, "Remuneração informada")


def _avaliar_preferencias(pos: Position, perfil_fatos: dict) -> tuple[float, str]:
    """Avalia match com preferências de órgão/banca."""
    orgao = (pos.edital.extracao.get("edital", {}).get("orgao", {}).get("valor") or "").lower()
    banca = (pos.edital.extracao.get("edital", {}).get("banca", {}).get("valor") or "").lower()
    tipos_orgao = perfil_fatos.get("objetivo.tipos_orgao")
    bancas_pref = perfil_fatos.get("objetivo.bancas")

    score = 0
    desc = []

    if tipos_orgao:
        if isinstance(tipos_orgao, list):
            tipos = " ".join(str(t) for t in tipos_orgao).lower()
        else:
            tipos = str(tipos_orgao).lower()
        if "federal" in tipos and "federal" in orgao:
            score += 10
            desc.append("Órgão federal (preferido)")
        if "estadual" in tipos and "estado" in orgao:
            score += 10
            desc.append("Órgão estadual (preferido)")
        if "municipal" in tipos and "prefeitura" in orgao:
            score += 10
            desc.append("Órgão municipal (preferido)")

    if bancas_pref:
        if isinstance(bancas_pref, list):
            bancas = " ".join(str(b) for b in bancas_pref).lower()
        else:
            bancas = str(bancas_pref).lower()
        if banca and banca in bancas:
            score += 10
            desc.append(f"Banca preferida: {banca}")

    if not desc:
        return (0, "Preferências não informadas ou não match")
    return (min(score, 20), "; ".join(desc) if desc else "Preferências parciais")


def _avaliar_disciplinas(pos: Position, perfil_fatos: dict) -> tuple[float, str]:
    """Avalia sobreposição de disciplinas com perfil."""
    disciplinas = [d.nome.lower() for d in pos.disciplinas]
    if not disciplinas:
        return (0, "Sem disciplinas materializadas")

    dificuldades = perfil_fatos.get("dificuldade.materias")
    if isinstance(dificuldades, list):
        dif_texto = " ".join(str(d) for d in dificuldades).lower()
    elif dificuldades:
        dif_texto = str(dificuldades).lower()
    else:
        dif_texto = ""

    # Disciplinas que o usuário tem dificuldade
    dif_encontradas = []
    for d in disciplinas:
        for palavra in dif_texto.split():
            if len(palavra) > 3 and palavra in d:
                dif_encontradas.append(d)
                break

    if dif_encontradas:
        return (-10, f"Dificuldades declaradas em: {', '.join(dif_encontradas)}")
    return (5, "Nenhuma dificuldade declarada nas disciplinas do edital")


def _avaliar_conhecimentos_medidos(pos: Position, perfil_fatos: dict) -> tuple[float, str]:
    """Avalia sobreposição com conhecimentos já medidos (diagnóstico).
    
    Na Fase 1, sem banco de questões, retorna neutro.
    """
    return (0, "Sem diagnóstico por questões disponível (Fase 1)")


def _avaliar_tempo_prova(pos: Position, perfil_fatos: dict) -> tuple[float, str]:
    """Avalia tempo até a prova."""
    from datetime import date, datetime
    prova_str = pos.edital.extracao.get("datas", {}).get("prova_objetiva", {}).get("valor")
    if not prova_str:
        return (0, "Data da prova não informada no edital")
    try:
        prova_date = date.fromisoformat(prova_str)
        hoje = date.today()
        dias = (prova_date - hoje).days
        if dias <= 30:
            return (-20, f"Prova em {dias} dias — tempo muito curto")
        elif dias <= 60:
            return (-10, f"Prova em {dias} dias — tempo curto")
        elif dias <= 90:
            return (0, f"Prova em {dias} dias — tempo moderado")
        elif dias <= 180:
            return (5, f"Prova em {dias} dias — tempo bom")
        else:
            return (10, f"Prova em {dias} dias — tempo amplo")
    except Exception:
        return (0, "Data da prova em formato inválido")


def _avaliar_historico_banca(pos: Position, perfil_fatos: dict) -> tuple[float, str]:
    """Avalia histórico com a banca."""
    historico = perfil_fatos.get("historico.provas")
    if isinstance(historico, list):
        hist_texto = " ".join(str(h) for h in historico).lower()
    elif historico:
        hist_texto = str(historico).lower()
    else:
        hist_texto = ""

    if not hist_texto:
        return (0, "Sem histórico de provas anterior")

    banca = (pos.edital.extracao.get("edital", {}).get("banca", {}).get("valor") or "").lower()
    if banca and banca in hist_texto:
        return (10, f"Experiência prévia com banca {banca}")
    return (0, f"Histórico de provas sem match com banca atual ({banca or 'não informada'})")


def _avaliar_vagas(pos: Position, perfil_fatos: dict) -> tuple[float, str]:
    """Avalia vagas e cadastro de reserva."""
    vagas = (pos.vagas_ampla or 0) + (pos.vagas_pcd or 0) + (pos.vagas_outras_reservas or 0)
    if vagas > 50:
        return (10, f"Muitas vagas ({vagas})")
    elif vagas > 10:
        return (5, f"Vagas moderadas ({vagas})")
    elif vagas > 0:
        return (0, f"Poucas vagas ({vagas})")
    else:
        # vagas == 0 ou None
        return (-5, "Vagas não informadas ou zeradas")


def _avaliar_exigencias_adicionais(pos: Position) -> tuple[float, str]:
    """Penaliza se houver exigências adicionais (teste físico, etc.)."""
    # Verifica requirements de categoria "requisito" que indiquem teste físico, etc.
    exigencias_especiais = [
        r for r in pos.requisitos
        if r.categoria in ("requisito", "experiencia") and
        any(p in r.texto.lower() for p in ["físico", "fisico", "aptidão", "aptidao", "tese", "defesa"])
    ]
    if exigencias_especiais:
        return (-10, f"Exigências adicionais: {', '.join(e.texto for e in exigencias_especiais[:2])}")
    return (0, "Sem exigências adicionais identificadas")


def calcular_indice_adequacao(
    db: Session, pos: Position, elegibilidade: ResultadoElegibilidade
) -> IndiceAdequacao:
    """Calcula o índice de adequação (0 a 100) com fatores explicativos."""
    perfil_fatos = _buscar_fatos_perfil(db)
    pesos = PESOS_ADEQUACAO_V1

    fatores_pos: list[FatorAdequacao] = []
    fatores_neg: list[FatorAdequacao] = []
    score_base = 50  # base neutra

    # 1. Elegibilidade (peso 30)
    eleg_score = _avaliar_elegibilidade_para_adequacao(elegibilidade)
    contrib = (eleg_score - 50) * pesos["elegibilidade"] / 100
    score_base += contrib
    if contrib > 0:
        fatores_pos.append(FatorAdequacao("elegibilidade", contrib, f"Elegibilidade: {elegibilidade.estado}"))
    elif contrib < 0:
        fatores_neg.append(FatorAdequacao("elegibilidade", contrib, f"Elegibilidade: {elegibilidade.estado}"))

    # 2. Escolaridade (peso 10)
    score, desc = _avaliar_escolaridade(pos, perfil_fatos)
    contrib = score * pesos["escolaridade"] / 100
    score_base += contrib
    if contrib > 0:
        fatores_pos.append(FatorAdequacao("escolaridade", contrib, desc))
    elif contrib < 0:
        fatores_neg.append(FatorAdequacao("escolaridade", contrib, desc))

    # 3. Região (peso 15)
    score, desc = _avaliar_regiao(pos, perfil_fatos)
    contrib = score * pesos["regiao"] / 100
    score_base += contrib
    if contrib > 0:
        fatores_pos.append(FatorAdequacao("regiao", contrib, desc))
    elif contrib < 0:
        fatores_neg.append(FatorAdequacao("regiao", contrib, desc))

    # 4. Remuneração (peso 10)
    score, desc = _avaliar_remuneracao(pos, perfil_fatos)
    contrib = score * pesos["remuneracao"] / 100
    score_base += contrib
    if contrib > 0:
        fatores_pos.append(FatorAdequacao("remuneracao", contrib, desc))

    # 5. Preferências (peso 10)
    score, desc = _avaliar_preferencias(pos, perfil_fatos)
    contrib = score * pesos["preferencias"] / 100
    score_base += contrib
    if contrib > 0:
        fatores_pos.append(FatorAdequacao("preferencias", contrib, desc))

    # 6. Disciplinas (peso 10)
    score, desc = _avaliar_disciplinas(pos, perfil_fatos)
    contrib = score * pesos["disciplinas"] / 100
    score_base += contrib
    if contrib > 0:
        fatores_pos.append(FatorAdequacao("disciplinas", contrib, desc))
    elif contrib < 0:
        fatores_neg.append(FatorAdequacao("disciplinas", contrib, desc))

    # 7. Conhecimentos medidos (peso 5)
    score, desc = _avaliar_conhecimentos_medidos(pos, perfil_fatos)
    contrib = score * pesos["conhecimentos_medidos"] / 100
    score_base += contrib
    if contrib > 0:
        fatores_pos.append(FatorAdequacao("conhecimentos_medidos", contrib, desc))

    # 8. Tempo até prova (peso 5)
    score, desc = _avaliar_tempo_prova(pos, perfil_fatos)
    contrib = score * pesos["tempo_prova"] / 100
    score_base += contrib
    if contrib > 0:
        fatores_pos.append(FatorAdequacao("tempo_prova", contrib, desc))

    # 9. Histórico com banca (peso 5)
    score, desc = _avaliar_historico_banca(pos, perfil_fatos)
    contrib = score * pesos["historico_banca"] / 100
    score_base += contrib
    if contrib > 0:
        fatores_pos.append(FatorAdequacao("historico_banca", contrib, desc))

    # 10. Vagas (peso 5)
    score, desc = _avaliar_vagas(pos, perfil_fatos)
    contrib = score * pesos["vagas"] / 100
    score_base += contrib
    if contrib > 0:
        fatores_pos.append(FatorAdequacao("vagas", contrib, desc))
    elif contrib < 0:
        fatores_neg.append(FatorAdequacao("vagas", contrib, desc))

    # 11. Exigências adicionais (peso -5, só penalidade)
    score, desc = _avaliar_exigencias_adicionais(pos)
    contrib = score * abs(pesos["exigencias_adicionais"]) / 100
    score_base += contrib
    if contrib < 0:
        fatores_neg.append(FatorAdequacao("exigencias_adicionais", contrib, desc))

    # Clampa entre 0 e 100
    valor_final = max(0, min(100, round(score_base)))

    return IndiceAdequacao(
        valor=valor_final,
        fatores_positivos=fatores_pos,
        fatores_negativos=fatores_neg,
        peso_versionado="v1",
    )


def calcular_prontidao(db: Session, pos: Position) -> Prontidao:
    """Calcula a prontidão baseada em desempenho em questões.
    
    Na Fase 1, sem banco de questões, retorna None com explicação.
    """
    # TODO: Fase 2 - implementar com banco de questões
    # Por ora, busca se há dados de diagnóstico no perfil
    fatos = _buscar_fatos_perfil(db)
    
    # Verifica se há fatos de diagnóstico
    diagnostico = fatos.get("diagnostico")
    if diagnostico:
        # Se houver diagnóstico, calcular baseado nele
        pass

    return Prontidao(
        valor=None,
        detalhes_por_disciplina=[
            {"disciplina": d.nome, "status": "sem_diagnostico"} 
            for d in pos.disciplinas
        ],
        tamanho_amostra=0,
    )


def estimar_probabilidade_aprovacao(
    adequacao: IndiceAdequacao, prontidao: Prontidao, elegibilidade: ResultadoElegibilidade
) -> ProbabilidadeAprovacao:
    """Estima probabilidade de aprovação (qualitativa sem base estatística)."""
    # Sem base estatística (notas de corte, inscritos, simulados), 
    # só avaliação qualitativa
    if elegibilidade.estado == "nao_elegivel":
        return ProbabilidadeAprovacao(
            estado="baixa",
            justificativa="Não elegível: requisitos eliminatórios não atendidos",
            base_estatistica={},
        )

    if prontidao.valor is None:
        # Sem diagnóstico → sem base estatística
        if adequacao.valor >= 80 and elegibilidade.estado == "elegivel":
            estado = "media"
            just = "Boa adequação e elegível, mas sem diagnóstico de prontidão"
        elif adequacao.valor >= 60:
            estado = "media"
            just = "Adequação moderada, sem diagnóstico de prontidão"
        else:
            estado = "baixa"
            just = "Adequação baixa, sem diagnóstico de prontidão"
        
        return ProbabilidadeAprovacao(
            estado=estado,
            justificativa=just + " — sem base estatística (notas de corte, simulados)",
            base_estatistica={"aviso": "sem_base_estatistica"},
        )

    # Com diagnóstico (futuro)
    # Combina adequação + prontidão para estimar
    if prontidao.valor >= 70 and adequacao.valor >= 70:
        return ProbabilidadeAprovacao(
            estado="alta",
            justificativa="Alta prontidão e boa adequação",
            base_estatistica={},
        )
    elif prontidao.valor >= 50 or adequacao.valor >= 70:
        return ProbabilidadeAprovacao(
            estado="media",
            justificativa="Prontidão ou adequação moderada",
            base_estatistica={},
        )
    else:
        return ProbabilidadeAprovacao(
            estado="baixa",
            justificativa="Baixa prontidão e adequação",
            base_estatistica={},
        )


def avaliar_compatibilidade(
    db: Session, pos: Position
) -> ResultadoCompatibilidade:
    """Avalia compatibilidade completa para uma posição (3 indicadores)."""
    # 1. Elegibilidade
    elegibilidade = avaliar_elegibilidade(db, pos)

    # 2. Índice de adequação
    adequacao = calcular_indice_adequacao(db, pos, elegibilidade)

    # 3. Prontidão
    prontidao = calcular_prontidao(db, pos)

    # 4. Probabilidade
    probabilidade = estimar_probabilidade_aprovacao(adequacao, prontidao, elegibilidade)

    return ResultadoCompatibilidade(
        posicao_id=pos.id,
        cargo=pos.nome,
        indice_adequacao=adequacao,
        prontidao=prontidao,
        probabilidade=probabilidade,
        elegibilidade=elegibilidade,
    )


def avaliar_edital_completo(db: Session, notice_version_id: int) -> list[ResultadoCompatibilidade]:
    """Avalia compatibilidade para todas as posições de um edital."""
    nv = db.get(NoticeVersion, notice_version_id)
    if nv is None:
        return []
    resultados = []
    for pos in nv.posicoes:
        resultados.append(avaliar_compatibilidade(db, pos))
    return resultados


def ranking_multi_edital(
    db: Session, resultados: list[ResultadoCompatibilidade]
) -> list[ResultadoCompatibilidade]:
    """Ordena resultados por adequação (decrescente) como ranking base.
    
    O usuário pode ajustar pesos. Aqui usa adequação como ordenação padrão.
    """
    return sorted(resultados, key=lambda r: r.indice_adequacao.valor, reverse=True)