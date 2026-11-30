#!/usr/bin/env python3
"""Build script for AthenAI standalone executable (Fase 4, GEMINI 13)."""

import subprocess
import sys
import shutil
from pathlib import Path


def run_cmd(cmd: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess:
    """Run command and return result."""
    print(f"  $ {' '.join(cmd)}")
    result = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if result.stdout:
        print(result.stdout)
    if result.stderr:
        print(result.stderr, file=sys.stderr)
    return result


def main() -> int:
    project_root = Path(__file__).parent.parent
    dist_dir = project_root / "dist"
    build_dir = project_root / "build"

    print("=== AthenAI Build Script (Fase 4, GEMINI 13) ===")
    print(f"Project root: {project_root}")

    # Clean previous builds
    print("\n1. Cleaning previous builds...")
    for d in [dist_dir, build_dir]:
        if d.exists():
            shutil.rmtree(d)
            print(f"  Removed {d}")

    # Verify pyproject.toml and spec exist
    spec_file = project_root / "athenai.spec"
    if not spec_file.exists():
        print(f"  ERROR: {spec_file} not found")
        return 1

    # Build with PyInstaller
    print("\n2. Building executable with PyInstaller...")
    result = run_cmd(
        ["uv", "run", "pyinstaller", "--clean", "athenai.spec"],
        cwd=project_root,
    )

    if result.returncode != 0:
        print(f"  ERROR: PyInstaller failed with code {result.returncode}")
        return result.returncode

    # Verify executable
    exe_path = dist_dir / "athenai"
    if not exe_path.exists():
        print(f"  ERROR: Executable not found at {exe_path}")
        return 1

    print(f"\n3. Verifying executable...")
    print(f"  Executable: {exe_path}")
    print(f"  Size: {exe_path.stat().st_size / 1024 / 1024:.1f} MB")

    # Test basic functionality
    print("\n4. Testing executable...")
    result = run_cmd([str(exe_path), "--help"])
    if result.returncode != 0:
        print(f"  WARNING: --help returned {result.returncode}")

    # Test subcommands
    test_commands = [
        ["questoes", "--help"],
        ["simulado", "--help"],
        ["conhecimento", "--help"],
        ["diagnostico", "--help"],
        ["gui", "--help"],
    ]

    for cmd in test_commands:
        result = run_cmd([str(exe_path)] + cmd)
        if result.returncode != 0:
            print(f"  WARNING: {' '.join(cmd)} returned {result.returncode}")

    print("\n=== Build Complete ===")
    print(f"Executable: {exe_path}")
    print(f"To test: {exe_path} --help")
    return 0


if __name__ == "__main__":
    sys.exit(main())