"""
Testes de integração da importação de exportações do Telegram Desktop (ADR-008).

Cobrem: criação de Document por chat, indexação FTS5, coleta de links,
filtro de termos, re-importação idempotente (upsert), inclusão de grupos
privados com flag, importação de mídia da pasta e erros de arquivo.
"""

import json
from pathlib import Path

import pytest
from sqlalchemy import text

from athenai.core.config import Settings
from athenai.core.database import Base, make_engine, make_session_factory
from athenai.knowledge.models import Document, DocumentStatus, DocumentType
from athenai.knowledge.search import search_chunks
from athenai.knowledge.telegram_import import importar_telegram_json

import athenai.core.models  # noqa: F401
import athenai.profile.models  # noqa: F401
import athenai.interview.models  # noqa: F401
import athenai.contests.models  # noqa: F401
import athenai.questions.models  # noqa: F401


def docs_all(db):
    return db.query(Document).all()


@pytest.fixture
def db_session(tmp_path):
    """Sessão de banco em memória com FTS5 + Settings apontando para tmp_path."""
    engine = make_engine(Settings(db_path=Path(":memory:")).db_path)
    Base.metadata.create_all(engine)
    from sqlalchemy import Text as _Text  # noqa: F401

    with engine.connect() as conn:
        conn.execute(
            text("""
            CREATE VIRTUAL TABLE document_chunk_fts USING fts5(
                chunk_id UNINDEXED,
                document_id UNINDEXED,
                chunk_index UNINDEXED,
                page_start UNINDEXED,
                page_end UNINDEXED,
                text_clean,
                tokenize='unicode61'
            );
        """)
        )
        conn.commit()
    Sessao = make_session_factory(engine)
    settings = Settings(db_path=tmp_path / "athenai.db")
    with Sessao() as db:
        yield db, settings


def _escrever_result_json(pasta: Path, dados: dict) -> Path:
    pasta.mkdir(parents=True, exist_ok=True)
    caminho = pasta / "result.json"
    caminho.write_text(json.dumps(dados, ensure_ascii=False), encoding="utf-8")
    return caminho


def _export_exemplo() -> dict:
    """Export mínimo com canal público, supergrupo público, grupo privado,
    canal privado (tipo do export oficial do Telegram Desktop) e chat pessoal."""
    return {
        "about": "export de teste",
        "chats": {
            "list": [
                {
                    "type": "channel",
                    "id": 1001,
                    "name": "Apostilas CE",
                    "messages": [
                        {"id": 1, "type": "service", "date": "2026-01-10T10:00:00", "action": "channel_create"},
                        {
                            "id": 2,
                            "type": "message",
                            "date": "2026-01-11T09:30:00",
                            "actor": "Apostilas CE",
                            "text": "Nova apostila de Raciocínio Lógico disponível no grupo de estudos.",
                            "link": "https://t.me/apostilas_ce/2",
                        },
                        {
                            "id": 3,
                            "type": "message",
                            "date": "2026-01-12T08:00:00",
                            "from": "João",
                            "text": "Bom dia! Alguém tem material de informática?",
                        },
                    ],
                },
                {
                    "type": "public_supergroup",
                    "id": 2002,
                    "name": "Questões Diárias",
                    "messages": [
                        {
                            "id": 1,
                            "type": "message",
                            "date": "2026-01-13T14:00:00",
                            "from": "Prof. Ana",
                            "text": "Questão de português: concordância verbal, link https://t.me/questoes_diarias",
                        },
                    ],
                },
                {
                    "type": "private_group",
                    "id": 3003,
                    "name": "Grupo Fechado de Estudos",
                    "messages": [
                        {
                            "id": 1,
                            "type": "message",
                            "date": "2026-01-14T09:00:00",
                            "from": "Colega",
                            "text": "Material exclusivo de direito administrativo.",
                        },
                    ],
                },
                {
                    "type": "private_channel",
                    "id": 5005,
                    "name": "Apostilas Premium",
                    "messages": [
                        {
                            "id": 1,
                            "type": "message",
                            "date": "2026-01-16T09:00:00",
                            "actor": "Apostilas Premium",
                            "text": "Resumo exclusivo de constitucional para assinantes.",
                        },
                    ],
                },
                {
                    "type": "personal_chat",
                    "id": 4004,
                    "name": "Amigo",
                    "messages": [
                        {"id": 1, "type": "message", "date": "2026-01-15T09:00:00", "text": "concurso? curso? apostila?"},
                    ],
                },
            ]
        },
    }


class TestImportarTelegramJson:
    """Fluxo completo: result.json → Document + chunks + FTS5 + links."""

    def test_importa_canais_e_supergrupos_publicos(self, db_session):
        db, settings = db_session
        pasta = settings.db_path.parent / "export"
        _escrever_result_json(pasta, _export_exemplo())

        relatorio = importar_telegram_json(db, pasta, db_settings=settings)

        assert relatorio.chats_importados == ["Apostilas CE", "Questões Diárias"]
        assert relatorio.mensagens_indexadas == 3
        assert relatorio.avisos == []

        docs = db.query(Document).order_by(Document.id).all()
        assert len(docs) == 2
        assert all(d.doc_type == DocumentType.TXT for d in docs)
        assert all(d.status == DocumentStatus.READY for d in docs)
        assert all(d.total_chunks > 0 for d in docs)
        # Corpus gravado na pasta estável ao lado do banco
        assert all(Path(d.original_path).parent.name == "telegram" for d in docs)

    def test_exclui_privado_e_pessoal_por_padrao(self, db_session):
        db, settings = db_session
        pasta = settings.db_path.parent / "export"
        _escrever_result_json(pasta, _export_exemplo())

        relatorio = importar_telegram_json(db, pasta, db_settings=settings)
        nomes = db.query(Document.filename).all()
        nomes = [n[0] for n in nomes]
        assert any("Apostilas_CE" in n for n in nomes)
        assert not any("Amigo" in n for n in nomes)
        # Canal privado também fica fora por padrão (Lote 2)
        assert not any("Apostilas_Premium" in n for n in nomes)
        # O texto do chat pessoal ("concurso? curso? apostila?") não pode entrar
        corpus_todo = " ".join(c.text for d in docs_all(db) for c in d.chunks)
        assert "concurso? curso? apostila?" not in corpus_todo
        # Já a mensagem do canal público deve estar
        assert "Alguém tem material de informática?" in corpus_todo
        assert relatorio.mensagens_indexadas == 3

    def test_inclui_privados_com_flag(self, db_session):
        db, settings = db_session
        pasta = settings.db_path.parent / "export"
        _escrever_result_json(pasta, _export_exemplo())

        relatorio = importar_telegram_json(
            db, pasta, db_settings=settings, incluir_privados=True
        )
        assert "Grupo Fechado de Estudos" in relatorio.chats_importados
        # Canal privado (private_channel, tipo do export oficial) entra com a flag
        assert "Apostilas Premium" in relatorio.chats_importados
        assert relatorio.mensagens_indexadas == 5
        # Chat pessoal continua fora mesmo com a flag
        assert "Amigo" not in relatorio.chats_importados

    def test_chunks_indexados_no_fts5(self, db_session):
        db, settings = db_session
        pasta = settings.db_path.parent / "export"
        _escrever_result_json(pasta, _export_exemplo())

        importar_telegram_json(db, pasta, db_settings=settings)

        resultados = search_chunks(db, "Raciocínio Lógico")
        assert len(resultados) >= 1
        trechos = " ".join(r.text_clean for r in resultados)
        assert "apostila de Raciocínio Lógico" in trechos

    def test_links_coletados_e_unicos(self, db_session):
        db, settings = db_session
        pasta = settings.db_path.parent / "export"
        _escrever_result_json(pasta, _export_exemplo())

        relatorio = importar_telegram_json(db, pasta, db_settings=settings)
        assert "https://t.me/apostilas_ce/2" in relatorio.links_telegram
        assert "https://t.me/questoes_diarias" in relatorio.links_telegram
        assert len(relatorio.links_telegram) == 2

    def test_filtro_de_termos(self, db_session):
        db, settings = db_session
        pasta = settings.db_path.parent / "export"
        _escrever_result_json(pasta, _export_exemplo())

        relatorio = importar_telegram_json(
            db, pasta, db_settings=settings, termos=["informática"]
        )
        # Só a mensagem "material de informática" do canal 1001 passa
        assert relatorio.mensagens_indexadas == 1
        corpus = Path(
            db.query(Document).filter(Document.filename.like("%Apostilas_CE%")).first().original_path
        ).read_text(encoding="utf-8")
        assert "informática" in corpus
        assert "Raciocínio Lógico" not in corpus

    def test_reimportacao_idempotente(self, db_session):
        db, settings = db_session
        pasta = settings.db_path.parent / "export"
        _escrever_result_json(pasta, _export_exemplo())

        primeiro = importar_telegram_json(db, pasta, db_settings=settings)
        n_docs_1 = db.query(Document).count()
        chunks_1 = db.execute(text("SELECT COUNT(*) FROM document_chunk_fts")).scalar()

        segundo = importar_telegram_json(db, pasta, db_settings=settings)

        assert db.query(Document).count() == n_docs_1  # upsert, não duplica
        chunks_2 = db.execute(text("SELECT COUNT(*) FROM document_chunk_fts")).scalar()
        assert chunks_2 == chunks_1
        assert segundo.chunks_totais == primeiro.chunks_totais
        assert segundo.mensagens_indexadas == primeiro.mensagens_indexadas
        assert len(segundo.avisos) == 0

    def test_importa_midia_da_pasta(self, db_session):
        db, settings = db_session
        pasta = settings.db_path.parent / "export"
        dados = _export_exemplo()
        # Canal sem mensagens de texto → só a mídia entra
        dados["chats"]["list"][0]["messages"] = [
            {"id": 1, "type": "message", "date": "2026-01-11", "text": "."}
        ]
        _escrever_result_json(pasta, dados)
        (pasta / "files").mkdir()
        # PDF real (gerado com PyMuPDF) para o extrator conseguir ler
        import fitz

        pdf = fitz.open()
        pagina = pdf.new_page()
        pagina.insert_text(
            (72, 72),
            "Resumo de direito constitucional para concurso: princípios fundamentais.",
        )
        pdf.save(str(pasta / "files" / "apostila.pdf"))
        pdf.close()
        (pasta / "files" / "resumo.txt").write_text(
            "Resumo de direito administrativo: poderes da administração pública.",
            encoding="utf-8",
        )
        (pasta / "files" / "imagem.png").write_bytes(b"nao indexavel")

        relatorio = importar_telegram_json(db, pasta, db_settings=settings)

        assert relatorio.documentos_arquivo == 2  # PDF + TXT; PNG fora
        hashes = [h[0] for h in db.query(Document.file_hash).all()]
        assert len(hashes) == len(set(hashes))  # dedup por hash funcionando
        # TXT da mídia é buscável
        resultados = search_chunks(db, "administrativo")
        assert len(resultados) >= 1

    def test_midia_ja_existente_nao_duplica_contagem(self, db_session):
        db, settings = db_session
        pasta = settings.db_path.parent / "export"
        _escrever_result_json(pasta, {"chats": {"list": []}})
        (pasta / "apostila.txt").write_text("Conteúdo de estudo X", encoding="utf-8")

        primeiro = importar_telegram_json(db, pasta, db_settings=settings)
        assert primeiro.documentos_arquivo == 1

        segundo = importar_telegram_json(db, pasta, db_settings=settings)
        assert segundo.documentos_arquivo == 0  # dedup por hash
        assert db.query(Document).count() == 1

    def test_result_json_ausente(self, db_session):
        db, settings = db_session
        pasta = settings.db_path.parent / "vazio"
        pasta.mkdir(parents=True)
        with pytest.raises(FileNotFoundError):
            importar_telegram_json(db, pasta, db_settings=settings)

    def test_result_json_invalido(self, db_session):
        db, settings = db_session
        pasta = settings.db_path.parent / "quebrado"
        pasta.mkdir(parents=True)
        (pasta / "result.json").write_text("{isso não é json", encoding="utf-8")
        with pytest.raises(ValueError):
            importar_telegram_json(db, pasta, db_settings=settings)

    def test_chat_com_erro_vira_aviso_e_nao_aborta(self, db_session, monkeypatch):
        db, settings = db_session
        pasta = settings.db_path.parent / "export"
        _escrever_result_json(pasta, _export_exemplo())

        from athenai.knowledge import telegram_import as mod

        chamadas = {"n": 0}
        original = mod._upsert_documento_texto

        def quebra_no_primeiro(*args, **kwargs):
            chamadas["n"] += 1
            if chamadas["n"] == 1:
                raise RuntimeError("falha simulada")
            return original(*args, **kwargs)

        monkeypatch.setattr(mod, "_upsert_documento_texto", quebra_no_primeiro)
        relatorio = mod.importar_telegram_json(db, pasta, db_settings=settings)

        assert len(relatorio.avisos) == 1
        assert "falha simulada" in relatorio.avisos[0]
        assert relatorio.chats_importados == ["Questões Diárias"]  # segundo chat segue

    def test_tipos_do_export_oficial_cobertos(self):
        """Contrato Lote 2: tipos do export oficial do Telegram Desktop cobertos.

        O Desktop oficial rotula canais públicos como ``public_channel`` e
        privados como ``private_channel`` (o Kotatogram usava ``channel``).
        """
        from athenai.knowledge.telegram_import import TIPOS_PRIVADOS, TIPOS_PUBLICOS

        assert "channel" in TIPOS_PUBLICOS          # exports antigos (Kotatogram)
        assert "public_channel" in TIPOS_PUBLICOS   # export oficial, canal público
        assert "public_supergroup" in TIPOS_PUBLICOS
        assert "private_group" in TIPOS_PRIVADOS
        assert "private_supergroup" in TIPOS_PRIVADOS
        assert "private_channel" in TIPOS_PRIVADOS  # export oficial, canal privado

    def test_canal_publico_oficial_importado_por_padrao(self, db_session):
        """``public_channel`` do export oficial entra sem flag (Lote 2)."""
        db, settings = db_session
        pasta = settings.db_path.parent / "export"
        dados = {
            "chats": {
                "list": [
                    {
                        "type": "public_channel",
                        "id": 6006,
                        "name": "Canal Oficial de Editais",
                        "messages": [
                            {
                                "id": 1,
                                "type": "message",
                                "date": "2026-01-17T10:00:00",
                                "actor": "Canal Oficial de Editais",
                                "text": "Edital do IBGE 2026 publicado; Veja o cronograma.",
                            },
                        ],
                    },
                ]
            }
        }
        _escrever_result_json(pasta, dados)

        relatorio = importar_telegram_json(db, pasta, db_settings=settings)

        assert relatorio.chats_importados == ["Canal Oficial de Editais"]
        assert relatorio.mensagens_indexadas == 1
        assert relatorio.avisos == []

    def test_canal_privado_importado_com_flag(self, db_session):
        """``private_channel`` do export oficial só entra com --privados (Lote 2)."""
        db, settings = db_session
        pasta = settings.db_path.parent / "export"
        _escrever_result_json(pasta, _export_exemplo())

        sem_flag = importar_telegram_json(db, pasta, db_settings=settings)
        assert "Apostilas Premium" not in sem_flag.chats_importados

        com_flag = importar_telegram_json(
            db, pasta, db_settings=settings, incluir_privados=True
        )
        assert "Apostilas Premium" in com_flag.chats_importados
        corpus = Path(
            db.query(Document)
            .filter(Document.filename.like("%Apostilas_Premium%"))
            .first()
            .original_path
        ).read_text(encoding="utf-8")
        assert "Resumo exclusivo de constitucional" in corpus
