"""Modelos de questões, tentativas, erros, revisão espaçada e diagnóstico (Fase 2).

GEMINI 8, 10.1–10.3: banco de questões, registro de tentativas, análise de erros,
desempenho por assunto/disciplina/banca, simulados, revisão espaçada (SM-2 simples),
diagnóstico de entrada.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from typing import TYPE_CHECKING, Literal

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from athenai.core.database import Base

if TYPE_CHECKING:
    # Topic mora em contests.models; import em tempo de execução criaria
    # ciclo de import (contests/__init__ puxa vários módulos). Só para o
    # type checker/SQLAlchemy resolver a anotação Mapped["Topic"].
    from athenai.contests.models import Topic

# --- Origem da questão (GEMINI 10.1) ---
ORIGEM_QUESTAO: tuple[str, ...] = (
    "oficial",      # prova oficial de banca
    "importado",    # importado de arquivo (ex.: JSON do Concursando)
    "gerado_ia",    # gerado por IA — rotulado, não entra em estatísticas de banca
    "academica",    # lista/exercício de disciplina (sem banca/órgão/cargo)
)
OrigemQuestao = Literal["oficial", "importado", "gerado_ia", "academica"]

# --- Nível de assistência (GEMINI 5.6, 10.4) ---
NIVEL_ASSISTENCIA: tuple[str, ...] = (
    "demonstracao",     # 1: exemplo resolvido
    "explicacao",       # 2: explicação
    "pistas",           # 3: pistas progressivas
    "tentativa_guiada", # 4: tentativa guiada
    "independente",     # 5: tentativa independente
    "avaliacao",        # 6: avaliação sem assistência (simulado)
)
NivelAssistencia = Literal[
    "demonstracao", "explicacao", "pistas", "tentativa_guiada", "independente", "avaliacao"
]

# --- Causa de erro (GEMINI 10.2) ---
CAUSA_ERRO: tuple[str, ...] = (
    "desconhecimento",   # não sabia a regra/conceito
    "interpretacao",     # leu errado ou entendeu errado o enunciado
    "atencao",           # erro de atenção/distração (ex.: marcou errado, cálculo bobo)
    "aplicacao",         # sabia a regra mas não soube aplicar ao caso
    "pegadinha",         # armadilha conhecida da banca
)
CausaErro = Literal["desconhecimento", "interpretacao", "atencao", "aplicacao", "pegadinha"]

# --- Estado da origem da causa (GEMINI 10.2: causa inferida fica marcada) ---
ORIGEM_CAUSA: tuple[str, ...] = ("inferida", "confirmada")
OrigemCausa = Literal["inferida", "confirmada"]

# --- Confiança declarada na resolução de diagnóstico (QConcursos-style) ---
# Opções escolhidas pelo usuário na tela de questão; opcional (NULL).
CONFIANCA_OPCOES: tuple[str, ...] = ("chutei", "acho", "certeza")

# --- Tipo de sessão de estudo ---
TIPO_SESSAO: tuple[str, ...] = (
    "estudo",      # bloco de estudo novo/prática
    "revisao",     # revisão espaçada
    "simulado",    # simulado completo
    "diagnostico", # diagnóstico de entrada
)
TipoSessao = Literal["estudo", "revisao", "simulado", "diagnostico"]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Question(Base):
    """Questão de concurso (GEMINI 10.1).

    Fonte: provas oficiais de bancas, baixadas manualmente.
    Não fazer scraping de plataformas comerciais.
    """

    __tablename__ = "question"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)

    # Identificação da prova. Nullable desde a migration 0031 (Fase 2,
    # ADR-014 Decisão 2 autorizada em 22/12/2026): questão de origem
    # acadêmica (lista de faculdade) não tem banca/órgão/cargo — a
    # identificação dela é disciplina/assunto (e a jornada, no plano).
    banca: Mapped[str | None] = mapped_column(String(120), nullable=True)
    ano: Mapped[int | None] = mapped_column(Integer, nullable=True)
    orgao: Mapped[str | None] = mapped_column(String(200), nullable=True)
    cargo: Mapped[str | None] = mapped_column(String(200), nullable=True)

    # Classificação pedagógica
    disciplina: Mapped[str] = mapped_column(String(200))
    assunto: Mapped[str] = mapped_column(String(300))

    # Conteúdo
    enunciado: Mapped[str] = mapped_column(Text)
    # None = sem gabarito divulgado. Anulada é coisa separada (coluna
    # `anulada`): questão anulada pela banca pode até ter tido gabarito
    # provisório, mas não é correção válida — simulado/diagnóstico nunca
    # a selecionam (prompt 01, lote 2.2).
    gabarito: Mapped[str | None] = mapped_column(String(10), nullable=True)  # A, B, C, D, E
    anulada: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("0"), default=False
    )
    alternativas: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # {"A": "texto", "B": "texto"}
    texto_apoio: Mapped[str | None] = mapped_column(Text, nullable=True)  # lei, imagem, tabela

    # Metadados
    origem: Mapped[str] = mapped_column(String(20))  # OrigemQuestao
    fonte_arquivo: Mapped[str | None] = mapped_column(String(255), nullable=True)  # caminho/URL de origem
    pagina_fonte: Mapped[int | None] = mapped_column(Integer, nullable=True)
    questao_numero: Mapped[int | None] = mapped_column(Integer, nullable=True)  # número na prova original
    # ID estável no sistema de origem (ex.: ID do catálogo Concursando).
    # É a chave de dedup primária da importação por arquivo; NULL = questão
    # sem identificador externo (dedup cai na constraint uq_questao_prova).
    id_externo: Mapped[str | None] = mapped_column(String(255), nullable=True)

    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    tentativas: Mapped[list["Attempt"]] = relationship(
        back_populates="questao", cascade="all, delete-orphan"
    )
    erros: Mapped[list["ErrorAnalysis"]] = relationship(
        back_populates="questao", cascade="all, delete-orphan"
    )

    __table_args__ = (
        # evitar duplicata da mesma questão na mesma prova
        UniqueConstraint("banca", "ano", "orgao", "cargo", "questao_numero", name="uq_questao_prova"),
        # mesmo id_externo = mesma questão. Índice ÚNICO PARCIAL: só indexa
        # valores não nulos (SQLite não permite unicidade com várias NULL).
        Index(
            "uq_question_id_externo",
            "id_externo",
            unique=True,
            sqlite_where=text("id_externo IS NOT NULL"),
        ),
    )


class Attempt(Base):
    """Registro de uma tentativa do usuário em uma questão (GEMINI 10.1).

    Guarda: resposta, acerto, tempo, confiança declarada, nível de assistência, data.
    """

    __tablename__ = "attempt"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    question_id: Mapped[int] = mapped_column(
        ForeignKey("question.id", ondelete="CASCADE"), index=True
    )

    resposta: Mapped[str] = mapped_column(String(10))  # A, B, C, D, E ou "pulei"
    acerto: Mapped[bool | None] = mapped_column(Boolean, nullable=True)  # None = pulou/não avaliado
    tempo_segundos: Mapped[int | None] = mapped_column(Integer, nullable=True)
    confianca_declarada: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 0–100
    nivel_assistencia: Mapped[str] = mapped_column(String(30))  # NivelAssistencia
    tipo_sessao: Mapped[str] = mapped_column(String(20))  # TipoSessao
    # Fase 3.4 (migration 0032): derivação determinística da transferência —
    # 0 = mesma questão repetida (T0), 1 = acerto independente anterior em
    # questão distinta do mesmo assunto (T1), NULL = primeiro contato ou
    # não classificado (T2/T3 não são derivados automaticamente).
    tipo_transferencia: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Contexto de execução (ADR-010 §7, prompt 02): opcional, nunca
    # retroativo — tentativas antigas ficam NULL. Só identifica em qual
    # StudySession a resposta foi dada; a tentativa segue sendo a fonte
    # de verdade da resposta e o ErrorAnalysis continua a análise do erro.
    study_session_id: Mapped[int | None] = mapped_column(
        ForeignKey("study_session.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    data: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    questao: Mapped[Question] = relationship(back_populates="tentativas")
    sessao_estudo: Mapped["StudySession | None"] = relationship()
    erro: Mapped["ErrorAnalysis | None"] = relationship(
        back_populates="tentativa", uselist=False, cascade="all, delete-orphan"
    )


class ErrorAnalysis(Base):
    """Análise de erro de uma tentativa incorreta (GEMINI 10.2).

    Cada erro recebe uma causa provável. O sistema pergunta ao usuário;
    causa inferida fica marcada como inferência.
    """

    __tablename__ = "error_analysis"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    attempt_id: Mapped[int] = mapped_column(
        ForeignKey("attempt.id", ondelete="CASCADE"), index=True, unique=True
    )
    question_id: Mapped[int] = mapped_column(
        ForeignKey("question.id", ondelete="CASCADE"), index=True
    )

    causa: Mapped[str] = mapped_column(String(30))  # CausaErro
    origem_causa: Mapped[str] = mapped_column(String(20))  # OrigemCausa
    observacao: Mapped[str | None] = mapped_column(Text, nullable=True)  # nota livre do usuário

    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    tentativa: Mapped[Attempt] = relationship(back_populates="erro")
    questao: Mapped[Question] = relationship(back_populates="erros")


class SpacedRepetitionCard(Base):
    """Cartão de revisão espaçada — variante simples do SM-2 (GEMINI 10.2).

    - intervalo_dias: intervalo atual em dias
    - facilidade: fator de facilidade (EF), padrão 2.5, mínimo 1.3
    - repeticoes: quantas vezes revisado com sucesso consecutivo
    - proxima_revisao: data da próxima revisão
    """

    __tablename__ = "spaced_repetition_card"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)

    # Escopo: pode ser por questão, assunto, disciplina, erro recorrente
    escopo_tipo: Mapped[str] = mapped_column(String(30))  # "questao" | "assunto" | "disciplina" | "erro_recorrente"
    escopo_id: Mapped[int] = mapped_column(Integer, index=True)  # ID conforme escopo_tipo
    escopo_chave: Mapped[str | None] = mapped_column(String(200), nullable=True)  # chave legível (ex.: assunto:portugues:concordancia)

    intervalo_dias: Mapped[int] = mapped_column(Integer, default=0)  # 0 = primeira vez
    facilidade: Mapped[float] = mapped_column(Float, default=2.5)  # EF do SM-2
    repeticoes: Mapped[int] = mapped_column(Integer, default=0)
    proxima_revisao: Mapped[date] = mapped_column(Date, index=True)

    ultima_qualidade: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 0–5 (SM-2)

    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    __table_args__ = (
        UniqueConstraint("escopo_tipo", "escopo_id", name="uq_sr_card_escopo"),
    )


class DiagnosticSession(Base):
    """Sessão de diagnóstico de entrada (GEMINI 5.3, 10.1).

    Curto, voluntário, por disciplina dos editais-alvo.
    """

    __tablename__ = "diagnostic_session"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)

    edital_chave: Mapped[str] = mapped_column(String(120), index=True)  # chave do edital-alvo
    disciplinas: Mapped[list[str]] = mapped_column(JSON)  # lista de nomes de disciplinas
    questoes_por_disciplina: Mapped[int] = mapped_column(Integer, default=5)

    estado: Mapped[str] = mapped_column(String(20), default="em_andamento")  # em_andamento | concluido
    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    concluido_em: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    itens: Mapped[list["DiagnosticItem"]] = relationship(
        back_populates="sessao", cascade="all, delete-orphan"
    )


class DiagnosticItem(Base):
    """Uma questão do diagnóstico com resultado."""

    __tablename__ = "diagnostic_item"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    sessao_id: Mapped[int] = mapped_column(
        ForeignKey("diagnostic_session.id", ondelete="CASCADE"), index=True
    )
    question_id: Mapped[int] = mapped_column(
        ForeignKey("question.id", ondelete="CASCADE"), index=True
    )
    disciplina: Mapped[str] = mapped_column(String(200))

    resposta: Mapped[str | None] = mapped_column(String(10), nullable=True)
    acerto: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    tempo_segundos: Mapped[int | None] = mapped_column(Integer, nullable=True)
    confianca_declarada: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Confiança declarada na resolução ("chutei" | "acho" | "certeza");
    # NULL quando o usuário não declarou (opcional).
    confianca: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # Ponte diagnóstico → Attempt persistente (migration 0034): chave de
    # idempotência da reconciliação — item com attempt_id nunca gera
    # segunda tentativa. NULL = ainda não reconciliado.
    attempt_id: Mapped[int | None] = mapped_column(
        ForeignKey("attempt.id", ondelete="SET NULL"), nullable=True, index=True
    )

    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)

    sessao: Mapped[DiagnosticSession] = relationship(back_populates="itens")
    questao: Mapped[Question] = relationship()
    tentativa: Mapped["Attempt | None"] = relationship(foreign_keys=[attempt_id])


# --- Tabelas que faltavam do GEMINI 8 ---

# Estados de etapa de concurso (GEMINI 8)
ESTADO_ETAPA: tuple[str, ...] = (
    "prevista",
    "realizada",
    "cancelada",
    "resultado_divulgado",
)
EstadoEtapa = Literal["prevista", "realizada", "cancelada", "resultado_divulgado"]


class ExamStage(Base):
    """Etapa do concurso (objetiva, discursiva, títulos, física, outras) — GEMINI 8."""

    __tablename__ = "exam_stage"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    position_id: Mapped[int] = mapped_column(
        ForeignKey("position.id", ondelete="CASCADE"), index=True
    )
    tipo: Mapped[str] = mapped_column(String(50))  # objetiva, discursiva, titulos, fisica, outras
    carater: Mapped[str] = mapped_column(String(20))  # eliminatoria | classificatoria
    data: Mapped[date | None] = mapped_column(Date, nullable=True)
    criterio_aprovacao: Mapped[str | None] = mapped_column(Text, nullable=True)
    pontuacao_minima: Mapped[float | None] = mapped_column(Float, nullable=True)
    estado: Mapped[str] = mapped_column(String(30), default="prevista")  # EstadoEtapa

    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )


# Estados de plano (GEMINI 8)
ESTADO_PLANO: tuple[str, ...] = (
    "rascunho",
    "ativo",
    "concluido",
    "arquivado",
)
EstadoPlano = Literal["rascunho", "ativo", "concluido", "arquivado"]

# --- Ciclo de estudos adaptativo (ADR-010) ---
# Estado de um BLOCO do ciclo (execução). Não confundir com o estado
# pedagógico de um tópico (novo/em desenvolvimento/consolidado/atenção):
# concluir um bloco registra que a atividade foi feita, não que o assunto
# foi aprendido.
ESTADOS_BLOCO: tuple[str, ...] = (
    "pendente",       # ainda não iniciado
    "em_andamento",   # sessão aberta
    "concluido",      # atividade finalizada
    "interrompido",   # parado no meio — retoma exatamente daqui
    "adiado",         # sai da frente, volta para a fila depois dos pendentes
    "pulado",         # descartado com justificativa (histórico preservado)
)
EstadoBloco = Literal[
    "pendente", "em_andamento", "concluido", "interrompido", "adiado", "pulado"
]

# Tipos de atividade — distinguem o que o estudante está fazendo (seção 7)
TIPOS_ATIVIDADE: tuple[str, ...] = (
    "estudo",     # conteúdo novo
    "revisao",    # revisão de conteúdo já estudado
    "questoes",   # resolução de questões
    "reforco",    # reforço de pré-requisito não dominado
    "simulado",   # simulado ou avaliação
)
TipoAtividade = Literal["estudo", "revisao", "questoes", "reforco", "simulado"]

# Sessão de estudo (seção 3 — iniciar, pausar, retomar, concluir)
ESTADOS_SESSAO: tuple[str, ...] = ("em_andamento", "encerrada")
RESULTADOS_SESSAO: tuple[str, ...] = ("concluido", "interrompido")
ResultadoSessao = Literal["concluido", "interrompido"]


class PreparationPlan(Base):
    """Plano de preparação por prova-alvo (GEMINI 8, 9.7, Apêndice D).

    Persiste o plano gerado pelo planejamento reverso.
    """

    __tablename__ = "preparation_plan"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    position_id: Mapped[int] = mapped_column(
        ForeignKey("position.id", ondelete="CASCADE"), index=True
    )
    # Jornada dona do plano (ADR-015, Etapa 2): nullable para os planos
    # legados — o backfill da migration 0029 liga todos à jornada IBGE.
    # SET NULL: apagar a jornada não apaga o plano (a evidência é do
    # conteúdo, não da jornada).
    journey_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("learning_journey.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    versao_parametros: Mapped[str] = mapped_column(String(20), default="v1")  # ParametrosPlanejamento.VERSAO
    estado: Mapped[str] = mapped_column(String(20), default="rascunho")  # EstadoPlano

    data_inicio: Mapped[date] = mapped_column(Date)
    data_prova: Mapped[date] = mapped_column(Date)
    dias_restantes: Mapped[int] = mapped_column(Integer)
    horas_liquidas_total: Mapped[float] = mapped_column(Float)
    horas_estudo_novo: Mapped[float] = mapped_column(Float)
    horas_revisao: Mapped[float] = mapped_column(Float)
    horas_simulados: Mapped[float] = mapped_column(Float)
    horas_folga: Mapped[float] = mapped_column(Float)
    deficit_horas: Mapped[bool] = mapped_column(Boolean, default=False)
    aviso_deficit: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Ciclo contínuo (ADR-010): ponteiro para o bloco recomendado AGORA.
    # É o que permite retomar exatamente de onde o estudante parou, mesmo
    # depois de reiniciar a aplicação. Sem FK (aponta para `study_block`,
    # criado na mesma migração 0012): coluna simples, recalculada a cada ação.
    bloco_atual_id: Mapped[int | None] = mapped_column(Integer, nullable=True)

    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    blocos: Mapped[list["PlanBlock"]] = relationship(
        back_populates="plano", cascade="all, delete-orphan", order_by="PlanBlock.data_inicio"
    )
    sequencia: Mapped[list["StudyBlock"]] = relationship(
        back_populates="plano",
        cascade="all, delete-orphan",
        order_by="StudyBlock.ordem",
        foreign_keys="StudyBlock.plano_id",
    )


class PlanBlock(Base):
    """Bloco semanal do plano (GEMINI 8, Apêndice D)."""

    __tablename__ = "plan_block"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    plano_id: Mapped[int] = mapped_column(
        ForeignKey("preparation_plan.id", ondelete="CASCADE"), index=True
    )

    semana: Mapped[int] = mapped_column(Integer)  # 1, 2, 3... a partir do início
    data_inicio: Mapped[date] = mapped_column(Date, index=True)
    data_fim: Mapped[date] = mapped_column(Date)

    # Horas planejadas por disciplina nesta semana (JSON: {disciplina: horas})
    horas_por_disciplina: Mapped[dict] = mapped_column(JSON)
    # Horas de revisão, simulados, folga
    horas_revisao: Mapped[float] = mapped_column(Float, default=0)
    horas_simulados: Mapped[float] = mapped_column(Float, default=0)
    horas_folga: Mapped[float] = mapped_column(Float, default=0)

    # Prioridades da semana (JSON: [{disciplina, prioridade, motivo}])
    prioridades: Mapped[list] = mapped_column(JSON)

    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    plano: Mapped[PreparationPlan] = relationship(back_populates="blocos")


class StudyBlock(Base):
    """Bloco de um ciclo contínuo de estudos (ADR-010, seção 3 do pedido).

    Unidade da SEQUÊNCIA: uma atividade sobre um tópico, com posição fixa.
    Diferente de `plan_block` (agregado semanal de horas), este modelo é o
    que o estudante executa bloco a bloco.

    - `disciplina_nome`/`topico_texto` são desnormalizados de propósito: a
      revisão de um edital recria `discipline`/`topic` (`revisao.py`), e o
      histórico do ciclo não pode sumir com isso. Os FKs são `SET NULL`.
    - `duracao_planejada_min` vs `duracao_realizada_min` separam o que foi
      prometido do que foi efetivamente estudado (seção 3).
    - `justificativa` registra o porquê de interrupção/adiamento/pulo.
    """

    __tablename__ = "study_block"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    plano_id: Mapped[int] = mapped_column(
        ForeignKey("preparation_plan.id", ondelete="CASCADE"), index=True
    )
    ordem: Mapped[int] = mapped_column(Integer, index=True)  # 1, 2, 3... na sequência

    tipo: Mapped[str] = mapped_column(String(20), default="estudo")  # TipoAtividade
    disciplina_nome: Mapped[str] = mapped_column(String(200))
    topico_texto: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Referências opcionais — `SET NULL` preserva o bloco ao rematerializar o edital
    discipline_id: Mapped[int | None] = mapped_column(
        ForeignKey("discipline.id", ondelete="SET NULL"), nullable=True, index=True
    )
    topico_id: Mapped[int | None] = mapped_column(
        ForeignKey("topic.id", ondelete="SET NULL"), nullable=True, index=True
    )

    duracao_planejada_min: Mapped[int] = mapped_column(Integer, default=0)
    duracao_realizada_min: Mapped[int] = mapped_column(Integer, default=0)

    # Etapa 2 (ADR-010): quando o bloco é uma REVISÃO do ciclo, aponta para o
    # cartão SM-2 que a originou (`spaced_repetition_card`) — é o que torna a
    # sincronização idempotente sem inventar um segundo mecanismo de revisão.
    card_id: Mapped[int | None] = mapped_column(
        ForeignKey("spaced_repetition_card.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    estado: Mapped[str] = mapped_column(String(20), default="pendente")  # EstadoBloco
    justificativa: Mapped[str | None] = mapped_column(Text, nullable=True)

    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    plano: Mapped["PreparationPlan"] = relationship(
        back_populates="sequencia", foreign_keys=[plano_id]
    )
    sessoes: Mapped[list["StudySession"]] = relationship(
        back_populates="bloco",
        cascade="all, delete-orphan",
        order_by="StudySession.inicio",
        foreign_keys="StudySession.block_id",
    )
    # Relationship to Topic (FK with SET NULL - Topic is in contests.models)
    topico: Mapped["Topic"] = relationship(
        foreign_keys=[topico_id],
    )


class StudySession(Base):
    """Sessão de estudo de um bloco: quando começou, quando e como terminou.

    Uma sessão aberta (`em_andamento`) existe no máximo uma por ciclo —
    encerrá-la é o que decide se o bloco avança (concluído) ou não
    (interrompido). Interromper NUNCA avança a sequência em silêncio.
    """

    __tablename__ = "study_session"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    block_id: Mapped[int] = mapped_column(
        ForeignKey("study_block.id", ondelete="CASCADE"), index=True
    )

    inicio: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    fim: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    estado: Mapped[str] = mapped_column(String(20), default="em_andamento")  # ESTADOS_SESSAO
    resultado: Mapped[str | None] = mapped_column(String(20), nullable=True)  # RESULTADOS_SESSAO
    motivo: Mapped[str | None] = mapped_column(Text, nullable=True)
    minutos: Mapped[int] = mapped_column(Integer, default=0)

    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )

    bloco: Mapped[StudyBlock] = relationship(
        back_populates="sessoes", foreign_keys=[block_id]
    )


class StudyDifficulty(Base):
    """Dificuldade registrada durante a sessão de um bloco (ADR-010, Etapa 2).

    Fica associada ao BLOCO e à SESSÃO em que ocorreu (cenário 7) e ao
    TÓPICO (FK + cópias desnormalizadas). É **histórico**: nada a apaga —
    uma retomada posterior preserva o registro anterior.

    Ela nunca marca o tópico como consolidado; no máximo o move de `novo`
    para `em_desenvolvimento`.
    """

    __tablename__ = "study_difficulty"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    block_id: Mapped[int] = mapped_column(
        ForeignKey("study_block.id", ondelete="CASCADE"), index=True
    )
    session_id: Mapped[int | None] = mapped_column(
        ForeignKey("study_session.id", ondelete="SET NULL"), nullable=True, index=True
    )
    topico_id: Mapped[int | None] = mapped_column(
        ForeignKey("topic.id", ondelete="SET NULL"), nullable=True, index=True
    )
    disciplina_nome: Mapped[str] = mapped_column(String(200))
    topico_texto: Mapped[str | None] = mapped_column(Text, nullable=True)
    motivo: Mapped[str] = mapped_column(Text)

    criado_em: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_utcnow, onupdate=_utcnow
    )