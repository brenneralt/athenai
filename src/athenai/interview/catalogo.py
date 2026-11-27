"""Catálogo de perguntas da entrevista de entrada (GEMINI 5.2, blocos A–G).

Determinístico e em código (GEMINI 4.3 — regras em código, não em prompts):
uma pergunta por vez, curta, em português claro; sem induzir resposta.
As perguntas vêm do Apêndice A da spec. Nenhuma pergunta sensível
(saúde, finanças, situação familiar) está no catálogo — só entram se
necessário claro para o planejamento e com consentimento (5.2).
"""

from __future__ import annotations

from dataclasses import dataclass

BLOCOS: tuple[str, ...] = ("A", "B", "C", "D", "E", "F", "G")

NOMES_BLOCOS: dict[str, str] = {
    "A": "Objetivo",
    "B": "Prazos",
    "C": "Tempo e rotina",
    "D": "Formação e documentos",
    "E": "Histórico de estudo",
    "F": "Dificuldades e estilo de aprendizagem",
    "G": "Preferências de interação",
}


@dataclass(frozen=True)
class Pergunta:
    """Uma pergunta da entrevista.

    - bloco: "A"–"G"; id: identificador estável ("A1") usado na resposta e no fato.
    - chave: chave do `profile_fact` em que a resposta vira fato.
    - texto: pergunta exibida (uma por vez, curta).
    """

    bloco: str
    id: str
    chave: str
    texto: str


PERGUNTAS: tuple[Pergunta, ...] = (
    # A. Objetivo
    Pergunta("A", "A1", "objetivo.cargos",
             "Para quais tipos de cargo você quer prestar concurso?"),
    Pergunta("A", "A2", "objetivo.nivel",
             "Que nível você quer prestar: fundamental, médio, técnico ou superior?"),
    Pergunta("A", "A3", "objetivo.tipos_orgao",
             "Que tipos de órgão interessam: prefeitura, estado, federal ou autarquia?"),
    Pergunta("A", "A4", "objetivo.regioes",
             "Em quais estados ou cidades você aceita trabalhar? Mudaria de cidade?"),
    Pergunta("A", "A5", "objetivo.prioridades",
             "O que pesa mais para você: salário, estabilidade ou localização?"),
    Pergunta("A", "A6", "objetivo.bancas",
             "Já conhece ou prefere alguma banca? Quais?"),
    # B. Prazos
    Pergunta("B", "B1", "prazo.prova_prevista",
             "Você já tem alguma prova marcada ou prevista? Qual?"),
    Pergunta("B", "B2", "prazo.data_limite",
             "Até quando você quer estar pronto para a primeira prova? (dd/mm/aaaa ou não sei)"),
    # C. Tempo e rotina
    Pergunta("C", "C1", "rotina.compromissos",
             "Quais compromissos fixos você tem durante a semana?"),
    Pergunta("C", "C2", "tempo.semana_horas",
             "Quantas horas líquidas por dia você consegue estudar de segunda a sexta?"),
    Pergunta("C", "C3", "tempo.fim_semana_horas",
             "E no fim de semana, quantas horas líquidas por dia?"),
    Pergunta("C", "C4", "rotina.melhor_horario",
             "Em que horário você rende mais: manhã, tarde ou noite?"),
    Pergunta("C", "C5", "rotina.energia_baixa",
             "Tem dias ou horários em que sua energia costuma ser baixa?"),
    Pergunta("C", "C6", "rotina.imprevistos",
             "Tem deslocamentos ou imprevistos frequentes na semana?"),
    # D. Formação e documentos
    Pergunta("D", "D1", "formacao.cursos",
             "Quais cursos você concluiu ou está cursando? Em que situação?"),
    Pergunta("D", "D2", "formacao.documentos",
             "Você tem registros ou documentos que editais costumam exigir?"),
    # E. Histórico de estudo
    Pergunta("E", "E1", "historico.estudo",
             "O que você já estudou para concursos e por quanto tempo?"),
    Pergunta("E", "E2", "historico.provas",
             "Já fez provas de alguma banca? Como foi?"),
    # F. Dificuldades e estilo de aprendizagem
    Pergunta("F", "F1", "dificuldade.materias",
             "Em quais matérias você sente mais dificuldade? (confirmaremos depois por questões)"),
    Pergunta("F", "F2", "dificuldade.atrapalhos",
             "O que costuma atrapalhar seus estudos?"),
    Pergunta("F", "F3", "dificuldade.estilo",
             "Como você aprende melhor?"),
    # G. Preferências de interação
    Pergunta("G", "G1", "preferencia.ajuda",
             "Quanta ajuda você quer por padrão: pouca, média ou muita?"),
    Pergunta("G", "G2", "preferencia.desafio",
             "Quando você erra uma questão, prefere ver a resposta logo ou tentar de novo com uma pista?"),
    Pergunta("G", "G3", "preferencia.alertas",
             "Que horário e canal você prefere para receber alertas?"),
)


def perguntas_do_bloco(bloco: str) -> tuple[Pergunta, ...]:
    """Perguntas de um bloco, na ordem do catálogo."""
    return tuple(p for p in PERGUNTAS if p.bloco == bloco)


def validar_catalogo() -> None:
    """Invariante do catálogo: blocos A–G, ids e chaves únicos (testado)."""
    ids = [p.id for p in PERGUNTAS]
    chaves = [p.chave for p in PERGUNTAS]
    assert len(ids) == len(set(ids)), "ids de pergunta duplicados"
    assert len(chaves) == len(set(chaves)), "chaves de fato duplicadas"
    assert {p.bloco for p in PERGUNTAS} == set(BLOCOS), "catálogo precisa cobrir A–G"
    for p in PERGUNTAS:
        assert p.bloco in BLOCOS
        assert p.id.startswith(p.bloco), f"{p.id} fora do bloco {p.bloco}"
