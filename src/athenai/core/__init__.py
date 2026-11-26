"""Core do AthenAI: configuração, banco, modelos base, auditoria e backups.

Regras permanentes: GEMINI.md seções 4 (princípios), 12 (segurança) e 16 (trabalho).
"""

from athenai.core.config import Settings
from athenai.core.database import Base, make_engine, make_session_factory

__all__ = ["Settings", "Base", "make_engine", "make_session_factory"]
