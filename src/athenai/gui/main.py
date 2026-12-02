"""AthenAI GUI — interface web local (FastAPI + HTMX).

Camada fina: cada endpoint monta e executa o subcomando `athenai` correspondente
via subprocess e devolve o resultado (stdout/stderr) para o HTMX renderizar.
Não reimplementa regras de negócio — o CLI é a única fonte de verdade.

Regras desta camada (GEMINI 4.7, 16.4):
- nada de dado fictício: o Dashboard lê `athenai resumo` (contagens reais);
- o Professor fala `athenai professor conversar --json` (Knowledge Engine +
  Model Gateway) e mostra erro claro quando não há provedor;
- assets são locais (sem CDN) e a página funciona sem JavaScript.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

app = FastAPI(title="AthenAI GUI", version="0.4.0")

BASE_DIR = Path(__file__).parent
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")

# Banco efetivo da interface: fixado uma vez para que os subprocessos
# `athenai ...` usem exatamente o mesmo arquivo que a interface lê.
try:
    from athenai.core.config import Settings

    _DB_PATH = str(Settings.from_env().db_path)
except Exception:  # pragma: no cover - defesa
    _DB_PATH = ""


def _comando_athenai() -> list[str]:
    """Executa o MESMO código da interface.

    Evita o erro clássico de a interface (código novo) chamar um binário antigo
    do PATH que ainda não conhece o subcomando. Em build PyInstaller o próprio
    executável é o CLI.
    """
    if getattr(sys, "frozen", False):
        return [sys.executable]
    ao_lado = Path(sys.executable).with_name("athenai")
    if ao_lado.exists():
        return [str(ao_lado)]
    return ["athenai"]


def run_cli(args: list[str], timeout: int = 120) -> dict[str, Any]:
    """Executa o comando `athenai` e devolve exit_code/stdout/stderr.

    `timeout` sobe para importações com extração (PDF grande + LLM), onde
    120 s não bastam; o estado continua honesto: estourou = erro claro.
    """
    env = os.environ.copy()
    if _DB_PATH:
        env.setdefault("ATHENAI_DB_PATH", _DB_PATH)
    try:
        result = subprocess.run(
            [*_comando_athenai(), *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
        )
        return {
            "exit_code": result.returncode,
            "stdout": result.stdout,
            "stderr": result.stderr,
            "success": result.returncode == 0,
        }
    except subprocess.TimeoutExpired:
        return {"exit_code": -1, "stdout": "", "stderr": f"Timeout ({timeout}s)", "success": False}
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


def cmd_result(result: dict[str, Any]) -> HTMLResponse:
    """Fragmento HTML (para o HTMX injetar no alvo)."""
    body = _escape_html(_texto(result))
    ok = result["success"]
    html = (
        f'<div class="saida-status {"ok" if ok else "erro"}">'
        f'{"concluído" if ok else "falhou"} (exit {result["exit_code"]})</div>'
        f'<pre class="saida">{body}</pre>'
    )
    return HTMLResponse(content=html)


def _resumo() -> dict[str, Any]:
    """Estado real consolidado pelo CLI `athenai resumo` (somente leitura)."""
    result = run_cli(["resumo"])
    if result["stdout"].strip():
        try:
            return json.loads(result["stdout"])
        except json.JSONDecodeError:
            pass
    return {"erros": [_texto(result)]}


# ===== Dashboard =====

@app.get("/", response_class=HTMLResponse)
async def dashboard(request: Request):
    return templates.TemplateResponse(
        request,
        "dashboard.html",
        {"r": _resumo()},
    )


# ===== Professor (conversa real: Knowledge Engine + Model Gateway) =====

_MAX_PERGUNTA = 4000
_MAX_HISTORICO = 12


def _pagina_professor(
    request: Request,
    mensagens: list[dict[str, Any]],
    *,
    r: dict[str, Any] | None = None,
    pergunta: str = "",
    disciplina: str = "",
    edital: str = "",
) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "professor.html",
        {
            "r": r if r is not None else _resumo(),
            "mensagens": mensagens,
            "pergunta": pergunta,
            "disciplina": disciplina,
            "edital": edital,
        },
    )


def _parse_historico(bruto: str) -> list[dict[str, str]]:
    """Histórico enviado pela página: JSON [{papel, texto}], sempre truncado."""
    if not bruto:
        return []
    try:
        dados = json.loads(bruto)
    except (json.JSONDecodeError, TypeError):
        return []
    if not isinstance(dados, list):
        return []
    limpo: list[dict[str, str]] = []
    for item in dados[-_MAX_HISTORICO:]:
        if not isinstance(item, dict):
            continue
        papel = item.get("papel")
        texto = item.get("texto")
        if papel in ("aluno", "professor") and isinstance(texto, str) and texto.strip():
            limpo.append({"papel": papel, "texto": texto.strip()[:800]})
    return limpo


@app.get("/professor", response_class=HTMLResponse)
async def professor_page(request: Request):
    return _pagina_professor(request, [])


@app.post("/professor/conversar")
async def professor_conversar(
    request: Request,
    pergunta: str = Form(""),
    sugestao: str = Form(""),
    disciplina: str = Form(""),
    edital: str = Form(""),
    historico: str = Form(""),
):
    texto = (pergunta or "").strip() or (sugestao or "").strip()
    texto = texto[:_MAX_PERGUNTA]
    disciplina = (disciplina or "").strip()[:120]
    edital = (edital or "").strip()[:80]
    historico_limpo = _parse_historico(historico)

    args = ["professor", "conversar", texto, "--json"]
    if disciplina:
        args += ["--disciplina", disciplina]
    if edital:
        args += ["--edital", edital]
    if historico_limpo:
        args += ["--historico", json.dumps(historico_limpo, ensure_ascii=False)]

    result = run_cli(args)

    dados: dict[str, Any] | None = None
    if result["stdout"].strip():
        try:
            parsed = json.loads(result["stdout"])
            if isinstance(parsed, dict):
                dados = parsed
        except json.JSONDecodeError:
            dados = None
    if dados is None:
        # O CLI avisa falha por exit != 0; sem JSON utilizável mostramos o motivo.
        dados = {
            "pergunta": texto,
            "resposta": _texto(result),
            "status": "erro" if not result["success"] else "sem_documentos",
            "fontes": [],
            "consultou_documentos": False,
            "provedor": None,
            "modelo": None,
            "tokens": 0,
            "latencia_ms": 0,
            "detalhe": None,
        }

    mensagens = historico_limpo + [
        {"papel": "aluno", "texto": texto},
        {"papel": "professor", "texto": dados.get("resposta", ""), "resp": dados},
    ]

    # Página com HTMX: fragmento para anexar na conversa.
    if (request.headers.get("hx-request") or "").lower() == "true":
        partes = [
            templates.get_template("_mensagem.html").render({"m": m})
            for m in mensagens[-2:]
        ]
        return HTMLResponse(content="".join(partes))

    # Sem JavaScript: submissão nativa → página completa com a conversa.
    return _pagina_professor(
        request,
        mensagens,
        pergunta="",
        disciplina=disciplina,
        edital=edital,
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


@app.post("/questoes/desempenho")
async def questoes_desempenho():
    return cmd_result(run_cli(["questoes", "desempenho"]))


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
    return templates.TemplateResponse(request, "plano.html", {"r": _resumo()})


@app.post("/plano/gerar")
async def plano_gerar(
    edital_chave: str = Form(...),
    versao: int | None = Form(None),
    com_conhecimento: bool = Form(False),
):
    # `plano` não tem --horas no CLI; horas vêm do perfil/entrevista.
    args = ["plano", edital_chave]
    if versao is not None:
        args += ["--versao", str(versao)]
    if com_conhecimento:
        args.append("--com-conhecimento")
    return cmd_result(run_cli(args))


# ===== Conhecimento =====

@app.get("/conhecimento", response_class=HTMLResponse)
async def conhecimento_page(request: Request):
    return templates.TemplateResponse(request, "conhecimento.html", {"r": _resumo()})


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


# ===== Editais e Trilhas (ADR-006) =====

def _lista_editais() -> tuple[list[dict[str, Any]], str | None]:
    """Lista real de editais (`athenai edital listar --json`)."""
    result = run_cli(["edital", "listar", "--json"])
    saida = result["stdout"].strip()
    if not saida:
        return [], None if result["success"] else _texto(result)
    try:
        dados = json.loads(saida)
    except json.JSONDecodeError:
        return [], f"saída ilegível do CLI: {saida[:200]}"
    return (dados if isinstance(dados, list) else []), None


def _detalhe_editais(chave: str) -> tuple[dict[str, Any] | None, str | None]:
    """Detalhe de um edital (`athenai edital mostrar <chave> --json`)."""
    result = run_cli(["edital", "mostrar", chave, "--json"])
    saida = result["stdout"].strip()
    if not saida:
        return None, _texto(result)
    try:
        dados = json.loads(saida)
    except json.JSONDecodeError:
        return None, f"saída ilegível do CLI: {saida[:200]}"
    return (dados if isinstance(dados, dict) else None), None


def _contexto_editais(aviso: tuple[str, str] | None = None) -> dict[str, Any]:
    """Contexto do fragmento/lista: dados reais + aviso opcional (linha a linha)."""
    lista, erro = _lista_editais()
    contexto: dict[str, Any] = {"lista": lista, "aviso": aviso}
    if erro:
        contexto["erro"] = erro
    return contexto


def _rotulo_edital(dados: dict[str, Any]) -> str:
    """Rótulo exibido: a identificação dada pelo usuário, nunca um ID numérico."""
    return dados.get("identificacao") or dados.get("chave") or "(sem identificação)"


@app.get("/editais", response_class=HTMLResponse)
async def editais_page(request: Request):
    return templates.TemplateResponse(request, "editais.html", _contexto_editais())


@app.post("/editais/upload")
def editais_upload(
    request: Request,
    arquivo: UploadFile = File(...),
    identificacao: str = Form(""),
):
    """Envia o PDF: validação + gravação + importação + acervo + extração.

    A interface só orquestra: as regras ficam em `editais.storage` e no CLI
    `athenai edital importar` (única fonte de verdade).
    """
    rotulo = (identificacao or "").strip()
    if not rotulo:
        aviso = (
            "erro",
            "Informe uma identificação para o edital (ex.: IBGE — Recenseador 2026).",
        )
        return templates.TemplateResponse(
            request, "_editais_lista.html", _contexto_editais(aviso)
        )

    from athenai.editais import storage as storage_editais

    try:
        salvo = storage_editais.salvar_pdf(
            arquivo.file,
            arquivo.filename or "",
            content_type=arquivo.content_type,
        )
    except storage_editais.ErroUpload as erro:
        return templates.TemplateResponse(
            request, "_editais_lista.html", _contexto_editais(("erro", str(erro)))
        )

    result = run_cli(
        [
            "edital", "importar", str(salvo.caminho),
            "--identificacao", rotulo,
            "--nome-original", salvo.nome_original,
            "--conhecimento",
            "--extrair",
        ],
        timeout=300,
    )
    texto = _texto(result)
    aviso = ("ok", texto) if result["success"] else ("erro", texto)
    return templates.TemplateResponse(
        request, "_editais_lista.html", _contexto_editais(aviso)
    )


@app.get("/editais/{chave}", response_class=HTMLResponse)
async def editais_detalhe(request: Request, chave: str):
    dados, erro = _detalhe_editais(chave)
    return templates.TemplateResponse(
        request,
        "editais_detalhe.html",
        {"chave": chave, "dados": dados, "erro": erro},
    )


@app.post("/editais/{chave}/extrair")
def editais_extrair(request: Request, chave: str):
    """Tenta de novo a extração estruturada (falha de provedor, PDF novo)."""
    result = run_cli(["edital", "extrair", chave], timeout=300)
    corpo = cmd_result(result).body.decode("utf-8")
    corpo += (
        '<p style="margin-top:var(--s-3)"><a class="btn btn-sm btn-outline-primary" '
        f'href="/editais/{_escape_html(chave)}">Atualizar estado</a></p>'
    )
    return HTMLResponse(content=corpo)


def _campos_revisao(chave: str) -> tuple[dict[str, Any] | None, str | None]:
    """Campos críticos com estado (`athenai edital revisar --listar --json`)."""
    result = run_cli(["edital", "revisar", chave, "--listar", "--json"])
    saida = result["stdout"].strip()
    if not saida:
        return None, _texto(result)
    try:
        dados = json.loads(saida)
    except json.JSONDecodeError:
        return None, f"saída ilegível do CLI: {saida[:200]}"
    return (dados if isinstance(dados, dict) else None), None


def _contexto_revisao(
    chave: str, aviso: tuple[str, str] | None = None
) -> dict[str, Any]:
    """Contexto do fragmento de revisão: dados reais + aviso opcional."""
    dados, erro = _campos_revisao(chave)
    contexto: dict[str, Any] = {"chave": chave, "dados": dados, "aviso": aviso}
    if erro:
        contexto["erro"] = erro
    return contexto


@app.get("/editais/{chave}/revisar", response_class=HTMLResponse)
async def editais_revisao_page(request: Request, chave: str):
    """Revisão humana lado a lado — a interface só apresenta; o CLI decide."""
    detalhe, _ = _detalhe_editais(chave)
    contexto = _contexto_revisao(chave)
    contexto["rotulo"] = _rotulo_edital(detalhe) if detalhe else chave
    return templates.TemplateResponse(request, "editais_revisao.html", contexto)


@app.post("/editais/{chave}/revisar/campo")
def editais_revisao_campo(
    request: Request,
    chave: str,
    caminho: str = Form(...),
    acao: str = Form(...),
    valor: str = Form(""),
):
    """Confirma ou corrige um campo crítico (CLI é a fonte de verdade)."""
    if acao == "confirmar":
        args = ["edital", "revisar", chave, "--confirmar", caminho, "--nao-interativo"]
    elif acao == "corrigir":
        correcao = json.dumps({caminho: valor}, ensure_ascii=False)
        args = ["edital", "revisar", chave, "--correcoes", correcao, "--nao-interativo"]
    else:
        return templates.TemplateResponse(
            request,
            "_revisao_campos.html",
            _contexto_revisao(chave, ("erro", f"Ação desconhecida: {acao}")),
        )
    result = run_cli(args)
    texto = _texto(result)
    aviso = ("ok", texto) if result["success"] else ("erro", texto)
    return templates.TemplateResponse(
        request, "_revisao_campos.html", _contexto_revisao(chave, aviso)
    )


@app.post("/editais/{chave}/revisar/finalizar")
def editais_revisao_finalizar(request: Request, chave: str):
    """Materializa Position/Requirement só com revisão completa (GEMINI 9.2)."""
    result = run_cli(["edital", "revisar", chave, "--finalizar", "--nao-interativo"])
    texto = _texto(result)
    aviso = ("ok", texto) if result["success"] else ("erro", texto)
    return templates.TemplateResponse(
        request, "_revisao_campos.html", _contexto_revisao(chave, aviso)
    )


# ===== Config =====

@app.get("/config", response_class=HTMLResponse)
async def config_page(request: Request):
    return templates.TemplateResponse(request, "config.html", {"r": _resumo()})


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
    return HTMLResponse(content=f'<pre class="saida">{_escape_html(body)}</pre>')


@app.get("/health")
async def health():
    return {"status": "ok", "service": "athenai-gui"}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)
