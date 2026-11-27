"""Testes do adaptador do monitor (GEMINI 9.1): detecção de mudança, falha de
coleta, página fora do ar, baseline e regras de situação — sem rede.

`MonitorFalso` substitui o script original (mesma interface: CONCURSOS +
fetch_links).
"""

import json
from pathlib import Path

import pytest

from athenai.contests.monitor import (
    Novidade,
    formatar_alerta,
    proxima_situacao,
    tem_retificacao,
    verificar_uma_vez,
)
from athenai.contests.models import Opportunity
from athenai.contests.servicos import cadastrar_oportunidade
from athenai.core.database import Base, make_engine, make_session_factory
from athenai.core.models import AuditLog


class MonitorFalso:
    """Mesma interface do script original, sem rede."""

    CONCURSOS = {
        "Triunfo-PB (Educa PB)": {
            "url": "https://educapb.teste/informacoes/5/", "key": "triunfo",
        },
        "Jaguaribe-CE (Consulpam)": {
            "url": "https://consulpam.teste/concursos", "key": "jaguaribe",
        },
    }

    def __init__(self, snapshots: dict[str, dict[str, str]], falhas=()):
        self.snapshots = {k: dict(v) for k, v in snapshots.items()}
        self.falhas = set(falhas)

    def fetch_links(self, url, key):
        if key in self.falhas:
            raise RuntimeError("página fora do ar (503)")
        return dict(self.snapshots.get(key, {}))


@pytest.fixture()
def db(tmp_path):
    engine = make_engine(tmp_path / "monitor.db")
    Base.metadata.create_all(engine)
    Sessao = make_session_factory(engine)
    with Sessao() as sessao:
        yield sessao


def _rodar(db, modulo, tmp_path, *, baseline=None, escrever=None, enviar=None):
    state = tmp_path / "monitor_state.json"
    saida = [] if escrever is None else None
    resultado = verificar_uma_vez(
        db,
        modulo=modulo,
        state_path=state,
        baseline_path=baseline,
        escrever=escrever or (saida.append if saida is not None else None),
        enviar=enviar,
    )
    db.commit()
    return resultado, state, saida


def test_primeira_execucao_registra_baseline_sem_alerta(db, tmp_path):
    modulo = MonitorFalso({"triunfo": {"https://x/edital.pdf": "Edital"}})

    resultado, state, saida = _rodar(db, modulo, tmp_path)

    assert resultado.inicial is True
    assert resultado.novidades == []
    assert resultado.lidos == 1
    assert state.is_file()  # cache gravado para a próxima comparação
    assert saida is None or "🚨" not in "".join(saida)


def test_detecta_mudanca_e_alerta_apenas_no_novo(db, tmp_path):
    inicial = {"triunfo": {"https://x/edital.pdf": "Edital"}}
    modulo = MonitorFalso(inicial)
    _rodar(db, modulo, tmp_path)

    # aparece um documento novo
    modulo.snapshots["triunfo"]["https://x/novo.pdf"] = (
        "Abertura de inscrições — prorrogação"
    )
    saida: list[str] = []
    resultado, _, _ = _rodar(db, modulo, tmp_path, escrever=lambda t: saida.append(t))

    assert resultado.inicial is False
    assert len(resultado.novidades) == 1
    novidade = resultado.novidades[0]
    assert novidade.concurso == "Triunfo-PB (Educa PB)"
    assert novidade.itens[0][0].startswith("Abertura de inscrições")
    # alerta emitido (terminal) e auditado
    assert any("🚨" in linha for linha in saida)
    acoes = [a.acao for a in db.query(AuditLog).all()]
    assert "monitor_novidade_detectada" in acoes


def test_novidade_sem_mudanca_nao_vira_oportunidade(db, tmp_path):
    modulo = MonitorFalso({"triunfo": {}, "jaguaribe": {}})
    _rodar(db, modulo, tmp_path)

    modulo.snapshots["triunfo"]["https://x/gabarito.pdf"] = "Gabarito definitivo"
    resultado, _, _ = _rodar(db, modulo, tmp_path)

    assert len(resultado.novidades) == 1
    assert db.query(Opportunity).all() == []  # sem palavra-chave de status


def test_novo_edital_cria_oportunidade_com_fonte_oficial(db, tmp_path):
    modulo = MonitorFalso({"triunfo": {}, "jaguaribe": {}})
    _rodar(db, modulo, tmp_path)

    modulo.snapshots["triunfo"]["https://x/edital.pdf"] = "Edital do concurso"
    _rodar(db, modulo, tmp_path)

    op = db.query(Opportunity).one()
    assert op.orgao == "Triunfo-PB (Educa PB)"
    assert op.situacao == "edital_publicado"
    assert op.fontes[0].tipo == "oficial"
    assert op.fontes[0].url.startswith("https://educapb.teste")


def test_inscricoes_avancam_situacao_com_historico(db, tmp_path):
    op = cadastrar_oportunidade(
        db, orgao="Triunfo-PB (Educa PB)", localidade="PB", situacao="previsto"
    )
    db.commit()

    modulo = MonitorFalso({"triunfo": {}, "jaguaribe": {}})
    _rodar(db, modulo, tmp_path)
    modulo.snapshots["triunfo"]["https://x/i.pdf"] = "Abertura de inscrições"
    _rodar(db, modulo, tmp_path)

    db.refresh(op)
    assert op.situacao == "inscricoes_abertas"
    assert op.historico[0].situacao_anterior == "previsto"


def test_retificacao_gera_evento_sem_voltar_situacao(db, tmp_path):
    op = cadastrar_oportunidade(
        db, orgao="Triunfo-PB (Educa PB)", localidade="PB",
        situacao="inscricoes_abertas",
    )
    db.commit()

    modulo = MonitorFalso({"triunfo": {}, "jaguaribe": {}})
    _rodar(db, modulo, tmp_path)
    modulo.snapshots["triunfo"]["https://x/r.pdf"] = "RETIFICAÇÃO DO EDITAL"
    _rodar(db, modulo, tmp_path)

    db.refresh(op)
    assert op.situacao == "inscricoes_abertas"  # 9.1: retificação não volta status
    assert any("retificação" in (h.descricao or "") for h in op.historico)


def test_falha_de_coleta_e_registrada_e_estado_e_preservado(db, tmp_path):
    modulo = MonitorFalso(
        {"triunfo": {"https://x/a.pdf": "A"}, "jaguaribe": {"https://y/b.pdf": "B"}}
    )
    _rodar(db, modulo, tmp_path)  # baseline com os dois

    modulo.falhas.add("jaguaribe")  # página fora do ar
    modulo.snapshots["triunfo"]["https://x/c.pdf"] = "C"
    saida: list[str] = []
    resultado, state, _ = _rodar(
        db, modulo, tmp_path, escrever=lambda t: saida.append(t)
    )

    assert [f.fonte for f in resultado.falhas] == ["Jaguaribe-CE (Consulpam)"]
    acoes = [a.acao for a in db.query(AuditLog).all()]
    assert "falha_coleta_monitor" in acoes  # registrada, nunca silenciada
    # último estado bom preservado para a fonte que falhou
    estado = json.loads(state.read_text(encoding="utf-8"))
    assert estado["jaguaribe"] == {"https://y/b.pdf": "B"}


def test_baseline_evita_alerta_falso_na_primeira_execucao(db, tmp_path):
    baseline = tmp_path / "concursos_state.json"
    baseline.write_text(
        json.dumps({"triunfo": {"https://x/edital.pdf": "Edital"}}),
        encoding="utf-8",
    )
    modulo = MonitorFalso({"triunfo": {"https://x/edital.pdf": "Edital"}})

    resultado, _, _ = _rodar(db, modulo, tmp_path, baseline=baseline)

    assert resultado.inicial is False  # já conhecia os documentos
    assert resultado.novidades == []   # logo: sem alerta falso


def test_falha_na_rede_nao_derruba_o_ciclo(db, tmp_path):
    modulo = MonitorFalso({"triunfo": {}}, falhas={"triunfo"})

    resultado, _, _ = _rodar(db, modulo, tmp_path)

    assert len(resultado.falhas) == 1
    assert resultado.novidades == []


def test_falha_de_envio_telegram_e_registrada(db, tmp_path):
    modulo = MonitorFalso({"triunfo": {}, "jaguaribe": {}})
    _rodar(db, modulo, tmp_path)
    modulo.snapshots["triunfo"]["https://x/n.pdf"] = "Edital novo"

    def enviar_quebrado(_texto):
        from athenai.contests.telegram import ErroTelegram

        raise ErroTelegram("sem token")

    saida: list[str] = []
    resultado, _, _ = _rodar(
        db, modulo, tmp_path, escrever=lambda t: saida.append(t),
        enviar=enviar_quebrado,
    )

    assert len(resultado.novidades) == 1
    assert any("Telegram indisponível" in linha for linha in saida)
    assert "falha_coleta_monitor" in [
        a.acao for a in db.query(AuditLog).all()
    ]  # falha registrada, não silenciada


# ---------- regras puras ----------


def test_proxima_situacao_so_avanca():
    assert proxima_situacao("previsto", "Edital do concurso") == "edital_publicado"
    assert proxima_situacao("previsto", "Abertura de inscrições") == "inscricoes_abertas"
    assert proxima_situacao("edital_publicado", "Encerramento das inscrições") == "encerrado"
    # para trás nunca
    assert proxima_situacao("inscricoes_abertas", "Edital retificado") is None
    # sem palavra-chave: nada muda
    assert proxima_situacao("previsto", "Gabarito definitivo") is None
    # escolhe o alvo mais à frente
    assert proxima_situacao("previsto", "Edital — abertura de inscrições") == "inscricoes_abertas"


def test_tem_retificacao():
    assert tem_retificacao("RETIFICAÇÃO DO EDITAL")
    assert not tem_retificacao("edital original")


def test_formatar_alerta_limita_itens():
    novidades = [
        Novidade(
            concurso="X",
            pagina="https://p",
            itens=[(f"doc {i}", f"https://u/{i}") for i in range(6)],
        )
    ]
    texto = formatar_alerta(novidades)
    assert "📌 X:" in texto
    assert "(+2 outros)" in texto
    assert formatar_alerta([]) == ""
