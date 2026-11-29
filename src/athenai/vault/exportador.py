"""Exportação de mão única para o cofre Obsidian (GEMINI 5.7, seção 11).

O banco é a fonte estruturada; aqui o estado vira Markdown navegável com
links internos (`[[...]]`). Regras:
- mão única: o AthenAI escreve, o usuário lê e explora;
- idempotente: rodar duas vezes não duplica nem destrói nada;
- só as regiões geradas mudam (ver `athenai.vault.notas`);
- pastas e nomes previsíveis; o `id` no frontmatter é estável e não quebra
  com mudança de nome de arquivo.

Notas exportadas (tipos iniciais da seção 11 com dados da Fase 1):
perfil, edital, cargo, plano e disciplina. Assunto, erro recorrente e
revisão semanal dependem do diagnóstico por questões (Fase 2).
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from athenai.contests import compatibilidade as mod_comp
from athenai.contests import planejamento as mod_plan
from athenai.contests.models import Discipline, NoticeVersion, Position, Topic
from athenai.profile.metas import metas_ativas
from athenai.profile.models import AvailabilitySlot, ProfileFact
from athenai.vault.notas import atualizar_nota

PASTA_RAIZ = "AthenAI"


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
            linhas.append(
                f"- {d.nome}: {d.horas_sugeridas:.1f}h — peso {d.peso}, "
                f"domínio {d.dominio:.0%}, prioridade {d.prioridade:.2f}"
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


def _conteudo_indice(editais: list[tuple[NoticeVersion, list[Position]]]) -> str:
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


def exportar_vault(
    db: Session, vault: Path, *, hoje: date | None = None
) -> ResumoExportacao:
    """Exporta o estado atual do banco para o cofre (idempotente).

    Args:
        db: sessão do banco (fonte estruturada de verdade).
        vault: caminho do cofre do Obsidian.
        hoje: data base para `atualizado_em` (padrão: hoje).

    Returns:
        Resumo com uma nota por arquivo e a ação executada.
    """
    hoje = hoje or date.today()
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

    for nv, cargos in editais:
        gravar(
            f"{PASTA_RAIZ}/Editais/edital-{nv.chave}.md",
            "edital",
            {"id": f"edital-{nv.chave}", "tipo": "edital",
             "origem": "oficial", "atualizado_em": hoje.isoformat()},
            _conteudo_edital(nv, cargos),
            f"Edital {nv.chave}",
        )

        for pos in cargos:
            res = mod_comp.avaliar_compatibilidade(db, pos)
            nome_slug = slug(pos.nome)
            disciplinas = _disciplinas_da_posicao(db, pos)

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

            cargo_rel = f"{PASTA_RAIZ}/Cargos/{nv.chave}/{nome_slug}.md"
            gravar(
                cargo_rel,
                "cargo",
                {"id": f"cargo-{nv.chave}-{nome_slug}", "tipo": "cargo",
                 "origem": "oficial", "atualizado_em": hoje.isoformat()},
                _conteudo_cargo(nv, pos, disciplinas, res),
                pos.nome,
            )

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

    # 4) Índice
    gravar(
        f"{PASTA_RAIZ}/Indice.md",
        "indice",
        {"id": "indice-athenai", "tipo": "indice",
         "origem": "inferido", "atualizado_em": hoje.isoformat()},
        _conteudo_indice(editais),
        "AthenAI — índice",
    )

    return resumo
