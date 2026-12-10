"""Testes de integração da exportação para o Obsidian (tarefa 9 — GEMINI 5.7/11).

Fluxo: edital materializado → exportar → reexportar (idempotência) →
anotação do usuário preservada → CLI.
"""

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import select

from athenai.cli import cmd_vault_exportar
from athenai.contests.models import (
    NoticeVersion,
    Opportunity,
    OpportunityUpdate,
    Position,
)
from athenai.contests.revisao import materializar_positions
from athenai.core.database import Base, make_engine, make_session_factory
from athenai.core.models import AuditLog
from athenai.knowledge.models import (
    Document,
    DocumentChunk,
    DocumentStatus,
    DocumentType,
)
from athenai.profile.models import ProfileFact
from athenai.questions.grafo import AMOSTRA_MINIMA_FRACO, LIMIAR_CONCEITO_FRACO
from athenai.questions.models import (
    Attempt,
    ErrorAnalysis,
    PreparationPlan,
    Question,
    SpacedRepetitionCard,
    StudyBlock,
    StudyDifficulty,
    StudySession,
)
from athenai.questions.simulados import Simulado, SimuladoItem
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


# ------------------------------------------------- Fase A2b: Materiais, Revisões, Simulados, Ciclos, Histórico


def _criar_documento(sessao, filename="livro.pdf", doc_type=DocumentType.PDF, status=DocumentStatus.READY, notice_version_id=None):
    """Cria um documento de teste com chunks."""
    from athenai.knowledge.models import Document, DocumentChunk
    import hashlib
    # Gera hash único baseado no filename
    file_hash = hashlib.sha256(filename.encode()).hexdigest()
    doc = Document(
        filename=filename,
        original_path=f"/fake/path/{filename}",
        file_hash=file_hash,
        file_size=1024,
        mime_type="application/pdf",
        doc_type=doc_type,
        status=status,
        total_pages=5,
        total_chunks=10,
        total_chars=1000,
        notice_version_id=notice_version_id,
    )
    sessao.add(doc)
    sessao.flush()
    # Adiciona chunks em 3 páginas com índices únicos
    char_offset = 0
    chunk_index = 0
    for pagina in [1, 2, 3]:
        for _ in range(3):
            text = f"Conteúdo do chunk {chunk_index} na página {pagina} do {filename}"
            chunk = DocumentChunk(
                document_id=doc.id,
                chunk_index=chunk_index,
                page_start=pagina,
                page_end=pagina,
                char_start=char_offset,
                char_end=char_offset + len(text),
                text=text,
                text_clean=text,
            )
            sessao.add(chunk)
            char_offset += len(text) + 1
            chunk_index += 1
    sessao.commit()
    return doc


_criar_cartao_revisao_counter = 0

def _criar_cartao_revisao(sessao, *, escopo_tipo="assunto", escopo_chave="assunto:Português:Crase", proxima_revisao=None):
    """Cria um cartão SM-2 de revisão."""
    global _criar_cartao_revisao_counter
    _criar_cartao_revisao_counter += 1
    from datetime import date, timedelta
    if proxima_revisao is None:
        proxima_revisao = date.today() + timedelta(days=7)
    card = SpacedRepetitionCard(
        escopo_tipo=escopo_tipo,
        escopo_chave=escopo_chave,
        escopo_id=_criar_cartao_revisao_counter,
        intervalo_dias=7,
        facilidade=2.5,
        repeticoes=2,
        proxima_revisao=proxima_revisao,
        ultima_qualidade=4,
    )
    sessao.add(card)
    sessao.commit()
    return card


def _criar_simulado(sessao, edital_chave="ibge-03-2026", cargo="Recenseador", nome="Simulado 1"):
    """Cria um simulado com itens vinculados a questões reais."""
    # Cria questões reais para vincular aos itens
    q1 = _criar_questao(sessao, disciplina="Português", assunto="Crase")
    q2 = _criar_questao(sessao, disciplina="Português", assunto="Concordância")
    q3 = _criar_questao(sessao, disciplina="Matemática", assunto="Porcentagem")
    sessao.flush()
    
    sim = Simulado(
        edital_chave=edital_chave,
        cargo=cargo,
        nome=nome,
        estado="concluido",
        tempo_limite_minutos=120,
        total_questoes=3,
        acertos=2,
        taxa_acerto=66.6,
        nota_ponderada=7.5,
        composicao={"Português": 2, "Matemática": 1},
        concluido_em=datetime(2026, 11, 20, tzinfo=timezone.utc),
    )
    sessao.add(sim)
    sessao.flush()
    # Itens vinculados às questões
    for ordem, (q, acerto) in enumerate([(q1, True), (q2, True), (q3, False)], 1):
        item = SimuladoItem(
            simulado_id=sim.id,
            question_id=q.id,
            ordem=ordem,
            disciplina=q.disciplina,
            assunto=q.assunto,
            resposta="A",
            acerto=acerto,
            peso=1.0,
            tempo_segundos=60,
            enunciado=q.enunciado,
            gabarito=q.gabarito,
        )
        sessao.add(item)
    sessao.commit()
    return sim


def _criar_ciclo(sessao, position_id=None):
    """Cria um ciclo (PreparationPlan) com blocos, sessões e dificuldades."""
    from datetime import date
    data_inicio = date(2026, 10, 1)
    data_prova = date(2027, 1, 31)
    dias_restantes = (data_prova - data_inicio).days
    plano = PreparationPlan(
        position_id=position_id,
        data_inicio=data_inicio,
        data_prova=data_prova,
        dias_restantes=dias_restantes,
        horas_liquidas_total=100.0,
        horas_estudo_novo=40.0,
        horas_revisao=30.0,
        horas_simulados=20.0,
        horas_folga=10.0,
        estado="em_andamento",
        bloco_atual_id=None,
    )
    sessao.add(plano)
    sessao.flush()
    # Blocos
    for ordem, (tipo, disciplina, topico, duracao, estado) in enumerate([
        ("estudo_novo", "Português", "Crase", 120, "concluido"),
        ("estudo_novo", "Matemática", "Porcentagem", 90, "em_andamento"),
        ("revisao", "Português", "Crase", 60, "planejado"),
    ], 1):
        bloco = StudyBlock(
            plano_id=plano.id,
            ordem=ordem,
            tipo=tipo,
            disciplina_nome=disciplina,
            topico_texto=topico,
            duracao_planejada_min=duracao,
            duracao_realizada_min=duracao if estado == "concluido" else 0,
            estado=estado,
        )
        sessao.add(bloco)
        sessao.flush()
        if estado == "concluido":
            sessao.add(StudySession(
                block_id=bloco.id,
                inicio=datetime(2026, 10, 15, 14, 0, tzinfo=timezone.utc),
                fim=datetime(2026, 10, 15, 16, 0, tzinfo=timezone.utc),
                estado="finalizada",
                resultado="ok",
                minutos=duracao,
            ))
    # Dificuldade
    # Cria um bloco para associar a dificuldade
    bloco_dificuldade = StudyBlock(
        plano_id=plano.id,
        ordem=4,
        tipo="estudo_novo",
        disciplina_nome="Matemática",
        topico_texto="Porcentagem",
        duracao_planejada_min=60,
        duracao_realizada_min=0,
        estado="planejado",
    )
    sessao.add(bloco_dificuldade)
    sessao.flush()
    sessao.add(StudyDifficulty(
        block_id=bloco_dificuldade.id,
        session_id=None,
        topico_id=None,
        disciplina_nome="Matemática",
        topico_texto="Porcentagem",
        motivo="Dificuldade com juros compostos",
    ))
    sessao.commit()
    return plano


def _criar_historico(sessao):
    """Cria logs de auditoria e updates de oportunidade agrupados por mês."""
    from athenai.core.models import AuditLog
    from athenai.contests.models import OpportunityUpdate, Opportunity
    from datetime import date
    # Busca ou cria uma oportunidade
    oportunidade = sessao.execute(select(Opportunity)).scalar()
    if oportunidade is None:
        oportunidade = Opportunity(
            orgao="IBGE",
            cargo="Recenseador",
            situacao="materializado",
            banca="FGV",
        )
        sessao.add(oportunidade)
        sessao.flush()
    # Logs em novembro/2026
    for i in range(3):
        sessao.add(AuditLog(
            data=datetime(2026, 11, 15 + i, 10, 0, tzinfo=timezone.utc),
            ator="usuario",
            acao=f"teste_acao_{i}",
            reversivel=True,
            entrada={"dado": f"valor_{i}"},
            resultado={"ok": True},
        ))
    # Update de oportunidade em novembro/2026
    sessao.add(OpportunityUpdate(
        oportunidade_id=oportunidade.id,
        data=datetime(2026, 11, 20, 14, 0, tzinfo=timezone.utc),
        situacao_anterior="em_analise",
        situacao_nova="materializado",
        descricao="Edital processado",
    ))
    # Logs em dezembro/2026
    for i in range(2):
        sessao.add(AuditLog(
            data=datetime(2026, 12, 5 + i, 10, 0, tzinfo=timezone.utc),
            ator="sistema",
            acao=f"processamento_{i}",
            reversivel=False,
            entrada=None,
            resultado=None,
        ))
    sessao.commit()


def test_exporta_materiais(db, tmp_path):
    sessao, _ = db
    # Cria documento associado ao edital
    nv = sessao.execute(select(NoticeVersion)).scalar()
    _criar_documento(sessao, "edital.pdf", notice_version_id=nv.id)
    _criar_documento(sessao, "livro_portugues.pdf")
    vault = tmp_path / "cofre"
    exportar_vault(sessao, vault, hoje=HOJE, escopo=["materiais"])

    # Verifica estrutura
    mats = list((vault / "AthenAI" / "Materiais").glob("**/*.md"))
    assert len(mats) >= 2  # 2 documentos, cada um com páginas
    # Nota do edital tem link para edital (o slug de "edital.pdf" é "edital-pdf")
    texto_edital = None
    for m in mats:
        if "edital-pdf" in str(m):
            texto_edital = m.read_text(encoding="utf-8")
            break
    assert texto_edital is not None, "Arquivo do edital não encontrado"
    assert "Edital:" in texto_edital
    assert "sem ligação identificada" in texto_edital  # sem assunto associado
    assert "Trecho — página" in texto_edital
    assert MARCADOR_INICIO in texto_edital and MARCADOR_FIM in texto_edital


def test_exporta_revisoes(db, tmp_path):
    sessao, _ = db
    _criar_cartao_revisao(sessao, escopo_chave="assunto:Português:Crase", proxima_revisao=HOJE - timedelta(days=1))
    _criar_cartao_revisao(sessao, escopo_chave="assunto:Matemática:Porcentagem", proxima_revisao=HOJE + timedelta(days=1))
    vault = tmp_path / "cofre"
    exportar_vault(sessao, vault, hoje=HOJE, escopo=["revisoes"])

    revisoes = list((vault / "AthenAI" / "Revisoes").glob("*.md"))
    assert len(revisoes) == 2
    # A primeira deve ser a vencida (proxima_revisao < hoje)
    texto_vencida = None
    for r in revisoes:
        t = r.read_text(encoding="utf-8")
        if "VENCIDA" in t:
            texto_vencida = t
            break
    assert texto_vencida is not None, "Nenhuma revisão marcada como VENCIDA"
    assert "Próxima revisão:" in texto_vencida
    assert "Facilidade (EF):" in texto_vencida
    assert MARCADOR_INICIO in texto_vencida and MARCADOR_FIM in texto_vencida


def test_exporta_simulados(db, tmp_path):
    sessao, _ = db
    _criar_simulado(sessao)
    vault = tmp_path / "cofre"
    exportar_vault(sessao, vault, hoje=HOJE, escopo=["simulados"])

    simulados = list((vault / "AthenAI" / "Simulados").glob("**/*.md"))
    assert len(simulados) == 1
    texto = simulados[0].read_text(encoding="utf-8")
    assert "Simulado 1" in texto
    assert "ibge-03-2026" in texto
    assert "concluido" in texto
    assert "**2** acerto(s) de 3" in texto  # com markdown bold
    assert "Composição" in texto
    assert "Itens" in texto
    assert MARCADOR_INICIO in texto and MARCADOR_FIM in texto


def test_exporta_ciclos(db, tmp_path):
    sessao, _ = db
    pos = sessao.execute(select(Position)).scalar()
    _criar_ciclo(sessao, position_id=pos.id)
    vault = tmp_path / "cofre"
    exportar_vault(sessao, vault, hoje=HOJE, escopo=["ciclos"])

    ciclos = list((vault / "AthenAI" / "Ciclos").glob("*.md"))
    assert len(ciclos) == 1
    texto = ciclos[0].read_text(encoding="utf-8")
    assert "Sequência de blocos" in texto
    assert "Sessões" in texto
    assert "Dificuldades registradas" in texto
    assert "juros compostos" in texto
    assert MARCADOR_INICIO in texto and MARCADOR_FIM in texto


def test_exporta_historico(db, tmp_path):
    sessao, _ = db
    _criar_historico(sessao)
    vault = tmp_path / "cofre"
    exportar_vault(sessao, vault, hoje=HOJE, escopo=["historico"])

    historicos = list((vault / "AthenAI" / "Historico").glob("*.md"))
    assert len(historicos) == 2  # novembro e dezembro
    # Verifica novembro
    nov = (vault / "AthenAI" / "Historico" / "2026-11.md").read_text(encoding="utf-8")
    assert "Eventos de auditoria: 3" in nov
    assert "Mudanças de oportunidade" in nov
    assert "materializado" in nov
    # Verifica dezembro
    dez = (vault / "AthenAI" / "Historico" / "2026-12.md").read_text(encoding="utf-8")
    assert "Eventos de auditoria: 2" in dez
    assert MARCADOR_INICIO in nov and MARCADOR_FIM in nov
    assert MARCADOR_INICIO in dez and MARCADOR_FIM in dez


def test_indice_inclui_a2b(db, tmp_path):
    sessao, _ = db
    nv = sessao.execute(select(NoticeVersion)).scalar()
    _criar_documento(sessao, "doc.pdf", notice_version_id=nv.id)
    _criar_cartao_revisao(sessao)
    _criar_simulado(sessao)
    pos = sessao.execute(select(Position)).scalar()
    _criar_ciclo(sessao, position_id=pos.id)
    _criar_historico(sessao)
    vault = tmp_path / "cofre"
    exportar_vault(sessao, vault, hoje=HOJE, escopo=["indice"])

    indice = (vault / "AthenAI" / "Indice.md").read_text(encoding="utf-8")
    assert "## Materiais" in indice
    assert "## Revisões" in indice
    assert "## Simulados" in indice
    assert "## Ciclos" in indice
    assert "## Histórico" in indice
    assert "doc.pdf" in indice
    assert "Simulado 1" in indice
    assert "2026-11" in indice


def test_reexportacao_idempotente_a2b(db, tmp_path):
    sessao, _ = db
    nv = sessao.execute(select(NoticeVersion)).scalar()
    _criar_documento(sessao, "doc.pdf", notice_version_id=nv.id)
    _criar_cartao_revisao(sessao)
    _criar_simulado(sessao)
    pos = sessao.execute(select(Position)).scalar()
    _criar_ciclo(sessao, position_id=pos.id)
    _criar_historico(sessao)

    vault = tmp_path / "cofre"
    exportar_vault(sessao, vault, hoje=HOJE)

    arquivos = sorted(vault.rglob("*.md"))
    conteudos = {a: a.read_text(encoding="utf-8") for a in arquivos}
    assert any("Materiais" in str(a) for a in arquivos)
    assert any("Revisoes" in str(a) for a in arquivos)
    assert any("Simulados" in str(a) for a in arquivos)
    assert any("Ciclos" in str(a) for a in arquivos)
    assert any("Historico" in str(a) for a in arquivos)

    resumo2 = exportar_vault(sessao, vault, hoje=HOJE)
    assert resumo2.criadas == 0
    assert resumo2.atualizadas == 0
    assert resumo2.inalteradas == len(arquivos)
    for a in arquivos:
        assert a.read_text(encoding="utf-8") == conteudos[a]


def test_anotacao_usuario_sobrevive_a2b(db, tmp_path):
    sessao, _ = db
    nv = sessao.execute(select(NoticeVersion)).scalar()
    _criar_documento(sessao, "doc.pdf", notice_version_id=nv.id)
    _criar_cartao_revisao(sessao)

    vault = tmp_path / "cofre"
    exportar_vault(sessao, vault, hoje=HOJE)

    # Adiciona anotação do usuário numa nota de material
    nota = list((vault / "AthenAI" / "Materiais").glob("**/*.md"))[0]
    texto = nota.read_text(encoding="utf-8")
    texto += "\nMinha anotação: importante para revisar.\n"
    nota.write_text(texto, encoding="utf-8")

    exportar_vault(sessao, vault, hoje=HOJE)
    depois = nota.read_text(encoding="utf-8")
    assert "Minha anotação: importante para revisar." in depois
    assert MARCADOR_INICIO in depois and MARCADOR_FIM in depois
