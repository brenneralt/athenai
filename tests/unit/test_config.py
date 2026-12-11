"""Testes do módulo de configuração (GEMINI 16.3: toda regra determinística testada)."""

import os
from pathlib import Path

from athenai.core.config import Settings, load_env_file, repo_root


def test_load_env_file_completa_sem_sobrescrever_ambiente(tmp_path, monkeypatch):
    arquivo = tmp_path / ".env"
    arquivo.write_text(
        "# comentário\n"
        "\n"
        "CHAVE_NOVA=valor_novo\n"
        "CHAVE_EXISTENTE=do_arquivo\n"
        'ASPAS="com aspas"\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("CHAVE_EXISTENTE", "do_ambiente")
    monkeypatch.delenv("ASPAS", raising=False)

    load_env_file(arquivo)

    assert os.environ["CHAVE_NOVA"] == "valor_novo"
    assert os.environ["CHAVE_EXISTENTE"] == "do_ambiente"  # ambiente vence
    assert os.environ["ASPAS"] == "com aspas"


def test_load_env_file_inexistente_nao_falha(tmp_path):
    load_env_file(tmp_path / "nao_existe.env")  # não deve levantar exceção


def test_settings_padrao_usa_storage_do_repo(tmp_path, monkeypatch):
    for chave in ("ATHENAI_HOME", "ATHENAI_DB_PATH", "ATHENAI_VAULT_PATH"):
        monkeypatch.delenv(chave, raising=False)

    s = Settings.from_env(root=tmp_path)

    assert s.db_path == tmp_path / "storage" / "athenai.db"
    assert s.vault_path is None


def test_settings_respeita_variavesis_do_ambiente(tmp_path, monkeypatch):
    monkeypatch.setenv("ATHENAI_HOME", str(tmp_path))
    monkeypatch.setenv("ATHENAI_DB_PATH", "outro/banco.db")
    monkeypatch.setenv("ATHENAI_VAULT_PATH", str(tmp_path / "vault"))

    s = Settings.from_env(root=tmp_path / "raiz_inexistente")

    assert s.db_path == tmp_path / "outro" / "banco.db"
    assert s.vault_path == tmp_path / "vault"


def test_repo_root_congelado_usa_diretorio_de_dados_do_usuario(tmp_path, monkeypatch):
    """Executável PyInstaller: o banco nunca pode cair em /tmp (some no reboot)."""
    import sys

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))

    raiz = repo_root()

    assert raiz == tmp_path / "athenai"
    assert raiz == Settings.from_env().db_path.parent.parent


def test_repo_root_congelado_sem_xdg_usa_home_padrao(tmp_path, monkeypatch):
    import sys

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))

    assert repo_root() == tmp_path / ".local" / "share" / "athenai"


# ===== salvar_env_var (09/12/2026 — GUI salvar chave no .env) =====


def test_salvar_env_var_cria_arquivo_com_permissao_restrita(tmp_path):
    from athenai.core.config import salvar_env_var

    arquivo = tmp_path / ".env"
    salvar_env_var(arquivo, "GEMINI_API_KEY", "AIzaFake")

    assert arquivo.read_text(encoding="utf-8") == "GEMINI_API_KEY=AIzaFake\n"
    assert (os.stat(arquivo).st_mode & 0o777) == 0o600  # só o dono lê


def test_salvar_env_var_atualiza_preservando_o_resto(tmp_path):
    from athenai.core.config import salvar_env_var

    arquivo = tmp_path / ".env"
    arquivo.write_text(
        "# comentário\n"
        "\n"
        "FREELLM_API_KEY=outra_chave\n"
        "GEMINI_API_KEY=antiga\n"
        "ATHENAI_DB_PATH=storage/athenai.db\n",
        encoding="utf-8",
    )

    salvar_env_var(arquivo, "GEMINI_API_KEY", "nova")

    texto = arquivo.read_text(encoding="utf-8")
    assert "GEMINI_API_KEY=nova" in texto
    assert "antiga" not in texto
    assert "FREELLM_API_KEY=outra_chave" in texto      # outra chave preservada
    assert "# comentário" in texto                     # comentário preservado
    assert "ATHENAI_DB_PATH=storage/athenai.db" in texto
    assert texto.count("GEMINI_API_KEY=") == 1         # nunca duplica


def test_salvar_env_var_sem_linha_existente_adiciona_no_fim(tmp_path):
    from athenai.core.config import salvar_env_var

    arquivo = tmp_path / ".env"
    arquivo.write_text("OUTRA=1\n", encoding="utf-8")

    salvar_env_var(arquivo, "GEMINI_API_KEY", "AIzaNova")

    texto = arquivo.read_text(encoding="utf-8")
    assert texto.splitlines()[0] == "OUTRA=1"
    assert texto.splitlines()[-1] == "GEMINI_API_KEY=AIzaNova"


def test_salvar_env_var_remove_duplicatas_antigas(tmp_path):
    from athenai.core.config import salvar_env_var

    arquivo = tmp_path / ".env"
    arquivo.write_text(
        "GEMINI_API_KEY=primeira\nOUTRA=1\nGEMINI_API_KEY=segunda\n",
        encoding="utf-8",
    )

    salvar_env_var(arquivo, "GEMINI_API_KEY", "unica")

    linhas = arquivo.read_text(encoding="utf-8").splitlines()
    assert linhas.count("GEMINI_API_KEY=unica") == 1
    assert not any(l.startswith("GEMINI_API_KEY=") and l != "GEMINI_API_KEY=unica" for l in linhas)
    assert "OUTRA=1" in linhas
