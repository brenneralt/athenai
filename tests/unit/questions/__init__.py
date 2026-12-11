"""Pacote de testes unitários do módulo `questions`.

`__init__.py` existe para que `test_professor.py` aqui tenha nome de módulo
distinto de `tests/unit/test_professor.py` (mesmo basename, pacotes
diferentes) — sem isso o pytest falha com "import file mismatch" na suíte
completa.
"""
