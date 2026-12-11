"""Renderização Markdown segura do Professor (`athenai.gui.main`).

O texto do modelo chega como plain text; o servidor escapa o HTML **antes**
de qualquer transformação e devolve `Markup` (o Jinja não re-escapa — sem
`|safe` no template). Cobre negrito, títulos, listas, citação, código,
links http/https e a recusa de HTML/link malicioso (XSS).
"""

import re

from athenai.gui.main import _escape_html, renderizar_com_rollback, renderizar_markdown


def test_escapa_html_antes_de_qualquer_transformacao():
    saida = str(renderizar_markdown("<script>alert('x')</script>"))
    assert "<script>" not in saida
    assert "&lt;script&gt;" in saida


def test_devolve_markup_para_o_jinja_nao_re_escapar():
    from markupsafe import Markup

    saida = renderizar_markdown("**forte**")
    assert isinstance(saida, Markup)
    assert "<strong>forte</strong>" in str(saida)
    # o Jinja imprime Markup sem escapar de novo
    assert "&lt;strong&gt;" not in str(saida)


def test_negrito_e_itaulico_inline():
    saida = str(renderizar_markdown("tem **negrito** e *italico* aqui"))
    assert "<strong>negrito</strong>" in saida
    assert "<em>italico</em>" in saida


def test_titulos_listas_e_citacao():
    texto = "### Título\n\n- item a\n- item b\n\n1. um\n2. dois\n\n> citação"
    saida = str(renderizar_markdown(texto))
    assert "<h3>Título</h3>" in saida
    assert "<ul><li>item a</li><li>item b</li></ul>" in saida
    assert "<ol><li>um</li><li>dois</li></ol>" in saida
    assert "<blockquote>citação</blockquote>" in saida


def test_codigo_em_bloco_nao_vira_negrito_e_escapa():
    texto = "`x` e ```\nif a < b:\n    pass\n```"
    saida = str(renderizar_markdown(texto))
    assert "<code>x</code>" in saida
    assert "<pre><code>" in saida
    assert "a &lt; b" in saida
    assert "<strong>" not in saida.split("<pre>")[1]


def test_link_http_vira_ancora_e_javascript_nao():
    boa = str(renderizar_markdown("[site](https://exemplo.com/a?b=1&c=2)"))
    assert '<a href="https://exemplo.com/a?b=1&amp;c=2"' in boa

    ruim = str(renderizar_markdown("[clique](javascript:alert(1))"))
    assert "<a href=\"javascript" not in ruim
    assert "javascript:alert(1)" in ruim  # fica como texto, sem link


def test_aspas_na_url_nao_quebram_o_atributo():
    saida = str(renderizar_markdown('[x](https://ex.com/a"onmouseover="alert(1))'))
    assert "&quot;" in saida  # aspas da URL viraram entidade
    assert 'a"onmouseover="' not in saida  # nada de aspa crua dentro do href
    assert saida.count("<a ") == 1  # um único atributo href aberto/fechado


def test_quebra_de_linha_dentro_do_negrito_e_um_so_elemento():
    saida = str(renderizar_markdown("**uma\nlinha**"))
    assert "<strong>uma<br>linha</strong>" in saida


def test_rollback_nunca_lanca_e_devolve_seguro():
    assert str(renderizar_com_rollback("a\n<b>")) == "<p>a<br>&lt;b&gt;</p>"
    assert str(renderizar_com_rollback("")) == ""


def test_nenhuma_entrada_produz_tag_viva():
    casos = [
        "<img src=x onerror=alert(1)>",
        "<iframe src=evil></iframe>",
        '<a href="https://x" onclick="evil()">x</a>',
        "**<b>negrito</b>**",
        "> <script>bad()</script>",
    ]
    for caso in casos:
        saida = str(renderizar_markdown(caso))
        assert re.search(r"<(script|iframe|img|onclick)\b", saida, re.I) is None, caso
