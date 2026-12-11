"""Planejamento reverso (GEMINI 5.5, Apêndice D) — funções puras, testáveis.

Dada a data da prova, disponibilidade semanal, disciplinas/pesos do edital
e diagnóstico (ou padrão), calcula:
- Dias e horas líquidas restantes
- Distribuição por disciplina (peso × lacuna)
- Reservas para revisão, simulados, folga
- Plano semanal até a prova

Regras (Apêndice D):
- Descanso e imprevistos são requisitos, não luxo.
- O plano nunca preenche toda a agenda.
- Se horas disponíveis não cobrem o edital, avisa e mostra opções.
- Recalculo semanal com o realizado, mostrando diferença e motivo.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from athenai.contests.compatibilidade import ResultadoCompatibilidade
from athenai.contests.models import Discipline, NoticeVersion, Position, Topic
from athenai.profile.disponibilidade import (
    AvailabilitySlot,
    NOMES_DIAS,
    dias_disponiveis,
    slots_da_semana,
)
from athenai.profile.fatos import valor_fato
from athenai.profile.metas import metas_ativas
from athenai.profile.models import Goal, ProfileFact
from athenai.questions.models import DiagnosticItem, DiagnosticSession
from athenai.questions.tentativas import calcular_desempenho_por_disciplina


# Parâmetros ajustáveis (Apêndice D) — versionados
class ParametrosPlanejamento:
    """Parâmetros do planejamento (padrões do Apêndice D, ajustáveis)."""
    
    VERSAO = "v1"
    
    FATOR_REALIZACAO = 0.7          # histórico de cumprimento
    RESERVA_REVISAO = 0.20          # 20% para revisões
    RESERVA_SIMULADO = 0.10         # 10% para simulados
    RESERVA_FOLGA = 0.10            # 10% para folga/imprevistos
    # ADR-010 (ausência de dados ≠ domínio 50%): constante legada, mantida
    # apenas como registro histórico/parâmetro de diagnóstico em
    # `PlanoSemanal.parametros`. NÃO é mais aplicada no cálculo de
    # prioridade — ver `DOMINIO_NAO_MEDIDO`/`LACUNA_SEM_MEDIACAO`.
    DOMINIO_PADRAO = 0.5
    # ADR-010: disciplina SEM medição de domínio fica com valor `None`
    # ("não medido"). No cálculo, ausência de evidência vira LACUNA TOTAL
    # (`LACUNA_SEM_MEDIACAO`): o tópico é tratado como NÃO dominado e o
    # planejamento agenda estudo. Nunca se assume domínio médio (GEMINI 4.7).
    DOMINIO_NAO_MEDIDO: float | None = None
    LACUNA_SEM_MEDIACAO = 1.0
    MIN_HORAS_DISCIPLINA = 2.0      # mínimo por disciplina eliminatória


@dataclass
class DisciplinaPlano:
    """Uma disciplina no plano de estudos."""
    nome: str
    peso: float
    # ADR-010: `None` = sem medição ("não medido"); nunca é preenchido por
    # suposição. O cálculo usa lacuna total quando é `None`.
    dominio: float | None
    prioridade: float  # peso × lacuna (lacuna = 1 - dominio; sem medição, lacuna total)
    horas_sugeridas: float
    topicos: list[str] = field(default_factory=list)
    eliminatoria: bool = False


@dataclass
class SemanaPlano:
    """Uma semana do plano."""
    numero: int
    inicio: date
    fim: date
    horas_totais: float
    horas_estudo_novo: float
    horas_revisao: float
    horas_simulado: float
    horas_folga: float
    disciplinas: list[tuple[str, float]]  # (nome, horas)
    observacoes: list[str] = field(default_factory=list)


@dataclass
class PlanoSemanal:
    """Plano completo até a prova."""
    posicao_id: int
    cargo: str
    data_prova: date
    hoje: date
    dias_restantes: int
    horas_liquidas_totais: float
    horas_estudo_novo: float
    horas_revisao: float
    horas_simulado: float
    horas_folga: float
    disciplinas: list[DisciplinaPlano]
    semanas: list[SemanaPlano]
    avisos: list[str] = field(default_factory=list)
    parametros: dict = field(default_factory=dict)


def _dias_uteis_ate_prova(hoje: date, data_prova: date) -> int:
    """Dias úteis (seg-sex) entre hoje e a prova, inclusive."""
    if hoje > data_prova:
        return 0
    dias = 0
    atual = hoje
    while atual <= data_prova:
        if atual.weekday() < 5:  # seg-sex
            dias += 1
        atual += timedelta(days=1)
    return dias


def _horas_semanais_disponiveis(db: Session) -> tuple[float | None, float | None]:
    """Retorna (horas_semana, horas_fim_semana) do perfil.
    
    Busca os fatos da entrevista (bloco C) ou calcula a partir dos slots.
    """
    # Tenta fatos diretos da entrevista
    hs = valor_fato(db, "tempo.semana_horas")
    hf = valor_fato(db, "tempo.fim_semana_horas")
    
    if hs is not None and hf is not None:
        return (float(hs), float(hf))
    
    # Fallback: calcula a partir dos slots (menos preciso)
    slots = db.scalars(select(AvailabilitySlot)).all()
    if not slots:
        return (None, None)
    
    # Conta dias com slots
    dias_semana = sum(1 for s in slots if s.dia_semana < 5)
    dias_fim = sum(1 for s in slots if s.dia_semana >= 5)
    
    # Assume horas médias baseadas na declaração (imperfeito)
    return (None, None)


def _buscar_dominio_por_disciplina(db: Session) -> dict[str, float]:
    """Busca domínio medido por disciplina (Fase 2: diagnóstico + tentativas).
    
    Combina:
    1. Sessões de diagnóstico concluídas (DiagnosticItem) - maior peso
    2. Tentativas independentes/avaliação (Attempt) - desempenho contínuo
    
    Retorna dict {disciplina_lower: dominio_0_a_1}.
    Domínio = taxa_acerto / 100.
    """
    dominios = {}
    
    # 1. Buscar de sessões de diagnóstico concluídas
    stmt = select(DiagnosticSession).where(DiagnosticSession.estado == "concluido")
    sessoes = db.execute(stmt).scalars().all()
    
    for sessao in sessoes:
        itens_stmt = select(DiagnosticItem).where(DiagnosticItem.sessao_id == sessao.id)
        itens = list(db.execute(itens_stmt).scalars())
        
        from collections import defaultdict
        por_disc: dict[str, dict] = defaultdict(lambda: {"total": 0, "acertos": 0})
        
        for item in itens:
            d = item.disciplina.lower()
            por_disc[d]["total"] += 1
            if item.acerto is True:
                por_disc[d]["acertos"] += 1
        
        for disc, vals in por_disc.items():
            total = vals["total"]
            acertos = vals["acertos"]
            if total > 0:
                taxa = acertos / total
                # Diagnóstico tem peso maior (evidência direta do edital-alvo)
                # Se já existe domínio de tentativas, faz média ponderada
                if disc in dominios:
                    dominios[disc] = (dominios[disc] + taxa) / 2
                else:
                    dominios[disc] = taxa
    
    # 2. Buscar de tentativas independentes/avaliação (desempenho contínuo)
    desempenho = calcular_desempenho_por_disciplina(db, apenas_independentes=True)
    
    for item in desempenho:
        disc = item["disciplina"].lower()
        taxa = item["taxa"] / 100.0
        amostra = item["amostra"]
        
        # Só considera se tem amostra mínima (3+ questões)
        if amostra >= 3:
            if disc in dominios:
                # Média ponderada pela amostra
                # Diagnóstico geralmente tem menos questões, tentativas mais
                peso_diagnostico = 1
                peso_tentativas = min(amostra / 10, 2)  # máximo peso 2
                dominios[disc] = (dominios[disc] * peso_diagnostico + taxa * peso_tentativas) / (peso_diagnostico + peso_tentativas)
            else:
                dominios[disc] = taxa
    
    return dominios


def _extrair_datas_edital(edital: NoticeVersion) -> dict[str, date]:
    """Extrai datas importantes do edital."""
    datas = {}
    extracao = edital.extracao or {}
    d = extracao.get("datas", {})
    
    for chave in ["prova_objetiva", "inscricao_inicio", "inscricao_fim"]:
        v = d.get(chave, {}).get("valor")
        if v:
            try:
                datas[chave] = date.fromisoformat(v)
            except Exception:
                pass
    return datas


def _extrair_disciplinas_posicao(pos: Position) -> list[dict]:
    """Extrai disciplinas da posição com peso e tópicos."""
    disciplinas = []
    for disc in pos.disciplinas:
        topicos = [t.texto for t in disc.topicos]
        disciplinas.append({
            "nome": disc.nome,
            "peso": disc.peso or 1.0,
            "quantidade_questoes": disc.quantidade_questoes,
            "topicos": topicos,
        })
    return disciplinas


def _calcular_prioridades(
    disciplinas: list[dict], 
    dominios: dict[str, float]
) -> list[DisciplinaPlano]:
    """Calcula prioridade = peso × lacuna para cada disciplina.

    ADR-010 (ausência de dados ≠ domínio 50%): disciplina sem medição em
    `dominios` fica com `dominio = None` ("não medido") e recebe lacuna
    TOTAL (`LACUNA_SEM_MEDIACAO`), ou seja, é tratada como NÃO dominada —
    o planejamento agenda estudo. Antes desta correção o padrão era
    `DOMINIO_PADRAO = 0.5`, o que transformava silenciosamente "sem dado"
    em "50% dominado" e subestimava a prioridade (GEMINI 4.7).
    """
    resultado = []
    for d in disciplinas:
        dominio = dominios.get(d["nome"].lower())  # None = sem medição (ADR-010)
        lacuna = (
            ParametrosPlanejamento.LACUNA_SEM_MEDIACAO
            if dominio is None
            else 1.0 - dominio
        )
        prioridade = d["peso"] * lacuna
        resultado.append(DisciplinaPlano(
            nome=d["nome"],
            peso=d["peso"],
            dominio=dominio,
            prioridade=prioridade,
            horas_sugeridas=0,  # será preenchido depois
            topicos=d["topicos"],
        ))
    # Ordena por prioridade decrescente
    resultado.sort(key=lambda x: x.prioridade, reverse=True)
    return resultado


def _distribuir_horas(
    disciplinas: list[DisciplinaPlano],
    horas_estudo: float,
) -> list[DisciplinaPlano]:
    """Distribui horas de estudo proporcional à prioridade, com mínimo."""
    if not disciplinas or horas_estudo <= 0:
        return disciplinas
    
    total_prioridade = sum(d.prioridade for d in disciplinas)
    if total_prioridade == 0:
        # Distribuição igual se todas prioridade 0
        por_disc = horas_estudo / len(disciplinas)
        for d in disciplinas:
            d.horas_sugeridas = max(por_disc, ParametrosPlanejamento.MIN_HORAS_DISCIPLINA)
        return disciplinas
    
    # Distribuição proporcional
    horas_restantes = horas_estudo
    for d in disciplinas:
        parte = (d.prioridade / total_prioridade) * horas_estudo
        d.horas_sugeridas = max(parte, ParametrosPlanejamento.MIN_HORAS_DISCIPLINA)
        horas_restantes -= d.horas_sugeridas
    
    # Se sobrou (mínimos consumiram mais), redistribui o excedente proporcionalmente
    if horas_restantes > 0.1:
        # Adiciona proporcionalmente às que têm prioridade > 0
        with_priority = [d for d in disciplinas if d.prioridade > 0]
        if with_priority:
            total_pri = sum(d.prioridade for d in with_priority)
            for d in with_priority:
                d.horas_sugeridas += (d.prioridade / total_pri) * horas_restantes
    
    return disciplinas


def _gerar_semanas(
    hoje: date,
    data_prova: date,
    disciplinas: list[DisciplinaPlano],
    horas_semana: float,
    horas_fim_semana: float,
) -> list[SemanaPlano]:
    """Gera o plano semana a semana até a prova."""
    semanas = []
    semana_num = 1
    inicio_semana = hoje
    
    # Ajusta para começar na segunda-feira
    if inicio_semana.weekday() != 0:
        inicio_semana = inicio_semana - timedelta(days=inicio_semana.weekday())
    
    # Horas por semana
    horas_por_semana = (horas_semana * 5) + (horas_fim_semana * 2)
    fator = ParametrosPlanejamento.FATOR_REALIZACAO
    horas_liquidas_semana = horas_por_semana * fator
    
    # Reservas
    reserva_revisao = ParametrosPlanejamento.RESERVA_REVISAO
    reserva_simulado = ParametrosPlanejamento.RESERVA_SIMULADO
    reserva_folga = ParametrosPlanejamento.RESERVA_FOLGA
    reserva_total = reserva_revisao + reserva_simulado + reserva_folga
    
    horas_estudo_novo_semana = horas_liquidas_semana * (1 - reserva_total)
    horas_revisao_semana = horas_liquidas_semana * reserva_revisao
    horas_simulado_semana = horas_liquidas_semana * reserva_simulado
    horas_folga_semana = horas_liquidas_semana * reserva_folga
    
    # Cópia mutável de horas restantes por disciplina
    horas_restantes = {d.nome: d.horas_sugeridas for d in disciplinas}
    
    while inicio_semana <= data_prova:
        fim_semana = inicio_semana + timedelta(days=6)
        if fim_semana > data_prova:
            fim_semana = data_prova
        
        # Verifica se a semana tem dias úteis
        dias_uteis_semana = sum(1 for i in range((fim_semana - inicio_semana).days + 1)
                               if (inicio_semana + timedelta(days=i)).weekday() < 5)
        
        if dias_uteis_semana == 0:
            inicio_semana = fim_semana + timedelta(days=1)
            continue
        
        # Ajusta horas da semana proporcionalmente aos dias úteis
        fator_dias = dias_uteis_semana / 5
        h_estudo = horas_estudo_novo_semana * fator_dias
        h_revisao = horas_revisao_semana * fator_dias
        h_simulado = horas_simulado_semana * fator_dias
        h_folga = horas_folga_semana * fator_dias
        
        # Distribui horas de estudo entre disciplinas (foca nas maiores restantes)
        disciplinas_semana = []
        h_disponivel = h_estudo
        
        for d in sorted(disciplinas, key=lambda x: horas_restantes.get(x.nome, 0), reverse=True):
            if h_disponivel <= 0:
                break
            hr = horas_restantes.get(d.nome, 0)
            alocar = min(hr, h_disponivel)
            if alocar > 0:
                disciplinas_semana.append((d.nome, round(alocar, 1)))
                horas_restantes[d.nome] = hr - alocar
                h_disponivel -= alocar
        
        obs = []
        if fim_semana >= data_prova:
            obs.append("Semana da prova")
        
        semanas.append(SemanaPlano(
            numero=semana_num,
            inicio=inicio_semana,
            fim=fim_semana,
            horas_totais=round(horas_liquidas_semana * fator_dias, 1),
            horas_estudo_novo=round(h_estudo, 1),
            horas_revisao=round(h_revisao, 1),
            horas_simulado=round(h_simulado, 1),
            horas_folga=round(h_folga, 1),
            disciplinas=disciplinas_semana,
            observacoes=obs,
        ))
        
        semana_num += 1
        inicio_semana = fim_semana + timedelta(days=1)
    
    return semanas


def gerar_plano_semanal(
    db: Session,
    pos: Position,
    *,
    hoje: date | None = None,
) -> PlanoSemanal:
    """Gera o plano semanal completo para uma posição (cargo de edital).
    
    Args:
        db: Sessão do banco
        pos: Posição (cargo) do edital
        hoje: Data base (padrão: hoje)
    
    Returns:
        PlanoSemanal com distribuição, semanas e avisos.
    """
    hoje = hoje or date.today()
    p = ParametrosPlanejamento
    
    # 1. Data da prova
    datas_edital = _extrair_datas_edital(pos.edital)
    data_prova = datas_edital.get("prova_objetiva")
    if not data_prova:
        return PlanoSemanal(
            posicao_id=pos.id,
            cargo=pos.nome,
            data_prova=hoje,
            hoje=hoje,
            dias_restantes=0,
            horas_liquidas_totais=0,
            horas_estudo_novo=0,
            horas_revisao=0,
            horas_simulado=0,
            horas_folga=0,
            disciplinas=[],
            semanas=[],
            avisos=["Data da prova não encontrada no edital"],
            parametros={"versao": p.VERSAO},
        )
    
    # 2. Dias restantes
    dias_restantes = _dias_uteis_ate_prova(hoje, data_prova)
    if dias_restantes <= 0:
        return PlanoSemanal(
            posicao_id=pos.id,
            cargo=pos.nome,
            data_prova=data_prova,
            hoje=hoje,
            dias_restantes=0,
            horas_liquidas_totais=0,
            horas_estudo_novo=0,
            horas_revisao=0,
            horas_simulado=0,
            horas_folga=0,
            disciplinas=[],
            semanas=[],
            avisos=["Prova já passou ou é hoje"],
            parametros={"versao": p.VERSAO},
        )
    
    # 3. Horas disponíveis por semana
    hs, hf = _horas_semanais_disponiveis(db)
    if hs is None or hf is None:
        # Tenta metas ativas
        metas = metas_ativas(db)
        for m in metas:
            if m.prazo and m.prazo >= hoje:
                # A meta tem prazo, mas não temos horas declaradas
                pass
        return PlanoSemanal(
            posicao_id=pos.id,
            cargo=pos.nome,
            data_prova=data_prova,
            hoje=hoje,
            dias_restantes=dias_restantes,
            horas_liquidas_totais=0,
            horas_estudo_novo=0,
            horas_revisao=0,
            horas_simulado=0,
            horas_folga=0,
            disciplinas=[],
            semanas=[],
            avisos=["Horas semanais não declaradas (faça a entrevista ou declare disponibilidade)"],
            parametros={"versao": p.VERSAO},
        )
    
    # 4. Horas líquidas totais
    semanas_restantes = max(1, (dias_restantes + 4) // 5)  # arredonda para cima em semanas
    horas_por_semana = (hs * 5) + (hf * 2)
    horas_liquidas_totais = horas_por_semana * p.FATOR_REALIZACAO * semanas_restantes
    
    # 5. Reservas
    reserva_total = p.RESERVA_REVISAO + p.RESERVA_SIMULADO + p.RESERVA_FOLGA
    horas_revisao = horas_liquidas_totais * p.RESERVA_REVISAO
    horas_simulado = horas_liquidas_totais * p.RESERVA_SIMULADO
    horas_folga = horas_liquidas_totais * p.RESERVA_FOLGA
    horas_estudo_novo = horas_liquidas_totais * (1 - reserva_total)
    
    # 6. Disciplinas e prioridades
    disciplinas_raw = _extrair_disciplinas_posicao(pos)
    if not disciplinas_raw:
        return PlanoSemanal(
            posicao_id=pos.id,
            cargo=pos.nome,
            data_prova=data_prova,
            hoje=hoje,
            dias_restantes=dias_restantes,
            horas_liquidas_totais=round(horas_liquidas_totais, 1),
            horas_estudo_novo=round(horas_estudo_novo, 1),
            horas_revisao=round(horas_revisao, 1),
            horas_simulado=round(horas_simulado, 1),
            horas_folga=round(horas_folga, 1),
            disciplinas=[],
            semanas=[],
            avisos=["Nenhuma disciplina materializada para este cargo"],
            parametros={"versao": p.VERSAO},
        )
    
    dominios = _buscar_dominio_por_disciplina(db)
    disciplinas_plano = _calcular_prioridades(disciplinas_raw, dominios)
    
    # 7. Distribuição de horas
    disciplinas_plano = _distribuir_horas(disciplinas_plano, horas_estudo_novo)
    
    # 8. Verifica se horas cobrem o edital
    total_horas_necessarias = sum(d.horas_sugeridas for d in disciplinas_plano)
    avisos = []
    if total_horas_necessarias > horas_estudo_novo * 1.5:
        avisos.append(
            f"⚠️ Horas necessárias ({total_horas_necessarias:.1f}h) muito acima do disponível "
            f"({horas_estudo_novo:.1f}h). Opções: focar nas maiores pesos, "
            f"adiar prova-alvo, ou escolher outro edital."
        )
    elif total_horas_necessarias > horas_estudo_novo:
        avisos.append(
            f"⚠️ Horas necessárias ({total_horas_necessarias:.1f}h) excedem o disponível "
            f"({horas_estudo_novo:.1f}h). Considere priorizar disciplinas de maior peso."
        )
    
    # 9. Gera semanas
    semanas = _gerar_semanas(hoje, data_prova, disciplinas_plano, hs, hf)
    
    return PlanoSemanal(
        posicao_id=pos.id,
        cargo=pos.nome,
        data_prova=data_prova,
        hoje=hoje,
        dias_restantes=dias_restantes,
        horas_liquidas_totais=round(horas_liquidas_totais, 1),
        horas_estudo_novo=round(horas_estudo_novo, 1),
        horas_revisao=round(horas_revisao, 1),
        horas_simulado=round(horas_simulado, 1),
        horas_folga=round(horas_folga, 1),
        disciplinas=disciplinas_plano,
        semanas=semanas,
        avisos=avisos,
        parametros={
            "versao": p.VERSAO,
            "fator_realizacao": p.FATOR_REALIZACAO,
            "reserva_revisao": p.RESERVA_REVISAO,
            "reserva_simulado": p.RESERVA_SIMULADO,
            "reserva_folga": p.RESERVA_FOLGA,
            # ADR-010: disciplina sem medição é reportada como "não medido"
            # (não como 50%). `dominio_padrao` permanece só como registro do
            # parâmetro legado — não é aplicado em `_calcular_prioridades`.
            "dominio_padrao": p.DOMINIO_PADRAO,
            "dominio_ausente": "nao_medido",
            "horas_semana_declaradas": hs,
            "horas_fim_semana_declaradas": hf,
        },
    )


def gerar_plano_para_edital(db: Session, notice_version_id: int) -> list[PlanoSemanal]:
    """Gera plano para todas as posições de um edital."""
    nv = db.get(NoticeVersion, notice_version_id)
    if nv is None:
        return []
    planos = []
    for pos in nv.posicoes:
        planos.append(gerar_plano_semanal(db, pos))
    return planos


def imprimir_plano(plano: PlanoSemanal, escrever: callable = print) -> None:
    """Imprime o plano de forma legível."""
    escrever(f"\n=== PLANO SEMANAL — {plano.cargo} ===")
    escrever(f"Prova: {plano.data_prova.strftime('%d/%m/%Y')} | Hoje: {plano.hoje.strftime('%d/%m/%Y')}")
    escrever(f"Dias úteis restantes: {plano.dias_restantes}")
    escrever(f"\nHoras líquidas totais: {plano.horas_liquidas_totais:.1f}h")
    escrever(f"  Estudo novo: {plano.horas_estudo_novo:.1f}h")
    escrever(f"  Revisões: {plano.horas_revisao:.1f}h")
    escrever(f"  Simulados: {plano.horas_simulado:.1f}h")
    escrever(f"  Folga: {plano.horas_folga:.1f}h")
    
    escrever("\n--- Disciplinas (prioridade = peso × lacuna; lacuna = 1 - domínio) ---")
    for d in plano.disciplinas:
        # ADR-010: sem medição, exibe "não medido" — nunca 50%.
        if d.dominio is None:
            dom = "não medido"
        elif d.dominio < 1:
            dom = f"{d.dominio:.0%}"
        else:
            dom = "medido"
        escrever(f"  {d.nome}: peso={d.peso}, domínio={dom}, "
                f"prioridade={d.prioridade:.2f}, horas={d.horas_sugeridas:.1f}h")
        if d.topicos:
            escrever(f"    Tópicos: {', '.join(d.topicos[:5])}"
                    + (f" (+{len(d.topicos)-5} mais)" if len(d.topicos) > 5 else ""))
    
    if plano.avisos:
        escrever("\n--- AVISOS ---")
        for a in plano.avisos:
            escrever(f"  {a}")
    
    escrever("\n--- Semanas ---")
    for s in plano.semanas:
        obs = " | " + " | ".join(s.observacoes) if s.observacoes else ""
        escrever(f"  Semana {s.numero} ({s.inicio.strftime('%d/%m')}–{s.fim.strftime('%d/%m')}): "
                f"Total {s.horas_totais:.1f}h | "
                f"Estudo {s.horas_estudo_novo:.1f}h | "
                f"Rev {s.horas_revisao:.1f}h | "
                f"Sim {s.horas_simulado:.1f}h | "
                f"Folga {s.horas_folga:.1f}h{obs}")
        for disc_nome, hrs in s.disciplinas:
            escrever(f"    {disc_nome}: {hrs:.1f}h")
        if not s.disciplinas and s.horas_estudo_novo > 0:
            escrever(f"    (horas disponíveis, sem disciplina específica restante)")