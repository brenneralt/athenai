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

# Configuração de logging
DAEMON_LOG_FILE = Path("/var/log/athenai-focus-daemon.log")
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
        return FocusBlocker(perfil)

    def _verificar_sessao_expirou(self, sessao: FocusSession) -> bool:
        """Verifica se a sessão expirou (tempo previsto acabou)."""
        if not sessao.prevista_terminar_em:
            return False
        return datetime.now(timezone.utc) >= sessao.prevista_terminar_em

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
                if self._blocker:
                    self._blocker.remover()
                    self._blocker = None
                db.commit()
                return

            # 3. Se sessão mudou, recarrega blocker
            if sessao.id != self._sessao_id:
                logger.info(f"Nova sessão ativa: #{sessao.id} ({sessao.perfil_snapshot.get('nome')})")
                self._blocker = self._carregar_blocker_da_sessao(db, sessao)
                self._sessao_id = sessao.id
                if self._blocker:
                    # Aplica imediatamente
                    resultado = self._blocker.aplicar()
                    logger.info(f"Bloqueio aplicado: {resultado}")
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


def main():
    parser = argparse.ArgumentParser(description="AthenAI Focus Daemon")
    parser.add_argument("--intervalo", type=int, default=5, help="Intervalo de verificação (segundos)")
    args = parser.parse_args()

    # Verifica se já está rodando (arquivo PID)
    pid_file = Path("/var/run/athenai-focus-daemon.pid")
    if pid_file.exists():
        try:
            pid = int(pid_file.read_text().strip())
            os.kill(pid, 0)
            logger.error(f"Daemon já rodando (PID {pid})")
            sys.exit(1)
        except (ValueError, ProcessLookupError, PermissionError):
            pass  # PID inválido ou processo morto, continua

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