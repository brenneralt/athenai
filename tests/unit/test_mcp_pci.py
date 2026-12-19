"""Testes do cliente MCP PCI (R11) — sem rede, testa parsing de respostas."""

from unittest.mock import patch, MagicMock
import json

from athenai.contests.mcp_pci import (
    MCPClient,
    MCPPCIError,
    ProvaPCI,
    pesquisar_provas_pci,
)


class TestMCPClientParsing:
    """Testa parsing de respostas MCP sem chamadas de rede reais."""

    def test_parse_prova_list_json_no_text(self):
        client = MCPClient()
        # Simula resposta do MCP com content array contendo JSON em "text"
        mock_resp = {
            "jsonrpc": "2.0",
            "id": 1,
            "result": {
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps([
                            {"descricao": "IBGE 2027 - Analista", "url_pagina": "https://www.pciconcursos.com.br/prova/ibge-2027", "banca": "Cebraspe", "orgao": "IBGE", "cargo": "Analista", "ano": 2027},
                            {"descricao": "PF 2026 - Agente", "url_pagina": "https://www.pciconcursos.com.br/prova/pf-2026", "banca": "Cebraspe", "orgao": "PF", "cargo": "Agente", "ano": 2026},
                        ])
                    }
                ]
            }
        }
        with patch.object(client, "_post", return_value=mock_resp):
            provas = client.pesquisar_provas("IBGE")
        assert len(provas) == 2
        assert provas[0].descricao == "IBGE 2027 - Analista"
        assert provas[0].url_pagina == "https://www.pciconcursos.com.br/prova/ibge-2027"
        assert provas[0].banca == "Cebraspe"
        assert provas[0].orgao == "IBGE"
        assert provas[0].cargo == "Analista"
        assert provas[0].ano == 2027

    def test_parse_single_prova_dict(self):
        client = MCPClient()
        mock_resp = {
            "jsonrpc": "2.0",
            "id": 1,
            "result": {
                "content": [
                    {"type": "text", "text": json.dumps({"descricao": "IBGE 2027", "url_pagina": "https://pci.com/prova", "banca": "Cebraspe"})}
                ]
            }
        }
        with patch.object(client, "_post", return_value=mock_resp):
            provas = client.pesquisar_provas("IBGE")
        assert len(provas) == 1
        assert provas[0].descricao == "IBGE 2027"
        assert provas[0].banca == "Cebraspe"

    def test_parse_text_not_json(self):
        client = MCPClient()
        # Texto simples sem JSON - deve usar como descrição bruta
        mock_resp = {
            "jsonrpc": "2.0",
            "id": 1,
            "result": {
                "content": [
                    {"type": "text", "text": "IBGE 2027 - Analista (link: https://pci.com/prova)"}
                ]
            }
        }
        with patch.object(client, "_post", return_value=mock_resp):
            provas = client.pesquisar_provas("IBGE")
        assert len(provas) == 1
        assert "IBGE 2027" in provas[0].descricao
        assert provas[0].url_pagina == ""

    def test_mcp_error_raises(self):
        client = MCPClient()
        mock_resp = {"jsonrpc": "2.0", "id": 1, "error": {"code": -32601, "message": "Method not found"}}
        with patch.object(client, "_post", return_value=mock_resp):
            try:
                client.pesquisar_provas("IBGE")
                assert False, "deveria ter levantado"
            except MCPPCIError as e:
                assert "Method not found" in str(e)

    def test_initialize_called_once(self):
        client = MCPClient()
        mock_init = {"jsonrpc": "2.0", "id": 1, "result": {"serverInfo": {"name": "PCI", "version": "1.0.0"}}}
        mock_search = {
            "jsonrpc": "2.0",
            "id": 2,
            "result": {"content": [{"type": "text", "text": "[]"}]}  # lista vazia
        }
        with patch.object(client, "_post", side_effect=[mock_init, mock_search]) as mock_post:
            client.initialize()
            provas = client.pesquisar_provas("teste")
            assert provas == []
            # initialize chamado uma vez
            assert mock_post.call_count == 2

    def test_convenience_function(self):
        mock_resp = {
            "jsonrpc": "2.0",
            "id": 1,
            "result": {
                "content": [
                    {"type": "text", "text": json.dumps([{"descricao": "Teste", "url_pagina": "https://pci.com"}])}
                ]
            }
        }
        with patch("athenai.contests.mcp_pci.MCPClient._post", side_effect=[
            {"jsonrpc": "2.0", "id": 1, "result": {}},  # initialize
            mock_resp,  # pesquisar_provas
        ]):
            provas = pesquisar_provas_pci("teste")
        assert len(provas) == 1
        assert provas[0].descricao == "Teste"


class TestProvaPCIDataclass:
    """Testa o dataclass ProvaPCI."""

    def test_creation_with_all_fields(self):
        p = ProvaPCI(
            descricao="Teste",
            url_pagina="https://pci.com",
            banca="Cebraspe",
            orgao="IBGE",
            cargo="Analista",
            ano=2027,
        )
        assert p.descricao == "Teste"
        assert p.banca == "Cebraspe"
        assert p.ano == 2027

    def test_creation_minimal(self):
        p = ProvaPCI(descricao="Teste", url_pagina="https://pci.com")
        assert p.banca is None
        assert p.orgao is None
        assert p.cargo is None
        assert p.ano is None