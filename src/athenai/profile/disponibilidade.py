"""Disponibilidade semanal (GEMINI 8 — `availability_slot`; saída do bloco C).

`dia_semana`: 0=segunda … 6=domingo (convenção `date.weekday()`).

Os slots são o estado ATUAL da disponibilidade (não histórico): uma nova
declaração substitui os anteriores. Sem commit — o chamador controla.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from athenai.profile.models import AvailabilitySlot

NOMES_DIAS: tuple[str, ...] = (
    "segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo",
)


@dataclass(frozen=True)
class SlotDeclarado:
    """Disponibilidade declarada: horas por dia agrupadas em janelas."""

    horas_semana: float | None      # segunda a sexta (horas líquidas/dia)
    horas_fim_semana: float | None  # sábado e domingo
    melhor_horario: str | None      # manhã | tarde | noite


def parse_horas(texto: str | None) -> float | None:
    """Horas a partir de texto livre ("2", "2,5", "2.5"); inválido → None.

    Determinístico: não há inferência — dado ausente vira ausência, não zero.
    """
    if texto is None:
        return None
    limpo = texto.strip().lower()
    if not limpo:
        return None
    # aceita "2", "2,5", "2.5", "2 horas"; qualquer outro formato → ausência
    primeiro = limpo.replace("h", " ").replace(",", ".").split()[0]
    try:
        horas = float(primeiro)
    except ValueError:
        return None
    return horas if 0 < horas <= 24 else None


def slots_da_semana(slot: SlotDeclarado) -> list[AvailabilitySlot]:
    """Converte a declaração em slots diários (sem gravar)."""
    janela = (slot.melhor_horario or "flexivel").strip().lower() or "flexivel"
    resultado: list[AvailabilitySlot] = []
    grupos = ((range(0, 5), slot.horas_semana), (range(5, 7), slot.horas_fim_semana))
    for dias, horas in grupos:
        if not horas or horas <= 0:
            continue
        for dia in dias:
            resultado.append(
                AvailabilitySlot(dia_semana=dia, janela=janela, tipo="flexivel")
            )
    return resultado


def substituir_slots(db: Session, slots: list[AvailabilitySlot]) -> None:
    """Substitui todos os slots pelos novos (estado atual, não histórico)."""
    db.execute(delete(AvailabilitySlot))
    for slot in slots:
        db.add(slot)


def resumo_disponibilidade(db: Session) -> list[str]:
    """Linhas "segunda: manhã (flexível)" para exibição (determinístico)."""
    linhas: list[str] = []
    slots = sorted(
        db.scalars(select(AvailabilitySlot)).all(),
        key=lambda s: (s.dia_semana, s.janela),
    )
    for slot in slots:
        dia = NOMES_DIAS[slot.dia_semana] if 0 <= slot.dia_semana < 7 else "?"
        linhas.append(f"{dia}: {slot.janela} ({slot.tipo})")
    return linhas


def dias_disponiveis(db: Session) -> list[int]:
    """Dias da semana com algum slot (ordem crescente)."""
    return sorted({s.dia_semana for s in db.scalars(select(AvailabilitySlot)).all()})


def hoje_dia_semana() -> int:
    """0=segunda … 6=domingo para a data de hoje."""
    return date.today().weekday()
