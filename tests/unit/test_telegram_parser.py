"""Testes unitários do importador de exportações do Telegram Desktop (ADR-008)."""

from athenai.knowledge.telegram_import import (
    extrair_links_telegram,
    extrair_texto_mensagem,
    filtrar_por_termos,
    montar_corpus_chat,
)


class TestExtrairTextoMensagem:
    """Extrai o campo `text` da mensagem, que pode ser string ou lista mista."""

    def test_texto_simples(self):
        msg = {"text": "Aula de hoje sobre RLC."}
        assert extrair_texto_mensagem(msg) == "Aula de hoje sobre RLC."

    def test_texto_lista_mista_string_e_link(self):
        msg = {
            "text": [
                "Material novo: ",
                {"type": "link", "text": "https://t.me/apostilas"},
                " (PDF completo).",
            ]
        }
        assert extrair_texto_mensagem(msg) == "Material novo: https://t.me/apostilas (PDF completo)."

    def test_texto_lista_somente_objetos(self):
        msg = {"text": [{"type": "plain", "text": "Resumo "}, {"type": "bold", "text": "capítulo 3"}]}
        assert extrair_texto_mensagem(msg) == "Resumo capítulo 3"

    def test_texto_ausente(self):
        assert extrair_texto_mensagem({}) == ""

    def test_texto_tipo_inesperado(self):
        assert extrair_texto_mensagem({"text": 12345}) == ""


class TestExtrairLinksTelegram:
    """Coleta links t.me/telegram.me sem segui-los (ADR-008)."""

    def test_link_simples(self):
        assert extrair_links_telegram("entre em t.me/estudos_ce") == ["t.me/estudos_ce"]

    def test_link_com_https(self):
        assert extrair_links_telegram("veja https://t.me/apostilas_pdf agora") == ["https://t.me/apostilas_pdf"]

    def test_link_convite_com_mais(self):
        resultado = extrair_links_telegram("grupo: https://t.me/+AbC123xyz")
        assert resultado == ["https://t.me/+AbC123xyz"]

    def test_link_joinchat(self):
        resultado = extrair_links_telegram("antigo: t.me/joinchat/AAAA1234")
        assert resultado == ["t.me/joinchat/AAAA1234"]

    def test_link_mensagem_grupo_privado(self):
        resultado = extrair_links_telegram("https://t.me/c/2198765432/4321")
        assert resultado == ["https://t.me/c/2198765432/4321"]

    def test_telegram_me(self):
        resultado = extrair_links_telegram("canal telegram.me/questoesdiarias")
        assert resultado == ["telegram.me/questoesdiarias"]

    def test_pontuacao_final_removida(self):
        resultado = extrair_links_telegram("link t.me/estudos, confira.")
        assert resultado == ["t.me/estudos"]

    def test_links_unicos_e_ordenados(self):
        resultado = extrair_links_telegram("t.me/b e https://t.me/a e de novo t.me/b")
        assert resultado == ["https://t.me/a", "t.me/b"]

    def test_sem_links(self):
        assert extrair_links_telegram("mensagem sem nenhum link") == []
        assert extrair_links_telegram("") == []

    def test_nao_colega_outros_dominios(self):
        assert extrair_links_telegram("acesse https://example.com/t.me/falso") == []


class TestFiltrarPorTermos:
    """Filtro de mensagens por palavras-chave (case-insensitive)."""

    def test_sem_termos_aceita_tudo(self):
        assert filtrar_por_termos("qualquer texto", None) is True
        assert filtrar_por_termos("qualquer texto", []) is True

    def test_termo_presente(self):
        assert filtrar_por_termos("Novo CURSO de português", ["curso", "apostila"]) is True

    def test_termo_ausente(self):
        assert filtrar_por_termos("bom dia a todos", ["curso", "apostila"]) is False

    def test_case_insensitive(self):
        assert filtrar_por_termos("APOSTILA atualizada", ["apostila"]) is True

    def test_texto_vazio_com_termos(self):
        assert filtrar_por_termos("", ["curso"]) is False


def _chat_basico() -> dict:
    """Chat de exemplo no formato do export do Telegram Desktop."""
    return {
        "type": "channel",
        "id": 1234567890,
        "name": "Apostilas CE",
        "messages": [
            {
                "id": 1,
                "type": "service",
                "date": "2026-01-10T10:00:00",
                "action": "channel_create",
                "title": "Apostilas CE",
            },
            {
                "id": 2,
                "type": "message",
                "date": "2026-01-11T09:30:00",
                "actor": "Apostilas CE",
                "text": "Novo material de concurso: apostila de Português.",
                "link": "https://t.me/apostilas_ce/2",
            },
            {
                "id": 3,
                "type": "message",
                "date": "2026-01-11T10:00:00",
                "from": "Maria",
                "text": [{"type": "link", "text": "https://t.me/estudos_pb"}, " ótimo canal"],
            },
            {"id": 4, "type": "message", "date": "2026-01-11T11:00:00", "text": ""},
        ],
    }


class TestMontarCorpusChat:
    """Corpus textual do chat: pula serviço/vazio, junta texto e links."""

    def test_corpus_conteudo(self):
        corpus, indexadas, links = montar_corpus_chat(_chat_basico())
        assert corpus.startswith("# Canal: Apostilas CE")
        assert indexadas == 2
        assert "[2026-01-11T09:30:00] Apostilas CE:" in corpus
        assert "apostila de Português" in corpus
        assert "[2026-01-11T10:00:00] Maria:" in corpus

    def test_links_coletados_de_todas_mensagens(self):
        _, _, links = montar_corpus_chat(_chat_basico())
        # Prévia do link e o link na lista mista, sem duplicar
        assert "https://t.me/apostilas_ce/2" in links
        assert "https://t.me/estudos_pb" in links
        assert len(links) == 2

    def test_filtro_termos_exclui_mensagens(self):
        corpus, indexadas, _ = montar_corpus_chat(_chat_basico(), termos=["concurso"])
        assert indexadas == 1
        assert "ótimo canal" not in corpus

    def test_chat_sem_mensagens(self):
        chat = {"type": "channel", "id": 1, "name": "vazio", "messages": []}
        corpus, indexadas, links = montar_corpus_chat(chat)
        assert indexadas == 0
        assert links == []
        assert corpus.startswith("# Canal: vazio")

    def test_mensagens_sem_tipo_mensagem_puladas(self):
        chat = {
            "type": "channel",
            "id": 1,
            "name": "x",
            "messages": [
                {"id": 1, "type": "service", "date": "2026-01-01", "action": "channel_create"},
                {"id": 2, "type": "message", "date": "2026-01-02", "text": "oi"},
            ],
        }
        _, indexadas, _ = montar_corpus_chat(chat)
        assert indexadas == 1
