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
        """IDs duplicados devem ser removidos na seleção individual."""
        fontes = [
            {"tipo": "document", "id": 1},
            {"tipo": "document", "id": 1},
            {"tipo": "document", "id": 1},
        ]
        doc_ids, erro = _resolver_fontes_json(json.dumps(fontes))
        assert erro is None
        assert doc_ids == [1]

    def test_tipos_validos_sao_aceitos(self):
        """Os três tipos válidos devem ser aceitos na validação."""
        for tipo in ("document", "notice_version", "cargo_track"):
            doc_ids, erro = _resolver_fontes_json(f'[{{"tipo": "{tipo}", "id": 1}}]')
            assert erro is None, f"Tipo {tipo} deveria ser válido"


class TestSemanticaInterseccao:
    """Opção A (ADR-007): filtros restritivos, documentos em união.

    Regra: D_final = (∩ filtros) ∩ (∪ documentos_marcados).
    Interseção vazia → [] (sem fallback global).
    """

    def test_filtros_sao_interseccionados(self, monkeypatch):
        """Dois filtros restritivos: só documentos em comum permanecem."""
        # Filtro 1 (professor) resolve docs {1, 2}; filtro 2 (edital) resolve {2, 3}
        respostas = [
            {
                "success": True,
                "stdout": json.dumps(
                    {"id": 1, "documentos_vinculados": [1, 2]}
                ),
            },
            {
                "success": True,
                "stdout": json.dumps([{"id": 2}, {"id": 3}]),
            },
        ]
        chamadas = {"n": 0}

        def fake_run_cli(args, timeout=120):
            r = respostas[chamadas["n"]]
            chamadas["n"] += 1
            return r

        from athenai.gui import main as gui_main

        monkeypatch.setattr(gui_main, "run_cli", fake_run_cli)

        fontes = [
            {"tipo": "professor", "id": 1},
            {"tipo": "notice_version", "id": 2},
        ]
        doc_ids, erro = _resolver_fontes_json(json.dumps(fontes))
        assert erro is None
        # Interseção: {1, 2} ∩ {2, 3} = {2}
        assert doc_ids == [2]

    def test_filtros_disjuntos_geram_interseccao_vazia(self, monkeypatch):
        """Filtros sem documentos em comum → [] (nunca união, nunca global)."""
        respostas = [
            {"success": True, "stdout": json.dumps({"id": 1, "documentos_vinculados": [1]})},
            {"success": True, "stdout": json.dumps([{"id": 99}])},
        ]
        chamadas = {"n": 0}

        def fake_run_cli(args, timeout=120):
            r = respostas[chamadas["n"]]
            chamadas["n"] += 1
            return r

        from athenai.gui import main as gui_main

        monkeypatch.setattr(gui_main, "run_cli", fake_run_cli)

        fontes = [
            {"tipo": "professor", "id": 1},
            {"tipo": "notice_version", "id": 2},
        ]
        doc_ids, erro = _resolver_fontes_json(json.dumps(fontes))
        assert erro is None
        # Interseção vazia: lista vazia sinaliza "escopo sem documentos"
        assert doc_ids == []

    def test_selecao_individual_e_uniao(self):
        """Vários documentos marcados: união (seleção múltipla do usuário)."""
        fontes = [
            {"tipo": "document", "id": 5},
            {"tipo": "document", "id": 2},
            {"tipo": "document", "id": 7},
        ]
        doc_ids, erro = _resolver_fontes_json(json.dumps(fontes))
        assert erro is None
        assert doc_ids == [2, 5, 7]

    def test_filtro_e_selecao_interseccionam(self, monkeypatch):
        """Filtro ∩ seleção individual: documento fora do filtro é descartado."""
        # Filtro professor resolve {1, 2}; usuário marca 2 e 99 → só 2
        resposta = {
            "success": True,
            "stdout": json.dumps({"id": 1, "documentos_vinculados": [1, 2]}),
        }
        from athenai.gui import main as gui_main

        monkeypatch.setattr(gui_main, "run_cli", lambda args, timeout=120: resposta)

        fontes = [
            {"tipo": "professor", "id": 1},
            {"tipo": "document", "id": 2},
            {"tipo": "document", "id": 99},
        ]
        doc_ids, erro = _resolver_fontes_json(json.dumps(fontes))
        assert erro is None
        assert doc_ids == [2]

    def test_filtro_sem_documentos_zera_interseccao(self, monkeypatch):
        """Filtro que não resolve nenhum documento zera o resultado final."""
        # Edital sem documentos vinculados → interseção vazia, sem global
        resposta = {"success": True, "stdout": json.dumps([])}
        from athenai.gui import main as gui_main

        monkeypatch.setattr(gui_main, "run_cli", lambda args, timeout=120: resposta)

        fontes = [
            {"tipo": "notice_version", "id": 1},
            {"tipo": "document", "id": 7},
        ]
        doc_ids, erro = _resolver_fontes_json(json.dumps(fontes))
        assert erro is None
        assert doc_ids == []


class TestResolverFontesJsonIntegracao:
    """Testes que dependem de CLI/mock - marcados como integração leve."""

    # Estes testes seriam executados com mocks do run_cli
    # Por enquanto testamos apenas a validação sintática acima
    pass