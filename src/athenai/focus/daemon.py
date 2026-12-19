"""Daemon de persistência do foco (estilo open-turkey).

Roda em background e verifica periodicamente se as camadas de bloqueio
ainda estão aplicadas. Reaplica se necessário.

Uso:
    python -m athenai.focus.daemon [--intervalo 5]
    # Ou via CLI: athenai foco daemon start
"""

from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

# focus_sessions referencia study_block/study_session: sem este import o
# flush ao expirar a sessão explodia (NoReferencedTableError) em loop.
import athenai.questions.models  # noqa: F401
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

# Configuração de logging - usa diretório do usuário para não precisar de root
DAEMON_LOG_FILE = Path.home() / ".local/state/athenai/focus/daemon.log"
DAEMON_LOG_FILE.parent.mkdir(parents=True, exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(DAEMON_LOG_FILE),
        logging.StreamHandler(sys.stdout),
    ],
)
logger = logging.getLogger("athenai-focus-daemon")


class FocusDaemon:
    """Daemon que monitora e mantém o bloqueio ativo."""

    def __init__(self, intervalo_segundos: int = 5):
        self.intervalo = intervalo_segundos
        self._rodando = False
        self._blocker: Optional[FocusBlocker] = None
        self._sessao_id: Optional[int] = None

        # Handlers de sinal
        signal.signal(signal.SIGTERM, self._sinal_encerrar)
        signal.signal(signal.SIGINT, self._sinal_encerrar)

    def _sinal_encerrar(self, signum, frame):
        logger.info(f"Sinal {signum} recebido, encerrando...")
        self._rodando = False

    def _obter_sessao_ativa(self, db: Session) -> Optional[FocusSession]:
        """Busca sessão de foco ativa no banco."""
        return db.execute(
            select(FocusSession).where(FocusSession.status == FocusSessionStatus.ATIVA)
        ).scalars().first()

    def _carregar_blocker_da_sessao(self, db: Session, sessao: FocusSession) -> Optional[FocusBlocker]:
        """Recria FocusBlocker a partir do snapshot da sessão."""
        snap = sessao.perfil_snapshot
        if not snap:
            return None

        perfil = FocusProfile(
            id=snap.get("id"),
            nome=snap.get("nome", "daemon-restaurado"),
            dominios=snap.get("dominios", []),
            processos=snap.get("processos", []),
            bloquear_chrome=snap.get("bloquear_chrome", True),
            bloquear_firefox=snap.get("bloquear_firefox", True),
            status=FocusProfileStatus.ATIVO,
        )
        whitelist = snap.get("whitelist", [])
        return FocusBlocker(perfil, whitelist=whitelist)

    def _verificar_sessao_expirou(self, sessao: FocusSession) -> bool:
        """Verifica se a sessão expirou (tempo previsto acabou)."""
        if not sessao.prevista_terminar_em:
            return False
        prevista = sessao.prevista_terminar_em
        # Garante que ambos são offset-aware para comparação
        if prevista.tzinfo is None:
            prevista = prevista.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc) >= prevista

    def _sessao_criada_recentemente(self, sessao: FocusSession, segundos: int = 30) -> bool:
        """Sessão criada há pouco (ativação ainda em andamento no CLI/GUI)."""
        criada = sessao.iniciada_em
        if criada is None:
            return False
        if criada.tzinfo is None:
            criada = criada.replace(tzinfo=timezone.utc)
        idade = (datetime.now(timezone.utc) - criada).total_seconds()
        return 0 <= idade <= segundos

    def _ciclo_verificacao(self) -> None:
        """Um ciclo de verificação e reaplicação."""
        settings = Settings.from_env()
        engine = make_engine(settings.db_path)
        Sessao = make_session_factory(engine)

        with Sessao() as db:
            # 1. Busca sessão ativa
            sessao = self._obter_sessao_ativa(db)
            if not sessao:
                # Nenhuma sessão ativa - se tínhamos blocker, limpa
                if self._blocker:
                    logger.info("Nenhuma sessão ativa, removendo bloqueios residuais")
                    self._blocker.remover()
                    self._blocker = None
                    self._sessao_id = None
                return

            # 2. Verifica se a sessão expirou
            if self._verificar_sessao_expirou(sessao):
                logger.info(f"Sessão #{sessao.id} expirou, desativando foco")
                sessao.status = FocusSessionStatus.EXPIRADA
                sessao.terminada_em = datetime.now(timezone.utc)
                # Daemon recém-iniciado ainda não carregou o blocker:
                # recarrega do snapshot, senão hosts/políticas ficavam
                # bloqueados para sempre após expirar no restart.
                blocker = self._blocker or self._carregar_blocker_da_sessao(db, sessao)
                if blocker:
                    resultado = blocker.remover()
                    logger.info(f"Bloqueio removido na expiração: {resultado}")
                self._blocker = None
                self._sessao_id = None
                db.commit()
                return

            # 3. Se sessão mudou, recarrega blocker
            if sessao.id != self._sessao_id:
                snap = sessao.perfil_snapshot or {}
                if "aplicacao" not in snap and self._sessao_criada_recentemente(sessao):
                    # CLI/GUI cria a sessão e só depois aplica o bloqueio:
                    # sem "aplicacao" no snapshot, a ativação está em
                    # andamento — verificar agora reaplicaria por cima
                    # (outro pedido root) em corrida com quem está ativando.
                    logger.info(
                        f"Sessão #{sessao.id} em ativação (sem aplicacao); aguardando"
                    )
                    return
                logger.info(f"Nova sessão ativa: #{sessao.id} ({snap.get('nome')})")
                self._blocker = self._carregar_blocker_da_sessao(db, sessao)
                self._sessao_id = sessao.id
                if self._blocker:
                    # Só verifica/reaplica o que faltar: reaplicar do zero
                    # reescreveria hosts/políticas já aplicados pelo CLI —
                    # outro pedido de senha root à toa.
                    resultado = self._blocker.verificar_e_reaplicar()
                    logger.info(f"Verificação da nova sessão: {resultado}")
                return

            # 4. Mesma sessão - verifica e reaplica se necessário
            if self._blocker:
                resultado = self._blocker.verificar_e_reaplicar()
                reaplicado = any(r.get("reaplicado") for r in resultado.values() if isinstance(r, dict))
                if reaplicado:
                    logger.warning(f"Reaplicação necessária: {resultado}")

    def rodar(self) -> None:
        """Loop principal do daemon."""
        logger.info(f"Daemon iniciado (intervalo: {self.intervalo}s)")
        self._rodando = True

        while self._rodando:
            try:
                self._ciclo_verificacao()
            except Exception as e:
                logger.exception(f"Erro no ciclo de verificação: {e}")

            # Sleep com verificação periódica de sinal
            for _ in range(self.intervalo):
                if not self._rodando:
                    break
                time.sleep(1)

        logger.info("Daemon encerrado")


def _outro_daemon_vivo(pid_file: Path, meu_pid: int) -> bool:
    """True se o pidfile aponta para OUTRO processo vivo.

    O CLI grava o PID do filho no pidfile logo após o Popen; sem
    ignorar o próprio PID, o daemon recém-nascido se autodetectava
    como "já rodando" e morria na largada (corrida CLI×daemon).
    """
    if not pid_file.exists():
        return False
    try:
        pid = int(pid_file.read_text().strip())
    except (ValueError, OSError):
        return False
    if pid == meu_pid:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False  # PID morto: arquivo obsoleto
    except PermissionError:
        return True  # Existe, só não é nosso
    return True


def main():
    parser = argparse.ArgumentParser(description="AthenAI Focus Daemon")
    parser.add_argument("--intervalo", type=int, default=5, help="Intervalo de verificação (segundos)")
    args = parser.parse_args()

    # Verifica se já está rodando (arquivo PID) - usa diretório do usuário
    pid_file = Path.home() / ".local/state/athenai/focus/daemon.pid"
    if _outro_daemon_vivo(pid_file, os.getpid()):
        logger.error(f"Daemon já rodando (PID {pid_file.read_text().strip()})")
        sys.exit(1)

    # Escreve PID
    pid_file.parent.mkdir(parents=True, exist_ok=True)
    pid_file.write_text(str(os.getpid()))

    try:
        daemon = FocusDaemon(intervalo_segundos=args.intervalo)
        daemon.rodar()
    finally:
        pid_file.unlink(missing_ok=True)


if __name__ == "__main__":
    main()