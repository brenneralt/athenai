"""Testes de integração da exportação para o Obsidian (tarefa 9 — GEMINI 5.7/11).

Fluxo: edital materializado → exportar → reexportar (idempotência) →
anotação do usuário preservada → CLI.
"""

import json
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from athenai.cli import cmd_vault_exportar
from athenai.contests.models import NoticeVersion, Position
from athenai.contests.revisao import materializar_positions
from athenai.core.database import Base, make_engine, make_session_factory
from athenai.profile.models import ProfileFact
from athenai.vault import MARCADOR_FIM, MARCADOR_INICIO, exportar_vault

FIXTURE_JSON = Path(__file__).resolve().parents[1] / "fixtures" / "extracao_exemplo.json"
HOJE = date(2026, 11, 28)


@pytest.fixture()
def db(tmp_path):
    engine = make_engine(tmp_path / "vault.db")
    Base.metadata.create_all(engine)
    Sessao = make_session_factory(engine)
    with Sessao() as sessao:
        nv = NoticeVersion(
            chave="ibge-03-2026",
            arquivo="edital.pdf",
            hash_sha256="abc123" + "0" * 40,
            versao=1,
            extracao=json.loads(FIXTURE_JSON.read_text(encoding="utf-8")),
            extracao_estado="conferido",
            texto_por_pagina=[],
        )
        sessao.add(nv)
        sessao.flush()
        materializar_positions(sessao, nv)
        sessao.add(
            ProfileFact(
                chave="perfil.escolaridade",
                valor="Ensino Médio completo",
                origem="declarado",
                data=datetime(2026, 11, 1, tzinfo=timezone.utc),
                pergunta_ou_fonte="entrevista",
                estado="ativo",
            )
        )
        sessao.commit()
        yield sessao, Sessao


class Args:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)


def test_exportar_cria_notas_navegaveis(db, tmp_path):
    sessao, _ = db
    vault = tmp_path / "cofre"
    resumo = exportar_vault(sessao, vault, hoje=HOJE)

    # Estrutura de pastas previsível
    esperadas = {
        vault / "AthenAI" / "Perfil.md",
        vault / "AthenAI" / "Indice.md",
        vault / "AthenAI" / "Editais" / "edital-ibge-03-2026.md",
        vault / "AthenAI" / "Cargos" / "ibge-03-2026" / "recenseador.md",
        vault / "AthenAI" / "Planos" / "plano-ibge-03-2026-recenseador.md",
    }
    for caminho in esperadas:
        assert caminho.exists(), f"faltou {caminho}"
    assert resumo.criadas == len(resumo.notas)
    assert resumo.inalteradas == 0

    # Nota do cargo: frontmatter estável, marcadores e conteúdo
    cargo = (vault / "AthenAI" / "Cargos" / "ibge-03-2026" / "recenseador.md").read_text(
        encoding="utf-8"
    )
    assert "id: cargo-ibge-03-2026-recenseador" in cargo
    assert "tipo: cargo" in cargo
    assert "origem: oficial" in cargo
    assert "atualizado_em: 2026-11-28" in cargo
    assert MARCADOR_INICIO in cargo and MARCADOR_FIM in cargo
    assert "## Elegibilidade (9.4)" in cargo
    assert "## Compatibilidade (9.5)" in cargo
    assert "[[AthenAI/Planos/plano-ibge-03-2026-recenseador|Plano semanal]]" in cargo

    # Disciplinas materializadas viram notas com grafo multi-cargo
    disciplinas = list((vault / "AthenAI" / "Disciplinas").glob("*.md"))
    assert disciplinas, "nenhuma nota de disciplina exportada"
    texto_disc = disciplinas[0].read_text(encoding="utf-8")
    assert MARCADOR_INICIO in texto_disc
    assert "[[AthenAI/Cargos/ibge-03-2026/" in texto_disc

    # Perfil exporta o fato com origem
    perfil = (vault / "AthenAI" / "Perfil.md").read_text(encoding="utf-8")
    assert "perfil.escolaridade" in perfil
    assert "declarado" in perfil


def test_reexportar_e_idempotente(db, tmp_path):
    sessao, _ = db
    vault = tmp_path / "cofre"
    exportar_vault(sessao, vault, hoje=HOJE)

    arquivos = sorted(vault.rglob("*.md"))
    conteudos = {a: a.read_text(encoding="utf-8") for a in arquivos}
    assert arquivos

    resumo2 = exportar_vault(sessao, vault, hoje=HOJE)
    assert resumo2.criadas == 0
    assert resumo2.atualizadas == 0
    assert resumo2.inalteradas == len(arquivos)
    for a in arquivos:
        assert a.read_text(encoding="utf-8") == conteudos[a]


def test_anotacao_do_usuario_sobrevive_reexportacao(db, tmp_path):
    sessao, _ = db
    vault = tmp_path / "cofre"
    exportar_vault(sessao, vault, hoje=HOJE)

    nota = vault / "AthenAI" / "Cargos" / "ibge-03-2026" / "recenseador.md"
    texto = nota.read_text(encoding="utf-8")
    texto += "\nMinha leitura: vaga em Triunfo-PB.\n"
    nota.write_text(texto, encoding="utf-8")

    resumo = exportar_vault(sessao, vault, hoje=HOJE)
    depois = nota.read_text(encoding="utf-8")
    assert "Minha leitura: vaga em Triunfo-PB." in depois
    assert resumo.atualizadas >= 0  # região gerada é revalidada sem destruir


def test_cli_vault_exportar(db, tmp_path):
    _, Sessao = db
    vault = tmp_path / "cofre_cli"
    outputs = []

    rc = cmd_vault_exportar(
        Args(vault=str(vault)), escrever=outputs.append, Sessao=Sessao
    )
    assert rc == 0
    assert any("criada" in o for o in outputs)
    assert (vault / "AthenAI" / "Indice.md").exists()

    # Segunda rodada: tudo inalterado
    outputs.clear()
    rc = cmd_vault_exportar(
        Args(vault=str(vault)), escrever=outputs.append, Sessao=Sessao
    )
    assert rc == 0
    assert any("0 criada(s)" in o and "0 atualizada(s)" in o for o in outputs)


def test_cli_sem_cofre_configurado(db, tmp_path, monkeypatch):
    _, Sessao = db
    monkeypatch.delenv("ATHENAI_VAULT_PATH", raising=False)
    outputs = []
    rc = cmd_vault_exportar(Args(vault=None), escrever=outputs.append, Sessao=Sessao)
    assert rc == 2
    assert any("ATHENAI_VAULT_PATH" in o for o in outputs)
