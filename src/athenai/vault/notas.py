"""Notas do cofre Obsidian — frontmatter estável e região gerada idempotente.

Regras (GEMINI 5.7 e 11):
- Cada nota tem identificador estável no frontmatter (id, tipo, origem,
  atualizado_em); o restante do frontmatter pode ser do usuário.
- O conteúdo gerado fica entre `<!-- athenai:inicio -->` e `<!-- athenai:fim -->`.
- O que estiver fora da região gerada (e do frontmatter gerenciado) é do
  usuário e nunca é sobrescrito.
- Exportação de mão única e idempotente: rodar duas vezes não duplica nem
  destrói nada; se o arquivo mudou fora das regiões geradas, preserve-o.
"""

from __future__ import annotations

from pathlib import Path

MARCADOR_INICIO = "<!-- athenai:inicio -->"
MARCADOR_FIM = "<!-- athenai:fim -->"

# Chaves do frontmatter gerenciadas pelo AthenAI (demais chaves são do usuário).
CHAVES_GERIDAS_PADRAO: tuple[str, ...] = ("id", "tipo", "origem", "atualizado_em")

# Cabeçalho inicial da área do usuário (escrito apenas na criação).
TITULO_AREA_USUARIO = "## Minhas anotações"


def _valor_yaml(valor: object) -> str:
    """Representa um valor escalar em YAML simples e seguro."""
    texto = str(valor)
    if (
        texto == ""
        or texto != texto.strip()
        or any(c in texto for c in (":", "#", "\n", '"'))
        or texto[0] in "[!&*|>{}%@`-"
    ):
        return '"' + texto.replace('"', '\\"') + '"'
    return texto


def renderizar_frontmatter(meta: dict) -> str:
    """Renderiza o bloco `---` com as chaves de `meta` na ordem dada."""
    linhas = ["---"]
    for chave, valor in meta.items():
        linhas.append(f"{chave}: {_valor_yaml(valor)}")
    linhas.append("---")
    return "\n".join(linhas)


def ler_frontmatter(texto: str) -> tuple[dict, list[str]] | None:
    """Lê o frontmatter inicial de uma nota.

    Retorna `(valores, linhas_brutas)` ou `None` se não houver frontmatter.
    As linhas brutas são preservadas para manter formatação e comentários do
    usuário.
    """
    linhas = texto.splitlines()
    if not linhas or linhas[0].strip() != "---":
        return None
    fim = None
    for i in range(1, len(linhas)):
        if linhas[i].strip() == "---":
            fim = i
            break
    if fim is None:
        return None

    valores: dict[str, str] = {}
    brutas: list[str] = []
    for linha in linhas[1:fim]:
        brutas.append(linha)
        if ":" in linha:
            chave, _, valor = linha.partition(":")
            chave = chave.strip()
            if chave:
                valores[chave] = valor.strip().strip('"')
    return valores, brutas


def _reconstruir_frontmatter(
    brutas: list[str], meta: dict, chaves_geridas: tuple[str, ...]
) -> list[str]:
    """Atualiza só as chaves gerenciadas, preservando as demais linhas."""
    novas: list[str] = []
    atualizadas: set[str] = set()
    for linha in brutas:
        chave = linha.partition(":")[0].strip() if ":" in linha else ""
        if chave in chaves_geridas:
            atualizadas.add(chave)
            if chave in meta:
                novas.append(f"{chave}: {_valor_yaml(meta[chave])}")
                continue
        novas.append(linha)
    for chave in chaves_geridas:
        if chave not in atualizadas and chave in meta:
            novas.append(f"{chave}: {_valor_yaml(meta[chave])}")
    return novas


def _substituir_regiao(texto: str, conteudo: str) -> str:
    """Substitui (ou acrescenta) a região entre os marcadores gerados."""
    corpo = f"{MARCADOR_INICIO}\n{conteudo}\n{MARCADOR_FIM}"
    inicio = texto.find(MARCADOR_INICIO)
    if inicio >= 0:
        fim = texto.find(MARCADOR_FIM, inicio + len(MARCADOR_INICIO))
        if fim >= 0:
            fim += len(MARCADOR_FIM)
            return texto[:inicio] + corpo + texto[fim:]
    # Sem marcadores válidos: anexa a região gerada sem tocar no resto.
    base = texto.rstrip("\n")
    sep = "\n\n" if base else ""
    return f"{base}{sep}{corpo}\n"


def atualizar_nota(
    caminho: Path,
    meta: dict,
    conteudo: str,
    *,
    titulo: str | None = None,
    chaves_geridas: tuple[str, ...] = CHAVES_GERIDAS_PADRAO,
) -> str:
    """Cria ou atualiza uma nota de forma idempotente.

    - Arquivo novo: escreve frontmatter, título, região gerada e a área do
      usuário.
    - Arquivo existente: altera apenas as chaves gerenciadas do frontmatter e
      o que está entre os marcadores; todo o resto é preservado.

    Retorna `"criada"`, `"atualizada"` ou `"inalterada"`.
    """
    conteudo = conteudo.strip("\n")

    if not caminho.exists():
        partes = [renderizar_frontmatter(meta), ""]
        if titulo:
            partes += [f"# {titulo}", ""]
        partes += [
            f"{MARCADOR_INICIO}\n{conteudo}\n{MARCADOR_FIM}",
            "",
            TITULO_AREA_USUARIO,
        ]
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_text("\n".join(partes) + "\n", encoding="utf-8")
        return "criada"

    texto = caminho.read_text(encoding="utf-8")
    novo = texto

    # 1) Frontmatter: só chaves gerenciadas mudam.
    bloco = ler_frontmatter(texto)
    if bloco is not None:
        valores, brutas = bloco
        novas_brutas = _reconstruir_frontmatter(brutas, meta, chaves_geridas)
        if novas_brutas != brutas:
            fim = texto.splitlines()
            # Recalcula o fim do frontmatter no texto original.
            idx_fim = 1 + len(brutas)
            novo = "\n".join(
                ["---", *novas_brutas, "---", *fim[idx_fim:]]
            )
            if texto.endswith("\n"):
                novo += "\n"

    # 2) Região gerada.
    novo = _substituir_regiao(novo, conteudo)

    if novo == texto:
        return "inalterada"
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(novo, encoding="utf-8")
    return "atualizada"
