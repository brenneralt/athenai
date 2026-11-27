"""Integração: CLI de oportunidades e monitor envolvido (GEMINI 13/16.3).

Banco migrado de verdade (Alembic), entrada roteirizada e módulo monitor
falso (mesma interface do script original) — nenhuma chamada de rede.
"""

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

from athenai.cli import cmd_monitor, main
from athenai.core.database import make_engine, make_session_factory
from athenai.core.models import AuditLog
from athenai.contests.models import Opportunity

RAIZ = Path(__file__).resolve().parents[2]


class MonitorFalso:
    CONCURSOS = {
        "Triunfo-PB (Educa PB)": {
            "url": "https://educapb.teste/informacoes/5/", "key": "triunfo",
        },
        "Jaguaribe-CE (Consulpam)": {
            "url": "https://consulpam.teste/concursos", "key": "jaguaribe",
        },
    }

    def __init__(self):
        self.snapshots: dict[str, dict[str, str]] = {"triunfo": {}, "jaguaribe": {}}
        self.falhas: set[str] = set()

    def fetch_links(self, url, key):
        if key in self.falhas:
            raise RuntimeError("página fora do ar")
        return dict(self.snapshots.get(key, {}))


@pytest.fixture()
def banco(tmp_path, monkeypatch):
    """Banco temporário migrado + variáveis de ambiente controladas."""
    caminho = tmp_path / "cli3.db"
    monkeypatch.setenv("ATHENAI_DB_PATH", str(caminho))
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    # baseline inexistente: o teste não pode herdar o estado real do scratch
    monkeypatch.setenv("ATHENAI_MONITOR_BASELINE", str(tmp_path / "sem_baseline.json"))
    cfg = Config(str(RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(RAIZ / "migrations"))
    command.upgrade(cfg, "head")
    return caminho


def _sessoes(caminho):
    engine = make_engine(caminho)
    return make_session_factory(engine)


def test_cadastrar_listar_e_mudar_pelo_cli(banco, capsys):
    codigo = main([
        "oportunidade", "add",
        "--orgao", "IBGE", "--localidade", "CE/ PB",
        "--situacao", "previsto", "--cargo", "Recenseador",
        "--banca", "Cesgranrio",
    ])
    assert codigo == 0
    assert "Oportunidade #1 cadastrada: IBGE — previsto" in capsys.readouterr().out

    assert main(["oportunidade", "lista"]) == 0
    assert "#1 [previsto] IBGE — CE/ PB" in capsys.readouterr().out

    codigo = main([
        "oportunidade", "mudar", "1",
        "--situacao", "edital_publicado", "--descricao", "edital publicado",
    ])
    assert codigo == 0

    Sessao = _sessoes(banco)
    with Sessao() as db:
        op = db.query(Opportunity).one()
        assert op.situacao == "edital_publicado"
        assert op.historico[0].situacao_anterior == "previsto"
        acoes = [a.acao for a in db.query(AuditLog).all()]
        assert "oportunidade_cadastrada" in acoes
        assert "oportunidade_situacao_alterada" in acoes

    # voltar atrás é recusado com código 2
    codigo = main(["oportunidade", "mudar", "1", "--situacao", "previsto"])
    assert codigo == 2
    assert "para trás" in capsys.readouterr().out


def test_situacao_invalida_e_recusada_pelo_argparse(banco):
    with pytest.raises(SystemExit):
        main(["oportunidade", "add", "--orgao", "X", "--situacao", "inventada"])


def test_monitor_uma_vez_com_mudanca_e_falha(banco, tmp_path, capsys):
    modulo = MonitorFalso()
    state = tmp_path / "monitor_state.json"

    # 1ª execução: baseline, sem alerta
    assert cmd_monitor(escrever=print, modulo=modulo, state_path=state) == 0
    assert "Baseline registrado" in capsys.readouterr().out

    # 2ª: documento novo em Triunfo + página do Jaguaribe fora do ar
    modulo.snapshots["triunfo"]["https://x/edital.pdf"] = "Edital do concurso"
    modulo.falhas.add("jaguaribe")
    assert cmd_monitor(escrever=print, modulo=modulo, state_path=state) == 0
    saida = capsys.readouterr().out

    assert "🚨 AthenAI" in saida                          # alerta só no que mudou
    assert "1 novidade(s)" in saida
    assert "1 falha(s) de coleta" in saida                # nunca silenciada
    assert "Telegram não configurado" in saida            # terminal avisa

    Sessao = _sessoes(banco)
    with Sessao() as db:
        # a novidade com palavra-chave "edital" virou oportunidade com fonte
        op = db.query(Opportunity).one()
        assert op.orgao == "Triunfo-PB (Educa PB)"
        assert op.situacao == "edital_publicado"
        assert op.fontes[0].tipo == "oficial"
        acoes = [a.acao for a in db.query(AuditLog).all()]
        assert "monitor_novidade_detectada" in acoes
        assert "falha_coleta_monitor" in acoes

    # 3ª: nada mudou → nenhum alerta
    assert cmd_monitor(escrever=print, modulo=modulo, state_path=state) == 0
    saida = capsys.readouterr().out
    assert "🚨" not in saida
    assert "0 novidade(s)" in saida
