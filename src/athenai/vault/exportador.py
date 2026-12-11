"""Exportação de mão única para o cofre Obsidian (GEMINI 5.7, seção 11).

O banco é a fonte estruturada; aqui o estado vira Markdown navegável com
links internos (`[[...]]`). Regras:
- mão única: o AthenAI escreve, o usuário lê e explora;
- idempotente: rodar duas vezes não duplica nem destrói nada;
- só as regiões geradas mudam (ver `athenai.vault.notas`);
- pastas e nomes previsíveis; o `id` no frontmatter é estável e não quebra
  com mudança de nome de arquivo.

Notas exportadas (seção 11): perfil, edital, cargo, plano e disciplina
(Fase 1); assunto, questão, erro e conceito fraco (Fase 2 — derivadas do
banco de questões e do Knowledge Graph); material, revisão, simulado,
ciclo e histórico (Fase A2b — documentos, cartões SM-2, simulados, ciclo
contínuo de estudos e auditoria agrupada por mês).

O parâmetro `escopo` permite exportar só alguns tipos de nota (parcial,
sem reescrever o resto); `None` exporta tudo.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from athenai.contests import compatibilidade as mod_comp
from athenai.contests import planejamento as mod_plan
from athenai.contests.models import (
    Discipline,
    NoticeVersion,
    OpportunityUpdate,
    Position,
    Topic,
)
from athenai.core.models import AuditLog
from athenai.knowledge.models import Document, DocumentChunk
from athenai.profile.metas import metas_ativas
from athenai.profile.models import AvailabilitySlot, ProfileFact
from athenai.questions.grafo import (
    AMOSTRA_MINIMA_FRACO,
    LIMIAR_CONCEITO_FRACO,
    construir_grafo,
)
from athenai.questions.models import (
    Attempt,
    ErrorAnalysis,
    PreparationPlan,
    Question,
    SpacedRepetitionCard,
    StudyBlock,
    StudyDifficulty,
    StudySession,
)
from athenai.questions.simulados import Simulado, SimuladoItem
from athenai.questions.tentativas import calcular_desempenho_por_assunto
from athenai.vault.notas import atualizar_nota

PASTA_RAIZ = "AthenAI"

# Limites das notas geradas — todo corte é anunciado no próprio conteúdo.
TRECHO_MATERIAL_MAX = 800   # caracteres do trecho de cada nota de material
LIMITE_HISTORICO_MES = 200  # eventos de auditoria por nota mensal

# Tipos de nota (canônicos): valem para o frontmatter `tipo` e para o
# parâmetro `escopo` de `exportar_vault`.
TIPOS_NOTA: frozenset[str] = frozenset(
    {
        "perfil",
        "edital",
        "cargo",
        "plano",
        "disciplina",
        "indice",
        "assunto",
        "questao",
        "erro",
        "conceito_fraco",
        "material",
        "revisao",
        "simulado",
        "ciclo",
        "historico",
    }
)

# Sinônimos aceitos no escopo (plural e "conceitos-fracos"), mapeados para
# o tipo canônico — ex.: `escopo={"questoes", "erros"}`.
_ALIASES_ESCOPO: dict[str, str] = {
    "editais": "edital",
    "cargos": "cargo",
    "planos": "plano",
    "disciplinas": "disciplina",
    "assuntos": "assunto",
    "questoes": "questao",
    "erros": "erro",
    "conceitos_fracos": "conceito_fraco",
    "conceitos-fracos": "conceito_fraco",
    "materiais": "material",
    "revisoes": "revisao",
    "simulados": "simulado",
    "ciclos": "ciclo",
    "historicos": "historico",
}


def _normalizar_escopo(escopo: Iterable[str] | None) -> set[str] | None:
    """Normaliza o escopo para tipos canônicos; `None` significa todos.

    Tipo desconhecido levanta `ValueError`: um escopo com erro de digitação
    não pode exportar em silêncio menos do que foi pedido.
    """
    if escopo is None:
        return None
    tipos: set[str] = set()
    for item in escopo:
        chave = str(item).strip().lower()
        canonico = _ALIASES_ESCOPO.get(chave, chave)
        if canonico not in TIPOS_NOTA:
            raise ValueError(f"tipo de nota desconhecido no escopo: {item!r}")
        tipos.add(canonico)
    return tipos


@dataclass
class NotaExportada:
    """Resultado da escrita de uma nota."""

    caminho: Path
    tipo: str
    acao: str  # "criada" | "atualizada" | "inalterada"


@dataclass
class ResumoExportacao:
    """Resumo de uma rodada de exportação."""

    vault: Path
    notas: list[NotaExportada] = field(default_factory=list)

    @property
    def criadas(self) -> int:
        return sum(1 for n in self.notas if n.acao == "criada")

    @property
    def atualizadas(self) -> int:
        return sum(1 for n in self.notas if n.acao == "atualizada")

    @property
    def inalteradas(self) -> int:
        return sum(1 for n in self.notas if n.acao == "inalterada")


def slug(texto: str) -> str:
    """Slug estável e sem acentos para nomes de arquivo e links."""
    normalizado = unicodedata.normalize("NFKD", texto)
    sem_acento = "".join(c for c in normalizado if not unicodedata.combining(c))
    sujo = re.sub(r"[^a-z0-9]+", "-", sem_acento.lower())
    return sujo.strip("-") or "sem-nome"


def _valor_legivel(valor: object) -> str:
    if isinstance(valor, (list, tuple)):
        return ", ".join(str(v) for v in valor)
    if isinstance(valor, dict):
        return json.dumps(valor, ensure_ascii=False)
    return str(valor)


def _rotulo_enum(valor: object) -> str:
    """Texto de um valor de coluna Enum (ou de uma string crua)."""
    return str(getattr(valor, "value", valor))


def _resumo_json(valor: object, limite: int = 160) -> str:
    """JSON compacto e truncado para caber numa linha de nota."""
    texto = _valor_legivel(valor)
    if len(texto) <= limite:
        return texto
    return texto[: limite - 1] + "…"


# ---------------------------------------------------------------- conteúdo


def _conteudo_perfil(db: Session) -> str:
    fatos = db.scalars(
        select(ProfileFact)
        .where(ProfileFact.estado == "ativo")
        .order_by(ProfileFact.chave)
    ).all()
    linhas = ["## Fatos do perfil", ""]
    if fatos:
        for f in fatos:
            origem = f.origem
            if f.pergunta_ou_fonte:
                origem += f" — {f.pergunta_ou_fonte}"
            linhas.append(
                f"- `{f.chave}` = {_valor_legivel(f.valor)} "
                f"({origem}, {f.data.date().isoformat()})"
            )
    else:
        linhas.append("- Nenhum fato registrado ainda (rode `athenai entrevista`).")

    linhas += ["", "## Metas", ""]
    metas = metas_ativas(db)
    if metas:
        for m in metas:
            prazo = m.prazo.isoformat() if m.prazo else "sem prazo"
            linhas.append(
                f"- {m.descricao} — prazo: {prazo}, prioridade {m.prioridade}"
            )
    else:
        linhas.append("- Nenhuma meta ativa.")

    linhas += ["", "## Disponibilidade semanal", ""]
    slots = db.scalars(
        select(AvailabilitySlot).order_by(
            AvailabilitySlot.dia_semana, AvailabilitySlot.janela
        )
    ).all()
    if slots:
        from athenai.profile.disponibilidade import NOMES_DIAS

        for s in slots:
            extra = f", energia: {s.energia}" if s.energia else ""
            linhas.append(
                f"- {NOMES_DIAS.get(s.dia_semana, s.dia_semana)}: "
                f"{s.janela} ({s.tipo}{extra})"
            )
    else:
        linhas.append("- Nenhuma janela declarada.")
    return "\n".join(linhas)


def _datas_do_edital(nv: NoticeVersion) -> list[tuple[str, str]]:
    extracao = nv.extracao or {}
    datas = extracao.get("datas") or {}
    pares: list[tuple[str, str]] = []
    for chave in sorted(datas):
        item = datas[chave]
        valor = item.get("valor") if isinstance(item, dict) else item
        if valor:
            pares.append((chave.replace("_", " "), str(valor)))
    return pares


def _campo_edital(nv: NoticeVersion, *caminho: str) -> str | None:
    atual: object = nv.extracao or {}
    for parte in caminho:
        if not isinstance(atual, dict):
            return None
        atual = atual.get(parte)
    if isinstance(atual, dict):
        valor = atual.get("valor")
        return str(valor) if valor is not None else None
    return str(atual) if atual is not None else None


def _conteudo_edital(nv: NoticeVersion, cargos: list[Position]) -> str:
    linhas = [
        f"- Estado da extração: **{nv.extracao_estado}**",
        f"- Versão: {nv.versao}",
        f"- Arquivo: `{nv.arquivo}`",
    ]
    orgao = _campo_edital(nv, "edital", "orgao")
    if orgao:
        linhas.append(f"- Órgão: {orgao}")
    banca = _campo_edital(nv, "edital", "banca")
    if banca:
        linhas.append(f"- Banca: {banca}")

    datas = _datas_do_edital(nv)
    if datas:
        linhas += ["", "## Datas"]
        linhas += [f"- {nome}: {valor}" for nome, valor in datas]

    if cargos:
        linhas += ["", "## Cargos"]
        for pos in cargos:
            alvo = f"{PASTA_RAIZ}/Cargos/{nv.chave}/{slug(pos.nome)}"
            linhas.append(f"- [[{alvo}|{pos.nome}]]")
    return "\n".join(linhas)


def _linhas_elegibilidade(res) -> list[str]:
    eleg = res.elegibilidade
    linhas = ["## Elegibilidade (9.4)", ""]
    linhas.append(f"**Estado:** `{eleg.estado}`")
    if eleg.resumo:
        linhas.append(f"— {eleg.resumo}")
    linhas.append("")
    if eleg.requisitos:
        for r in eleg.requisitos:
            marca = {
                "atendido": "[x]",
                "nao_atendido": "[ ]",
                "indeterminado": "[~]",
            }.get(r.estado, "[ ]")
            pagina = f", p. {r.pagina}" if r.pagina else ""
            linhas.append(
                f"- {marca} {r.texto} ({r.categoria}{pagina}) — "
                f"dado do perfil: {r.dado_perfil or 'não informado'}"
            )
            linhas.append(f"  - {r.justificativa}")
    return linhas


def _linhas_compatibilidade(res) -> list[str]:
    linhas = ["## Compatibilidade (9.5)", ""]
    linhas.append(
        f"- Adequação: **{res.indice_adequacao.valor:.0f}/100** "
        f"(pesos {res.indice_adequacao.peso_versionado})"
    )
    if res.prontidao.valor is None:
        linhas.append(
            f"- Prontidão: sem diagnóstico (amostra {res.prontidao.tamanho_amostra})"
        )
    else:
        linhas.append(
            f"- Prontidão: {res.prontidao.valor:.0f}/100 "
            f"(amostra {res.prontidao.tamanho_amostra})"
        )
    linhas.append(
        f"- Probabilidade: `{res.probabilidade.estado}` — "
        f"{res.probabilidade.justificativa}"
    )
    linhas.append("")
    if res.indice_adequacao.fatores_positivos:
        linhas.append("Fatores que elevam a adequação:")
        for f in res.indice_adequacao.fatores_positivos:
            linhas.append(f"- +{f.valor:.0f} {f.nome} — {f.descricao}")
    if res.indice_adequacao.fatores_negativos:
        linhas.append("Fatores que baixam a adequação:")
        for f in res.indice_adequacao.fatores_negativos:
            linhas.append(f"- {f.valor:.0f} {f.nome} — {f.descricao}")
    return linhas


def _posicoes_do_edital(db: Session, nv: NoticeVersion) -> list[Position]:
    """Consulta explícita: a coleção `nv.posicoes` fica desatualizada na
    mesma sessão em que os cargos foram materializados."""
    return list(
        db.scalars(
            select(Position)
            .where(Position.notice_version_id == nv.id)
            .order_by(Position.nome)
        ).all()
    )


def _disciplinas_da_posicao(db: Session, pos: Position) -> list[Discipline]:
    return list(
        db.scalars(
            select(Discipline)
            .where(Discipline.position_id == pos.id)
            .order_by(Discipline.nome)
        ).all()
    )


def _topicos_da_disciplina(db: Session, disc: Discipline) -> list[Topic]:
    return list(
        db.scalars(
            select(Topic)
            .where(Topic.discipline_id == disc.id)
            .order_by(Topic.texto)
        ).all()
    )


def _conteudo_cargo(
    nv: NoticeVersion, pos: Position, disciplinas: list[Discipline], res
) -> str:
    linhas = [
        f"- Edital: [[{PASTA_RAIZ}/Editais/edital-{nv.chave}|{nv.chave}]]",
        f"- Localidade: {pos.localidade or 'não informada'}",
        f"- Escolaridade: {pos.escolaridade_exigida or 'não informada'}",
    ]
    if pos.formacao_especifica:
        linhas.append(f"- Formação específica: {pos.formacao_especifica}")
    if pos.remuneracao:
        linhas.append(f"- Remuneração: {pos.remuneracao}")
    vagas = []
    if pos.vagas_ampla is not None:
        vagas.append(f"ampla {pos.vagas_ampla}")
    if pos.vagas_pcd is not None:
        vagas.append(f"PCD {pos.vagas_pcd}")
    if vagas:
        linhas.append(f"- Vagas: {' | '.join(vagas)}")
    linhas.append(
        f"- Revisão: {pos.estado_revisao} (origem: {pos.origem})"
    )

    linhas += ["", f"[[{PASTA_RAIZ}/Planos/plano-{nv.chave}-{slug(pos.nome)}|Plano semanal]]"]
    linhas += ["", *_linhas_elegibilidade(res)]

    if disciplinas:
        linhas += ["", "## Disciplinas", ""]
        for d in disciplinas:
            peso = f" — peso {d.peso}" if d.peso is not None else ""
            questoes = (
                f" — {d.quantidade_questoes} questões"
                if d.quantidade_questoes is not None
                else ""
            )
            alvo = f"{PASTA_RAIZ}/Disciplinas/{slug(d.nome)}"
            linhas.append(f"- [[{alvo}|{d.nome}]]{peso}{questoes}")

    linhas += ["", *_linhas_compatibilidade(res)]
    return "\n".join(linhas)


def _conteudo_plano(plano) -> str:
    linhas = [
        f"- Prova: {plano.data_prova.isoformat()} "
        f"(dias úteis restantes: {plano.dias_restantes})",
        f"- Horas líquidas: **{plano.horas_liquidas_totais:.1f}h** "
        f"(estudo novo {plano.horas_estudo_novo:.1f}h, "
        f"revisões {plano.horas_revisao:.1f}h, "
        f"simulados {plano.horas_simulado:.1f}h, "
        f"folga {plano.horas_folga:.1f}h)",
        f"- Parâmetros: {plano.parametros.get('versao', 'v1')}",
    ]
    if plano.avisos:
        linhas += ["", "## Avisos", ""]
        linhas += [f"- {a}" for a in plano.avisos]

    if plano.disciplinas:
        linhas += ["", "## Disciplinas (prioridade = peso × lacuna)", ""]
        for d in plano.disciplinas:
            # ADR-010: sem medição de domínio, exibe "não medido" — nunca 50%.
            dom_txt = "não medido" if d.dominio is None else f"{d.dominio:.0%}"
            linhas.append(
                f"- {d.nome}: {d.horas_sugeridas:.1f}h — peso {d.peso}, "
                f"domínio {dom_txt}, prioridade {d.prioridade:.2f}"
            )

    if plano.semanas:
        linhas += ["", "## Semanas", ""]
        for s in plano.semanas:
            obs = (" — " + "; ".join(s.observacoes)) if s.observacoes else ""
            linhas.append(
                f"- Semana {s.numero} ({s.inicio.isoformat()} a "
                f"{s.fim.isoformat()}): {s.horas_totais:.1f}h "
                f"(estudo {s.horas_estudo_novo:.1f}h, "
                f"revisão {s.horas_revisao:.1f}h, "
                f"simulado {s.horas_simulado:.1f}h, "
                f"folga {s.horas_folga:.1f}h){obs}"
            )
            for nome, hrs in s.disciplinas:
                linhas.append(f"  - {nome}: {hrs:.1f}h")
    return "\n".join(linhas)


def _conteudo_disciplina(nome: str, ocorrencias: list[dict]) -> str:
    linhas = ["## Onde aparece", ""]
    for o in ocorrencias:
        linhas.append(
            f"- [[{o['alvo_cargo']}|{o['cargo']}]] ({o['edital']}) — "
            f"peso {o['peso']}, {o['questoes']}"
        )
    linhas += ["", "## Conteúdo programático", ""]
    vistos: list[str] = []
    for o in ocorrencias:
        for topico in o["topicos"]:
            if topico["texto"] not in vistos:
                vistos.append(topico["texto"])
    if vistos:
        linhas += [f"- {t}" for t in vistos]
    else:
        linhas.append("- Não extraído neste edital.")
    return "\n".join(linhas)


# ------------------------------------------------- conteúdo Fase 2 (questões)


def _link_assunto(disciplina: str, assunto: str) -> str:
    """Caminho (sem `.md`) da nota de assunto — alvo de links `[[...]]`."""
    return f"{PASTA_RAIZ}/Assuntos/{slug(disciplina)}/{slug(assunto)}"


def _link_questao(q: Question) -> str:
    return (
        f"{PASTA_RAIZ}/Questoes/{slug(q.disciplina)}/{slug(q.assunto)}"
        f"/questao-{q.id}"
    )


def _link_erro(causa: str, disciplina: str, assunto: str) -> str:
    return (
        f"{PASTA_RAIZ}/Erros/{slug(causa)}"
        f"/{slug(disciplina)}-{slug(assunto)}"
    )


def _link_conceito_fraco(disciplina: str, assunto: str) -> str:
    return f"{PASTA_RAIZ}/Conceitos-Fracos/{slug(disciplina)}/{slug(assunto)}"


def _slug_chave_card(card: SpacedRepetitionCard) -> str:
    """Slug do nome de arquivo de uma nota de revisão (escopo-chave).

    Cartão sem `escopo_chave` usa o par (tipo, id), que é único na tabela.
    """
    if card.escopo_chave:
        return slug(card.escopo_chave)
    return slug(f"{card.escopo_tipo}-{card.escopo_id}")


def _assunto_do_cartao(card: SpacedRepetitionCard) -> tuple[str, str] | None:
    """`(disciplina, assunto)` de um cartão com escopo `assunto:` legível."""
    if card.escopo_tipo != "assunto":
        return None
    partes = (card.escopo_chave or "").split(":", 2)
    if len(partes) != 3:
        return None
    _, disciplina, assunto = partes
    disciplina, assunto = disciplina.strip(), assunto.strip()
    if not disciplina or not assunto:
        return None
    return disciplina, assunto


def _topicos_relacionados(
    dados: DadosFase2, disciplina: str, assunto: str
) -> list[tuple[str, Topic]]:
    """Tópicos do edital cujo texto casa com o assunto (slug contido).

    A disciplina do tópico pode diferir do nome usado nas questões (ex.:
    "Língua Portuguesa" no edital vs. "Português" no banco), então o
    relacionamento é por texto do conteúdo programático, não por nome de
    disciplina.
    """
    alvo = slug(assunto)
    relacionados: list[tuple[str, Topic]] = []
    for nome_disciplina, topico in dados.topicos:
        texto = slug(topico.texto)
        if alvo == texto or alvo in texto or texto in alvo:
            relacionados.append((nome_disciplina, topico))
    return relacionados


def _conteudo_assunto(item: dict, dados: DadosFase2, fracos: list[dict]) -> str:
    disciplina = item["disciplina"]
    assunto = item["assunto"]
    linhas = [
        f"- Disciplina: [[{PASTA_RAIZ}/Disciplinas/{slug(disciplina)}|{disciplina}]]"
    ]

    desempenho = dados.desempenho.get((disciplina, assunto))
    if desempenho:
        linhas.append(
            f"- Taxa de acerto: **{desempenho['taxa']}%** "
            f"({desempenho['acertos']}/{desempenho['total']} — "
            f"amostra {desempenho['amostra']}, tentativas independentes)"
        )
    else:
        linhas.append("- Taxa de acerto: sem tentativas independentes registradas")
    linhas.append(f"- Questões no banco: {len(item['questoes'])}")

    relacionados = _topicos_relacionados(dados, disciplina, assunto)
    linhas += ["", "## Tópicos do edital", ""]
    if relacionados:
        for nome_disciplina, topico in relacionados:
            pagina = f", p. {topico.pagina}" if topico.pagina is not None else ""
            linhas.append(
                f"- {nome_disciplina}: {topico.texto} — estado pedagógico: "
                f"**{topico.estado_pedagogico}**{pagina}"
            )
    else:
        linhas.append("- Nenhum tópico do edital relacionado a este assunto.")

    linhas += ["", "## Questões", ""]
    if item["questoes"]:
        for q in item["questoes"]:
            linhas.append(
                f"- [[{_link_questao(q)}|Questão {q.id}]] — {q.banca} {q.ano}"
            )
    else:
        linhas.append("- Nenhuma questão classificada neste assunto.")

    linhas += ["", "## Erros", ""]
    erros = [
        g
        for g in dados.grupos_erro
        if g["disciplina"] == disciplina and g["assunto"] == assunto
    ]
    if erros:
        for g in erros:
            linhas.append(
                f"- [[{_link_erro(g['causa'], disciplina, assunto)}|{g['causa']}]] "
                f"— {len(g['ocorrencias'])} ocorrência(s)"
            )
    else:
        linhas.append("- Nenhum erro registrado para este assunto.")

    fraco = next(
        (
            f
            for f in fracos
            if f["disciplina"] == disciplina and f["assunto"] == assunto
        ),
        None,
    )
    if fraco is not None:
        linhas += [
            "",
            "## Conceito fraco",
            "",
            f"- [[{_link_conceito_fraco(disciplina, assunto)}|"
            f"{assunto} ({disciplina})]] — {fraco['taxa_acerto']}% "
            f"em {fraco['amostra']} tentativas",
        ]
    return "\n".join(linhas)


def _conteudo_questao(q: Question, tentativas: list[Attempt]) -> str:
    linhas = [
        f"- Assunto: [[{_link_assunto(q.disciplina, q.assunto)}|"
        f"{q.disciplina} — {q.assunto}]]",
        f"- Banca: {q.banca} ({q.ano})",
        f"- Órgão: {q.orgao} — cargo {q.cargo}",
        f"- Origem: {q.origem}",
    ]
    if q.fonte_arquivo:
        fonte = f"- Fonte: `{q.fonte_arquivo}`"
        if q.pagina_fonte is not None:
            fonte += f", p. {q.pagina_fonte}"
        if q.questao_numero is not None:
            fonte += f", questão nº {q.questao_numero}"
        linhas.append(fonte)
    linhas.append(f"- Gabarito: **{q.gabarito}**")

    linhas += ["", "## Enunciado", "", q.enunciado]
    if q.texto_apoio:
        linhas += ["", "## Texto de apoio", "", q.texto_apoio]

    linhas += ["", "## Tentativas", ""]
    if tentativas:
        for t in tentativas:
            if t.acerto is None:
                resultado = "não avaliado"
            else:
                resultado = "acertou" if t.acerto else "errou"
            detalhes = [f"resposta **{t.resposta}**", resultado]
            if t.tempo_segundos is not None:
                detalhes.append(f"{t.tempo_segundos}s")
            if t.confianca_declarada is not None:
                detalhes.append(f"confiança {t.confianca_declarada}%")
            detalhes.append(f"assistência {t.nivel_assistencia}")
            detalhes.append(f"sessão {t.tipo_sessao}")
            linhas.append(
                f"- {t.data.isoformat(sep=' ', timespec='seconds')}: "
                + " — ".join(detalhes)
            )
    else:
        linhas.append("- Nenhuma tentativa registrada.")
    return "\n".join(linhas)


def _conteudo_erro(grupo: dict) -> str:
    disciplina = grupo["disciplina"]
    assunto = grupo["assunto"]
    ocorrencias = grupo["ocorrencias"]
    linhas = [
        f"- Causa: **{grupo['causa']}**",
        f"- Assunto: [[{_link_assunto(disciplina, assunto)}|"
        f"{disciplina} — {assunto}]]",
        f"- Ocorrências: {len(ocorrencias)}",
    ]
    por_origem: dict[str, int] = {}
    for o in ocorrencias:
        origem = o["erro"].origem_causa
        por_origem[origem] = por_origem.get(origem, 0) + 1
    linhas.append(
        "- Origem da causa: "
        + ", ".join(
            f"{origem} ({n})" for origem, n in sorted(por_origem.items())
        )
    )

    linhas += ["", "## Ocorrências", ""]
    for o in ocorrencias:
        erro, questao, tentativa = o["erro"], o["questao"], o["tentativa"]
        data = (
            tentativa.data.isoformat(sep=" ", timespec="seconds")
            if tentativa is not None
            else "sem data"
        )
        resposta = tentativa.resposta if tentativa is not None else "—"
        linhas.append(
            f"- [[{_link_questao(questao)}|Questão {questao.id}]] em {data}: "
            f"resposta {resposta} — origem {erro.origem_causa}"
        )
        if erro.observacao:
            linhas.append(f"  - Observação: {erro.observacao}")
    return "\n".join(linhas)


def _conteudo_conceito_fraco(
    fraco: dict, cartoes: list[SpacedRepetitionCard]
) -> str:
    disciplina = fraco["disciplina"]
    assunto = fraco["assunto"]
    linhas = [
        f"- Assunto: [[{_link_assunto(disciplina, assunto)}|"
        f"{disciplina} — {assunto}]]",
        f"- Taxa de acerto: **{fraco['taxa_acerto']}%** "
        f"(limiar: abaixo de {LIMIAR_CONCEITO_FRACO:g}%)",
        f"- Amostra: {fraco['amostra']} tentativas independentes "
        f"(mínimo {AMOSTRA_MINIMA_FRACO})",
        f"- Confiança: {fraco['confianca']}",
    ]
    linhas += ["", "## Revisões", ""]
    if cartoes:
        for card in cartoes:
            linhas.append(
                f"- Cartão #{card.id} ({card.escopo_chave or card.escopo_tipo}): "
                f"próxima revisão {card.proxima_revisao.isoformat()}, "
                f"intervalo {card.intervalo_dias}d, EF {card.facilidade:g} — "
                f"[[{_link_assunto(disciplina, assunto)}|revisar {assunto}]]"
            )
    else:
        linhas.append("- Nenhum cartão de revisão para este assunto.")
    return "\n".join(linhas)


# --------------------------------------- conteúdo Fase A2b (novos tipos)


def _conteudo_material(
    doc: Document,
    pagina: int,
    chunks: list[DocumentChunk],
    *,
    edital: NoticeVersion | None,
) -> str:
    linhas = [
        f"- Arquivo: `{doc.filename}`",
        f"- Tipo: {_rotulo_enum(doc.doc_type)} — status: "
        f"**{_rotulo_enum(doc.status)}**",
        f"- Páginas: {doc.total_pages} — pedaços indexados: {doc.total_chunks}",
        f"- Importado em: {doc.created_at.isoformat(sep=' ', timespec='seconds')}",
    ]
    if edital is not None:
        linhas.append(
            f"- Edital: [[{PASTA_RAIZ}/Editais/edital-{edital.chave}|{edital.chave}]]"
        )
    # `DocumentChunk` não guarda disciplina/assunto: sem ligação real com o
    # grafo, a nota diz isso em vez de inventar vínculo.
    linhas.append("- Assunto coberto: sem ligação identificada")

    linhas += ["", f"## Trecho — página {pagina}", ""]
    texto = "\n\n".join(c.text for c in chunks)
    if len(texto) > TRECHO_MATERIAL_MAX:
        texto = texto[:TRECHO_MATERIAL_MAX] + "…"
    linhas.append(texto)

    linhas += ["", "## Pedaços nesta página", ""]
    for c in chunks:
        linhas.append(f"- pedaço {c.chunk_index} (p. {c.page_start}–{c.page_end})")
    return "\n".join(linhas)


def _conteudo_revisao(card: SpacedRepetitionCard, hoje: date) -> str:
    escopo = f"`{card.escopo_tipo}`"
    if card.escopo_chave:
        escopo += f" — `{card.escopo_chave}`"
    else:
        escopo += f" — id {card.escopo_id}"
    qualidade = (
        card.ultima_qualidade if card.ultima_qualidade is not None else "sem registro"
    )
    linhas = [
        f"- Escopo: {escopo}",
        f"- Intervalo: {card.intervalo_dias} dia(s)",
        f"- Facilidade (EF): {card.facilidade:g}",
        f"- Repetições: {card.repeticoes}",
        f"- Última qualidade (SM-2): {qualidade}",
    ]

    linha = f"- Próxima revisão: {card.proxima_revisao.isoformat()}"
    if card.proxima_revisao < hoje:
        linha += f" — **VENCIDA** (hoje: {hoje.isoformat()})"
    linhas.append(linha)

    par = _assunto_do_cartao(card)
    if par is not None:
        disciplina, assunto = par
        linhas.append(
            f"- Assunto: [[{_link_assunto(disciplina, assunto)}|"
            f"{disciplina} — {assunto}]]"
        )
    return "\n".join(linhas)


def _conteudo_simulado(
    sim: Simulado, itens: list[SimuladoItem], *, edital_conhecido: bool
) -> str:
    if edital_conhecido:
        edital = (
            f"[[{PASTA_RAIZ}/Editais/edital-{slug(sim.edital_chave)}|"
            f"{sim.edital_chave}]]"
        )
    else:
        edital = sim.edital_chave
    linhas = [
        f"- Edital: {edital}",
        f"- Cargo: {sim.cargo}",
        f"- Estado: **{sim.estado}**",
    ]
    if sim.tempo_limite_minutos is not None:
        linhas.append(f"- Tempo limite: {sim.tempo_limite_minutos} min")
    else:
        linhas.append("- Tempo limite: não definido")
    if sim.iniciado_em is not None:
        linhas.append(
            f"- Iniciado em: {sim.iniciado_em.isoformat(sep=' ', timespec='seconds')}"
        )
    if sim.concluido_em is not None:
        linhas.append(
            f"- Concluído em: {sim.concluido_em.isoformat(sep=' ', timespec='seconds')}"
        )
    linhas.append(
        f"- Resultado: **{sim.acertos}** acerto(s) de {sim.total_questoes} — "
        f"taxa de acerto {sim.taxa_acerto:g}%"
    )
    if sim.nota_ponderada is not None:
        linhas.append(f"- Nota ponderada: {sim.nota_ponderada:g}")
    else:
        linhas.append("- Nota ponderada: sem nota")

    linhas += ["", "## Composição", ""]
    if sim.composicao:
        for nome in sorted(sim.composicao):
            linhas.append(f"- {nome}: {_valor_legivel(sim.composicao[nome])}")
    else:
        linhas.append("- Sem composição registrada.")

    linhas += ["", "## Itens", ""]
    if itens:
        for item in itens:
            if item.acerto is None:
                marca = "—"
            else:
                marca = "✓" if item.acerto else "✗"
            detalhes = [
                f"resposta {item.resposta}" if item.resposta else "sem resposta",
                f"peso {item.peso:g}",
            ]
            if item.tempo_segundos is not None:
                detalhes.append(f"{item.tempo_segundos}s")
            linhas.append(
                f"- {item.ordem}. {marca} {item.disciplina} — {item.assunto} — "
                + ", ".join(detalhes)
            )
    else:
        linhas.append("- Nenhum item registrado.")
    return "\n".join(linhas)


def _rotulo_bloco(bloco: StudyBlock) -> str:
    if bloco.topico_texto:
        return f"{bloco.disciplina_nome} — {bloco.topico_texto}"
    return bloco.disciplina_nome


def _conteudo_ciclo(item: dict) -> str:
    plano = item["plano"]
    pos = item["pos"]
    edital = item["edital"]
    linhas = [
        f"- Estado: **{plano.estado}**",
        f"- Período: {plano.data_inicio.isoformat()} a "
        f"{plano.data_prova.isoformat()} "
        f"({plano.dias_restantes} dia(s) restante(s))",
        f"- Horas líquidas: **{plano.horas_liquidas_total:.1f}h** "
        f"(estudo novo {plano.horas_estudo_novo:.1f}h, "
        f"revisões {plano.horas_revisao:.1f}h, "
        f"simulados {plano.horas_simulados:.1f}h, "
        f"folga {plano.horas_folga:.1f}h)",
    ]
    if pos is not None and edital is not None:
        linhas.append(
            f"- Cargo: [[{PASTA_RAIZ}/Cargos/{edital.chave}/{slug(pos.nome)}|"
            f"{pos.nome}]] — "
            f"[[{PASTA_RAIZ}/Planos/plano-{edital.chave}-{slug(pos.nome)}|"
            f"plano semanal]]"
        )
    if plano.aviso_deficit:
        linhas.append(f"- Aviso: {plano.aviso_deficit}")
    atual = item["atual"]
    if atual is not None:
        linhas.append(
            f"- Bloco atual: [{atual.ordem}] {_rotulo_bloco(atual)} ({atual.estado})"
        )

    linhas += ["", "## Sequência de blocos", ""]
    if item["blocos"]:
        for bloco in item["blocos"]:
            linhas.append(
                f"- [{bloco.ordem}] {bloco.tipo} — {_rotulo_bloco(bloco)} — "
                f"**{bloco.estado}** — "
                f"{bloco.duracao_realizada_min}/{bloco.duracao_planejada_min} min"
            )
            if bloco.justificativa:
                linhas.append(f"  - Justificativa: {bloco.justificativa}")
    else:
        linhas.append("- Nenhum bloco no ciclo.")

    linhas += ["", "## Sessões", ""]
    if item["sessoes"]:
        for sessao, ordem in item["sessoes"]:
            fim = (
                sessao.fim.isoformat(sep=" ", timespec="seconds")
                if sessao.fim is not None
                else "em aberto"
            )
            resultado = sessao.resultado if sessao.resultado else "—"
            linhas.append(
                f"- Bloco [{ordem}]: "
                f"{sessao.inicio.isoformat(sep=' ', timespec='seconds')} → {fim} — "
                f"{sessao.estado}/{resultado} — {sessao.minutos} min"
            )
    else:
        linhas.append("- Nenhuma sessão registrada.")

    linhas += ["", "## Dificuldades registradas", ""]
    if item["dificuldades"]:
        for dificuldade, ordem in item["dificuldades"]:
            topico = (
                f" — {dificuldade.topico_texto}" if dificuldade.topico_texto else ""
            )
            linhas.append(
                f"- Bloco [{ordem}] {dificuldade.disciplina_nome}{topico}: "
                f"{dificuldade.motivo}"
            )
    else:
        linhas.append("- Nenhuma dificuldade registrada.")
    return "\n".join(linhas)


def _conteudo_historico(item: dict) -> str:
    total = item["total"]
    logs = item["logs"]
    linhas = [
        f"- Período: {item['mes']}",
        f"- Eventos de auditoria: {total}",
    ]
    if len(logs) < total:
        linhas.append(
            f"- **Aviso:** exibindo os {len(logs)} eventos mais recentes de "
            f"{total} (os {total - len(logs)} mais antigos foram omitidos)."
        )

    linhas += ["", "## Eventos", ""]
    if logs:
        for log in logs:
            reversivel = "reversível" if log.reversivel else "irreversível"
            linha = (
                f"- {log.data.isoformat(sep=' ', timespec='seconds')} — "
                f"**{log.ator}** — {log.acao} — {reversivel}"
            )
            if log.entrada:
                linha += f" — entrada: {_resumo_json(log.entrada)}"
            if log.resultado:
                linha += f" — resultado: {_resumo_json(log.resultado)}"
            linhas.append(linha)
    else:
        linhas.append("- Nenhum evento de auditoria neste mês.")

    linhas += ["", "## Mudanças de oportunidade", ""]
    if item["updates"]:
        for update in item["updates"]:
            descricao = f" — {update.descricao}" if update.descricao else ""
            linhas.append(
                f"- {update.data.isoformat(sep=' ', timespec='seconds')} — "
                f"{update.situacao_anterior or '—'} → "
                f"{update.situacao_nova}{descricao}"
            )
    else:
        linhas.append("- Nenhuma mudança de situação registrada.")
    return "\n".join(linhas)


def _conteudo_indice(
    editais: list[tuple[NoticeVersion, list[Position]]],
    *,
    dados: DadosFase2 | None = None,
    fracos: list[dict] | None = None,
    materiais: list[dict] | None = None,
    revisoes: list[SpacedRepetitionCard] | None = None,
    simulados: list[dict] | None = None,
    ciclos: list[dict] | None = None,
    historico: list[dict] | None = None,
) -> str:
    linhas = ["## Editais", ""]
    if not editais:
        linhas.append("- Nenhum edital importado ainda.")
    for nv, cargos in editais:
        linhas.append(
            f"- [[{PASTA_RAIZ}/Editais/edital-{nv.chave}|{nv.chave}]] "
            f"({nv.extracao_estado}, {len(cargos)} cargo(s))"
        )
        for pos in cargos:
            alvo = f"{PASTA_RAIZ}/Cargos/{nv.chave}/{slug(pos.nome)}"
            linhas.append(f"  - [[{alvo}|{pos.nome}]]")

    linhas += ["", "## Assuntos", ""]
    itens = _agrupar_assuntos(dados) if dados is not None else []
    if itens:
        for it in itens:
            linhas.append(
                f"- [[{_link_assunto(it['disciplina'], it['assunto'])}|"
                f"{it['disciplina']} — {it['assunto']}]]"
            )
    else:
        linhas.append("- Nenhum assunto no banco de questões.")

    linhas += ["", "## Questões", ""]
    if dados is not None and dados.questoes:
        for q in dados.questoes:
            linhas.append(
                f"- [[{_link_questao(q)}|Questão {q.id} — "
                f"{q.disciplina}/{q.assunto}]] ({q.banca} {q.ano})"
            )
    else:
        linhas.append("- Nenhuma questão no banco.")

    linhas += ["", "## Erros", ""]
    if dados is not None and dados.grupos_erro:
        for g in dados.grupos_erro:
            linhas.append(
                f"- [[{_link_erro(g['causa'], g['disciplina'], g['assunto'])}|"
                f"{g['causa']} — {g['disciplina']}/{g['assunto']}]] "
                f"({len(g['ocorrencias'])} ocorrência(s))"
            )
    else:
        linhas.append("- Nenhum erro analisado.")

    linhas += ["", "## Conceitos fracos", ""]
    if fracos:
        for f in fracos:
            linhas.append(
                f"- [[{_link_conceito_fraco(f['disciplina'], f['assunto'])}|"
                f"{f['assunto']} ({f['disciplina']})]] — "
                f"{f['taxa_acerto']}% em {f['amostra']} tentativas"
            )
    else:
        linhas.append("- Nenhum conceito fraco derivado.")

    linhas += ["", "## Materiais", ""]
    if materiais:
        for m in materiais:
            nome = m["doc"].filename
            if m["paginas"]:
                primeira = min(m["paginas"])
                linhas.append(
                    f"- [[{PASTA_RAIZ}/Materiais/{slug(nome)}/pagina-{primeira}|"
                    f"{nome}]] ({m['doc'].total_pages} página(s), "
                    f"{m['doc'].total_chunks} pedaço(s))"
                )
            else:
                linhas.append(f"- {nome} (sem trecho extraído)")
    else:
        linhas.append("- Nenhum material importado.")

    linhas += ["", "## Revisões", ""]
    if revisoes:
        for card in revisoes:
            rotulo = card.escopo_chave or f"{card.escopo_tipo} {card.escopo_id}"
            linhas.append(
                f"- [[{PASTA_RAIZ}/Revisoes/{_slug_chave_card(card)}|{rotulo}]] — "
                f"próxima {card.proxima_revisao.isoformat()}"
            )
    else:
        linhas.append("- Nenhum cartão de revisão.")

    linhas += ["", "## Simulados", ""]
    if simulados:
        for entrada in simulados:
            sim = entrada["simulado"]
            alvo = f"{PASTA_RAIZ}/Simulados/{slug(sim.edital_chave)}/{slug(sim.nome)}"
            linhas.append(
                f"- [[{alvo}|{sim.nome}]] ({sim.edital_chave}, {sim.estado})"
            )
    else:
        linhas.append("- Nenhum simulado.")

    linhas += ["", "## Ciclos", ""]
    if ciclos:
        for entrada in ciclos:
            linhas.append(
                f"- [[{PASTA_RAIZ}/Ciclos/{entrada['nome']}|"
                f"{entrada['rotulo']}]] ({entrada['plano'].estado})"
            )
    else:
        linhas.append("- Nenhum ciclo de estudos.")

    linhas += ["", "## Histórico", ""]
    if historico:
        for entrada in historico:
            linhas.append(
                f"- [[{PASTA_RAIZ}/Historico/{entrada['mes']}|"
                f"{entrada['mes']}]] ({entrada['total']} evento(s))"
            )
    else:
        linhas.append("- Nenhum evento registrado.")
    return "\n".join(linhas)


# ------------------------------------------------------------- exportação


def _editais_ultima_versao(db: Session) -> list[NoticeVersion]:
    todos = db.scalars(
        select(NoticeVersion).order_by(NoticeVersion.chave, NoticeVersion.versao)
    ).all()
    ultimas: dict[str, NoticeVersion] = {}
    for nv in todos:
        ultimas[nv.chave] = nv  # ordenado por versão ascendente
    return sorted(ultimas.values(), key=lambda n: n.chave)


# --------------------------------------------------- dados da Fase 2 (banco)


@dataclass
class DadosFase2:
    """Dados de questões agregados uma vez por rodada de exportação.

    Os quatro tipos novos (assunto, questão, erro, conceito fraco) e o
    índice leem tudo daqui — ordem determinística em todas as listas, para
    a reexportação ser byte a byte igual.
    """

    questoes: list[Question] = field(default_factory=list)
    tentativas: dict[int, list[Attempt]] = field(default_factory=dict)
    grupos_erro: list[dict] = field(default_factory=list)
    desempenho: dict[tuple[str, str], dict] = field(default_factory=dict)
    topicos: list[tuple[str, Topic]] = field(default_factory=list)


def _agrupar_erros(db: Session) -> list[dict]:
    """Agrupa `ErrorAnalysis` por (causa, disciplina, assunto).

    Uma nota de erro por grupo (padrão do grafo: `erro_recorrente`), com as
    ocorrências ligadas à questão e à tentativa de origem.
    """
    grupos: dict[tuple[str, str, str], dict] = {}
    for erro in db.scalars(select(ErrorAnalysis).order_by(ErrorAnalysis.id)).all():
        questao = erro.questao
        chave = (erro.causa, questao.disciplina, questao.assunto)
        grupo = grupos.setdefault(
            chave,
            {
                "causa": erro.causa,
                "disciplina": questao.disciplina,
                "assunto": questao.assunto,
                "ocorrencias": [],
            },
        )
        grupo["ocorrencias"].append(
            {"erro": erro, "questao": questao, "tentativa": erro.tentativa}
        )
    return sorted(
        grupos.values(), key=lambda g: (g["causa"], g["disciplina"], g["assunto"])
    )


def _coletar_dados_fase2(db: Session) -> DadosFase2:
    dados = DadosFase2()
    dados.questoes = list(
        db.scalars(
            select(Question).order_by(
                Question.disciplina, Question.assunto, Question.id
            )
        ).all()
    )
    for tentativa in db.scalars(
        select(Attempt).order_by(Attempt.question_id, Attempt.data, Attempt.id)
    ).all():
        dados.tentativas.setdefault(tentativa.question_id, []).append(tentativa)
    for metrica in calcular_desempenho_por_assunto(db):
        dados.desempenho[(metrica["disciplina"], metrica["assunto"])] = metrica
    dados.topicos = [
        (nome_disciplina, topico)
        for topico, nome_disciplina in db.execute(
            select(Topic, Discipline.nome)
            .join(Discipline, Topic.discipline_id == Discipline.id)
            .order_by(Discipline.nome, Topic.texto, Topic.id)
        ).all()
    ]
    dados.grupos_erro = _agrupar_erros(db)
    return dados


def _agrupar_assuntos(dados: DadosFase2 | None) -> list[dict]:
    """Itens de nota por (disciplina, assunto): questões + tópicos do edital.

    A chave é o par exato de nomes (o mesmo que usam `Question`, as métricas
    de desempenho e o grafo) — o banco de questões e o edital podem nomear
    a disciplina diferente (ex.: "Português" vs. "Língua Portuguesa") e isso
    vira notas distintas, sem invenção de equivalência.
    """
    if dados is None:
        return []
    itens: dict[tuple[str, str], dict] = {}

    def item(disciplina: str, assunto: str) -> dict:
        return itens.setdefault(
            (disciplina, assunto),
            {"disciplina": disciplina, "assunto": assunto, "questoes": []},
        )

    for q in dados.questoes:
        item(q.disciplina, q.assunto)["questoes"].append(q)
    for nome_disciplina, topico in dados.topicos:
        item(nome_disciplina, topico.texto)
    return [
        itens[chave]
        for chave in sorted(itens, key=lambda c: (slug(c[0]), slug(c[1])))
    ]


def _conceitos_fracos(db: Session) -> list[dict]:
    """Nós `conceito_fraco` do grafo (já filtrados por amostra e limiar)."""
    grafo = construir_grafo(db)
    total = sum(1 for n in grafo.nos.values() if n.tipo == "conceito_fraco")
    return grafo.conceitos_fracos(limite=total)


def _cartoes_do_assunto(
    db: Session, disciplina: str, assunto: str
) -> list[SpacedRepetitionCard]:
    """Cartões SM-2 com escopo `assunto:{disciplina}:{assunto}`."""
    chave = f"assunto:{disciplina}:{assunto}"
    return list(
        db.scalars(
            select(SpacedRepetitionCard)
            .where(
                SpacedRepetitionCard.escopo_tipo == "assunto",
                SpacedRepetitionCard.escopo_chave == chave,
            )
            .order_by(
                SpacedRepetitionCard.proxima_revisao, SpacedRepetitionCard.id
            )
        ).all()
    )


# --------------------------------- dados Fase A2b (novos tipos, por rodada)


def _coletar_materiais(db: Session) -> list[dict]:
    """Documentos com os pedaços agrupados pela página inicial (ordem estável).

    Não existe ligação material ↔ assunto no modelo; a nota exportada diz
    "sem ligação identificada". O edital de origem (`notice_version_id`)
    existe de verdade e vira link quando a versão está no banco.
    """
    docs = db.scalars(
        select(Document).order_by(Document.filename, Document.id)
    ).all()
    por_documento: dict[int, list[DocumentChunk]] = {}
    for chunk in db.scalars(
        select(DocumentChunk)
        .order_by(
            DocumentChunk.document_id,
            DocumentChunk.chunk_index,
            DocumentChunk.id,
        )
    ).all():
        por_documento.setdefault(chunk.document_id, []).append(chunk)

    itens: list[dict] = []
    for doc in docs:
        paginas: dict[int, list[DocumentChunk]] = {}
        for chunk in por_documento.get(doc.id, []):
            paginas.setdefault(chunk.page_start, []).append(chunk)
        edital = (
            db.get(NoticeVersion, doc.notice_version_id)
            if doc.notice_version_id is not None
            else None
        )
        itens.append({"doc": doc, "paginas": paginas, "edital": edital})
    return itens


def _coletar_cartoes(db: Session) -> list[SpacedRepetitionCard]:
    """Cartões SM-2 em ordem estável (escopo único por tipo + id)."""
    return list(
        db.scalars(
            select(SpacedRepetitionCard).order_by(
                SpacedRepetitionCard.escopo_tipo, SpacedRepetitionCard.escopo_id
            )
        ).all()
    )


def _coletar_simulados(db: Session) -> list[dict]:
    """Simulados com os itens em ordem de prova (ordem, id)."""
    simulados = db.scalars(
        select(Simulado).order_by(Simulado.edital_chave, Simulado.nome, Simulado.id)
    ).all()
    itens: list[dict] = []
    for sim in simulados:
        itens.append(
            {
                "simulado": sim,
                "itens": list(
                    db.scalars(
                        select(SimuladoItem)
                        .where(SimuladoItem.simulado_id == sim.id)
                        .order_by(SimuladoItem.ordem, SimuladoItem.id)
                    ).all()
                ),
            }
        )
    return itens


def _nome_arquivo_ciclo(
    plano: PreparationPlan, pos: Position | None, edital: NoticeVersion | None
) -> str:
    """Nome base da nota do ciclo — mesmo padrão do plano semanal."""
    if pos is not None:
        chave = edital.chave if edital is not None else "sem-edital"
        return f"plano-{slug(chave)}-{slug(pos.nome)}"
    return f"plano-{plano.id}"


def _coletar_ciclos(db: Session) -> list[dict]:
    """Todos os `PreparationPlan`, com blocos, sessões e dificuldades.

    `athenai.contests.ciclo.estado_ciclo` só descreve o ciclo ATIVO; a
    exportação cobre todos os planos, então cada dado é consultado
    diretamente com ordenação estável (reexportação byte a byte).
    """
    planos = db.scalars(select(PreparationPlan).order_by(PreparationPlan.id)).all()
    itens: list[dict] = []
    for plano in planos:
        pos = db.get(Position, plano.position_id)
        edital = pos.edital if pos is not None else None
        blocos = list(
            db.scalars(
                select(StudyBlock)
                .where(StudyBlock.plano_id == plano.id)
                .order_by(StudyBlock.ordem, StudyBlock.id)
            ).all()
        )
        sessoes = list(
            db.execute(
                select(StudySession, StudyBlock.ordem)
                .join(StudyBlock, StudySession.block_id == StudyBlock.id)
                .where(StudyBlock.plano_id == plano.id)
                .order_by(StudySession.inicio, StudySession.id)
            ).all()
        )
        dificuldades = list(
            db.execute(
                select(StudyDifficulty, StudyBlock.ordem)
                .join(StudyBlock, StudyDifficulty.block_id == StudyBlock.id)
                .where(StudyBlock.plano_id == plano.id)
                .order_by(StudyDifficulty.id)
            ).all()
        )
        atual = (
            db.get(StudyBlock, plano.bloco_atual_id)
            if plano.bloco_atual_id is not None
            else None
        )
        itens.append(
            {
                "plano": plano,
                "pos": pos,
                "edital": edital,
                "nome": _nome_arquivo_ciclo(plano, pos, edital),
                "rotulo": pos.nome if pos is not None else f"ciclo {plano.id}",
                "blocos": blocos,
                "sessoes": sessoes,
                "dificuldades": dificuldades,
                "atual": atual,
            }
        )
    return itens


def _chave_mes(momento: date) -> str:
    """Chave `AAAA-MM` de uma data ou data/hora (para agrupar por mês)."""
    return f"{momento.year:04d}-{momento.month:02d}"


def _coletar_historico(db: Session) -> list[dict]:
    """Eventos de auditoria (e mudanças de oportunidade) por mês.

    Acima de `LIMITE_HISTORICO_MES`, mantém os eventos mais recentes do mês
    — o corte é anunciado no conteúdo da própria nota.
    """
    logs = db.scalars(select(AuditLog).order_by(AuditLog.data, AuditLog.id)).all()
    por_mes: dict[str, list[AuditLog]] = {}
    for log in logs:
        por_mes.setdefault(_chave_mes(log.data), []).append(log)

    updates = db.scalars(
        select(OpportunityUpdate).order_by(
            OpportunityUpdate.data, OpportunityUpdate.id
        )
    ).all()
    updates_mes: dict[str, list[OpportunityUpdate]] = {}
    for update in updates:
        updates_mes.setdefault(_chave_mes(update.data), []).append(update)

    itens: list[dict] = []
    for mes in sorted(set(por_mes) | set(updates_mes)):
        do_mes = por_mes.get(mes, [])
        total = len(do_mes)
        mantidos = (
            do_mes[-LIMITE_HISTORICO_MES:]
            if total > LIMITE_HISTORICO_MES
            else do_mes
        )
        itens.append(
            {
                "mes": mes,
                "logs": mantidos,
                "total": total,
                "updates": updates_mes.get(mes, []),
            }
        )
    return itens


def exportar_vault(
    db: Session,
    vault: Path,
    *,
    hoje: date | None = None,
    escopo: Iterable[str] | None = None,
) -> ResumoExportacao:
    """Exporta o estado atual do banco para o cofre (idempotente).

    Args:
        db: sessão do banco (fonte estruturada de verdade).
        vault: caminho do cofre do Obsidian.
        hoje: data base para `atualizado_em` (padrão: hoje).
        escopo: coleção opcional de tipos de nota a exportar (ex.:
            `{"questoes", "erros"}`; aceita o plural e `conceitos-fracos`).
            `None` (padrão) exporta todos. Exportação parcial não toca as
            notas fora do escopo nem o índice, a menos que ele esteja
            pedido. Tipo desconhecido levanta `ValueError`.

    Returns:
        Resumo com uma nota por arquivo e a ação executada.
    """
    tipos = _normalizar_escopo(escopo)  # falha rápido antes de escrever
    hoje = hoje or date.today()

    def _quer(tipo: str) -> bool:
        return tipos is None or tipo in tipos

    # Recarrega coleções (posições, requisitos, disciplinas): o export costuma
    # rodar na mesma sessão em que a materialização acabou de acontecer.
    db.expire_all()
    raiz = Path(vault)
    resumo = ResumoExportacao(vault=raiz)

    def gravar(relativo: str, tipo: str, meta: dict, conteudo: str, titulo: str) -> None:
        caminho = raiz / relativo
        acao = atualizar_nota(caminho, meta, conteudo, titulo=titulo)
        resumo.notas.append(NotaExportada(caminho=caminho, tipo=tipo, acao=acao))

    meta_base = {
        "origem": "declarado",
        "atualizado_em": hoje.isoformat(),
    }

    # 1) Perfil
    if _quer("perfil"):
        gravar(
            f"{PASTA_RAIZ}/Perfil.md",
            "perfil",
            {"id": "perfil-candidato", "tipo": "perfil", **meta_base},
            _conteudo_perfil(db),
            "Perfil do candidato",
        )

    # 2) Editais, cargos, planos e disciplinas
    editais = [(nv, _posicoes_do_edital(db, nv)) for nv in _editais_ultima_versao(db)]
    ocorrencias: dict[str, list[dict]] = {}
    quer_cargo_tudo = _quer("cargo") or _quer("plano") or _quer("disciplina")

    for nv, cargos in editais:
        if _quer("edital"):
            gravar(
                f"{PASTA_RAIZ}/Editais/edital-{nv.chave}.md",
                "edital",
                {"id": f"edital-{nv.chave}", "tipo": "edital",
                 "origem": "oficial", "atualizado_em": hoje.isoformat()},
                _conteudo_edital(nv, cargos),
                f"Edital {nv.chave}",
            )

        for pos in cargos:
            if not quer_cargo_tudo:
                continue
            nome_slug = slug(pos.nome)
            quer_disciplina = _quer("disciplina")
            disciplinas = (
                _disciplinas_da_posicao(db, pos)
                if (_quer("cargo") or quer_disciplina)
                else []
            )

            if _quer("plano"):
                plano = mod_plan.gerar_plano_semanal(db, pos, hoje=hoje)
                plano_rel = f"{PASTA_RAIZ}/Planos/plano-{nv.chave}-{nome_slug}.md"
                gravar(
                    plano_rel,
                    "plano",
                    {"id": f"plano-{nv.chave}-{nome_slug}", "tipo": "plano",
                     "origem": "inferido", "atualizado_em": hoje.isoformat()},
                    _conteudo_plano(plano),
                    f"Plano — {pos.nome}",
                )

            if _quer("cargo"):
                res = mod_comp.avaliar_compatibilidade(db, pos)
                cargo_rel = f"{PASTA_RAIZ}/Cargos/{nv.chave}/{nome_slug}.md"
                gravar(
                    cargo_rel,
                    "cargo",
                    {"id": f"cargo-{nv.chave}-{nome_slug}", "tipo": "cargo",
                     "origem": "oficial", "atualizado_em": hoje.isoformat()},
                    _conteudo_cargo(nv, pos, disciplinas, res),
                    pos.nome,
                )

            if not quer_disciplina:
                continue
            cargo_rel = f"{PASTA_RAIZ}/Cargos/{nv.chave}/{nome_slug}.md"
            for disc in disciplinas:
                topicos = [
                    {"texto": t.texto, "pagina": t.pagina}
                    for t in _topicos_da_disciplina(db, disc)
                ]
                ocorrencias.setdefault(disc.nome, []).append(
                    {
                        "alvo_cargo": cargo_rel.removesuffix(".md"),
                        "cargo": pos.nome,
                        "edital": nv.chave,
                        "peso": disc.peso if disc.peso is not None else "—",
                        "questoes": (
                            f"{disc.quantidade_questoes} questões"
                            if disc.quantidade_questoes is not None
                            else "sem contagem"
                        ),
                        "topicos": topicos,
                    }
                )

    # 3) Disciplinas agregadas por nome (grafo multi-edital)
    if _quer("disciplina"):
        for nome in sorted(ocorrencias, key=slug):
            ocorrencias[nome].sort(key=lambda o: (o["edital"], o["cargo"]))
            gravar(
                f"{PASTA_RAIZ}/Disciplinas/{slug(nome)}.md",
                "disciplina",
                {"id": f"disciplina-{slug(nome)}", "tipo": "disciplina",
                 "origem": "oficial", "atualizado_em": hoje.isoformat()},
                _conteudo_disciplina(nome, ocorrencias[nome]),
                nome,
            )

    # 4) Fase 2: assuntos, questões, erros e conceitos fracos
    quer_dados = any(
        _quer(t)
        for t in ("assunto", "questao", "erro", "conceito_fraco", "indice")
    )
    dados = _coletar_dados_fase2(db) if quer_dados else None
    # O grafo só é construído quando algo vai ler conceitos fracos.
    fracos = (
        _conceitos_fracos(db)
        if any(_quer(t) for t in ("assunto", "conceito_fraco", "indice"))
        else []
    )

    if _quer("assunto"):
        for item in _agrupar_assuntos(dados):
            disciplina, assunto = item["disciplina"], item["assunto"]
            origem = (
                "medido" if (disciplina, assunto) in dados.desempenho else "oficial"
            )
            gravar(
                f"{PASTA_RAIZ}/Assuntos/{slug(disciplina)}/{slug(assunto)}.md",
                "assunto",
                {"id": f"assunto-{slug(disciplina)}-{slug(assunto)}",
                 "tipo": "assunto", "origem": origem,
                 "atualizado_em": hoje.isoformat()},
                _conteudo_assunto(item, dados, fracos),
                f"{assunto} — {disciplina}",
            )

    if _quer("questao"):
        for q in dados.questoes:
            gravar(
                f"{_link_questao(q)}.md",
                "questao",
                {"id": f"questao-{q.id}", "tipo": "questao",
                 "origem": "oficial", "atualizado_em": hoje.isoformat()},
                _conteudo_questao(q, dados.tentativas.get(q.id, [])),
                f"Questão {q.id} — {q.disciplina}/{q.assunto}",
            )

    if _quer("erro"):
        for grupo in dados.grupos_erro:
            causa = grupo["causa"]
            disciplina = grupo["disciplina"]
            assunto = grupo["assunto"]
            origem = (
                "inferido"
                if any(
                    o["erro"].origem_causa == "inferida"
                    for o in grupo["ocorrencias"]
                )
                else "declarado"
            )
            gravar(
                f"{_link_erro(causa, disciplina, assunto)}.md",
                "erro",
                {"id": f"erro-{slug(causa)}-{slug(disciplina)}-{slug(assunto)}",
                 "tipo": "erro", "origem": origem,
                 "atualizado_em": hoje.isoformat()},
                _conteudo_erro(grupo),
                f"Erro: {causa} — {disciplina}/{assunto}",
            )

    if _quer("conceito_fraco"):
        for fraco in fracos:
            disciplina = fraco["disciplina"]
            assunto = fraco["assunto"]
            cartoes = _cartoes_do_assunto(db, disciplina, assunto)
            gravar(
                f"{_link_conceito_fraco(disciplina, assunto)}.md",
                "conceito_fraco",
                {"id": f"conceito-fraco-{slug(disciplina)}-{slug(assunto)}",
                 "tipo": "conceito_fraco", "origem": "inferido",
                 "atualizado_em": hoje.isoformat()},
                _conteudo_conceito_fraco(fraco, cartoes),
                f"Conceito fraco: {assunto} ({disciplina})",
            )

    # 5) Materiais, revisões, simulados, ciclos e histórico (Fase A2b)
    # Coleta só o que o escopo (ou o índice, que reflete o banco inteiro) lê.
    materiais = (
        _coletar_materiais(db) if (_quer("material") or _quer("indice")) else []
    )
    revisoes = (
        _coletar_cartoes(db) if (_quer("revisao") or _quer("indice")) else []
    )
    simulados = (
        _coletar_simulados(db) if (_quer("simulado") or _quer("indice")) else []
    )
    ciclos = (
        _coletar_ciclos(db) if (_quer("ciclo") or _quer("indice")) else []
    )
    historico = (
        _coletar_historico(db) if (_quer("historico") or _quer("indice")) else []
    )

    if _quer("material"):
        for entrada in materiais:
            doc = entrada["doc"]
            nome_doc = slug(doc.filename)
            for pagina in sorted(entrada["paginas"]):
                gravar(
                    f"{PASTA_RAIZ}/Materiais/{nome_doc}/pagina-{pagina}.md",
                    "material",
                    {"id": f"material-{nome_doc}-pagina-{pagina}",
                     "tipo": "material", "origem": "importado",
                     "atualizado_em": hoje.isoformat()},
                    _conteudo_material(
                        doc, pagina, entrada["paginas"][pagina],
                        edital=entrada["edital"],
                    ),
                    f"{doc.filename} — página {pagina}",
                )

    if _quer("revisao"):
        for card in revisoes:
            chave = _slug_chave_card(card)
            rotulo = card.escopo_chave or f"{card.escopo_tipo} {card.escopo_id}"
            gravar(
                f"{PASTA_RAIZ}/Revisoes/{chave}.md",
                "revisao",
                {"id": f"revisao-{chave}", "tipo": "revisao",
                 "origem": "medido", "atualizado_em": hoje.isoformat()},
                _conteudo_revisao(card, hoje),
                f"Revisão — {rotulo}",
            )

    if _quer("simulado"):
        chaves_editais = {nv.chave for nv, _ in editais}
        for entrada in simulados:
            sim = entrada["simulado"]
            nome_edital = slug(sim.edital_chave)
            nome_sim = slug(sim.nome)
            gravar(
                f"{PASTA_RAIZ}/Simulados/{nome_edital}/{nome_sim}.md",
                "simulado",
                {"id": f"simulado-{nome_edital}-{nome_sim}",
                 "tipo": "simulado", "origem": "medido",
                 "atualizado_em": hoje.isoformat()},
                _conteudo_simulado(
                    sim,
                    entrada["itens"],
                    edital_conhecido=sim.edital_chave in chaves_editais,
                ),
                f"{sim.nome} — {sim.edital_chave}",
            )

    if _quer("ciclo"):
        for entrada in ciclos:
            gravar(
                f"{PASTA_RAIZ}/Ciclos/{entrada['nome']}.md",
                "ciclo",
                {"id": f"ciclo-{entrada['nome']}", "tipo": "ciclo",
                 "origem": "inferido", "atualizado_em": hoje.isoformat()},
                _conteudo_ciclo(entrada),
                f"Ciclo — {entrada['rotulo']}",
            )

    if _quer("historico"):
        for entrada in historico:
            gravar(
                f"{PASTA_RAIZ}/Historico/{entrada['mes']}.md",
                "historico",
                {"id": f"historico-{entrada['mes']}", "tipo": "historico",
                 "origem": "medido", "atualizado_em": hoje.isoformat()},
                _conteudo_historico(entrada),
                f"Histórico — {entrada['mes']}",
            )

    # 6) Índice (reflete o banco inteiro, como os editais)
    if _quer("indice"):
        gravar(
            f"{PASTA_RAIZ}/Indice.md",
            "indice",
            {"id": "indice-athenai", "tipo": "indice",
             "origem": "inferido", "atualizado_em": hoje.isoformat()},
            _conteudo_indice(
                editais,
                dados=dados,
                fracos=fracos,
                materiais=materiais,
                revisoes=revisoes,
                simulados=simulados,
                ciclos=ciclos,
                historico=historico,
            ),
            "AthenAI — índice",
        )

    return resumo
