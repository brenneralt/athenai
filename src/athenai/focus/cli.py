"""CLI para o sistema de Foco (Focus/Blocking) do AthenAI.

Comandos:
- athenai foco perfil criar|listar|mostrar|remover
- athenai foco ativar|desativar|status
- athenai foco daemon start|stop|status
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session, attributes

from athenai.core.config import Settings
from athenai.core.database import make_engine, make_session_factory
from athenai.focus.blocker import FocusBlocker
from athenai.focus.models import (
    FocusConfig,
    FocusProfile,
    FocusProfileStatus,
    FocusSession,
    FocusSessionStatus,
)
from athenai.questions.models import StudyBlock, StudySession


# =============================================================================
# Utilitários CLI
# =============================================================================

CONFIRMA = {"sim", "s"}
REPROVA = {"não", "nao", "n"}


def _sessao() -> Any:
    """Fábrica de sessão DB."""
    settings = Settings.from_env()
    engine = make_engine(settings.db_path)
    return make_session_factory(engine)


def _escrever_json(dados: dict) -> None:
    """Escreve JSON no stdout (para --json)."""
    print(json.dumps(dados, ensure_ascii=False, default=str))


def _para_utc(dt: datetime) -> datetime:
    """Normaliza datetime para UTC aware.

    O SQLite devolve datetimes naive (sem tzinfo) mesmo em colunas
    ``DateTime(timezone=True)`` — comparar/subtrair com
    ``datetime.now(timezone.utc)`` (aware) levantava TypeError e
    quebrava `foco status` e o daemon. Naive é assumido UTC (foi
    assim gravado); aware é convertido.
    """
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _iso_local(dt: datetime) -> str:
    """ISO 8601 em hora local (para exibição na GUI/CLI)."""
    return _para_utc(dt).astimezone().isoformat()


def _tempo_restante(prevista: datetime, agora: datetime | None = None) -> timedelta:
    """Tempo até `prevista_terminar_em` (negativo se expirada)."""
    return _para_utc(prevista) - _para_utc(agora or datetime.now(timezone.utc))


def _ler_com_padrao(prompt: str, padrao: str = "") -> str:
    """Lê entrada com valor padrão visível."""
    if padrao:
        return input(f"{prompt} [{padrao}]: ").strip() or padrao
    return input(f"{prompt}: ").strip()


# =============================================================================
# Comandos: Perfil
# =============================================================================

def _cmd_perfil_criar(args, escrever: Callable[[str], None] = print) -> int:
    Sessao = _sessao()
    with Sessao() as db:
        nome = args.nome or _ler_com_padrao("Nome do perfil")
        if not nome:
            escrever("Erro: nome é obrigatório")
            return 2

        # Verifica duplicata ignorando caixa: "Estudo Profundo" e
        # "Estudo profundo" são o mesmo perfil para o usuário (a UNIQUE do
        # SQLite é case-sensitive e já deixou os dois coexistirem).
        existentes = db.scalars(select(FocusProfile.nome)).all()
        conflitante = next(
            (n for n in existentes if n.strip().casefold() == nome.strip().casefold()),
            None,
        )
        if conflitante is not None:
            escrever(f"Erro: perfil '{conflitante}' já existe (nome igual só muda a caixa)")
            return 2

        descricao = args.descricao or ""

        dominios = []
        if args.dominios:
            dominios = [d.strip() for d in args.dominios.split(",") if d.strip()]
        elif not args.json and sys.stdin.isatty():
            dominios_str = _ler_com_padrao("Domínios para bloquear (separados por vírgula)", "")
            if dominios_str:
                dominios = [d.strip() for d in dominios_str.split(",") if d.strip()]

        processos = []
        if args.processos:
            processos = [p.strip() for p in args.processos.split(",") if p.strip()]
        elif not args.json and sys.stdin.isatty():
            processos_str = _ler_com_padrao("Processos para matar (separados por vírgula)", "")
            if processos_str:
                processos = [p.strip() for p in processos_str.split(",") if p.strip()]

        perfil = FocusProfile(
            nome=nome,
            descricao=descricao or None,
            dominios=dominios,
            processos=processos,
            bloquear_chrome=not args.sem_chrome,
            bloquear_firefox=not args.sem_firefox,
        )
        db.add(perfil)
        db.commit()

        if args.json:
            _escrever_json({
                "id": perfil.id,
                "nome": perfil.nome,
                "sucesso": True,
                "mensagem": f"Perfil '{nome}' criado com ID {perfil.id}",
            })
            return 0

        escrever(f"Perfil '{nome}' criado com ID {perfil.id}")
        escrever(f"  Domínios: {len(dominios)}")
        escrever(f"  Processos: {len(processos)}")
        escrever(f"  Chrome: {'sim' if perfil.bloquear_chrome else 'não'}")
        escrever(f"  Firefox: {'sim' if perfil.bloquear_firefox else 'não'}")
    return 0


def _cmd_perfil_listar(args, escrever: Callable[[str], None] = print) -> int:
    Sessao = _sessao()
    with Sessao() as db:
        perfis = db.execute(select(FocusProfile).order_by(FocusProfile.nome)).scalars().all()

        if args.json:
            _escrever_json({
                "perfis": [
                    {
                        "id": p.id,
                        "nome": p.nome,
                        "descricao": p.descricao,
                        "dominios": len(p.dominios),
                        "dominios_lista": p.dominios,
                        "processos": len(p.processos),
                        "chrome": p.bloquear_chrome,
                        "firefox": p.bloquear_firefox,
                        "status": p.status.value,
                    }
                    for p in perfis
                ]
            })
            return 0

        if not perfis:
            escrever("Nenhum perfil cadastrado.")
            return 0

        escrever(f"{'ID':<4} {'Nome':<25} {'Domínios':<10} {'Processos':<10} {'Chrome':<6} {'Firefox':<7} Status")
        escrever("-" * 80)
        for p in perfis:
            escrever(
                f"{p.id:<4} {p.nome:<25} {len(p.dominios):<10} {len(p.processos):<10} "
                f"{'sim' if p.bloquear_chrome else 'não':<6} {'sim' if p.bloquear_firefox else 'não':<7} {p.status.value}"
            )
    return 0


def _cmd_perfil_mostrar(args, escrever: Callable[[str], None] = print) -> int:
    Sessao = _sessao()
    with Sessao() as db:
        perfil = db.get(FocusProfile, args.id)
        if not perfil:
            escrever(f"Perfil ID {args.id} não encontrado")
            return 2

        if args.json:
            _escrever_json({
                "id": perfil.id,
                "nome": perfil.nome,
                "descricao": perfil.descricao,
                "dominios": perfil.dominios,
                "processos": perfil.processos,
                "bloquear_chrome": perfil.bloquear_chrome,
                "bloquear_firefox": perfil.bloquear_firefox,
                "status": perfil.status.value,
                "criado_em": perfil.criado_em.isoformat() if perfil.criado_em else None,
            })
            return 0

        escrever(f"Perfil: {perfil.nome} (ID {perfil.id})")
        if perfil.descricao:
            escrever(f"Descrição: {perfil.descricao}")
        escrever(f"Status: {perfil.status.value}")
        escrever(f"Criado em: {perfil.criado_em}")
        escrever(f"\nDomínios ({len(perfil.dominios)}):")
        for d in perfil.dominios:
            escrever(f"  - {d}")
        escrever(f"\nProcessos ({len(perfil.processos)}):")
        for p in perfil.processos:
            escrever(f"  - {p}")
        escrever(f"\nNavegadores: Chrome={'sim' if perfil.bloquear_chrome else 'não'} Firefox={'sim' if perfil.bloquear_firefox else 'não'}")
    return 0


def _cmd_perfil_remover(args, escrever: Callable[[str], None] = print) -> int:
    Sessao = _sessao()
    with Sessao() as db:
        perfil = db.get(FocusProfile, args.id)
        if not perfil:
            escrever(f"Perfil ID {args.id} não encontrado")
            return 2

        if not args.forcar:
            resp = input(f"Remover perfil '{perfil.nome}'? (sim/não): ").strip().lower() if sys.stdin.isatty() else ""
            if resp not in CONFIRMA:
                escrever("Cancelado (use --forcar para confirmar).")
                return 0

        db.delete(perfil)
        db.commit()
        if args.json:
            _escrever_json({"sucesso": True, "id": args.id, "mensagem": f"Perfil '{perfil.nome}' removido."})
        else:
            escrever(f"Perfil '{perfil.nome}' removido.")
    return 0


# =============================================================================
# Comandos: Sessão de Foco (Ativar/Desativar/Status)
# =============================================================================

def _obter_config(db: Session) -> FocusConfig:
    """Obtém ou cria config global."""
    config = db.get(FocusConfig, 1)
    if not config:
        config = FocusConfig(id=1)
        db.add(config)
        db.commit()
    return config


def _obter_perfil_ativo(db: Session) -> Optional[FocusProfile]:
    """Busca perfil padrão da config ou o primeiro ativo."""
    config = _obter_config(db)
    if config.perfil_padrao_id:
        perfil = db.get(FocusProfile, config.perfil_padrao_id)
        if perfil and perfil.status == FocusProfileStatus.ATIVO:
            return perfil

    # Fallback: primeiro ativo
    return db.execute(
        select(FocusProfile).where(FocusProfile.status == FocusProfileStatus.ATIVO)
    ).scalars().first()


def _sessao_foco_aberta(db: Session) -> Optional[FocusSession]:
    """Busca sessão de foco ativa."""
    return db.execute(
        select(FocusSession).where(FocusSession.status == FocusSessionStatus.ATIVA)
    ).scalars().first()


def _ultima_sessao_foco(db: Session) -> Optional[FocusSession]:
    """Sessão mais recente com snapshot — base da repetição de remoção."""
    sessoes = db.execute(
        select(FocusSession).order_by(FocusSession.id.desc())
    ).scalars().all()
    return next((s for s in sessoes if s.perfil_snapshot), None)


def _cmd_ativar(args, escrever: Callable[[str], None] = print) -> int:
    Sessao = _sessao()
    with Sessao() as db:
        # Verifica se já tem sessão ativa
        existente = _sessao_foco_aberta(db)
        if existente:
            escrever(f"Já existe uma sessão de foco ativa (ID {existente.id}, perfil: {existente.perfil_snapshot.get('nome', '?')})")
            if not args.forcar:
                escrever("Use --forcar para sobrescrever ou 'athenai foco desativar' primeiro.")
                return 2
            # Desativa a anterior
            existente.status = FocusSessionStatus.INTERROMPIDA
            existente.terminada_em = datetime.now(timezone.utc)
            db.commit()

        # Busca perfil
        perfil = None
        if args.perfil:
            perfil = db.get(FocusProfile, args.perfil)
            if not perfil:
                escrever(f"Perfil ID {args.perfil} não encontrado")
                return 2
        else:
            perfil = _obter_perfil_ativo(db)
            if not perfil:
                escrever("Nenhum perfil disponível. Crie um com 'athenai foco perfil criar' ou passe --perfil.")
                return 2

        # Vinculação opcional com bloco/sessão de estudo
        study_block_id = None
        study_session_id = None
        if args.bloco:
            bloco = db.get(StudyBlock, args.bloco)
            if not bloco:
                escrever(f"Bloco de estudo ID {args.bloco} não encontrado")
                return 2
            study_block_id = bloco.id
            # Se o bloco tem sessão em andamento, vincula
            sessao_bloco = db.execute(
                select(StudySession).where(
                    StudySession.block_id == bloco.id,
                    StudySession.estado == "em_andamento"
                )
            ).scalars().first()
            if sessao_bloco:
                study_session_id = sessao_bloco.id

        # Duração
        prevista_terminar = None
        if args.duracao:
            prevista_terminar = datetime.now(timezone.utc) + timedelta(minutes=args.duracao)

        # Cria sessão de foco
        # Pega whitelist da config global
        config = _obter_config(db)
        whitelist = config.whitelist_dominios or []

        sessao = FocusSession(
            perfil_id=perfil.id,
            study_block_id=study_block_id,
            study_session_id=study_session_id,
            prevista_terminar_em=prevista_terminar,
            perfil_snapshot={
                "id": perfil.id,
                "nome": perfil.nome,
                "dominios": perfil.dominios,
                "processos": perfil.processos,
                "bloquear_chrome": perfil.bloquear_chrome,
                "bloquear_firefox": perfil.bloquear_firefox,
                "whitelist": whitelist,
            },
        )
        db.add(sessao)
        db.commit()

        # Aplica bloqueio com whitelist
        blocker = FocusBlocker(perfil, whitelist=whitelist)
        resultados = blocker.aplicar()

        # Atualiza sessão com resultado da aplicação
        sessao.perfil_snapshot["aplicacao"] = resultados
        attributes.flag_modified(sessao, "perfil_snapshot")
        db.commit()

        # Sessão com prazo previsto (--duracao): o daemon é quem expira
        # a sessão e remove o bloqueio no tempo previsto. Garante que
        # ele esteja rodando antes de retornar (best-effort).
        if prevista_terminar is not None:
            _garantir_daemon()

        if args.json:
            _escrever_json({
                "sessao_id": sessao.id,
                "perfil": perfil.nome,
                "resultados": resultados,
                "prevista_terminar_em": prevista_terminar.isoformat() if prevista_terminar else None,
            })
            return 0

        escrever(f"Foco ativado: '{perfil.nome}' (sessão #{sessao.id})")
        if perfil.dominios:
            escrever(f"  Domínios bloqueados: {', '.join(perfil.dominios)}")
        if prevista_terminar:
            escrever(f"Duração: {args.duracao} min (até {prevista_terminar.strftime('%H:%M')})")

        # Mostra resultados
        for camada, res in resultados.items():
            if res.get("ok"):
                if camada == "hosts":
                    escrever(f"  ✓ Hosts: {res['dominios']} domínios bloqueados")
                elif camada == "processos":
                    escrever(f"  ✓ Processos: {res['count']} processo(s) mortos")
                elif camada == "navegadores":
                    # Novo formato tem 'detalhes' com chrome/firefox
                    detalhes = res.get("detalhes", {})
                    navs = []
                    if detalhes.get("chrome", {}).get("ok"):
                        navs.append("Chrome")
                    if detalhes.get("firefox", {}).get("ok"):
                        navs.append("Firefox")
                    # Fallback para formato antigo
                    if not navs:
                        if res.get("chrome"):
                            navs.append("Chrome")
                        if res.get("firefox"):
                            navs.append("Firefox")
                    escrever(f"  ✓ Navegadores: {', '.join(navs) if navs else 'nenhum'}")
            else:
                escrever(f"  ✗ {camada.capitalize()}: {res.get('msg', res.get('erro', 'erro'))}")

        # Policies de navegador só valem na próxima abertura do navegador:
        # sem este aviso, o bloqueio "some" (hosts sozinho é furado pelo
        # DNS-sobre-HTTPS — corrigido desligando o DoH nas policies, mas a
        # policy também só carrega ao reiniciar).
        nav = resultados.get("navegadores") or {}
        if nav.get("precisa_reiniciar"):
            escrever("  ⚠ Reinicie Chrome/Firefox para aplicar as políticas de bloqueio")

        if study_block_id:
            escrever(f"  Vinculado ao bloco de estudo #{study_block_id}")
    return 0


def _cmd_desativar(args, escrever: Callable[[str], None] = print) -> int:
    Sessao = _sessao()
    with Sessao() as db:
        sessao = _sessao_foco_aberta(db)
        repeticao = False
        if not sessao:
            # Sem sessão ativa, a remoção pode ter falhado na tentativa
            # original (ex.: sem permissão) e o bloqueio continua de pé —
            # "nenhuma sessão ativa" e pronto deixava o resíduo sem saída
            # pelo comando que as mensagens indicam (validação 13/12/2026).
            # A remoção é idempotente: repetir a partir do snapshot da
            # última sessão é seguro.
            sessao = _ultima_sessao_foco(db)
            if sessao is None:
                escrever("Nenhuma sessão de foco ativa.")
                return 0
            repeticao = True
            escrever(
                "Nenhuma sessão de foco ativa — tentando remover o bloqueio "
                f"da última sessão (#{sessao.id})..."
            )

        # Recria blocker a partir do snapshot para remover corretamente
        perfil_snapshot = sessao.perfil_snapshot
        whitelist = perfil_snapshot.get("whitelist", [])
        perfil_temp = FocusProfile(
            id=perfil_snapshot.get("id"),
            nome=perfil_snapshot.get("nome", ""),
            dominios=perfil_snapshot.get("dominios", []),
            processos=perfil_snapshot.get("processos", []),
            bloquear_chrome=perfil_snapshot.get("bloquear_chrome", True),
            bloquear_firefox=perfil_snapshot.get("bloquear_firefox", True),
        )

        blocker = FocusBlocker(perfil_temp, whitelist=whitelist)
        resultados = blocker.remover()

        if not repeticao:
            sessao.status = FocusSessionStatus.CONCLUIDA
            sessao.terminada_em = datetime.now(timezone.utc)
        sessao.perfil_snapshot["remocao"] = resultados
        attributes.flag_modified(sessao, "perfil_snapshot")
        db.commit()

        if args.json:
            dados = {"sucesso": True, "sessao_id": sessao.id, "resultados": resultados}
            if repeticao:
                dados["repeticao"] = True
            _escrever_json(dados)
            return 0

        if repeticao:
            escrever(f"Bloqueio removido (sessão #{sessao.id}, já encerrada)")
        else:
            escrever(f"Foco desativado (sessão #{sessao.id})")
        for camada, res in resultados.items():
            if not isinstance(res, dict):
                escrever(f"  - {camada.capitalize()}: {res}")
                continue
            status = "✓" if res.get("ok") else "✗"
            escrever(f"  {status} {camada.capitalize()}")
    return 0


def _cmd_status(args, escrever: Callable[[str], None] = print) -> int:
    Sessao = _sessao()
    with Sessao() as db:
        sessao = _sessao_foco_aberta(db)
        config = _obter_config(db)

        if args.json:
            data = {
                "sessao_ativa": None,
                "config": {
                    "daemon_ativo": config.daemon_ativo,
                    "perfil_padrao_id": config.perfil_padrao_id,
                    "foco_automatico_no_ciclo": config.foco_automatico_no_ciclo,
                    "whitelist_dominios": config.whitelist_dominios or [],
                },
            }
            if sessao:
                aplicacao = sessao.perfil_snapshot.get("aplicacao") or {}
                data["sessao_ativa"] = {
                    "id": sessao.id,
                    "perfil": sessao.perfil_snapshot.get("nome"),
                    "iniciada_em": _iso_local(sessao.iniciada_em),
                    "prevista_terminar_em": _iso_local(sessao.prevista_terminar_em) if sessao.prevista_terminar_em else None,
                    "study_block_id": sessao.study_block_id,
                    "study_session_id": sessao.study_session_id,
                    "aplicacao": aplicacao,
                }
            _escrever_json(data)
            return 0

        escrever("=== Status do Foco ===")
        if sessao:
            perfil_nome = sessao.perfil_snapshot.get("nome", "?")
            escrever(f"Sessão ativa: #{sessao.id} — Perfil: {perfil_nome}")
            escrever(f"Iniciada em: {_para_utc(sessao.iniciada_em).astimezone().strftime('%H:%M:%S')}")
            if sessao.prevista_terminar_em:
                restante = _tempo_restante(sessao.prevista_terminar_em)
                if restante.total_seconds() > 0:
                    mins = int(restante.total_seconds() // 60)
                    secs = int(restante.total_seconds() % 60)
                    escrever(f"Tempo restante: {mins}m {secs}s")
                else:
                    escrever("Tempo restante: EXPIRADO")
            if sessao.study_block_id:
                escrever(f"Vinculado ao bloco: #{sessao.study_block_id}")
        else:
            escrever("Nenhuma sessão ativa")

        escrever(f"\nDaemon: {'ativo' if config.daemon_ativo else 'inativo'}")
        if config.perfil_padrao_id:
            perfil_padrao = db.get(FocusProfile, config.perfil_padrao_id)
            if perfil_padrao:
                escrever(f"Perfil padrão: {perfil_padrao.nome} (ID {perfil_padrao.id})")
    return 0


# =============================================================================
# Comando: Daemon (opcional)
# =============================================================================

# Usa diretório do usuário para não precisar de root
DAEMON_PID_FILE = Path.home() / ".local/state/athenai/focus/daemon.pid"
DAEMON_LOG_FILE = Path.home() / ".local/state/athenai/focus/daemon.log"


def _daemon_rodando() -> bool:
    if DAEMON_PID_FILE.exists():
        try:
            pid = int(DAEMON_PID_FILE.read_text().strip())
            # Verifica se processo existe
            import os
            os.kill(pid, 0)  # Signal 0 apenas verifica existência
            return True
        except (ValueError, ProcessLookupError, PermissionError):
            pass
    return False


def _garantir_daemon() -> bool:
    """Garante que o daemon de expiração esteja rodando.

    A sessão com `prevista_terminar_em` só é encerrada (status EXPIRADA
    e bloqueio removido) pelo daemon. Sem ele, o foco ficaria ativo
    para sempre. Best-effort: falha de spawn não derruba a ativação.
    """
    if _daemon_rodando():
        return True
    try:
        _cmd_daemon_start(argparse.Namespace(intervalo=None))
    except Exception:
        return False
    return _daemon_rodando()


def _cmd_daemon_start(args, escrever: Callable[[str], None] = print) -> int:
    if _daemon_rodando():
        escrever("Daemon já está rodando.")
        return 0

    Sessao = _sessao()
    with Sessao() as db:
        config = _obter_config(db)
        config.daemon_ativo = True
        db.commit()

    # Inicia processo em background
    import subprocess
    cmd = [sys.executable, "-m", "athenai.focus.daemon"]
    if args.intervalo:
        cmd += ["--intervalo", str(args.intervalo)]

    DAEMON_LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    # stdout/stderr para DEVNULL: o daemon já loga em arquivo próprio via
    # logging; apontar stdout para o mesmo arquivo duplicava cada linha.
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )

    DAEMON_PID_FILE.parent.mkdir(parents=True, exist_ok=True)
    DAEMON_PID_FILE.write_text(str(proc.pid))

    escrever(f"Daemon iniciado (PID {proc.pid}). Log: {DAEMON_LOG_FILE}")
    return 0


def _cmd_daemon_stop(args, escrever: Callable[[str], None] = print) -> int:
    if not _daemon_rodando():
        escrever("Daemon não está rodando.")
        return 0

    try:
        pid = int(DAEMON_PID_FILE.read_text().strip())
        import os
        os.kill(pid, 15)  # SIGTERM
        time.sleep(1)
        # Verifica se morreu
        try:
            os.kill(pid, 0)
            os.kill(pid, 9)  # SIGKILL se ainda vivo
        except ProcessLookupError:
            pass
        DAEMON_PID_FILE.unlink(missing_ok=True)

        Sessao = _sessao()
        with Sessao() as db:
            config = _obter_config(db)
            config.daemon_ativo = False
            db.commit()

        escrever("Daemon parado.")
    except Exception as e:
        escrever(f"Erro ao parar daemon: {e}")
        return 1
    return 0


def _cmd_daemon_status(args, escrever: Callable[[str], None] = print) -> int:
    rodando = _daemon_rodando()
    if args.json:
        _escrever_json({"rodando": rodando, "pid_file": str(DAEMON_PID_FILE)})
        return 0

    escrever(f"Daemon: {'rodando' if rodando else 'parado'}")
    if rodando:
        pid = DAEMON_PID_FILE.read_text().strip()
        escrever(f"PID: {pid}")
        escrever(f"Log: {DAEMON_LOG_FILE}")
    return 0


# =============================================================================
# Comando: Config (perfil padrão, whitelist)
# =============================================================================

def _cmd_config_mostrar(args, escrever: Callable[[str], None] = print) -> int:
    Sessao = _sessao()
    with Sessao() as db:
        config = _obter_config(db)
        if args.json:
            _escrever_json({
                "perfil_padrao_id": config.perfil_padrao_id,
                "daemon_ativo": config.daemon_ativo,
                "daemon_intervalo_segundos": config.daemon_intervalo_segundos,
                "whitelist_dominios": config.whitelist_dominios,
            })
            return 0

        escrever("=== Configuração do Foco ===")
        if config.perfil_padrao_id:
            perfil = db.get(FocusProfile, config.perfil_padrao_id)
            escrever(f"Perfil padrão: {perfil.nome if perfil else 'ID inválido'} (ID {config.perfil_padrao_id})")
        else:
            escrever("Perfil padrão: não definido")
        escrever(f"Daemon: {'ativo' if config.daemon_ativo else 'inativo'}")
        escrever(f"Intervalo do daemon: {config.daemon_intervalo_segundos}s")
        escrever(f"Whitelist domínios: {len(config.whitelist_dominios)}")
        for d in config.whitelist_dominios:
            escrever(f"  - {d}")
    return 0


def _cmd_config_definir_padrao(args, escrever: Callable[[str], None] = print) -> int:
    Sessao = _sessao()
    with Sessao() as db:
        if args.perfil_id:
            perfil = db.get(FocusProfile, args.perfil_id)
            if not perfil:
                escrever(f"Perfil ID {args.perfil_id} não encontrado")
                return 2
        else:
            perfil = None

        config = _obter_config(db)
        config.perfil_padrao_id = perfil.id if perfil else None
        db.commit()

        if args.json:
            _escrever_json({
                "perfil_padrao_id": config.perfil_padrao_id,
                "mensagem": f"Perfil padrão definido: {perfil.nome}" if perfil else "Perfil padrão removido",
            })
            return 0
        if perfil:
            escrever(f"Perfil padrão definido: {perfil.nome}")
        else:
            escrever("Perfil padrão removido")
    return 0


def _cmd_config_whitelist(args, escrever: Callable[[str], None] = print) -> int:
    Sessao = _sessao()
    with Sessao() as db:
        config = _obter_config(db)
        mensagem = ""

        if args.adicionar:
            for d in args.adicionar.split(","):
                d = d.strip().lower()
                if d and d not in config.whitelist_dominios:
                    config.whitelist_dominios.append(d)
            db.commit()
            mensagem = f"Adicionados à whitelist: {args.adicionar}"

        elif args.remover:
            for d in args.remover.split(","):
                d = d.strip().lower()
                if d in config.whitelist_dominios:
                    config.whitelist_dominios.remove(d)
            db.commit()
            mensagem = f"Removidos da whitelist: {args.remover}"

        elif args.limpar:
            config.whitelist_dominios = []
            db.commit()
            mensagem = "Whitelist limpa"

        else:
            escrever("Use --adicionar, --remover ou --limpar")
            return 2

        if args.json:
            _escrever_json({"whitelist": config.whitelist_dominios, "mensagem": mensagem})
            return 0
        escrever(mensagem)
    return 0
    return 0


# =============================================================================
# Parser Principal
# =============================================================================

def _adicionar_subcomandos_perfil(sub_perfil):
    c = sub_perfil.add_parser("criar", help="criar novo perfil de foco")
    c.add_argument("nome", nargs="?", help="nome do perfil")
    c.add_argument("--descricao", help="descrição")
    c.add_argument("--dominios", help="domínios separados por vírgula")
    c.add_argument("--processos", help="processos separados por vírgula")
    c.add_argument("--sem-chrome", action="store_true", help="não bloquear Chrome")
    c.add_argument("--sem-firefox", action="store_true", help="não bloquear Firefox")
    c.add_argument("--json", action="store_true", help="saída JSON")
    c.set_defaults(func=_cmd_perfil_criar)

    c = sub_perfil.add_parser("listar", help="listar perfis")
    c.add_argument("--json", action="store_true")
    c.set_defaults(func=_cmd_perfil_listar)

    c = sub_perfil.add_parser("mostrar", help="mostrar detalhes do perfil")
    c.add_argument("id", type=int, help="ID do perfil")
    c.add_argument("--json", action="store_true")
    c.set_defaults(func=_cmd_perfil_mostrar)

    c = sub_perfil.add_parser("remover", help="remover perfil")
    c.add_argument("id", type=int)
    c.add_argument("--forcar", action="store_true", help="não pedir confirmação")
    c.add_argument("--json", action="store_true")
    c.set_defaults(func=_cmd_perfil_remover)


def _adicionar_subcomandos_foco(sub_foco):
    c = sub_foco.add_parser("ativar", help="ativar modo foco")
    c.add_argument("--perfil", type=int, help="ID do perfil (padrão: perfil padrão)")
    c.add_argument("--duracao", type=int, help="duração em minutos")
    c.add_argument("--bloco", type=int, help="ID do bloco de estudo para vincular")
    c.add_argument("--forcar", action="store_true", help="sobrescrever sessão ativa")
    c.add_argument("--json", action="store_true")
    c.set_defaults(func=_cmd_ativar)

    c = sub_foco.add_parser("desativar", help="desativar modo foco")
    c.add_argument("--json", action="store_true")
    c.set_defaults(func=_cmd_desativar)

    c = sub_foco.add_parser("status", help="status do foco")
    c.add_argument("--json", action="store_true")
    c.set_defaults(func=_cmd_status)


def _adicionar_subcomandos_daemon(sub_daemon):
    c = sub_daemon.add_parser("start", help="iniciar daemon")
    c.add_argument("--intervalo", type=int, default=5, help="intervalo de verificação (segundos)")
    c.set_defaults(func=_cmd_daemon_start)

    c = sub_daemon.add_parser("stop", help="parar daemon")
    c.set_defaults(func=_cmd_daemon_stop)

    c = sub_daemon.add_parser("status", help="status do daemon")
    c.add_argument("--json", action="store_true")
    c.set_defaults(func=_cmd_daemon_status)


def _cmd_config_ciclo(args, escrever: Callable[[str], None] = print) -> int:
    """Liga/desliga o foco automático no ciclo (ativar ao iniciar bloco)."""
    Sessao = _sessao()
    with Sessao() as db:
        config = _obter_config(db)
        mensagem = ""
        if args.estado == "ligar":
            config.foco_automatico_no_ciclo = True
            mensagem = "Foco automático no ciclo LIGADO (ativa ao iniciar bloco, desativa ao encerrar)."
        elif args.estado == "desligar":
            config.foco_automatico_no_ciclo = False
            mensagem = "Foco automático no ciclo DESLIGADO."
        else:  # consultar
            mensagem = f"Foco automático no ciclo: {'ligado' if config.foco_automatico_no_ciclo else 'desligado'}"
        db.commit()
        if args.json:
            _escrever_json({"foco_automatico_no_ciclo": config.foco_automatico_no_ciclo, "mensagem": mensagem})
            return 0
        escrever(mensagem)
    return 0


def _adicionar_subcomandos_config(sub_config):
    c = sub_config.add_parser("mostrar", help="mostrar configuração")
    c.add_argument("--json", action="store_true")
    c.set_defaults(func=_cmd_config_mostrar)

    c = sub_config.add_parser("definir-padrao", help="definir perfil padrão")
    c.add_argument("perfil_id", nargs="?", type=int, help="ID do perfil (omitir para remover)")
    c.add_argument("--json", action="store_true", help="saída JSON")
    c.set_defaults(func=_cmd_config_definir_padrao)

    c = sub_config.add_parser("whitelist", help="gerenciar whitelist de domínios")
    c.add_argument("--adicionar", help="domínios para adicionar (separados por vírgula)")
    c.add_argument("--remover", help="domínios para remover (separados por vírgula)")
    c.add_argument("--limpar", action="store_true", help="limpar whitelist")
    c.add_argument("--json", action="store_true")
    c.set_defaults(func=_cmd_config_whitelist)

    c = sub_config.add_parser("ciclo", help="foco automático no ciclo de estudos (ligar|desligar|consultar)")
    c.add_argument("estado", nargs="?", default="consultar", choices=["ligar", "desligar", "consultar"])
    c.add_argument("--json", action="store_true")
    c.set_defaults(func=_cmd_config_ciclo)


def montar_parser_foco(subparsers: argparse._SubParsersAction) -> None:
    """Monta o subparser 'foco' no parser principal do AthenAI."""
    foco = subparsers.add_parser("foco", help="sistema de foco/bloqueio (estilo open-turkey)")
    sub_foco = foco.add_subparsers(dest="subcomando_foco", required=True, metavar="COMANDO")

    # Perfil
    perfil = sub_foco.add_parser("perfil", help="gerenciar perfis de bloqueio")
    sub_perfil = perfil.add_subparsers(dest="sub_perfil", required=True)
    _adicionar_subcomandos_perfil(sub_perfil)

    # Foco (ativar/desativar/status)
    _adicionar_subcomandos_foco(sub_foco)

    # Daemon
    daemon = sub_foco.add_parser("daemon", help="daemon de persistência (systemd-style)")
    sub_daemon = daemon.add_subparsers(dest="sub_daemon", required=True)
    _adicionar_subcomandos_daemon(sub_daemon)

    # Config
    config = sub_foco.add_parser("config", help="configuração global")
    sub_config = config.add_subparsers(dest="sub_config", required=True)
    _adicionar_subcomandos_config(sub_config)


def executar_foco(args, escrever: Callable[[str], None] = print) -> int:
    """Ponto de entrada para o comando 'foco'."""
    if not hasattr(args, "func"):
        escrever("Subcomando de foco não reconhecido.")
        return 1
    return args.func(args, escrever)