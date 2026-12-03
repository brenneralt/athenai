"""Testes unitários para menções @ no Professor (ADR-006 item 5).

Validação e resolução de fontes_json para document_ids.
"""

from __future__ import annotations

import json
import pytest

from athenai.gui.main import _resolver_fontes_json


class TestResolverFontesJson:
    """Testes para _resolver_fontes_json."""

    def test_json_invalido_retorna_erro(self):
        """JSON malformado deve retornar erro."""
        doc_ids, erro = _resolver_fontes_json("{invalid}")
        assert doc_ids is None
        assert "fontes_json inválido" in erro

    def test_nao_eh_array_retorna_erro(self):
        """Objeto JSON que não é array deve retornar erro."""
        doc_ids, erro = _resolver_fontes_json('{"tipo": "document", "id": 1}')
        assert doc_ids is None
        assert "fontes_json deve ser um array" in erro

    def test_array_vazio_retorna_none(self):
        """Array vazio retorna (None, None) - nenhuma fonte selecionada."""
        doc_ids, erro = _resolver_fontes_json("[]")
        assert doc_ids is None
        assert erro is None

    def test_string_vazia_retorna_none(self):
        """String vazia retorna (None, None) - nenhuma fonte selecionada."""
        doc_ids, erro = _resolver_fontes_json("")
        assert doc_ids is None
        assert erro is None

    def test_tipo_invalido_retorna_erro(self):
        """Tipo desconhecido deve retornar erro."""
        doc_ids, erro = _resolver_fontes_json('[{"tipo": "invalido", "id": 1}]')
        assert doc_ids is None
        assert "tipo inválido" in erro

    def test_id_invalido_retorna_erro(self):
        """ID não inteiro ou <= 0 deve retornar erro."""
        doc_ids, erro = _resolver_fontes_json('[{"tipo": "document", "id": "abc"}]')
        assert doc_ids is None
        assert "id inválido" in erro

        doc_ids, erro = _resolver_fontes_json('[{"tipo": "document", "id": 0}]')
        assert doc_ids is None
        assert "id inválido" in erro

        doc_ids, erro = _resolver_fontes_json('[{"tipo": "document", "id": -1}]')
        assert doc_ids is None
        assert "id inválido" in erro

    def test_objeto_invalido_no_array_retorna_erro(self):
        """Item do array que não é objeto deve retornar erro."""
        doc_ids, erro = _resolver_fontes_json('[1, 2, 3]')
        assert doc_ids is None
        assert "deve ser objeto" in erro

    def test_documento_direto_adiciona_id(self):
        """Tipo 'document' adiciona o ID diretamente (sem validação de existência)."""
        doc_ids, erro = _resolver_fontes_json('[{"tipo": "document", "id": 42}]')
        assert erro is None
        assert doc_ids == [42]

    def test_multiplas_fontes_documento(self):
        """Múltiplos documentos devem ser combinados e ordenados."""
        fontes = [
            {"tipo": "document", "id": 3},
            {"tipo": "document", "id": 1},
            {"tipo": "document", "id": 2},
        ]
        doc_ids, erro = _resolver_fontes_json(json.dumps(fontes))
        assert erro is None
        assert doc_ids == [1, 2, 3]

    def test_duplicatas_sao_removidas(self):
        """IDs duplicados devem ser removidos."""
        fontes = [
            {"tipo": "document", "id": 1},
            {"tipo": "document", "id": 1},
            {"tipo": "notice_version", "id": 1},  # mesmo ID mas tipo diferente
        ]
        doc_ids, erro = _resolver_fontes_json(json.dumps(fontes))
        assert erro is None
        # Como o notice_version não resolve (sem docs), só o document 1 permanece
        assert doc_ids == [1]

    def test_tipos_validos_sao_aceitos(self):
        """Os três tipos válidos devem ser aceitos na validação."""
        for tipo in ("document", "notice_version", "cargo_track"):
            doc_ids, erro = _resolver_fontes_json(f'[{{"tipo": "{tipo}", "id": 1}}]')
            assert erro is None, f"Tipo {tipo} deveria ser válido"


class TestResolverFontesJsonIntegracao:
    """Testes que dependem de CLI/mock - marcados como integração leve."""

    # Estes testes seriam executados com mocks do run_cli
    # Por enquanto testamos apenas a validação sintática acima
    pass