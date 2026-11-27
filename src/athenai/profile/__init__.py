"""Perfil do usuário: fatos com origem, metas e disponibilidade (GEMINI 8/9.3)."""

from athenai.profile.disponibilidade import (
    NOMES_DIAS,
    SlotDeclarado,
    dias_disponiveis,
    parse_horas,
    resumo_disponibilidade,
    slots_da_semana,
    substituir_slots,
)
from athenai.profile.fatos import fato_ativo, registrar_fato, valor_fato
from athenai.profile.metas import criar_ou_atualizar_meta, metas_ativas
from athenai.profile.models import AvailabilitySlot, Goal, ProfileFact

__all__ = [
    "AvailabilitySlot",
    "Goal",
    "NOMES_DIAS",
    "ProfileFact",
    "SlotDeclarado",
    "criar_ou_atualizar_meta",
    "dias_disponiveis",
    "fato_ativo",
    "metas_ativas",
    "parse_horas",
    "registrar_fato",
    "resumo_disponibilidade",
    "slots_da_semana",
    "substituir_slots",
    "valor_fato",
]
