"""Motor da entrevista de entrada (GEMINI 5.2).

Regras implementadas (determinísticas, em código — GEMINI 4.3):
- uma pergunta por vez, do catálogo (blocos A–G);
- sempre permite "não sei" e "pular" — puladas ficam pendentes, sem insistência;
- ao fim de cada bloco: resumo + confirmação (ou correção = refazer o bloco);
- estado salvo a cada resposta: a entrevista pode ser interrompida e retomada
  (uma nova instância do motor retoma a sessão em andamento);
- cada resposta vira `profile_fact` com origem "declarado", data e a pergunta
  que a gerou; "não sei" grava a resposta mas NÃO cria fato (ausência de dado,
  não dado falso);
- confirmação do bloco B gera meta; do bloco C gera `availability_slot`.
"""

from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from athenai.core.audit import registrar_auditoria
from athenai.interview.catalogo import (
    BLOCOS,
    NOMES_BLOCOS,
    Pergunta,
    perguntas_do_bloco,
)
from athenai.interview.models import InterviewAnswer, InterviewSession
from athenai.profile.disponibilidade import (
    SlotDeclarado,
    parse_horas,
    slots_da_semana,
    substituir_slots,
)
from athenai.profile.fatos import registrar_fato, valor_fato
from athenai.profile.metas import criar_ou_atualizar_meta, metas_ativas
from athenai.profile.disponibilidade import resumo_disponibilidade
from athenai.profile.models import ProfileFact

NAO_SEI = "não sei"
CHAVE_HORAS_SEMANA = "tempo.semana_horas"
CHAVE_HORAS_FIM_SEMANA = "tempo.fim_semana_horas"
CHAVE_MELHOR_HORARIO = "rotina.melhor_horario"
CHAVE_PRAZO = "prazo.data_limite"


def eh_nao_sei(texto: str) -> bool:
    """Detecta a resposta "não sei" (variações comuns, sem acento incluso)."""
    return texto.strip().lower().replace("_", " ") in {
        NAO_SEI, "nao sei", "n sei", "ns",
    }


def parse_data(texto: str | None) -> date | None:
    """Data em dd/mm/aaaa ou aaaa-mm-dd; inválido → None (sem inferência)."""
    if not texto:
        return None
    limpo = texto.strip()
    for formato in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(limpo, formato).date()
        except ValueError:
            continue
    return None


class MotorEntrevista:
    """Conduz uma sessão da entrevista; cada método persiste o estado."""

    def __init__(self, db: Session) -> None:
        self._db = db
        self._sessao: InterviewSession | None = None

    # ---------- sessão ----------

    @property
    def sessao(self) -> InterviewSession:
        if self._sessao is None:
            raise RuntimeError("Entrevista não iniciada — chame iniciar()")
        return self._sessao

    def iniciar(self) -> InterviewSession:
        """Retoma a sessão em andamento ou cria uma nova (auditando ambas)."""
        pendente = self._db.scalars(
            select(InterviewSession)
            .where(InterviewSession.estado == "em_andamento")
            .order_by(InterviewSession.id.desc())
        ).first()
        if pendente is not None:
            self._sessao = pendente
            registrar_auditoria(
                self._db, ator="usuario", acao="entrevista_retomada",
                entrada={"sessao_id": pendente.id, "bloco": pendente.bloco_atual},
                reversivel=True,
            )
        else:
            self._sessao = InterviewSession(estado="em_andamento", bloco_atual="A")
            self._db.add(self._sessao)
            self._db.flush()
            registrar_auditoria(
                self._db, ator="usuario", acao="entrevista_iniciada",
                entrada={"sessao_id": self._sessao.id}, reversivel=True,
            )
        self._db.commit()
        return self.sessao

    @property
    def bloco_atual(self) -> str:
        return self.sessao.bloco_atual

    @property
    def concluida(self) -> bool:
        return self.sessao.estado == "concluida"

    # ---------- navegação ----------

    def _respostas_do_bloco(self, bloco: str) -> dict[str, InterviewAnswer]:
        linhas = self._db.scalars(
            select(InterviewAnswer).where(
                InterviewAnswer.sessao_id == self.sessao.id,
                InterviewAnswer.bloco == bloco,
            )
        ).all()
        return {linha.pergunta_id: linha for linha in linhas}

    @property
    def pergunta_atual(self) -> Pergunta | None:
        """Próxima pergunta sem resposta no bloco atual, ou None (bloco fechado)."""
        if self.concluida:
            return None
        respondidas = self._respostas_do_bloco(self.bloco_atual)
        for pergunta in perguntas_do_bloco(self.bloco_atual):
            if pergunta.id not in respondidas:
                return pergunta
        return None

    def resumo_bloco(self) -> list[tuple[Pergunta, InterviewAnswer | None]]:
        """Todas as perguntas do bloco com a resposta (ou None = não respondida)."""
        respondidas = self._respostas_do_bloco(self.bloco_atual)
        return [
            (pergunta, respondidas.get(pergunta.id))
            for pergunta in perguntas_do_bloco(self.bloco_atual)
        ]

    # ---------- respostas ----------

    def _nova_resposta(
        self, pergunta: Pergunta, *, estado: str, resposta: str | None
    ) -> InterviewAnswer:
        linha = InterviewAnswer(
            sessao_id=self.sessao.id,
            bloco=pergunta.bloco,
            pergunta_id=pergunta.id,
            pergunta_texto=pergunta.texto,
            resposta=resposta,
            origem="declarado",
            estado=estado,
            data=datetime.now(timezone.utc),
        )
        self._db.add(linha)
        return linha

    def responder(self, texto: str) -> InterviewAnswer:
        """Grava a resposta, cria o fato "declarado" e salva o estado."""
        pergunta = self.pergunta_atual
        if pergunta is None:
            raise RuntimeError("Bloco já completo — confirme ou refaça o bloco")
        linha = self._nova_resposta(pergunta, estado="respondida", resposta=texto)
        if not eh_nao_sei(texto):
            registrar_fato(
                self._db,
                chave=pergunta.chave,
                valor=texto,
                origem="declarado",
                pergunta_ou_fonte=f"{pergunta.id}: {pergunta.texto}",
            )
        self._db.commit()
        return linha

    def pular(self) -> InterviewAnswer:
        """Marca como pulada (pendente no resumo); não insiste e não cria fato."""
        pergunta = self.pergunta_atual
        if pergunta is None:
            raise RuntimeError("Bloco já completo — confirme ou refaça o bloco")
        linha = self._nova_resposta(pergunta, estado="pulada", resposta=None)
        self._db.commit()
        return linha

    def nao_sei(self) -> InterviewAnswer:
        """Registra "não sei": resposta sim, fato não (ausência de dado)."""
        pergunta = self.pergunta_atual
        if pergunta is None:
            raise RuntimeError("Bloco já completo — confirme ou refaça o bloco")
        linha = self._nova_resposta(pergunta, estado="respondida", resposta=NAO_SEI)
        self._db.commit()
        return linha

    def refazer_bloco(self) -> int:
        """Apaga respostas e fatos declarados do bloco atual para correção.

        Devolve o número de respostas apagadas. Só faz sentido antes da
        confirmação (depois o bloco avançou).
        """
        bloco = self.bloco_atual
        respondidas = self._respostas_do_bloco(bloco)
        if not respondidas:
            return 0
        ids_perguntas = [p.id for p in perguntas_do_bloco(bloco)]
        for pergunta_id in ids_perguntas:
            self._db.execute(
                delete(InterviewAnswer).where(
                    InterviewAnswer.sessao_id == self.sessao.id,
                    InterviewAnswer.pergunta_id == pergunta_id,
                )
            )
            self._db.execute(
                delete(ProfileFact).where(
                    ProfileFact.pergunta_ou_fonte.like(f"{pergunta_id}:%"),
                    ProfileFact.origem == "declarado",
                )
            )
        self._db.commit()
        return len(respondidas)

    # ---------- fechamento do bloco ----------

    def confirmar_bloco(self) -> str | None:
        """Confirma o resumo: aplica efeitos do bloco e avança.

        Devolve o próximo bloco, ou None quando a entrevista conclui.
        """
        if self.pergunta_atual is not None:
            raise RuntimeError("Ainda há perguntas abertas neste bloco")
        bloco = self.bloco_atual
        if bloco == "B":
            self._gerar_meta_do_bloco_b()
        elif bloco == "C":
            self._gerar_disponibilidade_do_bloco_c()

        indice = BLOCOS.index(bloco)
        if indice + 1 < len(BLOCOS):
            proximo = BLOCOS[indice + 1]
            self.sessao.bloco_atual = proximo
            self._db.commit()
            return proximo

        self.sessao.estado = "concluida"
        registrar_auditoria(
            self._db, ator="usuario", acao="entrevista_concluida",
            entrada={"sessao_id": self.sessao.id},
            resultado={"blocos": len(BLOCOS)},
            reversivel=True,
        )
        self._db.commit()
        return None

    def _gerar_meta_do_bloco_b(self) -> None:
        prazo_texto = valor_fato(self._db, CHAVE_PRAZO)
        if not isinstance(prazo_texto, str) or eh_nao_sei(prazo_texto):
            return
        criar_ou_atualizar_meta(
            self._db,
            descricao="Estar pronto para a primeira prova",
            prazo=parse_data(prazo_texto),
            prioridade=1,
        )

    def _gerar_disponibilidade_do_bloco_c(self) -> None:
        horas_semana = parse_horas(_texto(valor_fato(self._db, CHAVE_HORAS_SEMANA)))
        horas_fim_semana = parse_horas(
            _texto(valor_fato(self._db, CHAVE_HORAS_FIM_SEMANA))
        )
        if horas_semana is None and horas_fim_semana is None:
            return  # sem horas declaradas → não apaga nem inventa disponibilidade
        melhor = _texto(valor_fato(self._db, CHAVE_MELHOR_HORARIO))
        slots = slots_da_semana(
            SlotDeclarado(
                horas_semana=horas_semana,
                horas_fim_semana=horas_fim_semana,
                melhor_horario=melhor if melhor and not eh_nao_sei(melhor) else None,
            )
        )
        substituir_slots(self._db, slots)

    # ---------- leitura final ----------

    def linhas_finais(self) -> list[str]:
        """Resumo pós-entrevista: metas e disponibilidade (exibição no CLI)."""
        linhas: list[str] = []
        for meta in metas_ativas(self._db):
            prazo = meta.prazo.strftime("%d/%m/%Y") if meta.prazo else "sem prazo"
            linhas.append(f"Meta: {meta.descricao} (prazo: {prazo})")
        linhas.extend(f"Disponível: {linha}" for linha in resumo_disponibilidade(self._db))
        return linhas


def _texto(valor: object) -> str | None:
    return valor if isinstance(valor, str) else None


def nome_do_bloco(bloco: str) -> str:
    """Nome legível do bloco para exibição."""
    return NOMES_BLOCOS.get(bloco, bloco)
