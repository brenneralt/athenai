"""Módulo Professor adaptativo (Fase 3b/4, GEMINI 10.4, 12).

Escala de assistência, modos de ensino, correção adaptativa,
estimativas de domínio e retenção, aula estruturada, resolução guiada,
desafios deliberados e dependência de ajuda.
"""
from __future__ import annotations

from athenai.questions.teaching.professor import (
    gerar_explicacao,
    gerar_pista_progresiva,
    corrigir_com_feedback,
    estimar_dominio_habilidade,
    gerar_aula_estruturada,
    gerar_resolucao_guiada,
    propor_desafio_deliberado,
    calcular_dependencia_ajuda,
    montar_resumo_historico,
    gerar_revisao_sm2,
    gerar_questao_isomorfica,
    salvar_questao_isomorfica,
    QuestaoIsomorficaGerada,
    ModeEnsino,
    ProfessorContext,
    RespostaProfessor,
    AulaEstruturada,
    DesafioDeliberado,
    DependenciaAjuda,
)

__all__ = [
    "gerar_explicacao",
    "gerar_pista_progresiva",
    "corrigir_com_feedback",
    "estimar_dominio_habilidade",
    "gerar_aula_estruturada",
    "gerar_resolucao_guiada",
    "propor_desafio_deliberado",
    "calcular_dependencia_ajuda",
    "montar_resumo_historico",
    "gerar_revisao_sm2",
    "gerar_questao_isomorfica",
    "salvar_questao_isomorfica",
    "QuestaoIsomorficaGerada",
    "ModeEnsino",
    "ProfessorContext",
    "RespostaProfessor",
    "AulaEstruturada",
    "DesafioDeliberado",
    "DependenciaAjuda",
]