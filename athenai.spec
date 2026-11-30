# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for AthenAI standalone executable (Fase 4, GEMINI 13)."""

import os
import sys
from pathlib import Path

# In PyInstaller spec, __file__ is not defined; use spec_dir instead
spec_dir = Path(__file__).parent if '__file__' in globals() else Path.cwd()

# Ensure src is in path
sys.path.insert(0, str(spec_dir / "src"))

block_cipher = None

# Data files to include
datas = [
    # Migrations
    ("migrations", "migrations"),
    # Test fixtures (for CLI examples)
    ("tests/fixtures", "tests/fixtures"),
    # GUI templates e static (FastAPI + HTMX)
    ("src/athenai/gui/templates", "athenai/gui/templates"),
    ("src/athenai/gui/static", "athenai/gui/static"),
]

# Hidden imports that PyInstaller might miss
hiddenimports = [
    "athenai",
    "athenai.cli",
    "athenai.core",
    "athenai.core.config",
    "athenai.core.database",
    "athenai.core.models",
    "athenai.core.audit",
    "athenai.core.backup",
    "athenai.profile",
    "athenai.profile.models",
    "athenai.profile.fatos",
    "athenai.profile.metas",
    "athenai.profile.disponibilidade",
    "athenai.interview",
    "athenai.interview.models",
    "athenai.contests",
    "athenai.contests.models",
    "athenai.contests.planejamento",
    "athenai.contests.integracao_conhecimento",
    "athenai.questions",
    "athenai.questions.models",
    "athenai.questions.tentativas",
    "athenai.questions.diagnostico",
    "athenai.questions.desempenho",
    "athenai.questions.grafo",
    "athenai.questions.simulados",
    "athenai.questions.teaching",
    "athenai.questions.teaching.professor",
    "athenai.knowledge",
    "athenai.knowledge.models",
    "athenai.knowledge.ingestion",
    "athenai.knowledge.search",
    "athenai.knowledge.qa",
    "athenai.knowledge.cli",
    "athenai.llm",
    "athenai.llm.gateway",
    "athenai.llm.provedores",
    "athenai.llm.erros",
    "athenai.llm.registro",
    "athenai.gui",
    "athenai.gui.main",
    "fastapi",
    "uvicorn",
    "jinja2",
    "multipart",
    "starlette",
    "pydantic",
    "pydantic_core",
    "sqlalchemy",
    "sqlalchemy.dialects.sqlite",
    "alembic",
    "alembic.config",
    "alembic.script",
    "alembic.migration",
    "fitz",
    "bs4",
    "dateutil",
    "dateutil.parser",
    "dateutil.tz",
]

# Collect all .py files in src/athenai for analysis
def collect_sources():
    sources = []
    src_path = Path("src/athenai")
    for py_file in src_path.rglob("*.py"):
        rel = py_file.relative_to("src")
        sources.append((str(py_file), str(rel.parent)))
    return sources

sources = collect_sources()

a = Analysis(
    ["src/athenai/cli.py"],
    pathex=["src"],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="athenai",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)