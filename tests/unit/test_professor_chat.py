"""Testes do serviço do Professor (`questions.teaching.chat`) — GEMINI 10.4, 12.

Sem rede: provedores falsos e busca falsa. Cobre os quatro estados honestos
(`ok`, `sem_documentos`, `sem_provedor`, `erro`), a citação de fontes só
quando houve consulta, o histórico da conversa no prompt e o registro de uso
em `llm_usage` (GEMINI 8).
"""

import json
import logging
from types import SimpleNamespace

import pytest

from athenai.core.database import Base, make_engine, make_session_factory
from athenai.knowledge.models import Document
from athenai.knowledge.search import SearchResult
from athenai.llm.erros import ErroProvedor
from athenai.llm.gateway import ModelGateway, Rota
from athenai.llm.provedores import RespostaProvedor
from athenai.questions.teaching import chat

import athenai.core.models  # noqa: F401
import athenai.profile.models  # noqa: F401
import athenai.interview.models  # noqa: F401
import athenai.contests.models  # noqa: F401
import athenai.questions.models  # noqa: F401
import athenai.questions.simulados  # noqa: F401
import athenai.knowledge.models  # noqa: F401


@pytest.fixture()
def sessao(tmp_path):
    engine = make_engine(tmp_path / "chat.db")
    Base.metadata.create_all(engine)
    yield make_session_factory(engine)
    engine.dispose()


class ProvedorOk:
    """Devolve uma resposta fixa e grava o prompt/sistema recebidos."""

    nome = "ok"

    def __init__(self, texto: str = "Resposta do tutor.") -> None:
        self.texto = texto
        self.sistemas: list[str] = []

    def gerar(self, *, modelo, prompt, sistema, timeout_s):
        self.sistemas.append(sistema or "")
        return RespostaProvedor(
            texto=self.texto,
            tokens_entrada=10,
            tokens_saida=5,
            latencia_ms=42,
        )


class ProvedorSemChave:
    """Simula chave ausente — o gateway junta as falhas e levanta indisponibilidade."""

    nome = "gemini"

    def gerar(self, *, modelo, prompt, sistema, timeout_s):
        raise ErroProvedor("GEMINI_API_KEY não configurada")


class ProvedorQuebrado:
    """Simula rede/endpoint morto."""

    nome = "freellmapi"

    def gerar(self, *, modelo, prompt, sistema, timeout_s):
        raise ErroProvedor("falha de rede/timeout: connection refused")


def _gateway(provedores, registrar_uso=None) -> ModelGateway:
    return ModelGateway(
        provedores=provedores,
        rotas={"default": [Rota(p, "modelo-teste") for p in provedores]},
        registrar_uso=registrar_uso,
    )


def _sem_documentos(monkeypatch):
    monkeypatch.setattr(chat, "search_chunks", lambda db, q, limit=5, document_ids=None: [])


def _com_documentos(monkeypatch):
    chunk = SearchResult(
        chunk_id=1,
        document_id=1,
        document_filename="edital-ibge.pdf",
        chunk_index=0,
        page_start=3,
        page_end=5,
        snippet="O cargo de Recenseador...",
        rank=1.0,
        text_clean="O cargo de Recenseador requer ensino médio completo.",
    )
    monkeypatch.setattr(chat, "search_chunks", lambda db, q, limit=5, document_ids=None: [chunk])


# ===== Estados =====


def test_pergunta_vazia_nao_chama_gateway(sessao):
    with sessao() as db:
        r = chat.conversar(
            db, "   ", gateway_factory=lambda: _gateway({"ok": ProvedorOk()})
        )
    assert r.status == "sem_documentos"
    assert r.detalhe == "pergunta vazia"
    assert r.consultou_documentos is False


def test_sem_documentos_avisa_que_nada_foi_consultado(sessao, monkeypatch):
    _sem_documentos(monkeypatch)
    with sessao() as db:
        r = chat.conversar(
            db, "o que é concordância?", gateway_factory=lambda: _gateway({"ok": ProvedorOk()})
        )
    assert r.status == "sem_documentos"
    assert r.consultou_documentos is False
    assert r.fontes == []
    assert r.resposta.startswith("Nenhum documento do seu acervo foi recuperado")
    assert r.provedor == "ok"
    assert r.tokens == 15


def test_sem_documentos_traz_motivo_e_acao_de_recuperacao(sessao, monkeypatch):
    """Toda mensagem `sem_documentos` diz o motivo E o que o aluno pode fazer."""
    _sem_documentos(monkeypatch)
    with sessao() as db:
        r = chat.conversar(
            db, "o que é concordância?", gateway_factory=lambda: _gateway({"ok": ProvedorOk()})
        )
    # ação de recuperação: reformular ou indexar mais documentos
    assert "Reformule a pergunta" in r.resposta
    assert "indexe mais documentos" in r.resposta


def test_fontes_vazias_traz_motivo_e_acao(sessao, monkeypatch):
    """Seleção de fontes sem documentos: motivo + ação, sem cair no acervo."""
    _sem_documentos(monkeypatch)
    with sessao() as db:
        r = chat.conversar(
            db,
            "o que é cota?",
            document_ids=[],
            gateway_factory=lambda: _gateway({"ok": ProvedorOk()}),
        )
    assert r.status == "sem_documentos"
    assert r.detalhe == "fontes_selecionadas_sem_documentos"
    assert "Confira os IDs das fontes" in r.resposta
    assert "remova a seleção" in r.resposta


def test_falha_de_busca_vira_mensagem_amigavel_e_vai_para_os_logs(
    sessao, monkeypatch, caplog
):
    """Falha de infraestrutura na busca: etapa indicada, motivo nos logs."""
    def quebra(db, q, limit=5, document_ids=None):
        raise RuntimeError("no such table: document_chunk_fts")

    monkeypatch.setattr(chat, "search_chunks", quebra)
    # Testes anteriores rodam `alembic upgrade` in-process; o fileConfig do
    # Alembic (disable_existing_loggers=True) desliga este logger para o
    # resto da sessão. O produto nunca faz isso em processo, então o teste
    # reabilita o estado normal antes de observar a saída.
    chat_logger = logging.getLogger("athenai.questions.teaching.chat")
    chat_logger.disabled = False
    with caplog.at_level(logging.WARNING, logger="athenai.questions.teaching.chat"):
        with sessao() as db:
            r = chat.conversar(
                db, "o que é concordância?", gateway_factory=lambda: _gateway({"ok": ProvedorOk()})
            )
    # status reflete a realidade e a etapa falhada está indicada
    assert r.status == "sem_documentos"
    assert "etapa de busca" in r.resposta
    assert "Tente novamente" in r.resposta
    # a resposta não vaza a exceção crua para o aluno
    assert "no such table" not in r.resposta
    # o motivo fica nos logs
    assert any("busca FTS5" in rec.message for rec in caplog.records)
    assert any("no such table" in rec.message for rec in caplog.records)


def test_com_documentos_responde_com_status_ok_e_fontes(sessao, monkeypatch):
    _com_documentos(monkeypatch)
    with sessao() as db:
        r = chat.conversar(
            db, "recenseador", gateway_factory=lambda: _gateway({"ok": ProvedorOk()})
        )
    assert r.status == "ok"
    assert r.consultou_documentos is True
    assert len(r.fontes) == 1
    assert r.fontes[0].documento == "edital-ibge.pdf"
    assert r.fontes[0].pagina_inicio == 3
    assert r.fontes[0].pagina_fim == 5
    assert "Nenhum documento do seu acervo" not in r.resposta


def test_and_vazio_repete_a_busca_em_antes_de_desistir(sessao, monkeypatch):
    """Pergunta natural: AND implícito não acha nada → segunda tentativa em OR."""
    chunk = SearchResult(
        chunk_id=7,
        document_id=1,
        document_filename="edital-ibge.pdf",
        chunk_index=12,
        page_start=137,
        page_end=139,
        snippet="Anexo III — Conteúdo programático...",
        rank=2.0,
        text_clean="Língua Portuguesa: interpretação e concordância.",
    )
    consultas: list[str] = []

    def busca(db, q, limit=5, document_ids=None):
        consultas.append(q)
        return [] if " OR " not in q else [chunk]

    monkeypatch.setattr(chat, "search_chunks", busca)
    with sessao() as db:
        r = chat.conversar(
            db,
            "O que diz o conteúdo programático do edital?",
            gateway_factory=lambda: _gateway({"ok": ProvedorOk()}),
        )

    assert len(consultas) == 2, "deve tentar a consulta relaxada depois do AND vazio"
    assert " OR " in consultas[1]
    assert r.status == "ok"
    assert r.consultou_documentos is True
    assert len(r.fontes) == 1
    assert r.fontes[0].pagina_inicio == 137


def test_frase_entre_aspas_nao_sofre_relaxamento(sessao, monkeypatch):
    """Aspas pedem busca literal: uma única tentativa, sem fallback em OR."""
    consultas: list[str] = []
    monkeypatch.setattr(
        chat, "search_chunks", lambda db, q, limit=5, document_ids=None: consultas.append(q) or []
    )
    with sessao() as db:
        chat.conversar(
            db, '"anexo iii"', gateway_factory=lambda: _gateway({"ok": ProvedorOk()})
        )
    assert len(consultas) == 1


def test_sem_provedor_configurado_vira_estado_claro(sessao, monkeypatch):
    _sem_documentos(monkeypatch)
    with sessao() as db:
        r = chat.conversar(
            db,
            "dúvida",
            gateway_factory=lambda: _gateway({"gemini": ProvedorSemChave()}),
        )
    assert r.status == "sem_provedor"
    assert ".env" in (r.detalhe or "")
    assert "GEMINI_API_KEY" in r.resposta


def test_falha_de_execucao_vira_estado_erro(sessao, monkeypatch):
    _sem_documentos(monkeypatch)
    with sessao() as db:
        r = chat.conversar(
            db,
            "dúvida",
            gateway_factory=lambda: _gateway({"freellmapi": ProvedorQuebrado()}),
        )
    assert r.status == "erro"
    assert "Não foi possível gerar a resposta agora" in r.resposta
    assert "connection refused" in r.detalhe


# ===== Contexto, histórico e uso =====


def test_contexto_de_disciplina_entra_no_prompt(sessao, monkeypatch):
    _sem_documentos(monkeypatch)
    provedor = ProvedorOk()
    with sessao() as db:
        chat.conversar(
            db,
            "dúvida",
            disciplina="Português",
            edital_chave="ibge-03-2026",
            gateway_factory=lambda: _gateway({"ok": provedor}),
        )
    sistema = provedor.sistemas[0]
    assert "Disciplina: Português" in sistema
    assert "Concurso/edital: ibge-03-2026" in sistema
    assert "nenhum documento recuperado" in sistema


def test_historico_da_conversa_entra_no_prompt(sessao, monkeypatch):
    _sem_documentos(monkeypatch)
    provedor = ProvedorOk()
    historico = [
        {"papel": "aluno", "texto": "oi, professor"},
        {"papel": "professor", "texto": "olá! como posso ajudar?"},
    ]
    with sessao() as db:
        chat.conversar(
            db,
            "me explica concordância",
            historico=historico,
            gateway_factory=lambda: _gateway({"ok": provedor}),
        )
    sistema = provedor.sistemas[0]
    assert "CONVERSA ANTERIOR" in sistema
    assert "Aluno: oi, professor" in sistema
    assert "Professor: olá! como posso ajudar?" in sistema


def test_resumo_historico_rotulado_entra_no_prompt(sessao, monkeypatch):
    _sem_documentos(monkeypatch)
    provedor = ProvedorOk()
    with sessao() as db:
        from athenai.questions.models import Attempt, Question

        q = Question(
            banca="FGV", ano=2023, orgao="TCU", cargo="Analista",
            disciplina="Matemática", assunto="Derivadas", enunciado="E",
            gabarito="A", origem="importado",
        )
        db.add(q)
        db.flush()
        db.add(
            Attempt(
                question_id=q.id, resposta="A", acerto=True,
                nivel_assistencia="independente", tipo_sessao="estudo",
            )
        )
        db.commit()
        chat.conversar(
            db, "me ajuda com derivadas", disciplina="Matemática",
            assunto="Derivadas",
            historico=[{"papel": "aluno", "texto": "oi"}],
            gateway_factory=lambda: _gateway({"ok": provedor}),
        )
    sistema = provedor.sistemas[0]
    assert "HISTÓRICO DE APRENDIZAGEM" in sistema
    assert "FATOS REGISTRADOS" in sistema
    assert "EVIDÊNCIA INSUFICIENTE" in sistema
    assert "CONVERSA ANTERIOR" in sistema
    assert sistema.index("HISTÓRICO DE APRENDIZAGEM") < sistema.index(
        "CONVERSA ANTERIOR"
    )


def test_consumo_e_gravado_em_llm_usage(sessao, monkeypatch):
    _sem_documentos(monkeypatch)
    from athenai.llm.registro import gravar_llm_usage

    from sqlalchemy import func

    from athenai.core.models import LlmUsage

    with sessao() as db:
        chat.conversar(
            db,
            "dúvida",
            gateway_factory=lambda: _gateway(
                {"ok": ProvedorOk()}, registrar_uso=lambda uso: gravar_llm_usage(db, uso)
            ),
        )
        db.commit()
        total = db.query(func.count(LlmUsage.id)).scalar()
    assert total == 1


def test_resposta_para_json_serializa_para_a_gui(sessao, monkeypatch):
    _com_documentos(monkeypatch)
    with sessao() as db:
        r = chat.conversar(
            db, "recenseador", gateway_factory=lambda: _gateway({"ok": ProvedorOk()})
        )
    dados = chat.resposta_para_json(r)
    assert dados["status"] == "ok"
    assert dados["consultou_documentos"] is True
    assert dados["fontes"][0]["documento"] == "edital-ibge.pdf"
    # serializável sem perda
    assert json.loads(json.dumps(dados, ensure_ascii=False))["tokens"] == 15


# ===== CLI: resumo e conversar =====


def test_cmd_resumo_em_banco_vazio_devolve_json_honesto(tmp_path):
    from athenai.cli import cmd_resumo

    engine = make_engine(tmp_path / "resumo.db")
    Base.metadata.create_all(engine)
    factory = make_session_factory(engine)

    saida: list[str] = []
    codigo = cmd_resumo(None, escrever=saida.append, Sessao=factory)
    engine.dispose()

    assert codigo == 0
    dados = json.loads(saida[0])
    assert dados["erros"] == []
    assert dados["desempenho"]["taxa_acerto"] is None
    assert dados["desempenho"]["avaliadas"] == 0
    assert dados["simulados"]["total"] == 0
    assert dados["conhecimento"]["documentos"] == 0
    assert dados["revisoes"]["pendentes"] == 0
    assert dados["evolucao"] == []
    assert isinstance(dados["sistema"]["gemini_configurado"], bool)


def test_cmd_professor_conversar_saida_json_e_exit_code(sessao, monkeypatch, capsys):
    from athenai.cli import cmd_professor_conversar

    _sem_documentos(monkeypatch)
    args = SimpleNamespace(
        pergunta="dúvida",
        disciplina=None,
        assunto=None,
        edital=None,
        questao=None,
        top_k=5,
        historico=None,
        json=True,
        document_ids=None,
        professor=None,  # ADR-007 fase 7.4
    )

    # provedor ok → exit 0
    original = chat.conversar

    def com_gateway(db, pergunta, **kw):
        kw["gateway_factory"] = lambda: _gateway({"ok": ProvedorOk()})
        return original(db, pergunta, **kw)

    monkeypatch.setattr(chat, "conversar", com_gateway)
    codigo = cmd_professor_conversar(args, Sessao=sessao)
    dados = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert codigo == 0
    assert dados["status"] == "sem_documentos"
    assert dados["consultou_documentos"] is False

    # sem provedor → exit 3
    def sem_provedor(db, pergunta, **kw):
        kw["gateway_factory"] = lambda: _gateway({"gemini": ProvedorSemChave()})
        return original(db, pergunta, **kw)

    monkeypatch.setattr(chat, "conversar", sem_provedor)
    codigo = cmd_professor_conversar(args, Sessao=sessao)
    assert codigo == 3


# ===== Dedupe, orçamento de contexto e busca multi-disciplina =====


def _chunk(cid: int, texto: str) -> SearchResult:
    return SearchResult(
        chunk_id=cid,
        document_id=1,
        document_filename="edital-ibge.pdf",
        chunk_index=cid,
        page_start=1,
        page_end=1,
        snippet=texto[:80],
        rank=1.0,
        text_clean=texto,
    )


def test_dedupe_remove_trechos_repetidos_preservando_ordem():
    """Acervo com o mesmo PDF indexado duas vezes não gasta o orçamento."""
    chunks = [
        _chunk(1, "o cargo exige ensino médio completo"),
        _chunk(2, "as inscrições vão de 05 a 25 de novembro"),
        _chunk(3, "  o cargo exige ensino médio completo  "),
        _chunk(4, "a prova será no dia 31 de janeiro"),
    ]

    unicos = chat._deduplicar_chunks(chunks)

    assert [c.chunk_id for c in unicos] == [1, 2, 4]


def test_dedupe_nao_remove_textos_diferentes():
    chunks = [_chunk(1, "português"), _chunk(2, "matemática")]
    assert len(chat._deduplicar_chunks(chunks)) == 2


def test_orcamento_do_contexto_e_separado_do_max_tokens():
    """`max_tokens` do professor limita a RESPOSTA; o contexto tem piso e teto."""
    assert chat._orcamento_contexto(3000) == 12000   # 3000 tokens ≈ 12k chars
    assert chat._orcamento_contexto(100) == 4000     # piso: nunca contexto minúsculo
    assert chat._orcamento_contexto(99999) == 16000  # teto: contexto nunca gigante


def test_contexto_nao_corta_trecho_relevante_apos_500_chars():
    """Trecho recuperado vai inteiro ao prompt; antes cortava fixo em 500 chars."""
    from athenai.knowledge.qa import build_context

    frase = "A maioria dos candidatos chegou cedo"
    texto = ("conteúdo inicial. " * 40) + frase
    assert texto.index(frase) > 500

    contexto, citacoes = build_context([_chunk(1, texto)], max_chars=8000)

    assert frase in contexto
    assert len(citacoes) == 1
    assert frase in citacoes[0].text_excerpt


def test_contexto_respeita_orcamento_total_de_chars():
    """O orçamento total continua valendo; chunk maior que ele é truncado."""
    from athenai.knowledge.qa import build_context

    contexto, citacoes = build_context([_chunk(1, "a" * 2000)], max_chars=300)

    assert len(contexto) <= 300
    assert len(citacoes) == 1
    assert citacoes[0].text_excerpt
    assert len(citacoes[0].text_excerpt) <= 300


def test_prompt_do_professor_inclui_trecho_alem_de_500_chars(sessao, monkeypatch):
    frase = "A maioria dos candidatos chegou cedo"
    texto = ("conteúdo inicial. " * 40) + frase
    chunk = _chunk(1, texto)
    monkeypatch.setattr(
        chat, "search_chunks", lambda db, q, limit=5, document_ids=None: [chunk]
    )
    provedor = ProvedorOk()

    with sessao() as db:
        r = chat.conversar(
            db,
            "maioria chegou cedo",
            gateway_factory=lambda: _gateway({"ok": provedor}),
        )

    assert r.status == "ok"
    assert frase in provedor.sistemas[0]
    assert frase in r.fontes[0].trecho


def test_contexto_com_max_tokens_padrao_cabe_mais_que_5_trechos(sessao, monkeypatch):
    """Antes `max_chars=max_tokens` (3000) cortava os trechos; agora não."""
    chunks = [_chunk(i, f"trecho {i} " + "conteúdo " * 60) for i in range(1, 9)]
    monkeypatch.setattr(chat, "search_chunks", lambda db, q, limit=5, document_ids=None: chunks)

    with sessao() as db:
        r = chat.conversar(
            db, "o que o edital diz?", gateway_factory=lambda: _gateway({"ok": ProvedorOk()})
        )

    assert r.status == "ok"
    assert len(r.fontes) == 8  # todos os trechos distintos entram no prompt


def test_busca_adiciona_disciplina_quando_a_pergunta_nao_acha(sessao, monkeypatch):
    """3ª tentativa inclui disciplina/assunto na consulta relaxada (multi-disciplina)."""
    chamadas: list[str] = []
    chunk = _chunk(1, "a crase é regida pela regra da palavra rectora")

    def busca(db, q, limit=5, document_ids=None):
        chamadas.append(q)
        # 1ª (pergunta) e 2ª (relaxada) vazias; só a 3ª (com disciplina) acha
        return [chunk] if len(chamadas) >= 3 else []

    monkeypatch.setattr(chat, "search_chunks", busca)

    with sessao() as db:
        r = chat.conversar(
            db,
            "como funciona a regra?",
            disciplina="Língua Portuguesa",
            gateway_factory=lambda: _gateway({"ok": ProvedorOk()}),
        )

    assert len(chamadas) == 3
    assert "Língua" in chamadas[2]
    assert r.consultou_documentos is True
    assert r.status == "ok"


def test_sem_disciplina_a_3a_tentativa_nao_ocorre(sessao, monkeypatch):
    chamadas: list[str] = []
    monkeypatch.setattr(
        chat, "search_chunks", lambda db, q, limit=5, document_ids=None: chamadas.append(q) or []
    )

    with sessao() as db:
        chat.conversar(
            db,
            "como funciona a concordância verbal?",
            gateway_factory=lambda: _gateway({"ok": ProvedorOk()}),
        )

    assert len(chamadas) == 2  # pergunta + relaxada; sem disciplina, sem 3ª


# ===== R6: "há materiais indexados" só quando de verdade =====


def _criar_documento(db, *, status, total_chunks: int, filename: str = "a.pdf") -> Document:
    from athenai.knowledge.models import DocumentType

    doc = Document(
        filename=filename,
        original_path=f"/tmp/{filename}",
        file_hash=(filename[:16].ljust(16, "x") + "0" * 64)[:64],
        file_size=1000,
        mime_type="application/pdf",
        doc_type=DocumentType.PDF,
        status=status,
        total_pages=10,
        total_chunks=total_chunks,
        total_chars=100,
    )
    db.add(doc)
    db.flush()
    return doc


def test_r6_doc_pronto_sem_correspondencia_nao_declara_fora_do_acervo(sessao, monkeypatch):
    """Documento READY com chunks no índice, busca sem match: diz que há
    materiais indexados em vez de declarar 'Nenhum documento do acervo'."""
    from athenai.knowledge.models import DocumentStatus

    _sem_documentos(monkeypatch)
    with sessao() as db:
        _criar_documento(db, status=DocumentStatus.READY, total_chunks=3)
        r = chat.conversar(
            db,
            "pergunta sem correspondência qualquer",
            gateway_factory=lambda: _gateway({"ok": ProvedorOk()}),
        )
    assert r.status == "sem_documentos"  # compatibilidade mantida
    assert "há materiais indexados" in r.resposta
    assert "Nenhum documento do seu acervo" not in r.resposta


def test_r6_doc_com_erro_nao_conta_como_indexado(sessao, monkeypatch):
    """Documento com falha de processamento (ERROR, 0 chunks) não está no
    índice FTS: a mensagem segue sendo de acervo vazio."""
    from athenai.knowledge.models import DocumentStatus

    _sem_documentos(monkeypatch)
    with sessao() as db:
        _criar_documento(db, status=DocumentStatus.ERROR, total_chunks=0, filename="falho.pdf")
        r = chat.conversar(
            db,
            "pergunta sem correspondência qualquer",
            gateway_factory=lambda: _gateway({"ok": ProvedorOk()}),
        )
    assert r.status == "sem_documentos"
    assert "Nenhum documento do seu acervo" in r.resposta
    assert "há materiais indexados" not in r.resposta


def test_r6_doc_pendente_sem_chunks_nao_conta_como_indexado(sessao, monkeypatch):
    """PENDING (nunca indexado) não pode sustentar a afirmação 'há materiais'."""
    from athenai.knowledge.models import DocumentStatus

    _sem_documentos(monkeypatch)
    with sessao() as db:
        _criar_documento(db, status=DocumentStatus.PENDING, total_chunks=0, filename="pendente.pdf")
        r = chat.conversar(
            db,
            "pergunta sem correspondência qualquer",
            gateway_factory=lambda: _gateway({"ok": ProvedorOk()}),
        )
    assert "Nenhum documento do seu acervo" in r.resposta
    assert "há materiais indexados" not in r.resposta


def test_r6_selecao_de_fontes_com_doc_erro_diz_que_nao_indexado(sessao, monkeypatch):
    """Seleção de fontes cujos documentos não estão indexados: mensagem de
    fontes sem documentos indexados, não de 'query sem correspondência'."""
    from athenai.knowledge.models import DocumentStatus

    _sem_documentos(monkeypatch)
    with sessao() as db:
        doc = _criar_documento(db, status=DocumentStatus.ERROR, total_chunks=0, filename="err.pdf")
        r = chat.conversar(
            db,
            "pergunta sem correspondência qualquer",
            document_ids=[doc.id],
            gateway_factory=lambda: _gateway({"ok": ProvedorOk()}),
        )
    assert r.status == "sem_documentos"
    assert "não possuem documentos indexados" in r.resposta
    assert "há materiais indexados" not in r.resposta


def test_r6_helper_deriva_escopo_do_professor(sessao):
    """Sem document_ids explícitos, o helper deriva os ids do professor
    (ramo morto 'return True' removido — conta só docs READY indexados)."""
    from athenai.knowledge.models import DocumentStatus

    with sessao() as db:
        doc_ok = _criar_documento(db, status=DocumentStatus.READY, total_chunks=2, filename="ok.pdf")
        # professor sem documentos vinculados: escopo vazio, nada indexado
        assert chat._tem_documentos_no_escopo(db, None, {"document_ids": []}) is False
        # professor só com documento não indexado
        assert chat._tem_documentos_no_escopo(db, None, {"document_ids": [doc_ok.id]}) is True
        doc_err = _criar_documento(db, status=DocumentStatus.ERROR, total_chunks=0, filename="e.pdf")
        assert chat._tem_documentos_no_escopo(db, None, {"document_ids": [doc_err.id]}) is False
        # busca global: algum READY com chunks?
        assert chat._tem_documentos_no_escopo(db, None, None) is True
