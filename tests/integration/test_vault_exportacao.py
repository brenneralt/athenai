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
from athenai.questions.grafo import AMOSTRA_MINIMA_FRACO, LIMIAR_CONCEITO_FRACO
from athenai.questions.models import Attempt, ErrorAnalysis, Question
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


# ------------------------------------------------- Fase 2: notas de questões


def _criar_questao(sessao, *, disciplina="Português", assunto="Crase", **campos):
    dados = dict(
        banca="FGV",
        ano=2023,
        orgao="IBGE",
        cargo="Recenseador",
        disciplina=disciplina,
        assunto=assunto,
        enunciado="Assinale a alternativa correta.",
        gabarito="A",
        origem="importado",
    )
    dados.update(campos)
    questao = Question(**dados)
    sessao.add(questao)
    sessao.flush()
    return questao


def _tentar(sessao, questao, *, acerto, resposta="A", nivel="independente"):
    tentativa = Attempt(
        question_id=questao.id,
        resposta=resposta,
        acerto=acerto,
        nivel_assistencia=nivel,
        tipo_sessao="estudo",
    )
    sessao.add(tentativa)
    sessao.flush()
    return tentativa


def _analisar_erro(sessao, tentativa, questao, **campos):
    dados = dict(causa="desconhecimento", origem_causa="confirmada")
    dados.update(campos)
    erro = ErrorAnalysis(attempt_id=tentativa.id, question_id=questao.id, **dados)
    sessao.add(erro)
    sessao.flush()
    return erro


def _preparar_fase2(sessao):
    """Cenário: Crase com 33,3% (conceito fraco) + erros e Concordância.

    - 3 questões de Crase, 1 acerto → amostra 3, taxa 33,3% < 60%:
      deriva conceito fraco; a 1ª vira erro `confirmada` (origem declarado).
    - 1 questão de Concordância com tentativa assistida (não conta em
      desempenho) + erro `inferida` (origem inferido) — casa com o tópico
      do edital "Concordância verbal e nominal".
    """
    questoes = [_criar_questao(sessao) for _ in range(3)]
    tentativas = [
        _tentar(sessao, q, acerto=acerto)
        for q, acerto in zip(questoes, (False, False, True))
    ]
    _analisar_erro(
        sessao,
        tentativas[0],
        questoes[0],
        observacao="Confundiu com acento agudo antes de palavra feminina.",
    )

    concordancia = _criar_questao(sessao, assunto="Concordância")
    tentativa_conc = _tentar(
        sessao, concordancia, acerto=False, nivel="explicacao"
    )
    _analisar_erro(
        sessao,
        tentativa_conc,
        concordancia,
        causa="interpretacao",
        origem_causa="inferida",
        observacao=None,
    )
    sessao.commit()
    return questoes


def test_exporta_notas_de_assunto_questao_erro_e_conceito_fraco(db, tmp_path):
    sessao, _ = db
    questoes = _preparar_fase2(sessao)
    vault = tmp_path / "cofre"
    resumo = exportar_vault(sessao, vault, hoje=HOJE)

    esperados = {
        vault / "AthenAI" / "Assuntos" / "portugues" / "crase.md",
        vault / "AthenAI" / "Assuntos" / "portugues" / "concordancia.md",
        vault / "AthenAI" / "Assuntos" / "lingua-portuguesa"
        / "concordancia-verbal-e-nominal.md",
        vault / "AthenAI" / "Questoes" / "portugues" / "crase"
        / f"questao-{questoes[0].id}.md",
        vault / "AthenAI" / "Erros" / "desconhecimento" / "portugues-crase.md",
        vault / "AthenAI" / "Erros" / "interpretacao" / "portugues-concordancia.md",
        vault / "AthenAI" / "Conceitos-Fracos" / "portugues" / "crase.md",
    }
    for caminho in esperados:
        assert caminho.exists(), f"faltou {caminho}"

    tipos = {n.tipo for n in resumo.notas}
    assert {"assunto", "questao", "erro", "conceito_fraco"} <= tipos
    assert resumo.criadas == len(resumo.notas)

    # Assunto de Crase: métrica medida e links para questão/erro/fraco
    crase = (vault / "AthenAI" / "Assuntos" / "portugues" / "crase.md").read_text(
        encoding="utf-8"
    )
    assert "33.3%" in crase
    assert "Questões no banco: 3" in crase

    # Assunto casa com o tópico do edital (estado pedagógico visível)
    conc = (vault / "AthenAI" / "Assuntos" / "portugues" / "concordancia.md").read_text(
        encoding="utf-8"
    )
    assert "Concordância verbal e nominal" in conc
    assert "estado pedagógico" in conc


def test_frontmatter_e_marcadores_das_novas_notas(db, tmp_path):
    sessao, _ = db
    questoes = _preparar_fase2(sessao)
    vault = tmp_path / "cofre"
    exportar_vault(sessao, vault, hoje=HOJE)

    casos = {
        vault / "AthenAI" / "Assuntos" / "portugues" / "crase.md": (
            "assunto-portugues-crase",
            "assunto",
            "medido",
        ),
        vault / "AthenAI" / "Assuntos" / "portugues" / "concordancia.md": (
            "assunto-portugues-concordancia",
            "assunto",
            "oficial",
        ),
        vault / "AthenAI" / "Questoes" / "portugues" / "crase"
        / f"questao-{questoes[0].id}.md": (
            f"questao-{questoes[0].id}",
            "questao",
            "oficial",
        ),
        vault / "AthenAI" / "Erros" / "desconhecimento" / "portugues-crase.md": (
            "erro-desconhecimento-portugues-crase",
            "erro",
            "declarado",
        ),
        vault / "AthenAI" / "Erros" / "interpretacao"
        / "portugues-concordancia.md": (
            "erro-interpretacao-portugues-concordancia",
            "erro",
            "inferido",
        ),
        vault / "AthenAI" / "Conceitos-Fracos" / "portugues" / "crase.md": (
            "conceito-fraco-portugues-crase",
            "conceito_fraco",
            "inferido",
        ),
    }
    for caminho, (nota_id, tipo, origem) in casos.items():
        texto = caminho.read_text(encoding="utf-8")
        assert f"id: {nota_id}" in texto, caminho
        assert f"tipo: {tipo}" in texto, caminho
        assert f"origem: {origem}" in texto, caminho
        assert "atualizado_em: 2026-11-28" in texto, caminho
        assert MARCADOR_INICIO in texto, caminho
        assert MARCADOR_FIM in texto, caminho

    # Erro traz causa, origem (inferida/confirmada), observação e ocorrências
    erro = (vault / "AthenAI" / "Erros" / "desconhecimento" / "portugues-crase.md").read_text(
        encoding="utf-8"
    )
    assert "**desconhecimento**" in erro
    assert "confirmada (1)" in erro
    assert "Confundiu com acento agudo" in erro
    assert "Ocorrências: 1" in erro


def test_reexportacao_idempotente_novas_notas(db, tmp_path):
    sessao, _ = db
    _preparar_fase2(sessao)
    vault = tmp_path / "cofre"
    exportar_vault(sessao, vault, hoje=HOJE)

    arquivos = sorted(vault.rglob("*.md"))
    conteudos = {a: a.read_text(encoding="utf-8") for a in arquivos}
    assert any("Conceitos-Fracos" in str(a) for a in arquivos)
    assert any("Questoes" in str(a) for a in arquivos)
    assert any("Erros" in str(a) for a in arquivos)
    assert any("Assuntos" in str(a) for a in arquivos)

    resumo2 = exportar_vault(sessao, vault, hoje=HOJE)
    assert resumo2.criadas == 0
    assert resumo2.atualizadas == 0
    assert resumo2.inalteradas == len(arquivos)
    for a in arquivos:
        assert a.read_text(encoding="utf-8") == conteudos[a]


def test_anotacao_do_usuario_sobrevive_reexportacao_notas_novas(db, tmp_path):
    sessao, _ = db
    _preparar_fase2(sessao)
    vault = tmp_path / "cofre"
    exportar_vault(sessao, vault, hoje=HOJE)

    nota = vault / "AthenAI" / "Assuntos" / "portugues" / "crase.md"
    texto = nota.read_text(encoding="utf-8")
    texto += "\nMinha régua: crase antes de palavra feminina.\n"
    nota.write_text(texto, encoding="utf-8")

    exportar_vault(sessao, vault, hoje=HOJE)
    depois = nota.read_text(encoding="utf-8")
    assert "Minha régua: crase antes de palavra feminina." in depois
    assert MARCADOR_INICIO in depois and MARCADOR_FIM in depois


def test_escopo_restrito_exporta_somente_o_pedido(db, tmp_path):
    sessao, _ = db
    _preparar_fase2(sessao)
    vault = tmp_path / "cofre"
    resumo = exportar_vault(sessao, vault, hoje=HOJE, escopo={"questoes", "erros"})

    tipos = {n.tipo for n in resumo.notas}
    assert tipos == {"questao", "erro"}
    assert resumo.criadas == len(resumo.notas) > 0
    assert (vault / "AthenAI" / "Questoes").exists()
    assert (vault / "AthenAI" / "Erros").exists()
    assert not (vault / "AthenAI" / "Perfil.md").exists()
    assert not (vault / "AthenAI" / "Indice.md").exists()
    assert not (vault / "AthenAI" / "Assuntos").exists()
    assert not (vault / "AthenAI" / "Conceitos-Fracos").exists()
    assert not (vault / "AthenAI" / "Editais").exists()
    assert not (vault / "AthenAI" / "Disciplinas").exists()

    # Tipo canônico (singular) também vale
    vault2 = tmp_path / "cofre_somente_assuntos"
    resumo2 = exportar_vault(sessao, vault2, hoje=HOJE, escopo={"assunto"})
    assert {n.tipo for n in resumo2.notas} == {"assunto"}

    # Escopo com tipo desconhecido falha alto, sem exportar nada
    with pytest.raises(ValueError):
        exportar_vault(sessao, tmp_path / "cofre_invalido", hoje=HOJE, escopo={"bananas"})


def test_links_internos_entre_notas_novas(db, tmp_path):
    sessao, _ = db
    questoes = _preparar_fase2(sessao)
    vault = tmp_path / "cofre"
    exportar_vault(sessao, vault, hoje=HOJE)
    q0 = questoes[0]

    assunto = (
        vault / "AthenAI" / "Assuntos" / "portugues" / "crase.md"
    ).read_text(encoding="utf-8")
    # assunto → questão, erro e conceito fraco
    assert (
        f"[[AthenAI/Questoes/portugues/crase/questao-{q0.id}|Questão {q0.id}]]"
        in assunto
    )
    assert "[[AthenAI/Erros/desconhecimento/portugues-crase|desconhecimento]]" in assunto
    assert "[[AthenAI/Conceitos-Fracos/portugues/crase|" in assunto

    # questão → assunto
    questao = (
        vault / "AthenAI" / "Questoes" / "portugues" / "crase" / f"questao-{q0.id}.md"
    ).read_text(encoding="utf-8")
    assert "[[AthenAI/Assuntos/portugues/crase|" in questao

    # erro → questão e assunto
    erro = (
        vault / "AthenAI" / "Erros" / "desconhecimento" / "portugues-crase.md"
    ).read_text(encoding="utf-8")
    assert f"[[AthenAI/Questoes/portugues/crase/questao-{q0.id}|" in erro
    assert "[[AthenAI/Assuntos/portugues/crase|" in erro

    # conceito fraco → assunto
    fraco = (
        vault / "AthenAI" / "Conceitos-Fracos" / "portugues" / "crase.md"
    ).read_text(encoding="utf-8")
    assert "[[AthenAI/Assuntos/portugues/crase|" in fraco


def test_conceito_fraco_somente_com_amostra_e_limiar(db, tmp_path):
    sessao, _ = db

    # Amostra pequena (2 < AMOSTRA_MINIMA_FRACO): não vira conceito fraco
    pequenas = [
        _criar_questao(sessao, disciplina="Matemática", assunto="Porcentagem")
        for _ in range(2)
    ]
    for q in pequenas:
        _tentar(sessao, q, acerto=False)

    # Taxa exatamente no limiar (60%): não vira conceito fraco
    no_limiar = _criar_questao(sessao, disciplina="Informática", assunto="Redes")
    for i in range(5):
        _tentar(sessao, no_limiar, acerto=(i < 3))

    # Abaixo do limiar com amostra mínima: vira conceito fraco
    _preparar_fase2(sessao)

    vault = tmp_path / "cofre"
    exportar_vault(sessao, vault, hoje=HOJE)
    fracos = vault / "AthenAI" / "Conceitos-Fracos"

    assert (fracos / "portugues" / "crase.md").exists()
    assert not (fracos / "matematica" / "porcentagem.md").exists()
    assert not (fracos / "informatica" / "redes.md").exists()

    texto = (fracos / "portugues" / "crase.md").read_text(encoding="utf-8")
    assert "33.3%" in texto
    assert f"mínimo {AMOSTRA_MINIMA_FRACO}" in texto
    assert f"abaixo de {LIMIAR_CONCEITO_FRACO:g}%" in texto
