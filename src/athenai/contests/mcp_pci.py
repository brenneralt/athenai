"""Cliente MCP fino para descoberta de provas no PCI Concursos (R11, pós-freeze 20/12/2026).

Conecta a https://mcp.pciconcursos.com.br/mcp via JSON-RPC 2.0,
chama `pesquisar_provas(termo)` e retorna lista de resultados com
descrição + link da página do PCI. Sem scraping, sem download automático.
O usuário baixa o PDF manualmente e importa via importadores atuais.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from typing import Any
from urllib.request import Request, urlopen
from urllib.error import URLError, HTTPError


MCP_ENDPOINT = "https://mcp.pciconcursos.com.br/mcp"
MCP_PROTOCOL_VERSION = "2025-06-18"


@dataclass(frozen=True)
class ProvaPCI:
    """Resultado de descoberta de prova no PCI (apenas metadados + link)."""
    descricao: str
    url_pagina: str
    # Campos opcionais que podem vir do servidor
    banca: str | None = None
    orgao: str | None = None
    cargo: str | None = None
    ano: int | None = None


class MCPPCIError(Exception):
    """Erro de comunicação com o servidor MCP do PCI."""
    pass


class MCPClient:
    """Cliente MCP fino para descoberta de provas (R11)."""

    def __init__(self, endpoint: str = MCP_ENDPOINT, timeout: int = 30):
        self.endpoint = endpoint
        self.timeout = timeout
        self._initialized = False
        self._request_id = 0

    def _next_id(self) -> int:
        self._request_id += 1
        return self._request_id

    def _post(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Envia JSON-RPC POST e retorna resposta parseada."""
        data = json.dumps(payload).encode("utf-8")
        req = Request(
            self.endpoint,
            data=data,
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
                "MCP-Protocol-Version": MCP_PROTOCOL_VERSION,
            },
            method="POST",
        )
        try:
            with urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8")
        except HTTPError as e:
            raise MCPPCIError(f"HTTP {e.code}: {e.read().decode('utf-8', 'ignore')}")
        except URLError as e:
            raise MCPPCIError(f"Erro de conexão: {e.reason}")

        # Resposta pode ser JSON único ou múltiplas linhas (SSE)
        # MCP sobre HTTP costuma retornar JSON puro ou NDJSON
        for line in raw.strip().split("\n"):
            line = line.strip()
            if not line or line.startswith(":"):
                continue
            if line.startswith("data: "):
                line = line[6:]
            try:
                parsed = json.loads(line)
                if "result" in parsed or "error" in parsed:
                    return parsed
            except json.JSONDecodeError:
                continue
        raise MCPPCIError(f"Resposta inválida do MCP: {raw[:200]}")

    def initialize(self) -> dict[str, Any]:
        """Handshake MCP: inicializa a sessão."""
        if self._initialized:
            return {"status": "already_initialized"}

        payload = {
            "jsonrpc": "2.0",
            "id": self._next_id(),
            "method": "initialize",
            "params": {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "athenai", "version": "0.1.0"},
            },
        }
        resp = self._post(payload)
        if "error" in resp:
            raise MCPPCIError(f"initialize falhou: {resp['error']}")
        self._initialized = True
        return resp.get("result", {})

    def pesquisar_provas(self, termo: str) -> list[ProvaPCI]:
        """Busca provas no PCI via MCP. Retorna lista de ProvaPCI (descrição + link).

        R11: apenas descoberta. O usuário baixa o PDF manualmente pelo link
        e importa via importadores atuais (questions/importador.py).
        """
        if not self._initialized:
            self.initialize()

        payload = {
            "jsonrpc": "2.0",
            "id": self._next_id(),
            "method": "tools/call",
            "params": {
                "name": "pesquisar_provas",
                "arguments": {"termo": termo},
            },
        }
        resp = self._post(payload)
        if "error" in resp:
            raise MCPPCIError(f"pesquisar_provas falhou: {resp['error']}")

        result = resp.get("result", {})
        content = result.get("content", [])
        provas: list[ProvaPCI] = []

        for item in content:
            if item.get("type") == "text":
                # O servidor retorna JSON em texto; tentar parsear
                try:
                    data = json.loads(item["text"])
                    if isinstance(data, list):
                        for p in data:
                            provas.append(ProvaPCI(
                                descricao=p.get("descricao", ""),
                                url_pagina=p.get("url_pagina", p.get("link", "")),
                                banca=p.get("banca"),
                                orgao=p.get("orgao"),
                                cargo=p.get("cargo"),
                                ano=p.get("ano"),
                            ))
                    elif isinstance(data, dict):
                        provas.append(ProvaPCI(
                            descricao=data.get("descricao", ""),
                            url_pagina=data.get("url_pagina", data.get("link", "")),
                            banca=data.get("banca"),
                            orgao=data.get("orgao"),
                            cargo=data.get("cargo"),
                            ano=data.get("ano"),
                        ))
                except json.JSONDecodeError:
                    # Texto não-JSON: usar como descrição bruta
                    provas.append(ProvaPCI(descricao=item["text"], url_pagina=""))

        return provas


def pesquisar_provas_pci(termo: str, *, endpoint: str = MCP_ENDPOINT) -> list[ProvaPCI]:
    """Função de conveniência: cria cliente, inicializa e busca provas."""
    client = MCPClient(endpoint=endpoint)
    client.initialize()
    return client.pesquisar_provas(termo)


# Exemplo de uso (CLI futuro):
#   python -m athenai.contests.mcp_pci "IBGE 2027"
if __name__ == "__main__":
    import sys
    termo = " ".join(sys.argv[1:]) if len(sys.argv) > 1 else "IBGE 2024"
    print(f"Buscando provas PCI para: {termo}")
    try:
        provas = pesquisar_provas_pci(termo)
        for i, p in enumerate(provas, 1):
            print(f"\n{i}. {p.descricao}")
            print(f"   Link: {p.url_pagina}")
            if p.banca:
                print(f"   Banca: {p.banca}")
            if p.orgao:
                print(f"   Órgão: {p.orgao}")
            if p.cargo:
                print(f"   Cargo: {p.cargo}")
            if p.ano:
                print(f"   Ano: {p.ano}")
    except MCPPCIError as e:
        print(f"Erro: {e}", file=sys.stderr)
        sys.exit(1)