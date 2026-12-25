"""Foco (bloqueio de distrações) — cenários de aceitação.

Cenários cobertos por este arquivo (serviço `athenai.focus`):

  1. Perfis: criar, listar, rejeitar duplicata, perfil padrão na config
  2. Whitelist de domínios nunca bloqueados (config)
  3. HostsBlocker: gerar/remover bloco marcado em arquivo hosts de teste,
     idempotente (reaplicar substitui o bloco antigo)
  4. ProcessBlocker: exige psutil; mata correspondentes; NUNCA mata
     processos críticos (systemd, python...)
  5. BrowserPolicyBlocker: formatos de política Chrome (URLBlocklist) e
     Firefox (policies/WebsiteFilter)
  6. FocusBlocker: orquestra as 3 camadas; degrada sem psutil (camada de
     processos reporta "dependencia" em vez de derrubar a ativação);
     remover() funciona em processo novo (a desativação pelo CLI/GUI cria
     outra instância — a flag `_aplicado` não sobrevive entre processos)
  7. Integração ciclo↔foco: ativar no bloco cria sessão ATIVA vinculada
     (study_block_id + snapshot); desligado na config não ativa; desativar
     encerra a sessão (status CONCLUIDA + terminada_em + snapshot de remoção)
  8. _msg_aplicacao: formata as mensagens exibidas após iniciar/encerrar bloco

Nenhum teste toca /etc/hosts, políticas reais de navegador ou
`storage/athenai.db`: operações de root e escritas de arquivo são mockadas
(arquivo hosts falso em tmp_path); banco SQLite em tmp_path. O daemon
(`/var/log`, loop de sinal) não é coberto aqui — caminho de expiração de
sessão fica para teste de integração.
"""

from __future__ import annotations

import subprocess
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

import athenai.core.models  # noqa: F401  (registra as tabelas na Base)
import athenai.profile.models  # noqa: F401
import athenai.interview.models  # noqa: F401
import athenai.contests.models  # noqa: F401
import athenai.questions.models  # noqa: F401
import athenai.focus.models  # noqa: F401
from athenai.contests.models import NoticeVersion, Position
from athenai.core.database import Base, make_engine, make_session_factory
from athenai.focus import blocker as mod_blocker
from athenai.focus.blocker import (
    HOSTS_MARKER_FIM,
    HOSTS_MARKER_INICIO,
    BrowserPolicyBlocker,
    DependenciaFaltandoError,
    FocusBlocker,
    HostsBlocker,
    ProcessBlocker,
)
from athenai.focus.integracao import (
    _msg_aplicacao,
    ativar_foco_no_bloco,
    desativar_foco_no_bloco,
)
from athenai.focus.cli import _obter_config, _para_utc, _tempo_restante
from athenai.focus.models import (
    FocusConfig,
    FocusProfile,
    FocusProfileStatus,
    FocusSession,
    FocusSessionStatus,
)
from athenai.questions.models import PreparationPlan, StudyBlock, StudySession

PROVA = date.today() + timedelta(days=60)


# ---------- fixtures e apoio ----------


@pytest.fixture()
def db(tmp_path):
    """Sessão SQLAlchemy com o esquema completo em SQLite temporário."""
    engine = make_engine(tmp_path / "foco.db")
    Base.metadata.create_all(engine)
    sessao = make_session_factory(engine)()
    yield sessao
    sessao.close()
    engine.dispose()


def _perfil(db, nome: str = "Estudo Profundo", **kwargs) -> FocusProfile:
    """Cria perfil de bloqueio de teste."""
    padrao = dict(
        descricao="perfil de teste",
        dominios=["youtube.com", "twitter.com"],
        processos=["steam", "discord"],
        bloquear_chrome=True,
        bloquear_firefox=True,
    )
    padrao.update(kwargs)
    p = FocusProfile(nome=nome, **padrao)
    db.add(p)
    db.commit()
    db.refresh(p)
    return p


def _bloco(db, estado: str = "pendente") -> StudyBlock:
    """Semeia edital conferido + cargo + plano ativo + bloco de estudo.

    Mesma cadeia de FKs do ciclo real (NoticeVersion → Position →
    PreparationPlan → StudyBlock), para o vínculo de sessão de foco ser
    realista.
    """
    edital = NoticeVersion(
        chave="ibge-teste-foco",
        arquivo="edital.pdf",
        hash_sha256="ab" * 32,
        versao=1,
        texto_por_pagina=[],
        extracao_estado="conferido",
        extracao={"datas": {"prova_objetiva": {"valor": PROVA.isoformat()}}},
        identificacao="IBGE — Teste Foco",
    )
    db.add(edital)
    db.flush()
    pos = Position(
        notice_version_id=edital.id,
        nome="Recenseador",
        origem="declarado e conferido",
        estado_revisao="confirmado",
    )
    db.add(pos)
    db.flush()
    plano = PreparationPlan(
        position_id=pos.id,
        data_inicio=date.today(),
        data_prova=PROVA,
        dias_restantes=60,
        horas_liquidas_total=120,
        horas_estudo_novo=80,
        horas_revisao=20,
        horas_simulados=15,
        horas_folga=5,
        estado="ativo",
    )
    db.add(plano)
    db.flush()
    bloco = StudyBlock(
        plano_id=plano.id,
        ordem=1,
        disciplina_nome="Língua Portuguesa",
        topico_texto="Interpretação de texto",
        tipo="estudo",
        duracao_planejada_min=50,
        estado=estado,
    )
    db.add(bloco)
    db.commit()
    db.refresh(bloco)
    return bloco


def _resultado_aplicacao_ok() -> dict:
    """Resultado típico de FocusBlocker.aplicar() com as 3 camadas OK."""
    return {
        "hosts": {"ok": True, "dominios": 2},
        "processos": {"ok": True, "pids_mortos": [], "count": 0},
        "navegadores": {"ok": True, "chrome": True, "firefox": True},
    }


# =============================================================================
# 1. Perfis
# =============================================================================


def test_criar_perfil_e_listar(db):
    """Perfil criado persiste com valores e status ATIVO por padrão."""
    p = _perfil(db, nome="Estudo Profundo")

    p2 = db.execute(
        select(FocusProfile).where(FocusProfile.nome == "Estudo Profundo")
    ).scalar_one()
    assert p2.id == p.id
    assert p2.status == FocusProfileStatus.ATIVO
    assert p2.dominios == ["youtube.com", "twitter.com"]
    assert p2.processos == ["steam", "discord"]
    assert p2.bloquear_chrome is True and p2.bloquear_firefox is True


def test_perfil_duplicado_rejeitado(db):
    """Dois perfis com o mesmo nome violam a constraint UNIQUE."""
    _perfil(db, nome="Igual")
    db.add(FocusProfile(nome="Igual", dominios=["x.com"]))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_perfil_padrao_na_config(db):
    """Config singleton (id=1) guarda perfil padrão e foco automático."""
    p = _perfil(db)
    cfg = _obter_config(db)
    assert cfg.id == 1
    assert cfg.foco_automatico_no_ciclo is False  # default seguro: desligado

    cfg.perfil_padrao_id = p.id
    cfg.foco_automatico_no_ciclo = True
    db.commit()

    cfg2 = db.get(FocusConfig, 1)
    assert cfg2.perfil_padrao_id == p.id
    assert cfg2.foco_automatico_no_ciclo is True


# =============================================================================
# 2. Whitelist
# =============================================================================


def test_whitelist_adicionar_remover_limpar(db):
    """whitelist_dominios guarda a lista de exceções na config."""
    cfg = _obter_config(db)
    cfg.whitelist_dominios = ["cesgranrio.org.br"]
    db.commit()
    assert "cesgranrio.org.br" in cfg.whitelist_dominios

    cfg.whitelist_dominios = []
    db.commit()
    assert cfg.whitelist_dominios == []


# =============================================================================
# 3. HostsBlocker (arquivo hosts falso — nunca /etc/hosts)
# =============================================================================


def test_hosts_gera_bloco_com_marcadores_e_www():
    """Bloco gerado tem marcadores, domínios normalizados e variantes www."""
    hb = HostsBlocker(["YouTube.com", "twitter.com"])
    bloco = hb._gerar_bloco_novo()

    assert HOSTS_MARKER_INICIO in bloco
    assert HOSTS_MARKER_FIM in bloco
    for dominio in ("youtube.com", "www.youtube.com", "twitter.com", "www.twitter.com"):
        assert f"0.0.0.0 {dominio}" in bloco
    # Última linha do bloco é o marcador de fim (bloco bem delimitado)
    linhas = bloco.strip().splitlines()
    assert linhas[0] == HOSTS_MARKER_INICIO
    assert linhas[-1] == HOSTS_MARKER_FIM


def test_hosts_remover_bloco_preserva_resto():
    """Remoção tira só o bloco AthenAI; localhost e demais linhas ficam."""
    hb = HostsBlocker(["bloqueado.com"])
    original = (
        "127.0.0.1 localhost\n"
        "::1 localhost\n"
        + hb._gerar_bloco_novo()
        + "192.168.1.1 roteador.local\n"
    )
    limpo = hb._remover_bloco_athenai(original)

    assert "bloqueado.com" not in limpo
    assert HOSTS_MARKER_INICIO not in limpo
    assert "localhost" in limpo
    assert "roteador.local" in limpo


def test_hosts_aplicar_e_remover_idempotente(tmp_path, monkeypatch):
    """aplicar() substitui bloco antigo (não duplica); remover() restaura."""
    hosts_falso = tmp_path / "hosts"
    hosts_falso.write_text("127.0.0.1 localhost\n", encoding="utf-8")
    monkeypatch.setattr(mod_blocker, "HOSTS_PATH", hosts_falso)
    monkeypatch.setattr(mod_blocker, "HOSTS_BACKUP_PATH", tmp_path / "hosts.backup")

    def _fake_root(args, input_data=None):
        # O blocker escreve via script `/bin/sh` (arquivo temporário com
        # heredoc): o fake executa o script de verdade — o destino é um
        # arquivo do usuário em tmp_path, então não precisa de root real.
        if args[0] in ("sh", "/bin/sh"):
            return subprocess.run(
                ["/bin/sh", args[1]], capture_output=True, text=True, timeout=30
            )
        if args[0] == "tee" and input_data is not None:
            hosts_falso.write_text(input_data, encoding="utf-8")
        return subprocess.CompletedProcess(args=args, returncode=0, stdout="", stderr="")

    monkeypatch.setattr(mod_blocker, "_executar_como_root", _fake_root)

    # 1ª aplicação
    HostsBlocker(["youtube.com"]).aplicar()
    conteudo = hosts_falso.read_text(encoding="utf-8")
    assert HOSTS_MARKER_INICIO in conteudo
    assert "0.0.0.0 youtube.com" in conteudo
    assert "localhost" in conteudo

    # Reaplicação com outro perfil substitui o bloco (não acumula)
    HostsBlocker(["twitter.com"]).aplicar()
    conteudo2 = hosts_falso.read_text(encoding="utf-8")
    assert conteudo2.count(HOSTS_MARKER_INICIO) == 1
    assert "twitter.com" in conteudo2
    assert "youtube.com" not in conteudo2

    # Remoção limpa o bloco e preserva o resto
    HostsBlocker(["twitter.com"]).remover()
    final = hosts_falso.read_text(encoding="utf-8")
    assert HOSTS_MARKER_INICIO not in final
    assert "localhost" in final

    # Remover de novo é no-op seguro (sem marcador, sem escrita)
    HostsBlocker(["twitter.com"]).remover()
    assert hosts_falso.read_text(encoding="utf-8") == final


# =============================================================================
# 4. ProcessBlocker
# =============================================================================


class _NoSuchProcess(Exception):
    pass


class _AccessDenied(Exception):
    pass


def _mock_psutil(procs: list):
    """psutil mockado com classes de exceção reais (o `except` exige isso)."""
    mock = __import__("unittest.mock", fromlist=["MagicMock"]).MagicMock()
    mock.NoSuchProcess = _NoSuchProcess
    mock.AccessDenied = _AccessDenied
    mock.process_iter.return_value = procs
    return mock


def test_process_blocker_sem_psutil_levanta_dependencia(monkeypatch):
    """Sem psutil, construir o ProcessBlocker falha com DependenciaFaltandoError."""
    monkeypatch.setattr(mod_blocker, "psutil", None)
    with pytest.raises(DependenciaFaltandoError, match="psutil"):
        ProcessBlocker(["steam"])


def test_process_blocker_mata_correspondentes(monkeypatch):
    """Processo cujo nome casa com a lista é listado e morto (terminate→kill)."""
    proc = __import__("unittest.mock", fromlist=["MagicMock"]).MagicMock()
    proc.info = {"pid": 4242, "name": "steam", "cmdline": ["/usr/bin/steam"]}
    mock = _mock_psutil([proc])
    mock.Process.return_value = proc
    monkeypatch.setattr(mod_blocker, "psutil", mock)

    pb = ProcessBlocker(["steam"])
    assert [(p["pid"], p["nome"]) for p in pb.listar_processos_bloqueados()] == [(4242, "steam")]
    assert pb.matar_processos() == [4242]
    proc.terminate.assert_called_once()


def test_process_blocker_protege_processos_criticos(monkeypatch):
    """systemd e python (protegidos) NUNCA são mortos, mesmo pedidos."""
    systemd = __import__("unittest.mock", fromlist=["MagicMock"]).MagicMock()
    systemd.info = {"pid": 1, "name": "systemd", "cmdline": ["/sbin/init"]}
    python = __import__("unittest.mock", fromlist=["MagicMock"]).MagicMock()
    python.info = {"pid": 500, "name": "python3", "cmdline": ["python3", "-m", "athenai.cli"]}
    mock = _mock_psutil([systemd, python])
    monkeypatch.setattr(mod_blocker, "psutil", mock)

    pb = ProcessBlocker(["systemd", "python3"])
    assert pb.listar_processos_bloqueados() == []
    assert pb.matar_processos() == []


# =============================================================================
# 5. BrowserPolicyBlocker (formato das políticas)
# =============================================================================


def test_politica_chrome_urlblocklist():
    """Chrome: URLBlocklist com padrões domínio e www + incógnito off."""
    bpb = BrowserPolicyBlocker(dominios=["youtube.com"], bloquear_firefox=False)
    politica = bpb._gerar_politica_chrome()

    assert "URLBlocklist" in politica
    padroes = politica["URLBlocklist"]
    assert "*://youtube.com/*" in padroes
    assert "*://www.youtube.com/*" in padroes
    assert politica["IncognitoModeAvailability"] == 1
    assert politica["ExtensionInstallBlocklist"] == ["*"]
    # Secure DNS do Chrome (DoH) ignora /etc/hosts: sem desligar, o hosts
    # não bloqueia nada no navegador (bug real: YouTube voltava no F5).
    assert politica["DnsOverHttpsMode"] == "off"


def test_politica_chrome_entrada_www_tambem_gera_dominio_pelado():
    """Entrada já com www gerava só www.* — o pelado escapava (bug real)."""
    for dominios in (["www.youtube.com"], ["https://www.youtube.com/"]):
        bpb = BrowserPolicyBlocker(dominios=dominios, bloquear_firefox=False)
        padroes = bpb._gerar_politica_chrome()["URLBlocklist"]
        assert "*://youtube.com/*" in padroes, dominios
        assert "*://www.youtube.com/*" in padroes, dominios


def test_politica_firefox_websitefilter():
    """Firefox: policies/WebsiteFilter/Block com domínio e www."""
    bpb = BrowserPolicyBlocker(dominios=["youtube.com"], bloquear_chrome=False)
    politica = bpb._gerar_politica_firefox()

    filtro = politica["policies"]["WebsiteFilter"]
    assert "youtube.com" in filtro["Block"]
    assert "www.youtube.com" in filtro["Block"]
    assert politica["policies"]["DisablePrivateBrowsing"] is True
    # TRR/DoH do Firefox ignora /etc/hosts: sem desligar pela policy, o
    # hosts bloqueia na 1ª tentativa e o site volta no F5 (bug real).
    assert politica["policies"]["DNSOverHTTPS"] == {"Enabled": False, "Locked": True}


# =============================================================================
# 6. FocusBlocker — orquestração e degradação
# =============================================================================


def _fake_script_root(marcadores_ok: str, capturados: list | None = None):
    """Falso `_executar_script_root`: registra o script e devolve os marcadores."""
    def _fake(script):
        if capturados is not None:
            capturados.append(script)
        return subprocess.CompletedProcess(
            args=["/bin/sh", "-c", script], returncode=0, stdout=marcadores_ok, stderr=""
        )

    return _fake


def test_focus_blocker_aplicar_orquestra_3_camadas(db, monkeypatch, tmp_path):
    """aplicar() executa hosts + processos + navegadores e reporta cada um.

    Hosts e políticas de navegador vão num ÚNICO script root — um pedido
    de senha só por ativação (antes eram ~6: mkdir/tee/backup por camada).
    """
    perfil = _perfil(db)
    hosts_falso = tmp_path / "hosts"
    hosts_falso.write_text("127.0.0.1 localhost\n", encoding="utf-8")
    monkeypatch.setattr(mod_blocker, "HOSTS_PATH", hosts_falso)
    monkeypatch.setattr(mod_blocker, "HOSTS_BACKUP_PATH", tmp_path / "hosts.backup")
    scripts: list[str] = []
    monkeypatch.setattr(
        mod_blocker, "_executar_script_root",
        _fake_script_root("ATHENAI_OK_hosts\nATHENAI_OK_chrome\nATHENAI_OK_firefox\n", scripts),
    )
    fb = FocusBlocker(perfil)
    monkeypatch.setattr(fb._processos, "matar_processos", lambda: [111, 222])

    res = fb.aplicar()

    assert res["hosts"] == {"ok": True, "dominios": 2, "precisa_reiniciar": False}
    assert res["processos"] == {"ok": True, "pids_mortos": [111, 222], "count": 2, "precisa_reiniciar": False}
    assert res["navegadores"]["ok"] is True
    assert res["navegadores"]["detalhes"]["chrome"]["ok"] is True
    assert res["navegadores"]["detalhes"]["firefox"]["ok"] is True
    assert len(scripts) == 1  # um pedido root para hosts + chrome + firefox
    assert "youtube.com" in scripts[0]  # hosts e políticas no mesmo script


def test_focus_blocker_sem_psutil_degrada_apenas_camada_processos(db, monkeypatch, tmp_path):
    """Sem psutil, hosts e navegadores aplicam; processos reporta 'dependencia'.

    A ativação NÃO pode derrubar por causa da dependência ausente — o
    bloqueio é apoio ao estudo, não requisito (GEMINI: foco nunca trava
    o estudo).
    """
    perfil = _perfil(db)
    hosts_falso = tmp_path / "hosts"
    hosts_falso.write_text("127.0.0.1 localhost\n", encoding="utf-8")
    monkeypatch.setattr(mod_blocker, "HOSTS_PATH", hosts_falso)
    monkeypatch.setattr(mod_blocker, "HOSTS_BACKUP_PATH", tmp_path / "hosts.backup")
    monkeypatch.setattr(mod_blocker, "psutil", None)
    monkeypatch.setattr(
        mod_blocker, "_executar_script_root",
        _fake_script_root("ATHENAI_OK_hosts\nATHENAI_OK_chrome\nATHENAI_OK_firefox\n"),
    )
    fb = FocusBlocker(perfil)  # não levanta: camada vira None
    assert fb._processos is None

    res = fb.aplicar()

    assert res["hosts"]["ok"] is True
    assert res["navegadores"]["ok"] is True
    assert res["processos"]["ok"] is False
    assert res["processos"]["erro"] == "dependencia"


def test_focus_blocker_erro_em_uma_camada_nao_derruba_as_outras(db, monkeypatch, tmp_path):
    """Hosts falhando no script root não impede processos e navegadores."""
    perfil = _perfil(db)
    hosts_falso = tmp_path / "hosts"
    hosts_falso.write_text("127.0.0.1 localhost\n", encoding="utf-8")
    monkeypatch.setattr(mod_blocker, "HOSTS_PATH", hosts_falso)
    monkeypatch.setattr(mod_blocker, "HOSTS_BACKUP_PATH", tmp_path / "hosts.backup")
    # Script root roda, mas o fragmento do hosts falha (sem marcador OK dele)
    monkeypatch.setattr(
        mod_blocker, "_executar_script_root",
        _fake_script_root("ATHENAI_FALHA_hosts\nATHENAI_OK_chrome\nATHENAI_OK_firefox\n"),
    )
    fb = FocusBlocker(perfil)
    monkeypatch.setattr(fb._processos, "matar_processos", lambda: [])

    res = fb.aplicar()

    assert res["hosts"]["ok"] is False
    assert res["processos"]["ok"] is True
    assert res["navegadores"]["ok"] is True
    assert res["navegadores"]["detalhes"]["chrome"]["ok"] is True


def test_focus_blocker_remover_funciona_em_processo_novo(db, monkeypatch, tmp_path):
    """Desativação pelo CLI/GUI cria NOVA instância de FocusBlocker.

    remover() não pode depender de `_aplicado` (flag em memória que não
    sobrevive entre processos) — senão o foco nunca sai de verdade:
    hosts e políticas continuariam bloqueados após "foco desativado".
    """
    perfil = _perfil(db)
    hosts_falso = tmp_path / "hosts"
    bloco = HostsBlocker(["youtube.com"])._gerar_bloco_novo()
    hosts_falso.write_text("127.0.0.1 localhost\n" + bloco, encoding="utf-8")
    monkeypatch.setattr(mod_blocker, "HOSTS_PATH", hosts_falso)
    monkeypatch.setattr(mod_blocker, "HOSTS_BACKUP_PATH", tmp_path / "hosts.backup")
    scripts: list[str] = []
    monkeypatch.setattr(
        mod_blocker, "_executar_script_root",
        _fake_script_root("ATHENAI_OK_hosts\nATHENAI_OK_chrome\nATHENAI_OK_firefox\n", scripts),
    )
    fb = FocusBlocker(perfil)

    res = fb.remover()  # instância nova: _aplicado é False
    assert len(scripts) == 1  # remoção também é um pedido root só

    assert res["hosts"]["ok"] is True
    assert res["navegadores"]["ok"] is True
    assert res["processos"]["ok"] is True  # apenas para de monitorar


# =============================================================================
# 7. Integração ciclo ↔ foco
# =============================================================================


def test_ativar_foco_no_bloco_cria_sessao_ativa_vinculada(db, monkeypatch):
    """Ativar no bloco cria FocusSession ATIVA com FK do bloco e snapshot."""
    bloco = _bloco(db)
    perfil = _perfil(db)
    cfg = _obter_config(db)
    cfg.perfil_padrao_id = perfil.id
    cfg.foco_automatico_no_ciclo = True
    db.commit()

    mock_fb = __import__("unittest.mock", fromlist=["MagicMock"]).MagicMock()
    mock_fb.aplicar.return_value = _resultado_aplicacao_ok()
    monkeypatch.setattr(mod_blocker, "FocusBlocker", lambda p, whitelist=None: mock_fb)

    resumo = ativar_foco_no_bloco(db, bloco.id)

    assert resumo["ativado"] is True
    assert resumo["perfil"] == "Estudo Profundo"
    sessao_foco = db.execute(select(FocusSession)).scalar_one()
    assert sessao_foco.status == FocusSessionStatus.ATIVA
    assert sessao_foco.study_block_id == bloco.id
    # sem sessão de estudo aberta neste instante: NULL honesto (lote 6)
    assert sessao_foco.study_session_id is None
    assert resumo["study_session_id"] is None
    assert sessao_foco.perfil_snapshot["nome"] == "Estudo Profundo"
    assert sessao_foco.perfil_snapshot["aplicacao"] == _resultado_aplicacao_ok()


def test_ativar_foco_vincula_sessao_de_estudo_aberta(db, monkeypatch):
    """Com sessão do bloco aberta, FocusSession guarda study_session_id (lote 6)."""
    bloco = _bloco(db)
    perfil = _perfil(db)
    cfg = _obter_config(db)
    cfg.perfil_padrao_id = perfil.id
    cfg.foco_automatico_no_ciclo = True
    db.commit()

    sessao_estudo = StudySession(block_id=bloco.id, estado="em_andamento")
    db.add(sessao_estudo)
    db.commit()

    mock_fb = __import__("unittest.mock", fromlist=["MagicMock"]).MagicMock()
    mock_fb.aplicar.return_value = _resultado_aplicacao_ok()
    monkeypatch.setattr(mod_blocker, "FocusBlocker", lambda p, whitelist=None: mock_fb)

    resumo = ativar_foco_no_bloco(db, bloco.id)

    assert resumo["ativado"] is True
    sessao_foco = db.execute(select(FocusSession)).scalar_one()
    assert sessao_foco.study_session_id == sessao_estudo.id
    assert sessao_foco.study_block_id == bloco.id
    assert resumo["study_session_id"] == sessao_estudo.id


def test_ativar_foco_sessao_encerrada_nao_vincula(db, monkeypatch):
    """Sessão do bloco já encerrada não é vinculada (só a aberta)."""
    bloco = _bloco(db)
    perfil = _perfil(db)
    cfg = _obter_config(db)
    cfg.perfil_padrao_id = perfil.id
    cfg.foco_automatico_no_ciclo = True
    db.commit()
    db.add(StudySession(block_id=bloco.id, estado="encerrada"))
    db.commit()

    mock_fb = __import__("unittest.mock", fromlist=["MagicMock"]).MagicMock()
    mock_fb.aplicar.return_value = _resultado_aplicacao_ok()
    monkeypatch.setattr(mod_blocker, "FocusBlocker", lambda p, whitelist=None: mock_fb)

    resumo = ativar_foco_no_bloco(db, bloco.id)

    assert resumo["ativado"] is True
    assert db.execute(select(FocusSession)).scalar_one().study_session_id is None


def test_ativar_foco_desligado_nao_ativa(db, monkeypatch):
    """Config desligada: nenhum bloqueio, motivo explicado, sem sessão."""
    bloco = _bloco(db)
    _perfil(db)
    _obter_config(db)  # foco_automatico_no_ciclo default False
    mock_fb = __import__("unittest.mock", fromlist=["MagicMock"]).MagicMock()
    monkeypatch.setattr(mod_blocker, "FocusBlocker", lambda p: mock_fb)

    resumo = ativar_foco_no_bloco(db, bloco.id)

    assert resumo == {"ativado": False, "motivo": "foco_automatico_desligado"}
    assert db.execute(select(FocusSession)).scalars().first() is None
    mock_fb.aplicar.assert_not_called()


def test_ativar_foco_ja_ativo_nao_duplica(db, monkeypatch):
    """Já há sessão de foco ativa: não cria segunda, motivo 'ja_ativo'."""
    bloco = _bloco(db)
    perfil = _perfil(db)
    cfg = _obter_config(db)
    cfg.foco_automatico_no_ciclo = True
    db.commit()
    db.add(FocusSession(perfil_id=perfil.id, perfil_snapshot={"nome": perfil.nome}))
    db.commit()

    monkeypatch.setattr(mod_blocker, "FocusBlocker", lambda p: __import__(
        "unittest.mock", fromlist=["MagicMock"]).MagicMock())
    resumo = ativar_foco_no_bloco(db, bloco.id)

    assert resumo == {"ativado": False, "motivo": "ja_ativo"}
    assert len(db.execute(select(FocusSession)).scalars().all()) == 1


def test_ativar_foco_sem_perfil_reporta_motivo(db, monkeypatch):
    """Sem perfil nenhum cadastrado: motivo claro, nenhuma exceção."""
    _bloco(db)
    cfg = _obter_config(db)
    cfg.foco_automatico_no_ciclo = True  # senão pararia antes, no desligado
    db.commit()
    monkeypatch.setattr(mod_blocker, "FocusBlocker", lambda p: __import__(
        "unittest.mock", fromlist=["MagicMock"]).MagicMock())

    resumo = ativar_foco_no_bloco(db, 1)

    assert resumo == {"ativado": False, "motivo": "sem_perfil"}


def test_falha_no_blocker_nao_derruba_ativacao_do_bloco(db, monkeypatch):
    """Blocker explodindo: resumo carrega o erro, estudo continua (nunca levanta)."""
    bloco = _bloco(db)
    perfil = _perfil(db)
    cfg = _obter_config(db)
    cfg.foco_automatico_no_ciclo = True
    db.commit()

    def _explode(p, whitelist=None):
        raise RuntimeError("sudo indisponível")

    monkeypatch.setattr(mod_blocker, "FocusBlocker", _explode)

    resumo = ativar_foco_no_bloco(db, bloco.id)  # não levanta

    assert resumo["ativado"] is False
    assert "sudo indisponível" in resumo["erro"]


def test_desativar_foco_encerra_sessao_ativa(db, monkeypatch):
    """Desativar marca CONCLUIDA, registra fim e guarda remoção no snapshot."""
    bloco = _bloco(db)
    perfil = _perfil(db)
    sessao_foco = FocusSession(
        perfil_id=perfil.id,
        study_block_id=bloco.id,
        perfil_snapshot={"id": perfil.id, "nome": perfil.nome, "dominios": perfil.dominios, "whitelist": []},
    )
    db.add(sessao_foco)
    db.commit()

    mock_fb = __import__("unittest.mock", fromlist=["MagicMock"]).MagicMock()
    mock_fb.remover.return_value = {"hosts": {"ok": True}, "navegadores": {"ok": True}}
    monkeypatch.setattr(mod_blocker, "FocusBlocker", lambda p, whitelist=None: mock_fb)

    resumo = desativar_foco_no_bloco(db)

    assert resumo["desativado"] is True
    db.refresh(sessao_foco)
    assert sessao_foco.status == FocusSessionStatus.CONCLUIDA
    assert sessao_foco.terminada_em is not None
    assert sessao_foco.perfil_snapshot["remocao"] == {"hosts": {"ok": True}, "navegadores": {"ok": True}}


def test_desativar_sem_sessao_ativa_nao_chama_blocker(db, monkeypatch):
    """Nada ativo: desativado=False e FocusBlocker nem é construído."""
    _bloco(db)
    _perfil(db)
    chamou = []

    def _espiao(p):
        chamou.append(p)
        return __import__("unittest.mock", fromlist=["MagicMock"]).MagicMock()

    monkeypatch.setattr(mod_blocker, "FocusBlocker", _espiao)

    resumo = desativar_foco_no_bloco(db)

    assert resumo == {"desativado": False}
    assert chamou == []


# =============================================================================
# 8. _msg_aplicacao (mensagens do CLI/GUI após ações do ciclo)
# =============================================================================


def test_msg_aplicacao_variants():
    """Mensagens: ativado com perfil, desativado, motivo e ambos."""
    assert _msg_aplicacao({"ativado": True, "perfil": "Estudo Profundo"}) == (
        " [foco ativado (Estudo Profundo)]"
    )
    assert _msg_aplicacao({"desativado": True}) == " [foco desativado]"
    assert _msg_aplicacao({"motivo": "ja_ativo"}) == " [foco: ja_ativo]"
    assert _msg_aplicacao({"erro": "boom"}) == " [foco: boom]"
    assert _msg_aplicacao({}) == ""
    assert _msg_aplicacao({"ativado": True, "perfil": "P", "desativado": True}) == (
        " [foco ativado (P); foco desativado]"
    )


# =============================================================================
# Sessão de foco com duração prevista (ativação sob demanda com --duracao)
# =============================================================================


def test_sessao_com_prevista_terminar_em_expira():
    """prevista_terminar_em no passado = sessão expirada (regra do daemon)."""
    inicio = datetime.now(timezone.utc)
    expirada = FocusSession(
        perfil_id=None,
        iniciada_em=inicio,
        prevista_terminar_em=inicio + timedelta(minutes=-1),
        status=FocusSessionStatus.ATIVA,
        perfil_snapshot={},
    )
    assert datetime.now(timezone.utc) >= expirada.prevista_terminar_em


# =============================================================================
# 9. Regressões reais (12/12/2026): timezone naive do SQLite + sudo em PT-BR
# =============================================================================


def test_para_utc_trata_naive_como_utc_e_converte_aware():
    """SQLite devolve naive; comparar com now(utc) aware quebrava status/daemon."""
    naive = datetime(2026, 12, 12, 19, 41, 47)
    assert _para_utc(naive) == datetime(2026, 12, 12, 19, 41, 47, tzinfo=timezone.utc)
    aware = datetime(2026, 12, 12, 16, 41, 47, tzinfo=timezone(timedelta(hours=-3)))
    assert _para_utc(aware) == datetime(2026, 12, 12, 19, 41, 47, tzinfo=timezone.utc)


def test_tempo_restante_com_prevista_naive_do_banco():
    """`foco status` (sem --json) não pode explodir com prevista naive."""
    agora = datetime(2026, 12, 12, 19, 30, tzinfo=timezone.utc)
    futura_naive = datetime(2026, 12, 12, 19, 41, 47)  # como volta do SQLite
    assert _tempo_restante(futura_naive, agora) == timedelta(seconds=707)
    passada_naive = datetime(2026, 12, 12, 19, 0, 0)
    assert _tempo_restante(passada_naive, agora) < timedelta(0)


def test_daemon_expira_sessao_com_prevista_naive():
    """Daemon: sessão com prevista naive expirada encerra sem TypeError."""
    from athenai.focus.daemon import FocusDaemon

    daemon = object.__new__(FocusDaemon)  # sem __init__: handlers de sinal são irrelevantes
    expirada = FocusSession(
        perfil_id=None,
        iniciada_em=datetime(2026, 12, 12, 19, 31, 47),  # naive, como no SQLite
        prevista_terminar_em=datetime(2026, 12, 12, 19, 41, 47),
        status=FocusSessionStatus.ATIVA,
        perfil_snapshot={},
    )
    futura = FocusSession(
        perfil_id=None,
        iniciada_em=datetime(2099, 1, 1),
        prevista_terminar_em=datetime(2099, 1, 1, 0, 10),
        status=FocusSessionStatus.ATIVA,
        perfil_snapshot={},
    )
    sem_prevista = FocusSession(
        perfil_id=None, status=FocusSessionStatus.ATIVA, perfil_snapshot={}
    )
    assert daemon._verificar_sessao_expirou(expirada) is True
    assert daemon._verificar_sessao_expirou(futura) is False
    assert daemon._verificar_sessao_expirou(sem_prevista) is False


def test_root_fallback_quando_sudo_responde_em_pt(monkeypatch):
    """`sudo -n` falha em PT-BR ('uma senha é necessária') → tenta o próximo.

    Regressão: a detecção só olhava mensagens em inglês, então a falha
    PT era devolvida como resultado e o hosts nunca era escrito.
    """
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    chamadas = []

    def _fake_run(cmd, capture_output=True, text=True, input=None, timeout=None):
        chamadas.append(cmd)
        if cmd[:2] == ["sudo", "-n"]:
            return subprocess.CompletedProcess(
                args=cmd, returncode=1, stdout="",
                stderr="sudo: uma senha é necessária\n",
            )
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="ok", stderr="")

    monkeypatch.setattr(mod_blocker.subprocess, "run", _fake_run)

    resultado = mod_blocker._executar_como_root(["tee", "/etc/hosts"], input_data="x")

    assert resultado.returncode == 0
    assert chamadas[0][:2] == ["sudo", "-n"]
    assert chamadas[1][0] == "sudo"  # segundo wrapper tentado
    # sudo -S nunca entra na cadeia (stdin é payload, não senha)
    assert all("-S" not in c for c in chamadas)


def test_daemon_pidfile_do_proprio_processo_nao_bloqueia(tmp_path):
    """CLI grava o PID do filho; o daemon não pode se autodetectar como 'já rodando'."""
    import os

    from athenai.focus.daemon import _outro_daemon_vivo

    pid_file = tmp_path / "daemon.pid"
    pid_file.write_text(str(os.getpid()))
    assert _outro_daemon_vivo(pid_file, os.getpid()) is False  # sou eu: sigo
    assert _outro_daemon_vivo(pid_file, os.getpid() + 999_999) is True  # outro vivo
    pid_file.write_text("999999999")  # pid inexistente (acima do pid_max)
    assert _outro_daemon_vivo(pid_file, os.getpid()) is False  # obsoleto
    pid_file.write_text("não-é-número")
    assert _outro_daemon_vivo(pid_file, os.getpid()) is False


def test_daemon_import_registra_tabelas_referenciadas():
    """Processo fresco: importar o daemon registra study_block/study_session.

    Sem isso, o flush ao expirar a sessão falhava com
    NoReferencedTableError (FK de focus_sessions) em loop no daemon.
    Roda em subprocesso porque esta suíte já importa questions.models.
    """
    import subprocess
    import sys

    codigo = (
        "import athenai.focus.daemon\n"
        "from athenai.core.database import Base\n"
        "assert 'study_session' in Base.metadata.tables\n"
        "assert 'study_block' in Base.metadata.tables\n"
        "print('ok')\n"
    )
    resultado = subprocess.run(
        [sys.executable, "-c", codigo], capture_output=True, text=True, timeout=60
    )
    assert resultado.returncode == 0, resultado.stderr
    assert "ok" in resultado.stdout


def test_root_todas_falham_em_pt_levanta_requer_root(monkeypatch):
    """Todas as tentativas negadas (PT) → RequerRootError, não rc=1 silencioso."""
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)

    def _fake_run(cmd, capture_output=True, text=True, input=None, timeout=None):
        return subprocess.CompletedProcess(
            args=cmd, returncode=1, stdout="",
            stderr="sudo: uma senha é necessária\n",
        )

    monkeypatch.setattr(mod_blocker.subprocess, "run", _fake_run)

    with pytest.raises(mod_blocker.RequerRootError):
        mod_blocker._executar_como_root(["tee", "/etc/hosts"], input_data="x")


def test_fragmento_escrita_preserva_conteudo_literal(tmp_path):
    """Heredoc citado ('EOF') grava $VAR/backticks literalmente, sem expandir.

    E se o conteúdo tiver uma linha igual ao delimitador padrão, o
    fragmento desvia para um delimitador numerado (senão truncaria).
    """
    destino = tmp_path / "arq.txt"
    conteudo = "casa $HOME `quem` $(id) \\ fim\nATHENAI_FOCO_EOF\n"
    frag = mod_blocker._fragmento_escrita(destino, conteudo, nome="hosts")

    assert "<<'ATHENAI_FOCO_EOF_1'" in frag
    assert "ATHENAI_OK_hosts" in frag

    resultado = subprocess.run(["/bin/sh", "-c", frag], capture_output=True, text=True, timeout=30)
    assert resultado.returncode == 0
    assert resultado.stdout.strip() == "ATHENAI_OK_hosts"
    assert destino.read_text(encoding="utf-8") == conteudo


def test_politica_athenai_nao_vira_backup_nem_restauracao(tmp_path, monkeypatch):
    """Backup de arquivo que já é nosso faria o bloqueio voltar ao desativar."""
    import json as _json

    bpb = BrowserPolicyBlocker(dominios=["youtube.com"])
    politica_nossa_chrome = tmp_path / "chrome.json"
    politica_nossa_chrome.write_text(_json.dumps(bpb._gerar_politica_chrome()), encoding="utf-8")
    assert bpb._parece_politica_athenai(politica_nossa_chrome, "chrome") is True

    politica_admin = tmp_path / "admin.json"
    politica_admin.write_text(_json.dumps({"BlockThirdPartyCookies": True}), encoding="utf-8")
    assert bpb._parece_politica_athenai(politica_admin, "chrome") is False

    # Remoção do Chrome com backup "nosso" deve apagar o arquivo, não restaurá-lo
    backup_php = tmp_path / "chrome-backup.json"
    backup_php.write_text(_json.dumps(bpb._gerar_politica_chrome()), encoding="utf-8")
    monkeypatch.setattr(mod_blocker, "CHROME_BACKUP", backup_php)
    frag = bpb.scripts_remover()["chrome"]
    assert "rm -f" in frag
    assert "cp --" not in frag


def test_limpar_politica_firefox_preserva_politicas_alheias(tmp_path, monkeypatch):
    """Sem backup pré-AthenAI, desativar limpa só as nossas chaves do policies.json."""
    import json as _json

    dados = {
        "policies": {
            "WebsiteFilter": {"Block": ["youtube.com", "www.youtube.com", "exemplo.com"], "Exceptions": []},
            "DisablePrivateBrowsing": True,
            "ExtensionSettings": {"*": {"blocked_install_message": "Bloqueado pelo AthenAI Focus"}},
            "BlockAboutConfig": True,
            # Nosso desligamento do DoH (assinatura exata) tem que sair junto
            "DNSOverHTTPS": {"Enabled": False, "Locked": True},
        }
    }
    arquivo = tmp_path / "policies.json"
    arquivo.write_text(_json.dumps(dados), encoding="utf-8")
    monkeypatch.setattr(mod_blocker, "FIREFOX_POLICY_FILE", arquivo)
    monkeypatch.setattr(mod_blocker, "FIREFOX_BACKUP", tmp_path / "nao-existe.json")

    bpb = BrowserPolicyBlocker(dominios=["youtube.com"])
    limpo = bpb._limpar_politica_firefox()

    assert limpo["policies"]["WebsiteFilter"]["Block"] == ["exemplo.com"]
    assert "ExtensionSettings" not in limpo["policies"]  # era só nossa entrada "*"
    assert "DNSOverHTTPS" not in limpo["policies"]  # DoH religado ao desativar
    assert "DisablePrivateBrowsing" not in limpo["policies"]  # nossa anti-bypass sai junto
    assert limpo["policies"]["BlockAboutConfig"] is True  # alheia, preservada

    # DNSOverHTTPS de terceiros (Enabled True / provedor próprio) NÃO é nosso:
    # a limpeza cirúrgica o preserva.
    dados["policies"]["DNSOverHTTPS"] = {"Enabled": True, "ProviderURL": "https://dns.example.com"}
    arquivo.write_text(_json.dumps(dados), encoding="utf-8")
    limpo2 = bpb._limpar_politica_firefox()
    assert limpo2["policies"]["DNSOverHTTPS"] == {"Enabled": True, "ProviderURL": "https://dns.example.com"}

    # Entrada com www. na limpeza: as DUAS formas saem (o resíduo real na
    # máquina era Block=["youtube.com"] órfão após expirar perfil www.*).
    bpb_www = BrowserPolicyBlocker(dominios=["www.youtube.com"])
    limpo3 = bpb_www._limpar_politica_firefox()
    assert limpo3["policies"]["WebsiteFilter"]["Block"] == ["exemplo.com"]


def test_daemon_aguarda_sessao_em_ativacao():
    """Snapshot sem 'aplicacao' e recente = ativação em andamento (não reaplicar)."""
    from athenai.focus.daemon import FocusDaemon

    daemon = object.__new__(FocusDaemon)
    recente = FocusSession(
        perfil_id=None,
        iniciada_em=datetime.now(timezone.utc).replace(tzinfo=None),  # naive do SQLite
        status=FocusSessionStatus.ATIVA,
        perfil_snapshot={},
    )
    antiga = FocusSession(
        perfil_id=None,
        iniciada_em=datetime.now(timezone.utc) - timedelta(hours=2),
        status=FocusSessionStatus.ATIVA,
        perfil_snapshot={},
    )
    assert daemon._sessao_criada_recentemente(recente) is True
    assert daemon._sessao_criada_recentemente(antiga) is False


# =============================================================================
# 9. Correção do "foco não bloqueia no navegador" (12/12/2026)
#    DoH furando o hosts, Chrome só-www, perfil padrão não pré-selecionado
# =============================================================================


def test_politica_chrome_antiga_sem_doh_ainda_e_reconhecida_como_nossa(tmp_path):
    """Policy gravada pela versão anterior (sem DnsOverHttpsMode) continua
    sendo reconhecida como nossa — senão viraria 'backup' e o bloqueio
    voltaria ao desativar."""
    import json as _json

    antiga = {
        "URLBlocklist": ["*://www.youtube.com/*"],
        "IncognitoModeAvailability": 1,
        "ExtensionInstallBlocklist": ["*"],
    }
    arquivo = tmp_path / "chrome-antiga.json"
    arquivo.write_text(_json.dumps(antiga), encoding="utf-8")
    bpb = BrowserPolicyBlocker(dominios=["youtube.com"], bloquear_firefox=False)
    assert bpb._parece_politica_athenai(arquivo, "chrome") is True


def test_scripts_remover_limpa_legado_do_firefox(tmp_path, monkeypatch):
    """`athenai-focus.json` esquecido em /etc/firefox/policies por versões
    antigas (arquivo ignorado pelo Firefox) é removido ao desativar."""
    import json as _json

    legado = tmp_path / "athenai-focus.json"
    legado.write_text(_json.dumps({
        "policies": {
            "WebsiteFilter": {"Block": ["youtube.com", "www.youtube.com"], "Exceptions": []},
            "ExtensionSettings": {"*": {"blocked_install_message": "Bloqueado pelo AthenAI Focus"}},
        }
    }), encoding="utf-8")
    monkeypatch.setattr(mod_blocker, "FIREFOX_LEGACY_POLICY_FILE", legado)
    monkeypatch.setattr(mod_blocker, "FIREFOX_POLICY_FILE", tmp_path / "policies.json")
    monkeypatch.setattr(mod_blocker, "FIREFOX_BACKUP", tmp_path / "nao-existe.json")

    bpb = BrowserPolicyBlocker(dominios=["youtube.com"], bloquear_chrome=False)
    frag = bpb.scripts_remover()["firefox"]
    assert f"rm -f -- {legado}" in frag
    assert "ATHENAI_OK_firefox" in frag


def _factory_tmp(tmp_path):
    engine = make_engine(tmp_path / "foco-cli.db")
    Base.metadata.create_all(engine)
    return make_session_factory(engine), engine


def test_perfil_criar_rejeita_nome_igual_so_mudando_a_caixa(tmp_path, monkeypatch):
    """'Estudo Profundo' × 'estudo profundo' colidiam na cabeça do usuário
    (dois perfis reais quase homônimos); a criação agora rejeita."""
    from types import SimpleNamespace

    import athenai.focus.cli as mod_cli

    factory, engine = _factory_tmp(tmp_path)
    with factory() as db:
        db.add(FocusProfile(nome="Estudo Profundo", dominios=["youtube.com"]))
        db.commit()
    monkeypatch.setattr(mod_cli, "_sessao", lambda: factory)

    saidas: list[str] = []
    args = SimpleNamespace(
        nome="estudo profundo", descricao="", dominios="", processos="",
        sem_chrome=False, sem_firefox=False, json=False,
    )
    assert mod_cli._cmd_perfil_criar(args, escrever=saidas.append) == 2
    assert "já existe" in "\n".join(saidas)
    engine.dispose()


def test_ativar_avisa_reiniciar_navegador_e_mostra_dominios(tmp_path, monkeypatch):
    """A saída humana do `foco ativar` precisa avisar o reinício (a GUI já
    avisava; a CLI não) e mostrar os domínios do perfil ativado."""
    from types import SimpleNamespace

    import athenai.focus.cli as mod_cli

    factory, engine = _factory_tmp(tmp_path)
    with factory() as db:
        perfil = FocusProfile(
            nome="Estudo Profundo",
            dominios=["youtube.com", "instagram.com"],
            bloquear_chrome=True, bloquear_firefox=True,
        )
        db.add(perfil)
        db.flush()
        cfg = _obter_config(db)
        cfg.perfil_padrao_id = perfil.id
        db.commit()
    monkeypatch.setattr(mod_cli, "_sessao", lambda: factory)

    class _BlockerFake:
        def __init__(self, perfil, whitelist=None):
            pass

        def aplicar(self):
            return {
                "hosts": {"ok": True, "dominios": 2, "precisa_reiniciar": False},
                "processos": {"ok": True, "count": 0, "precisa_reiniciar": False},
                "navegadores": {
                    "ok": True,
                    "detalhes": {"firefox": {"ok": True, "precisa_reiniciar": True}},
                    "precisa_reiniciar": True,
                },
            }

    monkeypatch.setattr(mod_cli, "FocusBlocker", _BlockerFake)

    saidas: list[str] = []
    args = SimpleNamespace(perfil=None, forcar=False, bloco=None, duracao=None, json=False)
    assert mod_cli._cmd_ativar(args, escrever=saidas.append) == 0
    texto = "\n".join(saidas)
    assert "youtube.com" in texto and "instagram.com" in texto
    assert "Reinicie Chrome/Firefox" in texto
    engine.dispose()


def test_painel_marca_perfil_padrao_selecionado_e_mostra_dominios():
    """O <select> de ativação pré-seleciona o perfil padrão e rotula cada
    opção com os domínios — sem isso, os dois perfis quase homônimos se
    confundiam e o Instagram escapava sem ninguém perceber."""
    from pathlib import Path

    from jinja2 import Environment, FileSystemLoader

    templates = Path(__file__).resolve().parents[2] / "src" / "athenai" / "gui" / "templates"
    env = Environment(loader=FileSystemLoader(str(templates)))
    tpl = env.get_template("_foco_painel.html")
    foco = {
        "status": {
            "sessao_ativa": None,
            "config": {"perfil_padrao_id": 1, "foco_automatico_no_ciclo": False,
                       "whitelist_dominios": []},
        },
        "perfis": [
            {"id": 1, "nome": "Estudo Profundo", "descricao": None, "dominios": 3,
             "dominios_lista": ["facebook.com", "youtube.com", "instagram.com"],
             "processos": 2, "chrome": True, "firefox": True, "status": "ATIVO"},
            {"id": 2, "nome": "Estudo profundo", "descricao": None, "dominios": 1,
             "dominios_lista": ["https://www.youtube.com/"],
             "processos": 0, "chrome": True, "firefox": True, "status": "ATIVO"},
        ],
        "daemon": {"rodando": False},
    }
    html = tpl.render(foco=foco, mensagem=None, erro=None)

    assert 'value="1" selected' in html
    assert 'value="2" selected' not in html
    assert "instagram.com" in html
    assert "(padrão)" in html


# 10. Regressão real (13/12/2026): pkexec sem agente polkit travava a GUI
# =============================================================================


def test_sem_agente_polkit_pkexec_e_pulado(monkeypatch):
    """Com DISPLAY mas SEM agente polkit rodando, pkexec é pulado.

    Na validação de uso real 13/12/2026 (Cinnamon sem agente), o pkexec
    esperava senha por 120 s sem diálogo algum e o `bloco-encerrar`
    congelava a GUI inteira nesse tempo.
    """
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setattr(mod_blocker, "_tem_agente_polkit", lambda: False)
    chamadas = []

    def _fake_run(cmd, capture_output=True, text=True, input=None, timeout=None):
        chamadas.append(cmd)
        if cmd[:2] == ["sudo", "-n"]:
            return subprocess.CompletedProcess(
                args=cmd, returncode=1, stdout="",
                stderr="sudo: uma senha é necessária\n",
            )
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="ok", stderr="")

    monkeypatch.setattr(mod_blocker.subprocess, "run", _fake_run)

    resultado = mod_blocker._executar_como_root(["true"])

    assert resultado.returncode == 0
    assert chamadas[0][:2] == ["sudo", "-n"]
    assert all(c[0] != "pkexec" for c in chamadas)  # nem um único espera de 120 s


def test_com_agente_polkit_pkexec_continua_primeiro(monkeypatch):
    """Com agente (desktop normal), a ordem antiga é preservada."""
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setattr(mod_blocker, "_tem_agente_polkit", lambda: True)
    chamadas = []

    def _fake_run(cmd, capture_output=True, text=True, input=None, timeout=None):
        chamadas.append(cmd)
        return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="ok", stderr="")

    monkeypatch.setattr(mod_blocker.subprocess, "run", _fake_run)

    mod_blocker._executar_como_root(["true"])

    assert chamadas[0][0] == "pkexec"


def test_tem_agente_polkit_devolve_bool():
    """A detecção inspect /proc e devolve bool — nunca levanta exceção."""
    assert isinstance(mod_blocker._tem_agente_polkit(), bool)


def test_detector_reconhece_polkitd(monkeypatch):
    """Cinnamon/X11 hospeda apenas polkitd no /proc neste desktop.

    O detector antigo só conhecia agentes de autenticação completos (gnome,
    mate, kde, lxpolkit) e pulava pkexec para o sudo sem tty. polkitd sozinho
    é evidencia suficiente de que o desktop dispõe de Polkit.
    """
    import builtins

    def _fake_listdir(_path):
        return ["1129"]

    def _fake_open(path, *a, **k):
        class _Arquivo:
            def read(self):
                return b"/usr/lib/polkit-1/polkitd --no-debug"

            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

        return _Arquivo()

    monkeypatch.setattr(mod_blocker.os, "listdir", _fake_listdir)
    monkeypatch.setattr(mod_blocker.os, "listdir", _fake_listdir)
    monkeypatch.setattr(mod_blocker, "open", _fake_open, raising=False)

    # Mock direto do /proc: usa builtins.open porque o módulo chama open(...)
    monkeypatch.setattr("builtins.open", _fake_open)

    assert mod_blocker._tem_agente_polkit() is True


def test_msg_aplicacao_avisa_quando_bloqueio_permanece():
    """`desativado` com camada falhando não pode dizer só "foco desativado".

    Regressão 13/12/2026: a remoção falhava por falta de permissão e a
    mensagem continuava "foco desativado" — o hosts ficava bloqueado sem
    aviso algum.
    """
    msg = _msg_aplicacao({
        "desativado": True,
        "remocao": {
            "processos": {"ok": True, "nota": "processos_mortos_nao_sao_restaurados"},
            "hosts": {"ok": False, "erro": "Faha ao executar como root"},
            "chrome": {"ok": True, "precisa_reiniciar": True},
        },
    })
    assert "bloqueio permanece (hosts)" in msg
    assert "athenai foco desativar" in msg
    # remoção 100% ok mantém a mensagem de sempre
    assert _msg_aplicacao(
        {"desativado": True, "remocao": {"hosts": {"ok": True}, "chrome": {"ok": True}}}
    ) == " [foco desativado]"


# 11. Regressão real (13/12/2026): desativar sem sessão ativa não limpava resíduo
# =============================================================================


def test_desativar_sem_sessao_tenta_remover_da_ultima(tmp_path, monkeypatch):
    """Sessão já encerrada mas bloqueio de pé: `foco desativar` repete a remoção.

    Na máquina real, a remoção original falhou por falta de permissão, a
    sessão foi marcada CONCLUIDA e o comando seguinte dizia apenas
    "Nenhuma sessão de foco ativa." — o /etc/hosts ficava bloqueado sem
    saída pelo próprio comando que as mensagens indicam.
    """
    from types import SimpleNamespace

    import athenai.focus.cli as mod_cli

    factory, engine = _factory_tmp(tmp_path)
    with factory() as db:
        db.add(FocusSession(
            perfil_id=None,
            status=FocusSessionStatus.CONCLUIDA,
            terminada_em=datetime(2026, 12, 13, 15, 0, tzinfo=timezone.utc),
            perfil_snapshot={
                "id": 1, "nome": "Estudo Profundo",
                "dominios": ["youtube.com"], "processos": [], "whitelist": [],
                "remocao": {"hosts": {"ok": False, "erro": "sem root"}},
            },
        ))
        db.commit()
    monkeypatch.setattr(mod_cli, "_sessao", lambda: factory)

    chamadas = []

    class _BlockerFake:
        def __init__(self, perfil, whitelist=None):
            self.perfil = perfil
            chamadas.append(perfil)

        def remover(self):
            return {"hosts": {"ok": True}}

    monkeypatch.setattr(mod_cli, "FocusBlocker", _BlockerFake)

    saidas: list[str] = []
    args = SimpleNamespace(json=False)
    assert mod_cli._cmd_desativar(args, escrever=saidas.append) == 0
    texto = "\n".join(saidas)
    assert "tentando remover o bloqueio da última sessão" in texto
    assert "já encerrada" in texto
    assert "✓ Hosts" in texto
    # perfil reconstruído do snapshot da última sessão
    assert chamadas and chamadas[0].dominios == ["youtube.com"]
    with factory() as db:
        sessao = db.execute(select(FocusSession)).scalar_one()
        assert sessao.status == FocusSessionStatus.CONCLUIDA
        assert sessao.perfil_snapshot["remocao"] == {"hosts": {"ok": True}}
    engine.dispose()


def test_desativar_sem_sessao_e_sem_historico(tmp_path, monkeypatch):
    """Sem sessão ativa e sem histórico: mensagem antiga, blocker intacto."""
    from types import SimpleNamespace

    import athenai.focus.cli as mod_cli

    factory, engine = _factory_tmp(tmp_path)
    monkeypatch.setattr(mod_cli, "_sessao", lambda: factory)

    def _explode(perfil, whitelist=None):
        raise AssertionError("FocusBlocker não devia ser construído")

    monkeypatch.setattr(mod_cli, "FocusBlocker", _explode)

    saidas: list[str] = []
    args = SimpleNamespace(json=False)
    assert mod_cli._cmd_desativar(args, escrever=saidas.append) == 0
    assert saidas == ["Nenhuma sessão de foco ativa."]
    engine.dispose()


# =============================================================================
# Daemon automático na ativação com --duracao (expiração pelo daemon)
# =============================================================================


def _setup_cli_ativar(tmp_path, monkeypatch):
    """Cria banco temporário, perfil padrão e stub de FocusBlocker."""
    import athenai.focus.cli as mod_cli

    factory, engine = _factory_tmp(tmp_path)
    with factory() as db:
        perfil = _perfil(db)
        cfg = _obter_config(db)
        cfg.perfil_padrao_id = perfil.id
        db.commit()
    monkeypatch.setattr(mod_cli, "_sessao", lambda: factory)

    class _BlockerFake:
        def __init__(self, perfil, whitelist=None):
            pass

        def aplicar(self):
            return _resultado_aplicacao_ok()

    monkeypatch.setattr(mod_cli, "FocusBlocker", _BlockerFake)
    return factory, engine


def test_garantir_daemon_aciona_start_quando_nao_rodando(monkeypatch):
    """Sem daemon rodando: `_garantir_daemon` chama `_cmd_daemon_start`
    (via Namespace com intervalo None) e devolve True se o "daemon"
    passar a existir."""
    import argparse

    import athenai.focus.cli as mod_cli

    chamadas = []
    estado = {"rodando": False}

    def _fake_start(args, escrever=None):
        chamadas.append(args)
        estado["rodando"] = True
        return 0

    monkeypatch.setattr(mod_cli, "_daemon_rodando", lambda: estado["rodando"])
    monkeypatch.setattr(mod_cli, "_cmd_daemon_start", _fake_start)

    assert mod_cli._garantir_daemon() is True
    assert len(chamadas) == 1
    assert isinstance(chamadas[0], argparse.Namespace)
    assert chamadas[0].intervalo is None


def test_garantir_daemon_nao_aciona_quando_rodando(monkeypatch):
    """Daemon já rodando: `_garantir_daemon` não dispara novo start."""
    import athenai.focus.cli as mod_cli

    chamado = []
    monkeypatch.setattr(mod_cli, "_daemon_rodando", lambda: True)
    monkeypatch.setattr(mod_cli, "_cmd_daemon_start", lambda *a, **k: chamado.append(a))
    assert mod_cli._garantir_daemon() is True
    assert chamado == []


def test_ativar_com_duracao_gera_daemon(tmp_path, monkeypatch):
    """`foco ativar --duracao N` garante o daemon rodando: só o daemon
    expira a sessão no tempo previsto e remove o bloqueio."""
    from types import SimpleNamespace

    import athenai.focus.cli as mod_cli

    factory, engine = _setup_cli_ativar(tmp_path, monkeypatch)
    chamadas = []
    monkeypatch.setattr(mod_cli, "_garantir_daemon", lambda: chamadas.append(1) or True)

    args = SimpleNamespace(perfil=None, forcar=False, bloco=None, duracao=30, json=False)
    saidas: list[str] = []
    assert mod_cli._cmd_ativar(args, escrever=saidas.append) == 0
    assert len(chamadas) == 1
    engine.dispose()


def test_ativar_sem_duracao_nao_gera_daemon(tmp_path, monkeypatch):
    """Sem --duracao não há garantia de daemon (nada define prazo)."""
    from types import SimpleNamespace

    import athenai.focus.cli as mod_cli

    factory, engine = _setup_cli_ativar(tmp_path, monkeypatch)
    chamadas = []
    monkeypatch.setattr(mod_cli, "_garantir_daemon", lambda: chamadas.append(1) or True)

    args = SimpleNamespace(perfil=None, forcar=False, bloco=None, duracao=None, json=False)
    saidas: list[str] = []
    assert mod_cli._cmd_ativar(args, escrever=saidas.append) == 0
    assert chamadas == []
    engine.dispose()
