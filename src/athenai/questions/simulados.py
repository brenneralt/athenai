"""Simulados (GEMINI 10.4).

Geração, execução, correção e relatório de simulados completos.
Baseado na composição da prova do edital (disciplinas, quantidade de questões, pesos).
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import date, datetime, timezone
from typing import Literal

from sqlalchemy import ForeignKey, Integer, String, Text, Date, DateTime, JSON
from sqlalchemy.orm import Mapped, mapped_column, relationship, Session

from athenai.core.database import Base
from athenai.questions.models import Question, NivelAssistencia, TipoSessao
from athenai.questions.tentativas import registrar_tentativa


# --- Estados do simulado ---
ESTADO_SIMULADO: tuple[str, ...] = (
    "rascunho",       # gerado, ainda não iniciado
    "em_andamento",   # usuário respondendo
    "concluido",      # finalizado, corrigido
    "arquivado",      # arquivado pelo usuário
)
EstadoSimulado = Literal["rascunho", "em_andamento", "concluido", "arquivado"]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Simulado(Base):
    """Simulado completo (GEMINI 10.4).

    Representa uma prova simulada baseada na composição do edital.
    """

    __tablename__ = "simulado"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)

    # Referência ao edital/cargo
    edital_chave: Mapped[str] = mapped_column(String(120), index=True)
    cargo: Mapped[str] = mapped_column(String(200))

    # Configuração
    nome: Mapped[str] = mapped_column(String(200))  # ex.: "Simulado 1 - IBGE Recenseador"
    composicao: Mapped[dict] = mapped_column(JSON)  # {disciplina: {"qtd": 15, "peso": 1, "assuntos": [...]}}
    tempo_limite_minutos: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Estado
    estado: Mapped[str] = mapped_column(String(20), default="rascunho")  # EstadoSimulado
    iniciado_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    concluido_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Resultados agregados
    total_questoes: Mapped[int] = mapped_column(Integer, default=0)
    acertos: Mapped[int] = mapped_column(Integer, default=0)
    taxa_acerto: Mapped[float] = mapped_column(default=0.0)
    nota_ponderada: Mapped[float | None] = mapped_column(nullable=True)  # considerando pesos

    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    itens: Mapped[list["SimuladoItem"]] = relationship(
        back_populates="simulado", cascade="all, delete-orphan", order_by="SimuladoItem.ordem"
    )


class SimuladoItem(Base):
    """Uma questão dentro de um simulado."""

    __tablename__ = "simulado_item"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    simulado_id: Mapped[int] = mapped_column(
        ForeignKey("simulado.id", ondelete="CASCADE"), index=True
    )
    question_id: Mapped[int] = mapped_column(
        ForeignKey("question.id", ondelete="CASCADE"), index=True
    )

    ordem: Mapped[int] = mapped_column(Integer)  # 1, 2, 3... ordem no simulado
    disciplina: Mapped[str] = mapped_column(String(200))
    assunto: Mapped[str] = mapped_column(String(300))
    peso: Mapped[float] = mapped_column(default=1.0)

    # Resposta do usuário
    resposta: Mapped[str | None] = mapped_column(String(10), nullable=True)  # A, B, C, D, E ou "pulei"
    acerto: Mapped[bool | None] = mapped_column(nullable=True)
    tempo_segundos: Mapped[int | None] = mapped_column(Integer, nullable=True)
    confianca_declarada: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 0-100

    # Metadados da questão (cache para relatório rápido)
    enunciado: Mapped[str] = mapped_column(Text)
    # Nullable porque `Question.gabarito` pode ser None (questão anulada).
    # `gerar_simulado` só seleciona questões COM gabarito, então na prática
    # o item de simulado sempre nasce preenchido.
    gabarito: Mapped[str | None] = mapped_column(String(10), nullable=True)
    texto_apoio: Mapped[str | None] = mapped_column(Text, nullable=True)

    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    simulado: Mapped[Simulado] = relationship(back_populates="itens")
    questao: Mapped[Question] = relationship()


# --- Erros customizados ---
class ErroSimulado(Exception):
    pass


class ErroEstadoInvalido(ErroSimulado):
    pass


class ErroComposicaoInvalida(ErroSimulado):
    pass


# --- Dataclasses para entrada/saída ---
@dataclass(frozen=True)
class DisciplinaComposicao:
    """Uma disciplina na composição do simulado."""
    disciplina: str
    qtd: int
    peso: float = 1.0
    assuntos: list[str] | None = None  # None = todos os assuntos da disciplina


@dataclass(frozen=True)
class SimuladoResultado:
    """Resultado do simulado para relatório."""
    simulado_id: int
    nome: str
    total_questoes: int
    acertos: int
    taxa_acerto: float
    nota_ponderada: float | None
    por_disciplina: list[dict]  # [{disciplina, qtd, acertos, taxa, peso, nota_ponderada}]
    tempo_total_segundos: int | None
    concluido_em: datetime | None


# --- Funções públicas ---

def gerar_simulado(
    db: Session,
    *,
    edital_chave: str,
    cargo: str,
    nome: str,
    composicao: list[DisciplinaComposicao],
    tempo_limite_minutos: int | None = None,
    seed: int | None = None,
) -> Simulado:
    """Gera um simulado selecionando questões do banco conforme a composição.

    Args:
        db: Sessão do banco
        edital_chave: Chave do edital (ex.: "ibge-03-2026")
        cargo: Nome do cargo (ex.: "Recenseador")
        nome: Nome do simulado (ex.: "Simulado 1")
        composicao: Lista de DisciplinaComposicao
        tempo_limite_minutos: Tempo limite opcional
        seed: Seed para reprodutibilidade (opcional)

    Returns:
        Simulado criado (estado = rascunho). Atributo transitório ``avisos``
        (não é coluna) lista o que faltou quando o simulado saiu parcial.

    Raises:
        ErroComposicaoInvalida: se NENHUMA questão com gabarito estiver
            disponível para as disciplinas da composição.

    Regra de disponibilidade (decisão do usuário, 2026-12-11): quando faltam
    questões numa disciplina, gera PARCIAL com as disponíveis e registra o
    aviso — só falha se o banco não tiver questão alguma. A regra anterior
    (recusar qualquer composição incompleta) esbarrava em banco pequeno e o
    usuário nunca conseguia gerar nada.
    """
    if seed is not None:
        random.seed(seed)

    # Validar e buscar questões para cada disciplina
    itens_para_criar: list[dict] = []
    avisos_gerados: list[str] = []
    ordem = 1

    for disc_comp in composicao:
        # Regra de negócio (Lote B + prompt 01 lote 2): simulado NUNCA inclui
        # questão sem gabarito nem anulada — sem gabarito não há como corrigir
        # a prova e anulada não é correção válida. O filtro acontece no ponto
        # de SELEÇÃO, então a contagem de disponibilidade e a amostragem já
        # desconsideram essas questões.
        query = (
            db.query(Question)
            .filter_by(cargo=cargo, disciplina=disc_comp.disciplina)
            .filter(Question.gabarito.is_not(None))
            .filter(Question.anulada.is_(False))
        )

        if disc_comp.assuntos:
            query = query.filter(Question.assunto.in_(disc_comp.assuntos))

        questoes_disponiveis = query.all()

        if not questoes_disponiveis:
            avisos_gerados.append(
                f"Disciplina '{disc_comp.disciplina}': nenhuma questão válida "
                f"(com gabarito, não anulada) — disciplina pulada "
                f"(a composição pede {disc_comp.qtd})"
            )
            continue

        # Parcial com aviso: usa o que existe e explicita quanto faltou.
        qtd_efetiva = disc_comp.qtd
        if len(questoes_disponiveis) < disc_comp.qtd:
            qtd_efetiva = len(questoes_disponiveis)
            avisos_gerados.append(
                f"Disciplina '{disc_comp.disciplina}': só há {qtd_efetiva} "
                f"questão(ões) válida(s) com gabarito — gerando parcial "
                f"(a composição pede {disc_comp.qtd}; faltam {disc_comp.qtd - qtd_efetiva})"
            )

        # Selecionar aleatoriamente sem repetição
        selecionadas = random.sample(questoes_disponiveis, qtd_efetiva)

        for q in selecionadas:
            itens_para_criar.append({
                "ordem": ordem,
                "question_id": q.id,
                "disciplina": q.disciplina,
                "assunto": q.assunto,
                "peso": disc_comp.peso,
                "enunciado": q.enunciado,
                "gabarito": q.gabarito,
                "texto_apoio": q.texto_apoio,
            })
            ordem += 1

    # Embaralhar a ordem final (prova misturada)
    random.shuffle(itens_para_criar)
    for i, item in enumerate(itens_para_criar):
        item["ordem"] = i + 1

    # Falha só quando o banco não tem questão alguma para a composição —
    # nesse caso não há prova a montar (regra de disponibilidade acima).
    if not itens_para_criar:
        raise ErroComposicaoInvalida(
            "nenhuma questão válida (com gabarito, não anulada) disponível "
            "no banco para as disciplinas da composição — importe questões "
            "antes de gerar o simulado"
        )

    # Criar simulado
    total_questoes = len(itens_para_criar)
    composicao_json = {
        d.disciplina: {"qtd": d.qtd, "peso": d.peso, "assuntos": d.assuntos}
        for d in composicao
    }

    simulado = Simulado(
        edital_chave=edital_chave,
        cargo=cargo,
        nome=nome,
        composicao=composicao_json,
        tempo_limite_minutos=tempo_limite_minutos,
        total_questoes=total_questoes,
    )
    db.add(simulado)
    db.flush()  # para obter o ID

    # Atributo transitório (não coluna): o que faltou para a composição
    # pedida. CLI e GUI imprimem antes da confirmação de sucesso.
    simulado.avisos = avisos_gerados

    # Criar itens
    for item_data in itens_para_criar:
        item = SimuladoItem(simulado_id=simulado.id, **item_data)
        db.add(item)

    db.commit()
    return simulado


def iniciar_simulado(db: Session, simulado_id: int) -> Simulado:
    """Marca o simulado como iniciado."""
    simulado = db.get(Simulado, simulado_id)
    if not simulado:
        raise ErroSimulado(f"Simulado {simulado_id} não encontrado")
    if simulado.estado != "rascunho":
        raise ErroEstadoInvalido(f"Simulado está em '{simulado.estado}', não pode iniciar")
    simulado.estado = "em_andamento"
    simulado.iniciado_em = _utcnow()
    db.commit()
    return simulado


def responder_item_simulado(
    db: Session,
    simulado_id: int,
    item_ordem: int,
    resposta: str,
    *,
    tempo_segundos: int | None = None,
    confianca_declarada: int | None = None,
) -> SimuladoItem:
    """Registra a resposta do usuário para um item do simulado."""
    # Normaliza em um lugar só (a CLI envia `.upper()`, a GUI envia o texto
    # digitado): "pulei"/"PULEI" vira sempre `pulei` minúsculo e as letras
    # viram maiúsculas — contrato de gravação do modelo inalterado.
    resposta = resposta.strip()
    resposta = "pulei" if resposta.upper() == "PULEI" else resposta.upper()
    if resposta not in ("A", "B", "C", "D", "E", "pulei"):
        raise ErroSimulado("Resposta deve ser A, B, C, D, E ou 'pulei'")

    simulado = db.get(Simulado, simulado_id)
    if not simulado:
        raise ErroSimulado(f"Simulado {simulado_id} não encontrado")
    if simulado.estado != "em_andamento":
        raise ErroEstadoInvalido(f"Simulado está em '{simulado.estado}', não pode responder")

    item = db.query(SimuladoItem).filter_by(
        simulado_id=simulado_id, ordem=item_ordem
    ).first()
    if not item:
        raise ErroSimulado(f"Item {item_ordem} não encontrado no simulado {simulado_id}")

    if item.resposta is not None:
        raise ErroSimulado(f"Item {item_ordem} já foi respondido")

    item.resposta = resposta
    item.tempo_segundos = tempo_segundos
    item.confianca_declarada = confianca_declarada

    if resposta == "pulei":
        item.acerto = None
    else:
        item.acerto = (resposta == item.gabarito)

    db.commit()
    return item


def concluir_simulado(db: Session, simulado_id: int) -> Simulado:
    """Finaliza o simulado, calcula resultados e atualiza agregados.

    Atômico: um único commit após registrar tudo (simulado + tentativas).
    """
    simulado = db.get(Simulado, simulado_id)
    if not simulado:
        raise ErroSimulado(f"Simulado {simulado_id} não encontrado")
    if simulado.estado != "em_andamento":
        raise ErroEstadoInvalido(f"Simulado está em '{simulado.estado}', não pode concluir")

    itens = db.query(SimuladoItem).filter_by(simulado_id=simulado_id).all()

    # Calcular resultados - "pulei" não conta como respondido para taxa
    respondidos = [i for i in itens if i.resposta is not None and i.resposta != "pulei"]
    acertos = sum(1 for i in respondidos if i.acerto)
    total = len(respondidos)
    taxa = (acertos / total * 100) if total > 0 else 0.0

    # Nota ponderada por disciplina
    por_disciplina: dict[str, dict] = {}
    for item in respondidos:
        d = item.disciplina
        if d not in por_disciplina:
            por_disciplina[d] = {"qtd": 0, "acertos": 0, "peso": item.peso}
        por_disciplina[d]["qtd"] += 1
        if item.acerto:
            por_disciplina[d]["acertos"] += 1

    nota_ponderada = 0.0
    peso_total = 0.0
    for d, dados in por_disciplina.items():
        taxa_d = (dados["acertos"] / dados["qtd"] * 100) if dados["qtd"] > 0 else 0.0
        nota_ponderada += taxa_d * dados["peso"]
        peso_total += dados["peso"]
    nota_ponderada = (nota_ponderada / peso_total) if peso_total > 0 else 0.0

    # Tempo total
    tempo_total = sum(i.tempo_segundos or 0 for i in respondidos)

    # Atualizar simulado
    simulado.estado = "concluido"
    simulado.concluido_em = _utcnow()
    simulado.acertos = acertos
    simulado.taxa_acerto = round(taxa, 2)
    simulado.nota_ponderada = round(nota_ponderada, 2) if peso_total > 0 else None

    # Registrar tentativas no banco de questões (nível "avaliacao")
    # registrar_tentativa faz apenas flush; commit único ao final
    for item in respondidos:
        if item.resposta != "pulei":
            registrar_tentativa(
                db,
                item.question_id,
                item.resposta,
                tempo_segundos=item.tempo_segundos,
                confianca_declarada=item.confianca_declarada,
                nivel_assistencia="avaliacao",
                tipo_sessao="simulado",
            )

    db.commit()
    return simulado


def gerar_relatorio_simulado(db: Session, simulado_id: int) -> SimuladoResultado:
    """Gera relatório detalhado do simulado."""
    simulado = db.get(Simulado, simulado_id)
    if not simulado:
        raise ErroSimulado(f"Simulado {simulado_id} não encontrado")
    if simulado.estado != "concluido":
        raise ErroEstadoInvalido(f"Simulado está em '{simulado.estado}', não concluído")

    itens = db.query(SimuladoItem).filter_by(simulado_id=simulado_id).order_by(SimuladoItem.ordem).all()
    # "pulei" não conta como respondido para relatório
    respondidos = [i for i in itens if i.resposta is not None and i.resposta != "pulei"]

    # Por disciplina
    por_disc: dict[str, dict] = {}
    for item in respondidos:
        d = item.disciplina
        if d not in por_disc:
            por_disc[d] = {"disciplina": d, "qtd": 0, "acertos": 0, "peso": item.peso, "assuntos": {}}
        por_disc[d]["qtd"] += 1
        if item.acerto:
            por_disc[d]["acertos"] += 1

        # Por assunto
        a = item.assunto
        if a not in por_disc[d]["assuntos"]:
            por_disc[d]["assuntos"][a] = {"qtd": 0, "acertos": 0}
        por_disc[d]["assuntos"][a]["qtd"] += 1
        if item.acerto:
            por_disc[d]["assuntos"][a]["acertos"] += 1

    por_disciplina_lista = []
    for d, dados in por_disc.items():
        taxa = (dados["acertos"] / dados["qtd"] * 100) if dados["qtd"] > 0 else 0.0
        por_disciplina_lista.append({
            "disciplina": d,
            "qtd": dados["qtd"],
            "acertos": dados["acertos"],
            "taxa_acerto": round(taxa, 2),
            "peso": dados["peso"],
            "assuntos": [
                {"assunto": a, "qtd": v["qtd"], "acertos": v["acertos"],
                 "taxa_acerto": round(v["acertos"] / v["qtd"] * 100, 2) if v["qtd"] > 0 else 0.0}
                for a, v in sorted(dados["assuntos"].items())
            ],
        })

    tempo_total = sum(i.tempo_segundos or 0 for i in respondidos)

    return SimuladoResultado(
        simulado_id=simulado.id,
        nome=simulado.nome,
        total_questoes=len(respondidos),
        acertos=simulado.acertos,
        taxa_acerto=simulado.taxa_acerto,
        nota_ponderada=simulado.nota_ponderada,
        por_disciplina=por_disciplina_lista,
        tempo_total_segundos=tempo_total if tempo_total > 0 else None,
        concluido_em=simulado.concluido_em,
    )


def listar_simulados(db: Session, edital_chave: str | None = None) -> list[Simulado]:
    """Lista simulados, opcionalmente filtrados por edital."""
    query = db.query(Simulado).order_by(Simulado.criado_em.desc())
    if edital_chave:
        query = query.filter_by(edital_chave=edital_chave)
    return query.all()


def obter_simulado(db: Session, simulado_id: int) -> Simulado | None:
    """Obtém simulado por ID."""
    return db.get(Simulado, simulado_id)


def obter_item_simulado(db: Session, simulado_id: int, ordem: int):
    """Obtém um item específico do simulado pela ordem (1-based)."""
    from sqlalchemy import select
    return db.execute(
        select(SimuladoItem).where(
            SimuladoItem.simulado_id == simulado_id,
            SimuladoItem.ordem == ordem
        )
    ).scalar_one_or_none()


def arquivar_simulado(db: Session, simulado_id: int, *, desarquivar: bool = False) -> Simulado:
    """Arquiva ou desarquiva um simulado.

    Transições permitidas:
    - rascunho -> arquivado
    - concluido -> arquivado
    - arquivado -> rascunho (desarquivar)
    """
    simulado = db.get(Simulado, simulado_id)
    if not simulado:
        raise ErroSimulado(f"Simulado {simulado_id} não encontrado")

    if desarquivar:
        if simulado.estado != "arquivado":
            raise ErroEstadoInvalido(f"Simulado está em '{simulado.estado}', não está arquivado")
        simulado.estado = "rascunho"
    else:
        if simulado.estado not in ("rascunho", "concluido"):
            raise ErroEstadoInvalido(f"Simulado está em '{simulado.estado}', só pode arquivar rascunho ou concluído")
        simulado.estado = "arquivado"

    db.commit()
    return simulado