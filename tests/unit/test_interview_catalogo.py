"""Testes do catálogo da entrevista (GEMINI 5.2: blocos A–G, uma por vez)."""

from athenai.interview.catalogo import (
    BLOCOS,
    NOMES_BLOCOS,
    PERGUNTAS,
    perguntas_do_bloco,
    validar_catalogo,
)


def test_catalogo_valido():
    validar_catalogo()  # levanta AssertionError se houver duplicata/ lacuna


def test_blocos_completos_de_a_a_g():
    assert BLOCOS == ("A", "B", "C", "D", "E", "F", "G")
    assert set(NOMES_BLOCOS) == set(BLOCOS)
    for bloco in BLOCOS:
        assert perguntas_do_bloco(bloco), f"bloco {bloco} sem perguntas"


def test_perguntas_por_bloco_na_ordem():
    a1 = perguntas_do_bloco("A")[0]
    assert a1.id == "A1" and a1.chave == "objetivo.cargos"
    c = perguntas_do_bloco("C")
    assert [p.id for p in c] == ["C1", "C2", "C3", "C4", "C5", "C6"]
    # C2 (horas) antes de C3 (fim de semana) antes de C4 (horário)
    assert c[1].chave == "tempo.semana_horas"


def test_toda_pergunta_tem_chave_de_fato_e_texto_curto():
    for p in PERGUNTAS:
        assert p.chave and "." in p.chave
        assert "?" in p.texto, f"{p.id} sem pergunta: {p.texto}"
        assert len(p.texto) < 200, f"{p.id} longa demais (uma pergunta por vez, 5.2)"


def test_nenhuma_pergunta_sensivel_no_catalogo():
    """GEMINI 5.2: nunca perguntar saúde sem necessidade clara."""
    proibidos = ("saúde", "saude", "doença", "renda", "salário líquido", "filhos")
    for p in PERGUNTAS:
        texto = p.texto.lower()
        for termo in proibidos:
            assert termo not in texto, f"{p.id} toca em assunto sensível: {texto}"
