"""Knowledge Graph — grafo de conhecimento (GEMINI 5.8, seção 11).

Não há treinamento de redes neurais. O que dá a impressão de um sistema que
aprende é um grafo de entidades ligadas, persistido no banco e exibido pelo
Obsidian por meio de links entre notas:

    questao errada -> assunto -> conceito fraco -> material -> revisao -> nova avaliacao

Entidades (nos):
- ``disciplina``    — nome de disciplina (ex.: "Língua Portuguesa")
- ``assunto``       — assunto/tópico dentro de uma disciplina
- ``questao``       — questão do banco (id)
- ``erro_recorrente`` — causa de erro recorrente agregada por assunto
- ``conceito_fraco``  — assunto com desempenho abaixo do limiar (derivado)
- ``material``      — chunk do Knowledge Engine que cobre um assunto

Arestas carregam, por regra (GEMINI 11):
- ``origem``    — de onde veio a aresta (banco_questoes, edital, usuario,
  analise_curricular, inferido, desempenho, knowledge_engine, revisao)
- ``evidencia`` — descrição verificável da evidência
- ``confianca`` — 0–1
- ``estado``    — "confirmado" | "inferido" | "hipotese"

"Não crie conexões indiscriminadas": só existe aresta com evidência e
confiança explícitas. Pré-requisito é lido de `topic_pre_requisito`
(evidência estruturada — Lote A); a antiga heurística que encadeava os
assuntos por ordem alfabética foi removida, porque ordem de nome não é
evidência de dependência real. Similaridade continua inferida por
coocorrência de erros, com confiança declarada.
"""
from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Iterable, Literal, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from athenai.contests.models import Discipline, Topic, TopicPreRequisito
from athenai.questions.models import Attempt, ErrorAnalysis, Question

# ---------------------------------------------------------------------------
# Tipos
# ---------------------------------------------------------------------------

TipoNo = Literal[
    "disciplina", "assunto", "questao", "erro_recorrente", "conceito_fraco", "material"
]

TipoAresta = Literal[
    "pertence_a",        # assunto -> disciplina
    "testa",             # questao -> assunto
    "tem_pre_requisito", # assunto -> assunto (inferido do edital)
    "similar_a",         # assunto -> assunto (inferido por coocorrência de erros)
    "fraco_em",          # conceito_fraco -> assunto
    "erro_em",           # erro_recorrente -> assunto
    "cobre",             # material -> assunto
]

EstadoAresta = Literal["confirmado", "inferido", "hipotese"]

# Limiar de desempenho (taxa de acerto %) para considerar um assunto "fraco".
LIMIAR_CONCEITO_FRACO = 60.0
# Amostra mínima para derivar um conceito fraco com confiança razoável.
AMOSTRA_MINIMA_FRACO = 3
# Limiar de confiança para arestas inferidas serem exibidas como hipótese.
CONFIANCA_HIPOTESE = 0.3


# ---------------------------------------------------------------------------
# Estruturas
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class No:
    """Nó do grafo."""

    id: str
    tipo: TipoNo
    rotulo: str
    atributos: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Aresta:
    """Aresta direcionada com metadados de proveniência (GEMINI 11)."""

    origem_id: str
    destino_id: str
    tipo: TipoAresta
    origem: str
    evidencia: str
    confianca: float
    estado: EstadoAresta


@dataclass
class KnowledgeGraph:
    """Grafo de conhecimento em memória, construído a partir do banco."""

    nos: dict[str, No] = field(default_factory=dict)
    arestas: list[Aresta] = field(default_factory=list)

    # -- construção ---------------------------------------------------------

    def adicionar_no(self, no: No) -> None:
        self.nos[no.id] = no

    def adicionar_aresta(self, aresta: Aresta) -> None:
        # Evita arestas duplicadas (mesma origem/destino/tipo).
        for a in self.arestas:
            if (
                a.origem_id == aresta.origem_id
                and a.destino_id == aresta.destino_id
                and a.tipo == aresta.tipo
            ):
                return
        self.arestas.append(aresta)

    # -- índices derivados --------------------------------------------------

    def _adjacencia(self) -> dict[str, list[Aresta]]:
        adj: dict[str, list[Aresta]] = defaultdict(list)
        for a in self.arestas:
            adj[a.origem_id].append(a)
        return adj

    # -- consultas ----------------------------------------------------------

    def obter_no(self, no_id: str) -> Optional[No]:
        return self.nos.get(no_id)

    def vizinhos(
        self, no_id: str, *, tipo_aresta: TipoAresta | None = None
    ) -> list[tuple[Aresta, No]]:
        """Retorna (aresta, nó vizinho) a partir de ``no_id``."""
        adj = self._adjacencia()
        resultado: list[tuple[Aresta, No]] = []
        for a in adj.get(no_id, []):
            if tipo_aresta is not None and a.tipo != tipo_aresta:
                continue
            destino = self.nos.get(a.destino_id)
            if destino is not None:
                resultado.append((a, destino))
        return resultado

    def caminho_entre(
        self, origem_id: str, destino_id: str, *, max_passos: int = 6
    ) -> list[str] | None:
        """Menor caminho (BFS) entre dois nós, ou ``None`` se não houver."""
        if origem_id not in self.nos or destino_id not in self.nos:
            return None
        if origem_id == destino_id:
            return [origem_id]

        adj = self._adjacencia()
        fila: deque[list[str]] = deque([[origem_id]])
        visitados = {origem_id}
        while fila:
            caminho = fila.popleft()
            if len(caminho) > max_passos:
                continue
            atual = caminho[-1]
            for a in adj.get(atual, []):
                if a.destino_id in visitados:
                    continue
                novo = caminho + [a.destino_id]
                if a.destino_id == destino_id:
                    return novo
                visitados.add(a.destino_id)
                fila.append(novo)
        return None

    def conceitos_fracos(self, *, limite: int = 10) -> list[dict]:
        """Nós ``conceito_fraco`` ordenados por confiança decrescente."""
        fracos = [n for n in self.nos.values() if n.tipo == "conceito_fraco"]
        fracos.sort(
            key=lambda n: n.atributos.get("confianca", 0.0), reverse=True
        )
        return [
            {
                "id": n.id,
                "assunto": n.atributos.get("assunto"),
                "disciplina": n.atributos.get("disciplina"),
                "taxa_acerto": n.atributos.get("taxa_acerto"),
                "amostra": n.atributos.get("amostra"),
                "confianca": n.atributos.get("confianca"),
            }
            for n in fracos[:limite]
        ]

    def assuntos_relacionados(self, assunto_id: str) -> list[dict]:
        """Assuntos ligados por pré-requisito ou similaridade."""
        resultado: list[dict] = []
        for aresta, viz in self.vizinhos(assunto_id):
            if aresta.tipo not in ("tem_pre_requisito", "similar_a"):
                continue
            resultado.append(
                {
                    "assunto": viz.rotulo,
                    "tipo": aresta.tipo,
                    "confianca": aresta.confianca,
                    "estado": aresta.estado,
                    "evidencia": aresta.evidencia,
                }
            )
        return resultado

    def estatisticas(self) -> dict:
        """Resumo do grafo (nós por tipo, arestas por tipo)."""
        nos_por_tipo: dict[str, int] = defaultdict(int)
        for n in self.nos.values():
            nos_por_tipo[n.tipo] += 1
        arestas_por_tipo: dict[str, int] = defaultdict(int)
        for a in self.arestas:
            arestas_por_tipo[a.tipo] += 1
        return {
            "total_nos": len(self.nos),
            "total_arestas": len(self.arestas),
            "nos_por_tipo": dict(nos_por_tipo),
            "arestas_por_tipo": dict(arestas_por_tipo),
        }


# ---------------------------------------------------------------------------
# Helpers de id
# ---------------------------------------------------------------------------


def _id_disciplina(nome: str) -> str:
    return f"disciplina:{nome}"


def _id_assunto(disciplina: str, assunto: str) -> str:
    return f"assunto:{disciplina}:{assunto}"


def _id_questao(question_id: int) -> str:
    return f"questao:{question_id}"


def _id_erro(causa: str, disciplina: str, assunto: str) -> str:
    return f"erro_recorrente:{causa}:{disciplina}:{assunto}"


def _id_conceito_fraco(disciplina: str, assunto: str) -> str:
    return f"conceito_fraco:{disciplina}:{assunto}"


def _id_material(chunk_id: int) -> str:
    return f"material:{chunk_id}"


# ---------------------------------------------------------------------------
# Construção do grafo
# ---------------------------------------------------------------------------


def _estado_por_confianca(confianca: float) -> EstadoAresta:
    if confianca >= 0.9:
        return "confirmado"
    if confianca >= CONFIANCA_HIPOTESE:
        return "inferido"
    return "hipotese"


def construir_grafo(
    db: Session,
    *,
    disciplina: str | None = None,
    banca: str | None = None,
) -> KnowledgeGraph:
    """Constrói o grafo de conhecimento a partir do banco.

    Fontes:
    - ``Question``     → nós de disciplina/assunto/questão + arestas pertence_a/testa
    - ``Attempt``      → desempenho por assunto → nós conceito_fraco + aresta fraco_em
    - ``ErrorAnalysis``→ nós erro_recorrente + aresta erro_em
    - similaridade e pré-requisito são inferidos por coocorrência (ver abaixo)

    Args:
        db: sessão do banco.
        disciplina: restringe a uma disciplina (opcional).
        banca: restringe a uma banca (opcional).
    """
    grafo = KnowledgeGraph()

    # 1) Questões → nós e arestas diretas (confirmado, confiança 1.0)
    stmt = select(Question)
    if disciplina:
        stmt = stmt.where(Question.disciplina == disciplina)
    if banca:
        stmt = stmt.where(Question.banca == banca)
    questoes = list(db.execute(stmt).scalars())

    for q in questoes:
        grafo.adicionar_no(
            No(
                id=_id_disciplina(q.disciplina),
                tipo="disciplina",
                rotulo=q.disciplina,
                atributos={"questoes": 0},
            )
        )
        grafo.adicionar_no(
            No(
                id=_id_assunto(q.disciplina, q.assunto),
                tipo="assunto",
                rotulo=q.assunto,
                atributos={"disciplina": q.disciplina},
            )
        )
        grafo.adicionar_no(
            No(
                id=_id_questao(q.id),
                tipo="questao",
                rotulo=f"Questão {q.id}",
                atributos={
                    "banca": q.banca,
                    "ano": q.ano,
                    "disciplina": q.disciplina,
                    "assunto": q.assunto,
                    "gabarito": q.gabarito,
                },
            )
        )
        grafo.adicionar_aresta(
            Aresta(
                origem_id=_id_assunto(q.disciplina, q.assunto),
                destino_id=_id_disciplina(q.disciplina),
                tipo="pertence_a",
                origem="banco_questoes",
                evidencia=f"questão {q.id} classificada em {q.disciplina}/{q.assunto}",
                confianca=1.0,
                estado="confirmado",
            )
        )
        grafo.adicionar_aresta(
            Aresta(
                origem_id=_id_questao(q.id),
                destino_id=_id_assunto(q.disciplina, q.assunto),
                tipo="testa",
                origem="banco_questoes",
                evidencia=f"questão {q.id} testa o assunto {q.assunto}",
                confianca=1.0,
                estado="confirmado",
            )
        )

    # 2) Desempenho → conceitos fracos + aresta fraco_em (inferido)
    _derivar_conceitos_fracos(db, grafo, disciplina=disciplina, banca=banca)

    # 3) Erros → nós erro_recorrente + aresta erro_em (confirmado)
    _derivar_erros_recorrentes(db, grafo, disciplina=disciplina, banca=banca)

    # 4) Similaridade (inferida por coocorrência de erros)
    _inferir_similaridade(grafo)

    # 5) Pré-requisitos: SÓ de evidência estruturada (`topic_pre_requisito`).
    #    A antiga heurística alfabética foi removida — ordem de nome não é
    #    evidência de dependência real (Lote A).
    _carregar_pre_requisitos_estruturados(db, grafo, disciplina=disciplina)

    return grafo


def _derivar_conceitos_fracos(
    db: Session,
    grafo: KnowledgeGraph,
    *,
    disciplina: str | None,
    banca: str | None,
) -> None:
    """Agrupa tentativas independentes/avançadas por assunto e marca fracos."""
    stmt = select(Attempt).join(Question).where(Attempt.acerto.is_not(None))
    stmt = stmt.where(Attempt.nivel_assistencia.in_(["independente", "avaliacao"]))
    if disciplina:
        stmt = stmt.where(Question.disciplina == disciplina)
    if banca:
        stmt = stmt.where(Question.banca == banca)
    tentativas = list(db.execute(stmt).scalars())

    agg: dict[tuple[str, str], dict] = defaultdict(lambda: {"total": 0, "acertos": 0})
    for t in tentativas:
        q = t.questao
        chave = (q.disciplina, q.assunto)
        agg[chave]["total"] += 1
        if t.acerto:
            agg[chave]["acertos"] += 1

    for (disc, assunto), vals in agg.items():
        total = vals["total"]
        acertos = vals["acertos"]
        taxa = (acertos / total * 100) if total > 0 else 0.0
        if taxa >= LIMIAR_CONCEITO_FRACO or total < AMOSTRA_MINIMA_FRACO:
            continue

        # Confiança cresce com a amostra, limitada a 0.95.
        confianca = round(min(total / 10, 0.95), 2)
        no_id = _id_conceito_fraco(disc, assunto)
        grafo.adicionar_no(
            No(
                id=no_id,
                tipo="conceito_fraco",
                rotulo=f"{assunto} ({disc})",
                atributos={
                    "disciplina": disc,
                    "assunto": assunto,
                    "taxa_acerto": round(taxa, 1),
                    "amostra": total,
                    "confianca": confianca,
                },
            )
        )
        grafo.adicionar_aresta(
            Aresta(
                origem_id=no_id,
                destino_id=_id_assunto(disc, assunto),
                tipo="fraco_em",
                origem="desempenho",
                evidencia=(
                    f"{acertos}/{total} acertos independentes ({taxa:.0f}%) "
                    f"em {disc}/{assunto}"
                ),
                confianca=confianca,
                estado=_estado_por_confianca(confianca),
            )
        )


def _derivar_erros_recorrentes(
    db: Session,
    grafo: KnowledgeGraph,
    *,
    disciplina: str | None,
    banca: str | None,
) -> None:
    """Cria nós erro_recorrente por (causa, disciplina, assunto) e aresta erro_em."""
    stmt = select(ErrorAnalysis).join(Question)
    if disciplina:
        stmt = stmt.where(Question.disciplina == disciplina)
    if banca:
        stmt = stmt.where(Question.banca == banca)
    erros = list(db.execute(stmt).scalars())

    agg: dict[tuple[str, str, str], int] = defaultdict(int)
    for e in erros:
        q = e.questao
        agg[(e.causa, q.disciplina, q.assunto)] += 1

    for (causa, disc, assunto), n in agg.items():
        no_id = _id_erro(causa, disc, assunto)
        confianca = round(min(n / 5, 0.95), 2)
        grafo.adicionar_no(
            No(
                id=no_id,
                tipo="erro_recorrente",
                rotulo=f"{causa.replace('_', ' ').title()} em {assunto}",
                atributos={
                    "causa": causa,
                    "disciplina": disc,
                    "assunto": assunto,
                    "ocorrencias": n,
                },
            )
        )
        grafo.adicionar_aresta(
            Aresta(
                origem_id=no_id,
                destino_id=_id_assunto(disc, assunto),
                tipo="erro_em",
                origem="banco_questoes",
                evidencia=f"{n} erro(s) de causa '{causa}' em {disc}/{assunto}",
                confianca=confianca,
                estado=_estado_por_confianca(confianca),
            )
        )


def _inferir_similaridade(grafo: KnowledgeGraph) -> None:
    """Arestas similar_a entre assuntos que compartilham erros recorrentes.

    A similaridade é inferida: dois assuntos que concentram a mesma causa de
    erro tendem a estar relacionados. A confiança cresce com o número de causas
    compartilhadas.
    """
    # Mapeia assunto -> conjunto de causas de erro que o afetam.
    causas_por_assunto: dict[str, set[str]] = defaultdict(set)
    for no in grafo.nos.values():
        if no.tipo == "erro_recorrente":
            assunto_id = _id_assunto(
                no.atributos["disciplina"], no.atributos["assunto"]
            )
            causas_por_assunto[assunto_id].add(no.atributos["causa"])

    assuntos = list(causas_por_assunto)
    for i in range(len(assuntos)):
        for j in range(i + 1, len(assuntos)):
            a, b = assuntos[i], assuntos[j]
            # Só compara assuntos da mesma disciplina.
            disc_a = grafo.nos[a].atributos.get("disciplina")
            disc_b = grafo.nos[b].atributos.get("disciplina")
            if disc_a != disc_b:
                continue
            compartilhadas = causas_por_assunto[a] & causas_por_assunto[b]
            if not compartilhadas:
                continue
            confianca = round(min(len(compartilhadas) / 3, 0.9), 2)
            evidencia = (
                f"causas de erro compartilhadas: {', '.join(sorted(compartilhadas))}"
            )
            grafo.adicionar_aresta(
                Aresta(
                    origem_id=a,
                    destino_id=b,
                    tipo="similar_a",
                    origem="inferido",
                    evidencia=evidencia,
                    confianca=confianca,
                    estado=_estado_por_confianca(confianca),
                )
            )


def _carregar_pre_requisitos_estruturados(
    db: Session,
    grafo: KnowledgeGraph,
    *,
    disciplina: str | None,
) -> None:
    """Arestas ``tem_pre_requisito`` vindas de ``topic_pre_requisito``.

    Esta é a ÚNICA fonte de pré-requisito do grafo. A heurística anterior
    (ordenar os nomes em alfabeto e encadear) foi removida no Lote A: ordem
    alfabética não é evidência de dependência real e produzia conexões
    discriminadas de propósito.

    Cada aresta carrega exatamente o que foi registrado: confiança, estado
    (confirmado | inferido | hipotese), origem (edital | usuario |
    analise_curricular) e a evidência escrita.
    """
    topicos = {t.id: t for t in db.scalars(select(Topic)).all()}
    disciplinas = {d.id: d for d in db.scalars(select(Discipline)).all()}

    for pre in db.scalars(select(TopicPreRequisito)).all():
        topico = topicos.get(pre.topico_id)
        base = topicos.get(pre.pre_requisito_id)
        if topico is None or base is None:
            continue  # FK garante consistência; defensivo contra cascade
        disc_topico = disciplinas.get(topico.discipline_id)
        disc_base = disciplinas.get(base.discipline_id)
        if disc_topico is None or disc_base is None:
            continue
        if disciplina and disc_topico.nome != disciplina:
            continue
        # Pré-requisito de outra disciplina também é válido (dependência
        # real entre disciplinas); o nó recebe a disciplina do PRÉ-requisito.
        origem_id = _id_assunto(disc_topico.nome, topico.texto)
        destino_id = _id_assunto(disc_base.nome, base.texto)

        grafo.adicionar_no(
            No(
                id=origem_id,
                tipo="assunto",
                rotulo=topico.texto,
                atributos={"disciplina": disc_topico.nome},
            )
        )
        grafo.adicionar_no(
            No(
                id=destino_id,
                tipo="assunto",
                rotulo=base.texto,
                atributos={"disciplina": disc_base.nome},
            )
        )
        grafo.adicionar_aresta(
            Aresta(
                origem_id=origem_id,
                destino_id=destino_id,
                tipo="tem_pre_requisito",
                origem=pre.origem,
                evidencia=pre.evidencia
                or f"pré-requisito registrado ({pre.origem})",
                confianca=pre.confianca,
                estado=pre.estado,  # type: ignore[arg-type]
            )
        )


# ---------------------------------------------------------------------------
# Exportação para o Obsidian (links internos formam o grafo — GEMINI 11)
# ---------------------------------------------------------------------------


def exportar_grafo_para_obsidian(grafo: KnowledgeGraph) -> str:
    """Renderiza o grafo como Markdown com links internos ``[[...]]``.

    Cada nó vira uma linha com seus vizinhos; as arestas inferidas exibem
    confiança e estado para não criar conexões indiscriminadas.
    """
    linhas: list[str] = ["# Grafo de conhecimento", ""]
    resumo = grafo.estatisticas()
    linhas.append(
        f"**{resumo['total_nos']} nós**, **{resumo['total_arestas']} arestas**."
    )
    linhas.append("")

    # Agrupa nós por tipo para uma visão estável.
    por_tipo: dict[str, list[No]] = defaultdict(list)
    for no in grafo.nos.values():
        por_tipo[no.tipo].append(no)

    ordem = [
        "disciplina",
        "assunto",
        "conceito_fraco",
        "erro_recorrente",
        "questao",
        "material",
    ]
    for tipo in ordem:
        nos = por_tipo.get(tipo)
        if not nos:
            continue
        linhas.append(f"## {tipo.replace('_', ' ').title()}")
        linhas.append("")
        for no in sorted(nos, key=lambda n: n.rotulo):
            vizinhos = grafo.vizinhos(no.id)
            if not vizinhos:
                linhas.append(f"- **{no.rotulo}**")
                continue
            links = []
            for aresta, viz in vizinhos:
                marca = ""
                if aresta.estado != "confirmado":
                    marca = f" ({aresta.estado}, conf {aresta.confianca})"
                links.append(f"[[{viz.rotulo}|{viz.rotulo}]]{marca}")
            linhas.append(f"- **{no.rotulo}** → " + ", ".join(links))
        linhas.append("")

    return "\n".join(linhas)