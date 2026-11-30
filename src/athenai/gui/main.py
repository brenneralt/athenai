"""AthenAI GUI — interface web local (FastAPI + HTMX).

Camada fina: cada endpoint monta e executa o subcomando `athenai` correspondente
via subprocess e devolve o resultado (stdout/stderr) para o HTMX renderizar.
Não reimplementa regras de negócio — o CLI é a única fonte de verdade.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

app = FastAPI(title="AthenAI GUI", version="0.4.0")

BASE_DIR = Path(__file__).parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")


def run_cli(args: list[str]) -> dict[str, Any]:
    """Executa o comando `athenai` e devolve exit_code/stdout/stderr."""
    try:
        result = subprocess.run(
            ["athenai", *args],
            capture_output=True,
            text=True,
            timeout=120,
        )
        return {
            "exit_code": result.returncode,
            "stdout": result.stdout,
            "stderr": result.stderr,
            "success": result.returncode == 0,
        }
    except subprocess.TimeoutExpired:
        return {"exit_code": -1, "stdout": "", "stderr": "Timeout (120s)", "success": False}
    except FileNotFoundError:
        return {"exit_code": -1, "stdout": "", "stderr": "Comando 'athenai' não encontrado no PATH", "success": False}
    except Exception as exc:  # pragma: no cover - defesa
        return {"exit_code": -1, "stdout": "", "stderr": str(exc), "success": False}


def _texto(result: dict[str, Any]) -> str:
    """Texto a exibir: stdout se houver, senão stderr."""
    return result["stdout"].strip() or result["stderr"].strip() or "(sem saída)"


def _escape_html(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def cmd_result(result: dict[str, Any]) -> JSONResponse:
    """Resposta HTML (fragmento) para o HTMX injetar no #*-result."""
    body = _escape_html(_texto(result))
    status = "ok" if result["success"] else "erro"
    cls = "text-success" if result["success"] else "text-danger"
    html = (
        f'<div class="small {cls} mb-1"><strong>{status}</strong> '
        f'(exit {result["exit_code"]})</div>'
        f"<pre class=\"mb-0\">{body}</pre>"
    )
    return HTMLResponse(content=html)


# ===== Dashboard =====

@app.get("/", response_class=HTMLResponse)
async def dashboard(request: Request):
    revisoes = run_cli(["questoes", "revisao", "--listar"])
    simulados = run_cli(["simulado", "listar"])
    return templates.TemplateResponse(
        request,
        "dashboard.html",
        {
            "revisoes": {"raw": _texto(revisoes) if revisoes["success"] else ""},
            "simulados": {"raw": _texto(simulados) if simulados["success"] else ""},
        },
    )


# ===== Simulados =====

@app.get("/simulado", response_class=HTMLResponse)
async def simulado_page(request: Request):
    lista = run_cli(["simulado", "listar"])
    return templates.TemplateResponse(
        request,
        "simulado.html",
        {"simulados": {"raw": _texto(lista) if lista["success"] else ""}},
    )


@app.post("/simulado/gerar")
async def simulado_gerar(
    edital_chave: str = Form(...),
    cargo: str = Form(...),
    nome: str = Form(...),
    disciplinas: str = Form("[]"),
    qtd: int = Form(10),
    seed: int | None = Form(None),
):
    # `simulado gerar` compõe a partir do edital; disciplinas/qtd são informativos
    # (o balanceamento vem do edital). nome é obrigatório no CLI.
    args = ["simulado", "gerar", edital_chave, cargo, nome]
    if seed is not None:
        args += ["--seed", str(seed)]
    return cmd_result(run_cli(args))


@app.post("/simulado/iniciar")
async def simulado_iniciar(simulado_id: int = Form(...)):
    return cmd_result(run_cli(["simulado", "iniciar", str(simulado_id)]))


@app.post("/simulado/responder")
async def simulado_responder(
    simulado_id: int = Form(...),
    ordem: int = Form(...),
    resposta: str = Form(...),
    tempo_segundos: int | None = Form(None),
    confianca: int | None = Form(None),
):
    args = ["simulado", "responder", str(simulado_id), str(ordem), resposta]
    if tempo_segundos is not None:
        args += ["--tempo", str(tempo_segundos)]
    if confianca is not None:
        args += ["--confianca", str(confianca)]
    return cmd_result(run_cli(args))


@app.post("/simulado/concluir")
async def simulado_concluir(simulado_id: int = Form(...)):
    return cmd_result(run_cli(["simulado", "concluir", str(simulado_id)]))


@app.post("/simulado/relatorio")
async def simulado_relatorio(simulado_id: int = Form(...)):
    return cmd_result(run_cli(["simulado", "relatorio", str(simulado_id)]))


# ===== Questões =====

@app.get("/questoes", response_class=HTMLResponse)
async def questoes_page(request: Request):
    desempenho = run_cli(["questoes", "desempenho"])
    return templates.TemplateResponse(
        request,
        "questoes.html",
        {"desempenho": {"raw": _texto(desempenho) if desempenho["success"] else ""}},
    )


@app.post("/questoes/importar")
async def questoes_importar(
    arquivo: str = Form(...),
    banca: str | None = Form(None),
    ano: int | None = Form(None),
    orgao: str | None = Form(None),
    cargo: str | None = Form(None),
):
    args = ["questoes", "importar", arquivo]
    if banca:
        args += ["--banca-default", banca]
    if ano is not None:
        args += ["--ano-default", str(ano)]
    if orgao:
        args += ["--orgao-default", orgao]
    if cargo:
        args += ["--cargo-default", cargo]
    return cmd_result(run_cli(args))


@app.post("/questoes/responder")
async def questoes_responder(
    questao_id: int = Form(...),
    resposta: str = Form(...),
    assistencia: str = Form("independente"),
    tempo: int | None = Form(None),
    confianca: int | None = Form(None),
):
    args = ["questoes", "responder", str(questao_id), resposta, "--assistencia", assistencia]
    if tempo is not None:
        args += ["--tempo", str(tempo)]
    if confianca is not None:
        args += ["--confianca", str(confianca)]
    return cmd_result(run_cli(args))


@app.post("/questoes/erro")
async def questoes_erro(
    attempt_id: int = Form(...),
    causa: str = Form(...),
    origem: str = Form("inferida"),
):
    return cmd_result(run_cli(["questoes", "erro", str(attempt_id), causa, "--origem", origem]))


@app.post("/questoes/revisao")
async def questoes_revisao(listar: bool = Form(True)):
    # O CLI usa --listar para listar pendentes.
    return cmd_result(run_cli(["questoes", "revisao", "--listar"]))


@app.post("/questoes/grafo")
async def questoes_grafo(exportar: bool = Form(False), fracos: bool = Form(False)):
    args = ["questoes", "grafo"]
    if exportar:
        args.append("--exportar")
    if fracos:
        args.append("--fracos")
    return cmd_result(run_cli(args))


@app.post("/questoes/professor")
async def questoes_professor(
    tipo: str = Form(...),
    disciplina: str = Form(...),
    assunto: str | None = Form(None),
    questao: int | None = Form(None),
    tipo_desafio: str | None = Form(None),
):
    args = ["questoes", "professor", tipo, "--disciplina", disciplina]
    if assunto:
        args += ["--assunto", assunto]
    if questao is not None:
        args += ["--questao", str(questao)]
    if tipo_desafio:
        args += ["--tipo-desafio", tipo_desafio]
    return cmd_result(run_cli(args))


# ===== Plano =====

@app.get("/plano", response_class=HTMLResponse)
async def plano_page(request: Request):
    return templates.TemplateResponse(request, "plano.html", {})


@app.post("/plano/gerar")
async def plano_gerar(
    edital_chave: str = Form(...),
    versao: int | None = Form(None),
    horas_semanais: float | None = Form(None),
    com_conhecimento: bool = Form(False),
):
    # `plano` não tem --horas no CLI; horas são derivadas do perfil/entrevista.
    args = ["plano", edital_chave]
    if versao is not None:
        args += ["--versao", str(versao)]
    if com_conhecimento:
        args.append("--com-conhecimento")
    return cmd_result(run_cli(args))


# ===== Conhecimento =====

@app.get("/conhecimento", response_class=HTMLResponse)
async def conhecimento_page(request: Request):
    return templates.TemplateResponse(request, "conhecimento.html", {})


@app.post("/conhecimento/importar")
async def conhecimento_importar(
    arquivo: str = Form(...),
    oportunidade: int | None = Form(None),
    edital: int | None = Form(None),
):
    args = ["conhecimento", "importar", arquivo]
    if oportunidade is not None:
        args += ["--oportunidade", str(oportunidade)]
    if edital is not None:
        args += ["--edital", str(edital)]
    return cmd_result(run_cli(args))


@app.post("/conhecimento/buscar")
async def conhecimento_buscar(
    query: str = Form(...),
    top_k: int = Form(10),
    oportunidade: int | None = Form(None),
):
    args = ["conhecimento", "buscar", query, "--limite", str(top_k)]
    if oportunidade is not None:
        args += ["--oportunidade", str(oportunidade)]
    return cmd_result(run_cli(args))


@app.post("/conhecimento/perguntar")
async def conhecimento_perguntar(
    query: str = Form(...),
    top_k: int = Form(5),
    oportunidade: int | None = Form(None),
):
    args = ["conhecimento", "perguntar", query, "--top-k", str(top_k)]
    if oportunidade is not None:
        args += ["--oportunidade", str(oportunidade)]
    return cmd_result(run_cli(args))


# ===== Config =====

@app.get("/config", response_class=HTMLResponse)
async def config_page(request: Request):
    return templates.TemplateResponse(request, "config.html", {})


@app.post("/config/testar")
async def config_testar(
    vault_path: str | None = Form(None),
    telegram_token: str | None = Form(None),
    telegram_chat: str | None = Form(None),
    gemini_key: str | None = Form(None),
):
    results: dict[str, Any] = {}
    if vault_path:
        r = run_cli(["vault", "exportar", "--vault", vault_path])
        results["vault"] = "ok" if r["success"] else _texto(r)
    if telegram_token and telegram_chat:
        results["telegram"] = "credenciais fornecidas (envio real requer monitor)"
    if gemini_key:
        results["gemini"] = "chave fornecida (validação real requer chamada API)"
    if not results:
        results["aviso"] = "nada para testar"
    body = "\n".join(f"{k}: {v}" for k, v in results.items())
    return HTMLResponse(content=f'<pre class="mb-0">{_escape_html(body)}</pre>')


@app.get("/health")
async def health():
    return {"status": "ok", "service": "athenai-gui"}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)