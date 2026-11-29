"""Testes do núcleo de notas do cofre (tarefa 9 — GEMINI 11).

Cobrem: criação com frontmatter e marcadores, idempotência, preservação da
área do usuário e do frontmatter do usuário, e anexação segura quando não
há marcadores.
"""

from pathlib import Path

from athenai.vault.notas import (
    MARCADOR_FIM,
    MARCADOR_INICIO,
    TITULO_AREA_USUARIO,
    atualizar_nota,
    ler_frontmatter,
    renderizar_frontmatter,
)

META = {
    "id": "cargo-ibge-03-2026-recenseador",
    "tipo": "cargo",
    "origem": "oficial",
    "atualizado_em": "2026-11-28",
}
CONTEUDO = "- Elegibilidade: `indeterminado`\n- Adequação: 62/100"


class TestRenderizarFrontmatter:
    def test_ordem_das_chaves(self):
        bloco = renderizar_frontmatter(META)
        linhas = bloco.splitlines()
        assert linhas[0] == "---"
        assert linhas[-1] == "---"
        assert linhas[1] == "id: cargo-ibge-03-2026-recenseador"
        assert "tipo: cargo" in linhas
        assert "atualizado_em: 2026-11-28" in linhas

    def test_valores_com_dois_pontos_sao_citados(self):
        bloco = renderizar_frontmatter({"id": "x", "nota": "ver: p. 12"})
        assert 'nota: "ver: p. 12"' in bloco


class TestLerFrontmatter:
    def test_le_e_preserva_linhas_brutas(self):
        texto = "---\nid: a\ntipo: b\nchave_do_usuario: [x]\n---\n\n# Título\n"
        resultado = ler_frontmatter(texto)
        assert resultado is not None
        valores, brutas = resultado
        assert valores["id"] == "a"
        assert valores["chave_do_usuario"] == "[x]"
        assert len(brutas) == 3

    def test_sem_frontmatter_retorna_none(self):
        assert ler_frontmatter("# Só título\n") is None


class TestAtualizarNota:
    def test_cria_nota_completa(self, tmp_path: Path):
        caminho = tmp_path / "vault" / "cargo.md"
        acao = atualizar_nota(caminho, META, CONTEUDO, titulo="Recenseador")
        assert acao == "criada"
        texto = caminho.read_text(encoding="utf-8")
        assert texto.startswith("---\n")
        assert "id: cargo-ibge-03-2026-recenseador" in texto
        assert "# Recenseador" in texto
        assert MARCADOR_INICIO in texto and MARCADOR_FIM in texto
        assert CONTEUDO.splitlines()[0] in texto
        assert TITULO_AREA_USUARIO in texto

    def test_segunda_execucao_e_inalterada(self, tmp_path: Path):
        caminho = tmp_path / "cargo.md"
        atualizar_nota(caminho, META, CONTEUDO, titulo="Recenseador")
        antes = caminho.read_text(encoding="utf-8")
        acao = atualizar_nota(caminho, META, CONTEUDO, titulo="Recenseador")
        assert acao == "inalterada"
        assert caminho.read_text(encoding="utf-8") == antes

    def test_atualiza_somente_a_regiao_gerada(self, tmp_path: Path):
        caminho = tmp_path / "cargo.md"
        atualizar_nota(caminho, META, CONTEUDO, titulo="Recenseador")

        # Simula o usuário escrevendo fora da região gerada.
        texto = caminho.read_text(encoding="utf-8")
        texto = texto.replace("# Recenseador", "# Recenseador (meu apelido)")
        texto = texto.replace(
            TITULO_AREA_USUARIO,
            f"{TITULO_AREA_USUARIO}\nMinha anotação pessoal sobre a prova.",
        )
        caminho.write_text(texto, encoding="utf-8")

        novo_conteudo = "- Elegibilidade: `elegivel`\n- Adequação: 80/100"
        acao = atualizar_nota(caminho, META, novo_conteudo, titulo="Recenseador")
        assert acao == "atualizada"
        depois = caminho.read_text(encoding="utf-8")
        assert "# Recenseador (meu apelido)" in depois
        assert "Minha anotação pessoal sobre a prova." in depois
        assert "elegivel" in depois
        assert "indeterminado" not in depois

    def test_preserva_chaves_do_frontmatter_do_usuario(self, tmp_path: Path):
        caminho = tmp_path / "cargo.md"
        atualizar_nota(caminho, META, CONTEUDO, titulo="Recenseador")
        texto = caminho.read_text(encoding="utf-8")
        texto = texto.replace(
            "tipo: cargo", "tipo: cargo\ntags: [estudo, ibge]\npeso: 10"
        )
        caminho.write_text(texto, encoding="utf-8")

        nova_meta = {**META, "atualizado_em": "2026-12-01"}
        acao = atualizar_nota(caminho, nova_meta, CONTEUDO, titulo="Recenseador")
        assert acao == "atualizada"
        depois = caminho.read_text(encoding="utf-8")
        assert "tags: [estudo, ibge]" in depois
        assert "peso: 10" in depois
        assert "atualizado_em: 2026-12-01" in depois

    def test_sem_marcadores_preserva_conteudo_e_anexa(self, tmp_path: Path):
        caminho = tmp_path / "nota.md"
        caminho.write_text(
            "---\nid: nota-antiga\n---\n\n# Título do usuário\n\nTexto que eu escrevi.\n",
            encoding="utf-8",
        )
        acao = atualizar_nota(caminho, META, CONTEUDO, titulo="Ignorado")
        assert acao == "atualizada"
        depois = caminho.read_text(encoding="utf-8")
        # Conteúdo do usuário preservado
        assert "# Título do usuário" in depois
        assert "Texto que eu escrevi." in depois
        # Região gerada anexada sem destruir nada
        assert MARCADOR_INICIO in depois and MARCADOR_FIM in depois
        # Frontmatter gerenciado atualizado (id, tipo, origem, atualizado_em)
        valores, _ = ler_frontmatter(depois)
        assert valores["id"] == "cargo-ibge-03-2026-recenseador"
        assert valores["tipo"] == "cargo"
        assert valores["atualizado_em"] == "2026-11-28"

    def test_regiao_invalida_preserva_e_normaliza_na_segunda_rodada(self, tmp_path: Path):
        """Marcador de início sem fim: nada é apagado; a 2ª rodada normaliza."""
        caminho = tmp_path / "nota.md"
        caminho.write_text(
            f"# Título\n\n{MARCADOR_INICIO}\nconteudo velho\n",
            encoding="utf-8",
        )
        atualizar_nota(caminho, META, CONTEUDO, titulo="Título")
        depois = caminho.read_text(encoding="utf-8")
        # 1ª rodada: conteúdo preservado e par completo anexado
        assert "# Título" in depois
        assert "conteudo velho" in depois
        assert depois.count(MARCADOR_FIM) == 1

        # 2ª rodada: região passa a ser única (a antiga estava dentro da região)
        atualizar_nota(caminho, META, CONTEUDO, titulo="Título")
        fina = caminho.read_text(encoding="utf-8")
        assert fina.count(MARCADOR_INICIO) == 1
        assert fina.count(MARCADOR_FIM) == 1
        assert "# Título" in fina
