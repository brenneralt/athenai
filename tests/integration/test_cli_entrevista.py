"""Integração: CLI da entrevista de ponta a ponta (GEMINI 13 e 16.3).

Roteiriza a entrada (sem TTY real), grava em banco temporário e verifica o
estado final: sessão concluída, fatos com origem, meta com prazo,
disponibilidade semanal, auditoria e saída legível. Também cobre
interrupção (EOF) + retomada — a regra do 5.2.
"""

import pytest

from athenai.cli import cmd_entrevista
from athenai.core.config import Settings
from athenai.core.database import make_engine, make_session_factory
from athenai.core.models import AuditLog
from athenai.interview.catalogo import BLOCOS, perguntas_do_bloco
from athenai.interview.models import InterviewAnswer, InterviewSession
from athenai.profile.models import AvailabilitySlot, Goal, ProfileFact

RESPOSTAS = {
    "A1": "Analista e técnico",
    "A2": "médio e superior",
    "A3": "estado e autarquia",
    "A4": "Rio Grande do Sim, mudaria sim",
    "A5": "estabilidade",
    "A6": "nenhuma",
    "B1": "IBGE em 31/01/2027",
    "B2": "25/12/2026",
    "C1": "trabalho das 8 às 17",
    "C2": "2",
    "C3": "4",
    "C4": "manhã",
    "C5": "segunda de manhã",
    "C6": "nenhum",
    "D1": "superior concluído em administração",
    "D2": "cnh e título de eleitor",
    "E1": "estudei direito administrativo por 3 meses",
    "E2": "cesgranrio, fui bem",
    "F1": "raciocínio lógico",
    "F2": "redes sociais",
    "F3": "exercícios",
    "G1": "média",
    "G2": "tentar com pista",
    "G3": "às 7h por Telegram",
}


class EntradaScript:
    """Substitui `input`: devolve as linhas e levanta EOF ao acabar."""

    def __init__(self, linhas):
        self._linhas = list(linhas)
        self.chamadas = 0

    def __call__(self, _prompt: str) -> str:
        self.chamadas += 1
        if not self._linhas:
            raise EOFError
        return self._linhas.pop(0)


def script_completo(desde: str = "A1") -> list[str]:
    """Respostas + confirmações, a partir da pergunta `desde`."""
    linhas: list[str] = []
    iniciado = False
    for bloco in BLOCOS:
        for p in perguntas_do_bloco(bloco):
            if p.id == desde:
                iniciado = True
            if iniciado:
                linhas.append(RESPOSTAS[p.id])
        if iniciado:
            linhas.append("sim")
    return linhas


@pytest.fixture()
def db_path(tmp_path, monkeypatch):
    """Banco temporário com a migração real aplicada (como na produção)."""
    from pathlib import Path

    from alembic import command
    from alembic.config import Config

    caminho = tmp_path / "cli.db"
    monkeypatch.setenv("ATHENAI_DB_PATH", str(caminho))
    raiz = Path(__file__).resolve().parents[2]
    cfg = Config(str(raiz / "alembic.ini"))
    cfg.set_main_option("script_location", str(raiz / "migrations"))
    command.upgrade(cfg, "head")
    return caminho


def _abrir(caminho):
    engine = make_engine(caminho)
    return make_session_factory(engine)


def test_entrevista_completa_pelo_cli(db_path, capsys):
    entrada = EntradaScript(script_completo())

    codigo = cmd_entrevista(ler=entrada, escrever=print)

    assert codigo == 0
    saida = capsys.readouterr().out
    assert "AthenAI — entrevista de entrada" in saida
    assert "[A1]" in saida and "[G3]" in saida          # última pergunta
    assert "Resumo do bloco G" in saida
    assert "Entrevista concluída" in saida
    assert "Meta: Estar pronto para a primeira prova (prazo: 25/12/2026)" in saida
    assert "Disponível: segunda: manhã (flexivel)" in saida

    Sessao = _abrir(db_path)
    with Sessao() as db:
        sessao = db.query(InterviewSession).one()
        assert sessao.estado == "concluida"
        assert db.query(InterviewAnswer).count() == 24
        assert db.query(ProfileFact).count() == 24      # 24 perguntas, todas respondidas
        meta = db.query(Goal).one()
        assert meta.prazo is not None and str(meta.prazo) == "2026-12-25"
        assert db.query(AvailabilitySlot).count() == 7  # seg a dom
        acoes = [a.acao for a in db.query(AuditLog).all()]
        assert "entrevista_iniciada" in acoes
        assert "entrevista_concluida" in acoes


def test_interrompe_com_eof_e_retoma_depois(db_path, capsys):
    # primeira execução: só duas respostas e a entrada acaba (EOF)
    primeira = EntradaScript(script_completo()[:2])
    assert cmd_entrevista(ler=primeira, escrever=print) == 0
    assert "progresso salvo" in capsys.readouterr().out

    Sessao = _abrir(db_path)
    with Sessao() as db:
        sessao = db.query(InterviewSession).one()
        assert sessao.estado == "em_andamento"
        assert db.query(InterviewAnswer).count() == 2
        id_primeira = sessao.id

    # segunda execução: retoma em A3 e termina
    segunda = EntradaScript(script_completo(desde="A3"))
    assert cmd_entrevista(ler=segunda, escrever=print) == 0

    with Sessao() as db:
        sessao = db.query(InterviewSession).one()   # mesma sessão, sem duplicar
        assert sessao.id == id_primeira
        assert sessao.estado == "concluida"
        assert db.query(InterviewAnswer).count() == 24
        assert db.query(ProfileFact).count() == 24


def test_pular_e_nao_sei_pelo_cli(db_path, capsys):
    # A1 pulada, A2 "não sei", demais respondidas e confirmadas
    linhas = ["pular", "não sei"] + script_completo(desde="A3")
    entrada = EntradaScript(linhas)

    assert cmd_entrevista(ler=entrada, escrever=print) == 0

    Sessao = _abrir(db_path)
    with Sessao() as db:
        respostas = {
            r.pergunta_id: r.estado
            for r in db.query(InterviewAnswer).all()
        }
        assert respostas["A1"] == "pulada"
        assert respostas["A2"] == "respondida"
        chaves = {f.chave for f in db.query(ProfileFact).all()}
        assert "objetivo.cargos" not in chaves     # pulada → sem fato
        assert "objetivo.nivel" not in chaves      # não sei → sem fato
        assert db.query(InterviewSession).one().estado == "concluida"
