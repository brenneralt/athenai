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


def _resolver_fontes_json(fontes_json: str) -> tuple[list[int] | None, str | None]:
    """Resolve fontes_json para lista de document_ids.

    Semântica (ADR-007, Opção A — menções cumulativas e restritivas):

    - Fontes-filtro (`professor`, `materia`, `notice_version`, `cargo_track`)
      são restritivas: cada uma resolve para um conjunto de documentos e os
      conjuntos são **interseccionados** entre si.
    - Documentos individuais (`document`) marcados na mesma pergunta formam
      uma seleção múltipla: são **união** entre si (o usuário marcou os
      arquivos que quer consultar).
    - Final: `(∩ filtros) ∩ (∪ documentos_marcados)`. Sem filtros, vale a
      união da seleção; sem seleção individual, vale a interseção dos filtros.
    - Interseção vazia retorna `[]` — o chamador responde "sem trechos na
      seleção", **sem** fallback para a biblioteca global.

    fontes_json: JSON array de objetos com tipos suportados:
    - {tipo: "document", id: int} - documento direto
    - {tipo: "notice_version", id: int} - edital (resolve para seus documentos)
    - {tipo: "cargo_track", id: int} - trilha (resolve para docs dos editais das posições confirmadas)
    - {tipo: "professor", id: int} - professor (resolve para seus documentos vinculados)
    - {tipo: "materia", id: int} - matéria via professor_id do professor ativo (resolve para docs de todos professores ativos da matéria)
    Retorna: (document_ids, erro) - erro é None se sucesso
    """
    if not fontes_json or not fontes_json.strip():
        return None, None

    try:
        fontes = json.loads(fontes_json)
    except json.JSONDecodeError as e:
        return None, f"fontes_json inválido: {e}"

    if not isinstance(fontes, list):
        return None, "fontes_json deve ser um array"

    if len(fontes) == 0:
        return None, None

    filtros: list[set[int]] = []
    selecao_individual: set[int] = set()

    for i, f in enumerate(fontes):
        if not isinstance(f, dict):
            return None, f"fonte[{i}]: deve ser objeto"
        tipo = f.get("tipo")
        id_val = f.get("id")
        if tipo not in ("document", "notice_version", "cargo_track", "professor", "materia"):
            return None, f"fonte[{i}]: tipo inválido '{tipo}' (use document|notice_version|cargo_track|professor|materia)"
        if not isinstance(id_val, int) or id_val <= 0:
            return None, f"fonte[{i}]: id inválido"

        if tipo == "document":
            # Seleção individual de arquivos: união entre si.
            selecao_individual.add(id_val)
            continue

        # Fontes-filtro: cada uma resolve para um conjunto restritivo.
        docs_da_fonte: set[int] = set()

        if tipo == "professor":
            # Resolver professor para seus documentos vinculados
            result = run_cli(["conhecimento", "professor", "mostrar", str(id_val), "--json"])
            if result["success"] and result["stdout"].strip():
                try:
                    prof = json.loads(result["stdout"])
                    if isinstance(prof, dict):
                        docs_vinculados = prof.get("documentos_vinculados", [])
                        for doc_id in docs_vinculados:
                            if isinstance(doc_id, int):
                                docs_da_fonte.add(doc_id)
                except json.JSONDecodeError:
                    pass
        elif tipo == "materia":
            # Resolver matéria: buscar todos professores ativos dessa matéria (via professor_id como referência)
            # Usamos o professor_id para buscar o professor e obter sua matéria, depois buscar todos ativos
            result = run_cli(["conhecimento", "professor", "mostrar", str(id_val), "--json"])
            if result["success"] and result["stdout"].strip():
                try:
                    prof = json.loads(result["stdout"])
                    if isinstance(prof, dict):
                        materia = prof.get("materia")
                        if materia:
                            # Buscar todos professores ativos dessa matéria
                            result2 = run_cli(["conhecimento", "professor", "listar", "--json", "--so-ativos", "--materia", materia])
                            if result2["success"] and result2["stdout"].strip():
                                try:
                                    professores = json.loads(result2["stdout"])
                                    if isinstance(professores, list):
                                        for p in professores:
                                            if isinstance(p, dict):
                                                docs_vinculados = p.get("documentos_vinculados", [])
                                                for doc_id in docs_vinculados:
                                                    if isinstance(doc_id, int):
                                                        docs_da_fonte.add(doc_id)
                                except json.JSONDecodeError:
                                    pass
                except json.JSONDecodeError:
                    pass
        elif tipo == "notice_version":
            # Resolver notice_version para seus documentos
            result = run_cli(["conhecimento", "listar", "--json", "--edital", str(id_val)])
            if result["success"] and result["stdout"].strip():
                try:
                    docs = json.loads(result["stdout"])
                    if isinstance(docs, list):
                        for d in docs:
                            if isinstance(d, dict) and isinstance(d.get("id"), int):
                                docs_da_fonte.add(d["id"])
                except json.JSONDecodeError:
                    pass
        elif tipo == "cargo_track":
            # Resolver cargo_track para documentos das posições confirmadas
            # 1. Buscar a trilha com posições
            result = run_cli(["trilha", "mostrar", str(id_val), "--json"])
            if result["success"] and result["stdout"].strip():
                try:
                    trilha = json.loads(result["stdout"])
                    if isinstance(trilha, dict):
                        posicoes = trilha.get("posicoes", [])
                        # Coletar chaves de edital das posições confirmadas
                        edital_chaves: set[str] = set()
                        for p in posicoes:
                            if isinstance(p, dict) and p.get("estado") == "confirmado":
                                edital_chave = p.get("edital")
                                if edital_chave:
                                    edital_chaves.add(str(edital_chave))

                        if edital_chaves:
                            # 2. Buscar todos os editais para mapear chave -> notice_version_id
                            result2 = run_cli(["edital", "listar", "--json"])
                            if result2["success"] and result2["stdout"].strip():
                                try:
                                    editais = json.loads(result2["stdout"])
                                    if isinstance(editais, list):
                                        edital_para_nv: dict[str, int] = {}
                                        for e in editais:
                                            if isinstance(e, dict):
                                                chave = e.get("chave") or e.get("identificacao")
                                                nv_id = e.get("id")
                                                if chave and nv_id:
                                                    edital_para_nv[str(chave)] = nv_id

                                        # 3. Para cada edital_chave, buscar documentos
                                        for chave in edital_chaves:
                                            nv_id = edital_para_nv.get(chave)
                                            if nv_id:
                                                result3 = run_cli(["conhecimento", "listar", "--json", "--edital", str(nv_id)])
                                                if result3["success"] and result3["stdout"].strip():
                                                    try:
                                                        docs = json.loads(result3["stdout"])
                                                        if isinstance(docs, list):
                                                            for d in docs:
                                                                if isinstance(d, dict) and isinstance(d.get("id"), int):
                                                                    docs_da_fonte.add(d["id"])
                                                    except json.JSONDecodeError:
                                                        pass
                                except json.JSONDecodeError:
                                    pass
                except json.JSONDecodeError:
                    pass

        filtros.append(docs_da_fonte)

    # Interseção dos filtros (cada menção-filtro restringe) …
    if filtros:
        resultado = set.intersection(*filtros)
        # … recortada pela seleção individual de arquivos, quando houver.
        if selecao_individual:
            resultado &= selecao_individual
    else:
        resultado = selecao_individual

    # Se o usuário selecionou fontes mas o conjunto final ficou vazio
    # (seleção sem documentos ou interseção incompatível), retorna lista
    # vazia (não None) para sinalizar "escopo sem documentos".
    # O chamador responde explicitamente — nunca busca global.
    return sorted(resultado), None


@app.post("/professor/conversar")
async def professor_conversar(
    request: Request,
    pergunta: str = Form(""),
    sugestao: str = Form(""),
    disciplina: str = Form(""),
    edital: str = Form(""),
    historico: str = Form(""),
    fontes_json: str = Form(""),
    professor_id: int = Form(None),  # Professor ativo (ADR-007)
):
    texto = (pergunta or "").strip() or (sugestao or "").strip()
    texto = texto[:_MAX_PERGUNTA]
    disciplina = (disciplina or "").strip()[:120]
    edital = (edital or "").strip()[:80]
    historico_limpo = _parse_historico(historico)

    # Menção @Professor no texto tem prioridade sobre o seletor: seleção
    # explícita sempre vale (ADR-007, Opção A — nunca ignorar silenciosamente).
    # Formato: @Professor <id> ou @Professor <nome>
    professor_id_ativo = professor_id
    import re

    _erro_mencao: str | None = None
    match = re.search(r'@Professor\s+(\d+)', texto)
    if match:
        professor_id_ativo = int(match.group(1))
        texto = re.sub(r'@Professor\s+\d+\s*', '', texto).strip()
    else:
        match_nome = re.search(r'@Professor\s+([^\s@]+)', texto)
        if match_nome:
            nome_prof = match_nome.group(1).strip()
            professor_id_ativo = None
            # Buscar professor ativo por nome
            result = run_cli(["conhecimento", "professor", "listar", "--json", "--so-ativos"])
            if result["success"] and result["stdout"].strip():
                try:
                    professores = json.loads(result["stdout"])
                    for p in professores:
                        if isinstance(p, dict) and p.get("nome", "").lower() == nome_prof.lower():
                            professor_id_ativo = p.get("id")
                            break
                except json.JSONDecodeError:
                    pass
            # Remover a menção do texto
            texto = re.sub(r'@Professor\s+[^\s@]+\s*', '', texto).strip()
            if professor_id_ativo is None:
                _erro_mencao = (
                    f"O professor mencionado (@Professor {nome_prof}) não foi "
                    "encontrado entre os professores ativos. Corrija a menção "
                    "ou selecione outro professor."
                )

    # Menção por id: valida existência e atividade antes de consultar
    if professor_id_ativo is not None and match is not None:
        result_prof = run_cli(["conhecimento", "professor", "mostrar", str(professor_id_ativo), "--json"])
        prof_ok = False
        if result_prof["success"] and result_prof["stdout"].strip():
            try:
                prof_dado = json.loads(result_prof["stdout"])
                prof_ok = isinstance(prof_dado, dict) and prof_dado.get("ativo", True)
            except json.JSONDecodeError:
                prof_ok = False
        if not prof_ok:
            _erro_mencao = (
                f"O professor mencionado (@Professor {professor_id_ativo}) não "
                "foi encontrado ou está inativo. Corrija a menção ou selecione "
                "outro professor ativo."
            )

    # Menção @Professor inválida/inativa: responde explicitamente, sem LLM
    if _erro_mencao:
        dados = {
            "pergunta": texto,
            "resposta": _erro_mencao,
            "status": "erro",
            "fontes": [],
            "consultou_documentos": False,
            "provedor": None,
            "modelo": None,
            "tokens": 0,
            "latencia_ms": 0,
            "detalhe": "mencao_professor_invalida",
        }
        mensagens = historico_limpo + [
            {"papel": "aluno", "texto": texto},
            {"papel": "professor", "texto": _erro_mencao, "resp": dados},
        ]
        if (request.headers.get("hx-request") or "").lower() == "true":
            partes = [
                templates.get_template("_mensagem.html").render({"m": m})
                for m in mensagens[-2:]
            ]
            return HTMLResponse(content="".join(partes))
        return _pagina_professor(
            request,
            mensagens,
            pergunta="",
            disciplina=disciplina,
            edital=edital,
        )

    # Resolver fontes_json para document_ids
    document_ids, erro_fontes = _resolver_fontes_json(fontes_json)
    if erro_fontes:
        dados = {
            "pergunta": texto,
            "resposta": f"Erro nas fontes selecionadas: {erro_fontes}",
            "status": "erro",
            "fontes": [],
            "consultou_documentos": False,
            "provedor": None,
            "modelo": None,
            "tokens": 0,
            "latencia_ms": 0,
            "detalhe": erro_fontes,
        }
        mensagens = historico_limpo + [
            {"papel": "aluno", "texto": texto},
            {"papel": "professor", "texto": dados.get("resposta", ""), "resp": dados},
        ]
        if (request.headers.get("hx-request") or "").lower() == "true":
            partes = [
                templates.get_template("_mensagem.html").render({"m": m})
                for m in mensagens[-2:]
            ]
            return HTMLResponse(content="".join(partes))
        return _pagina_professor(
            request,
            mensagens,
            pergunta="",
            disciplina=disciplina,
            edital=edital,
        )

    # Se fontes_json foi informado mas resolveu a lista vazia (seleção feita, sem docs),
    # responde explicitamente "sem trechos na seleção" — não cai para busca global
    if document_ids is not None and len(document_ids) == 0:
        dados = {
            "pergunta": texto,
            "resposta": "Sem trechos na seleção: as fontes mencionadas não possuem documentos indexados.",
            "status": "sem_documentos",
            "fontes": [],
            "consultou_documentos": False,
            "provedor": None,
            "modelo": None,
            "tokens": 0,
            "latencia_ms": 0,
            "detalhe": "fontes_selecionadas_sem_documentos",
        }
        mensagens = historico_limpo + [
            {"papel": "aluno", "texto": texto},
            {"papel": "professor", "texto": dados.get("resposta", ""), "resp": dados},
        ]
        if (request.headers.get("hx-request") or "").lower() == "true":
            partes = [
                templates.get_template("_mensagem.html").render({"m": m})
                for m in mensagens[-2:]
            ]
            return HTMLResponse(content="".join(partes))
        return _pagina_professor(
            request,
            mensagens,
            pergunta="",
            disciplina=disciplina,
            edital=edital,
        )

    args = ["professor", "conversar", texto, "--json"]
    if disciplina:
        args += ["--disciplina", disciplina]
    if edital:
        args += ["--edital", edital]
    if historico_limpo:
        args += ["--historico", json.dumps(historico_limpo, ensure_ascii=False)]
    if document_ids is not None:
        args += ["--document-ids", *[str(d) for d in document_ids]]
    # Passar professor_id ativo (ADR-007 fase 7.4)
    if professor_id_ativo is not None:
        args += ["--professor", str(professor_id_ativo)]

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


# ===== Ciclo de estudos (ADR-010) =====

def _ciclo_status() -> dict[str, Any]:
    """Estado do ciclo via `athenai ciclo status --json` (fonte única: o CLI)."""
    result = run_cli(["ciclo", "status", "--json"])
    if result["stdout"].strip():
        try:
            dados = json.loads(result["stdout"])
            if isinstance(dados, dict):
                return dados
        except json.JSONDecodeError:
            pass
    return {
        "erro": _texto(result),
        "ciclo": None,
        "proximo": None,
        "sessao_em_andamento": None,
        "sequencia": [],
        "posicoes_disponiveis": [],
        "avisos": [],
    }


def _painel_ciclo(request: Request, *, mensagem: str | None = None,
                  erro: str | None = None) -> HTMLResponse:
    """Fragmento do ciclo — é o que as ações HTMX devolvem."""
    return templates.TemplateResponse(
        request,
        "_ciclo_painel.html",
        {"ciclo": _ciclo_status(), "mensagem": mensagem, "erro": erro},
    )


def _acao_ciclo(request: Request, args: list[str]) -> HTMLResponse:
    """Executa uma ação do ciclo e devolve o painel atualizado.

    O CLI devolve JSON com a mensagem da ação; quando recusa (exit 2) o
    motivo vem como texto simples e vira alerta de erro — nada é engolido.
    """
    result = run_cli([*args, "--json"])
    stdout = result["stdout"].strip()
    if result["success"] and stdout:
        try:
            dados = json.loads(stdout)
            return _painel_ciclo(request, mensagem=dados.get("mensagem"))
        except json.JSONDecodeError:
            pass
    return _painel_ciclo(request, erro=_texto(result))


@app.get("/ciclo", response_class=HTMLResponse)
async def ciclo_page(request: Request):
    return templates.TemplateResponse(request, "ciclo.html", {"ciclo": _ciclo_status()})


@app.post("/ciclo/iniciar")
async def ciclo_iniciar(
    request: Request,
    edital_chave: str = Form(...),
    cargo: str = Form(""),
    duracao: int = Form(45),
):
    args = ["ciclo", "iniciar", edital_chave, "--duracao", str(duracao)]
    if cargo.strip():
        args += ["--cargo", cargo.strip()]
    return _acao_ciclo(request, args)


@app.post("/ciclo/bloco/iniciar")
async def ciclo_bloco_iniciar(request: Request):
    return _acao_ciclo(request, ["ciclo", "bloco-iniciar"])


@app.post("/ciclo/bloco/encerrar")
async def ciclo_bloco_encerrar(request: Request, resultado: str = Form(...),
                               motivo: str = Form("")):
    args = ["ciclo", "bloco-encerrar", "--resultado", resultado]
    if motivo.strip():
        args += ["--motivo", motivo.strip()]
    return _acao_ciclo(request, args)


@app.post("/ciclo/bloco/adiar")
async def ciclo_bloco_adiar(request: Request, motivo: str = Form("")):
    args = ["ciclo", "bloco-adiar"]
    if motivo.strip():
        args += ["--motivo", motivo.strip()]
    return _acao_ciclo(request, args)


@app.post("/ciclo/bloco/pular")
async def ciclo_bloco_pular(request: Request, motivo: str = Form("")):
    return _acao_ciclo(request, ["ciclo", "bloco-pular", "--motivo", motivo.strip()])


@app.post("/ciclo/concluir")
async def ciclo_concluir(request: Request):
    return _acao_ciclo(request, ["ciclo", "concluir"])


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


# ===== Trilhas de Cargo (ADR-006) =====

def _dados_trilha_json(nome: str) -> tuple[dict[str, Any] | None, str | None]:
    """Obtém os dados de uma trilha via CLI em formato JSON."""
    result = run_cli(["trilha", "mostrar", nome, "--json"])
    saida = result["stdout"].strip()
    if not saida:
        return None, _texto(result)
    try:
        dados = json.loads(saida)
        return dados, None
    except json.JSONDecodeError:
        return None, f"saída ilegível do CLI: {saida[:200]}"


def _posicoes_disponiveis() -> tuple[list[dict[str, Any]], str | None]:
    """Lista posições disponíveis para associar a uma trilha (via CLI).

    Mesma regra das demais ações da GUI: o subprocesso `athenai trilha posicoes
    --json` é a única fonte — nenhuma consulta direta ao banco aqui.
    """
    result = run_cli(["trilha", "posicoes", "--json"])
    if not result["success"]:
        return [], f"Erro ao listar posições: {_texto(result)}"
    saida = result["stdout"].strip()
    if not saida:
        return [], None
    try:
        dados = json.loads(saida)
    except json.JSONDecodeError:
        return [], f"saída ilegível do CLI: {saida[:200]}"
    if not isinstance(dados, list):
        return [], f"saída inesperada do CLI: {saida[:200]}"
    return dados, None


def _contexto_trilhas(aviso: tuple[str, str] | None = None, trilhas: list | None = None) -> dict[str, Any]:
    """Contexto da página de trilhas: dados reais + aviso opcional."""
    result = run_cli(["trilha", "listar", "--json"])
    saida = result["stdout"].strip()
    if saida:
        try:
            trilhas_dados = json.loads(saida)
            if isinstance(trilhas_dados, list):
                # Adicionar total_posicoes e confirmadas calculados
                for t in trilhas_dados:
                    posicoes = t.get("posicoes", [])
                    t["total_posicoes"] = len(posicoes)
                    t["confirmadas"] = sum(1 for p in posicoes if p.get("estado") == "confirmado")
        except json.JSONDecodeError:
            trilhas_dados = []
    else:
        trilhas_dados = []
    
    contexto: dict[str, Any] = {"trilhas": trilhas_dados if trilhas_dados else trilhas or [], "aviso": aviso}
    if aviso and not result["success"]:
        contexto["erro"] = aviso[1]
    return contexto


# ===== CargoTrack (trilhas) - ROTAS ESPECÍFICAS ANTES DE PARÂMETRICAS =====

# Rotas específicas (devem vir ANTES de rotas com parâmetros {nome})

@app.get("/trilhas/_form-criar", response_class=HTMLResponse)
async def trilhas_form_criar(request: Request):
    """Formulário de criação de trilha (para carregar via HTMX)."""
    return templates.TemplateResponse(request, "_trilha_form_criar.html", {"csrf_token": ""})


@app.get("/trilhas/posicoes")
async def trilhas_posicoes(q: str | None = None):
    """API para buscar posições disponíveis (para autocompletar)."""
    posicoes, erro = _posicoes_disponiveis()
    if erro:
        return {"erro": erro}
    
    # Filtrar por query se fornecida
    if q:
        q_lower = q.lower()
        posicoes = [p for p in posicoes if q_lower in str(p.get("nome", "")).lower() or 
                    q_lower in str(p.get("edital", "")).lower() or
                    q_lower in str(p.get("orgao", "")).lower()]
    
    return {"posicoes": posicoes, "total": len(posicoes)}


# Rotas com parâmetros (mais genéricas)

@app.get("/trilhas", response_class=HTMLResponse)
async def trilhas_page(request: Request):
    """Página principal de trilhas - lista todas as trilhas."""
    return templates.TemplateResponse(request, "trilhas.html", _contexto_trilhas())


@app.get("/trilhas/{nome}", response_class=HTMLResponse)
async def trilha_detalhe(request: Request, nome: str):
    """Detalhe de uma trilha específica."""
    dados, erro = _dados_trilha_json(nome)
    if erro:
        return templates.TemplateResponse(
            request, "trilhas.html", _contexto_trilhas(("erro", erro))
        )
    # Calcular total_posicoes e confirmadas se não estiverem no dado
    if dados:
        posicoes = dados.get("posicoes", [])
        dados["total_posicoes"] = len(posicoes)
        dados["confirmadas"] = sum(1 for p in posicoes if p.get("estado") == "confirmado")
    return templates.TemplateResponse(request, "trilhas.html", {"trilha": dados, "trilhas": []})


@app.post("/trilhas", response_class=HTMLResponse)
async def trilhas_criar(
    request: Request,
    nome: str = Form(...),
    escolaridade: str | None = Form(None),
    arquivada: bool = Form(False),
):
    """Criar uma nova trilha."""
    args = ["trilha", "criar", nome]
    if escolaridade:
        args += ["--escolaridade", escolaridade]
    if arquivada:
        args.append("--arquivada")
    result = run_cli(args)
    texto = _texto(result)
    
    if result["success"]:
        # Recarregar a lista atualizada
        contexto = _contexto_trilhas()
        contexto["mensagem"] = "sucesso"
        contexto["tipo"] = "sucesso"
        contexto["icone"] = "check-circle"
        contexto["texto"] = texto
        return templates.TemplateResponse(request, "trilhas.html", contexto)
    
    contexto = _contexto_trilhas()
    contexto["mensagem"] = "erro"
    contexto["tipo"] = "erro"
    contexto["icone"] = "alert-triangle"
    contexto["texto"] = texto
    return templates.TemplateResponse(request, "trilhas.html", contexto)


@app.post("/trilhas/{nome}/posicoes/associar")
async def trilhas_adicionar_posicao(
    nome: str,
    posicao_id: int = Form(...),
    papel: str = Form("principal"),
    estado: str = Form("pendente"),
    observacao: str | None = Form(None),
):
    """Associar uma posição a uma trilha."""
    args = ["trilha", "adicionar-posicao", nome, str(posicao_id), "--papel", papel, "--estado", estado]
    if observacao:
        args += ["--observacao", observacao]
    result = run_cli(args)
    return cmd_result(result)


@app.delete("/trilhas/{nome}/{posicao_id}/remover")
async def trilhas_remover_posicao(nome: str, posicao_id: int):
    """Remover uma posição de uma trilha."""
    result = run_cli(["trilha", "remover-posicao", nome, str(posicao_id)])
    return cmd_result(result)


@app.post("/trilhas/{nome}/buscar-posicoes")
async def trilhas_buscar_posicoes(nome: str, query: str = Form(...)):
    """Buscar posições dentro de uma trilha específica."""
    posicoes, erro = _posicoes_disponiveis()
    if erro:
        return {"erro": erro, "posicoes": []}
    
    # Filtrar por query
    q_lower = query.lower()
    posicoes_filtradas = [p for p in posicoes if q_lower in str(p.get("nome", "")).lower() or 
                          q_lower in str(p.get("edital", "")).lower() or
                          q_lower in str(p.get("orgao", "")).lower()]
    
    return {"posicoes": posicoes_filtradas, "total": len(posicoes_filtradas)}


@app.get("/trilhas/{nome}/posicoes-disponiveis", response_class=HTMLResponse)
async def trilhas_posicoes_disponiveis_page(request: Request, nome: str, q: str = ""):
    """Página de busca de posições disponíveis para associar a uma trilha."""
    posicoes, erro = _posicoes_disponiveis()
    if q:
        q_lower = q.lower()
        posicoes = [p for p in posicoes if q_lower in str(p.get("nome", "")).lower() or 
                    q_lower in str(p.get("edital", "")).lower() or
                    q_lower in str(p.get("orgao", "")).lower()]
    
    # Buscar a trilha para mostrar nome no topo
    trilha, _ = _dados_trilha_json(nome)
    
    return templates.TemplateResponse(
        request,
        "trilhas.html",
        {
            "trilha": trilha,
            "trilhas": [],
            "posicoes_disponiveis": posicoes,
            "query": q,
        }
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


# ===== Professor CRUD (ADR-007) =====


@app.get("/professores/lista-ativos")
async def professores_lista_ativos():
    """Retorna lista de professores ativos para o seletor (ADR-007 fase 7.5)."""
    result = run_cli(["conhecimento", "professor", "listar", "--json", "--so-ativos"])
    professores = []
    if result["success"] and result["stdout"].strip():
        try:
            professores = json.loads(result["stdout"])
        except json.JSONDecodeError:
            pass
    return {"professores": professores}


@app.get("/professores", response_class=HTMLResponse)
async def professores_page(request: Request):
    """Página de gerenciamento de professores."""
    result = run_cli(["conhecimento", "professor", "listar", "--json", "--so-ativos"])
    professores = []
    if result["success"] and result["stdout"].strip():
        try:
            professores = json.loads(result["stdout"])
        except json.JSONDecodeError:
            pass
    return templates.TemplateResponse(
        request,
        "professores.html",
        {"professores": professores, "materia_filtro": "", "r": _resumo()},
    )


@app.get("/professores/_form-criar", response_class=HTMLResponse)
async def professores_form_criar(request: Request):
    """Formulário de criação de professor (para carregar via HTMX)."""
    return templates.TemplateResponse(request, "_professor_form_criar.html", {"csrf_token": ""})


@app.post("/professores", response_class=HTMLResponse)
async def professores_criar(
    request: Request,
    nome: str = Form(...),
    materia: str = Form(...),
    profundidade: str = Form("medio"),
    estilo_explicacao: str = Form("direto"),
    limit_chunks: int = Form(8),
    max_tokens: int = Form(3000),
    instrucoes_pedagogicas: str = Form(""),
):
    """Criar um novo professor."""
    args = ["conhecimento", "professor", "criar", nome, materia,
            "--profundidade", profundidade,
            "--estilo", estilo_explicacao,
            "--limit-chunks", str(limit_chunks),
            "--max-tokens", str(max_tokens)]
    if instrucoes_pedagogicas.strip():
        args += ["--instrucoes", instrucoes_pedagogicas]
    result = run_cli(args)
    texto = _texto(result)

    if result["success"]:
        # Recarregar a lista atualizada
        result_list = run_cli(["conhecimento", "professor", "listar", "--json", "--so-ativos"])
        professores = []
        if result_list["success"] and result_list["stdout"].strip():
            try:
                professores = json.loads(result_list["stdout"])
            except json.JSONDecodeError:
                pass
        return templates.TemplateResponse(
            request,
            "professores.html",
            {"professores": professores, "materia_filtro": "", "mensagem": "sucesso", "texto": texto, "r": _resumo()},
        )

    result_list = run_cli(["conhecimento", "professor", "listar", "--json", "--so-ativos"])
    professores = []
    if result_list["success"] and result_list["stdout"].strip():
        try:
            professores = json.loads(result_list["stdout"])
        except json.JSONDecodeError:
            pass
    return templates.TemplateResponse(
        request,
        "professores.html",
        {"professores": professores, "materia_filtro": "", "mensagem": "erro", "texto": texto, "r": _resumo()},
    )


@app.get("/professores/{professor_id}", response_class=HTMLResponse)
async def professor_detalhe(request: Request, professor_id: int):
    """Detalhe de um professor específico."""
    result = run_cli(["conhecimento", "professor", "mostrar", str(professor_id), "--json"])
    professor = None
    if result["success"] and result["stdout"].strip():
        try:
            professor = json.loads(result["stdout"])
        except json.JSONDecodeError:
            pass

    # Buscar documentos disponíveis para vincular
    result_docs = run_cli(["conhecimento", "listar", "--json"])
    documentos = []
    if result_docs["success"] and result_docs["stdout"].strip():
        try:
            documentos = json.loads(result_docs["stdout"])
        except json.JSONDecodeError:
            pass

    return templates.TemplateResponse(
        request,
        "professor_detalhe.html",
        {"professor": professor, "documentos": documentos, "r": _resumo()},
    )


@app.get("/professores/{professor_id}/_form-editar", response_class=HTMLResponse)
async def professor_form_editar(request: Request, professor_id: int):
    """Formulário de edição de professor (para carregar via HTMX)."""
    result = run_cli(["conhecimento", "professor", "mostrar", str(professor_id), "--json"])
    professor = None
    if result["success"] and result["stdout"].strip():
        try:
            professor = json.loads(result["stdout"])
        except json.JSONDecodeError:
            pass
    if not professor:
        return HTMLResponse(content='<div class="alert alert-danger">Professor não encontrado.</div>')
    return templates.TemplateResponse(request, "_professor_form_editar.html", {"professor": professor})


@app.post("/professores/{professor_id}/editar", response_class=HTMLResponse)
async def professor_editar(
    professor_id: int,
    nome: str | None = Form(None),
    materia: str | None = Form(None),
    profundidade: str | None = Form(None),
    estilo_explicacao: str | None = Form(None),
    ativo: bool | None = Form(None),
    limit_chunks: int | None = Form(None),
    max_tokens: int | None = Form(None),
    instrucoes_pedagogicas: str | None = Form(None),
):
    """Editar um professor."""
    args = ["conhecimento", "professor", "editar", str(professor_id)]
    if nome is not None and nome.strip():
        args += ["--nome", nome.strip()]
    if materia is not None and materia.strip():
        args += ["--materia", materia.strip()]
    if profundidade is not None:
        args += ["--profundidade", profundidade]
    if estilo_explicacao is not None:
        args += ["--estilo", estilo_explicacao]
    if ativo is not None:
        args += ["--ativo", str(ativo).lower()]
    if limit_chunks is not None:
        args += ["--limit-chunks", str(limit_chunks)]
    if max_tokens is not None:
        args += ["--max-tokens", str(max_tokens)]
    if instrucoes_pedagogicas is not None and instrucoes_pedagogicas.strip():
        args += ["--instrucoes", instrucoes_pedagogicas]
    result = run_cli(args)
    return cmd_result(result)


@app.delete("/professores/{professor_id}", response_class=HTMLResponse)
async def professor_remover(professor_id: int, forcar: bool = Form(False)):
    """Remover um professor."""
    args = ["conhecimento", "professor", "remover", str(professor_id)]
    if forcar:
        args.append("--forcar")
    result = run_cli(args)
    return cmd_result(result)


@app.post("/professores/{professor_id}/vincular-doc", response_class=HTMLResponse)
async def professor_vincular_doc(professor_id: int, document_id: int = Form(...)):
    """Vincular documento ao professor."""
    result = run_cli(["conhecimento", "professor", "vincular-doc", str(professor_id), str(document_id)])
    return cmd_result(result)


@app.delete("/professores/{professor_id}/desvincular-doc/{document_id}", response_class=HTMLResponse)
async def professor_desvincular_doc(professor_id: int, document_id: int):
    """Desvincular documento do professor."""
    result = run_cli(["conhecimento", "professor", "desvincular-doc", str(professor_id), str(document_id)])
    return cmd_result(result)


# ===== API para menções @ no Professor (ADR-006 item 5) =====


def _buscar_fontes_autocomplete(q: str) -> list[dict[str, Any]]:
    """Busca documentos, versões de edital e trilhas para autocomplete de menções @.

    Retorna lista de dicts com: id, tipo (document|notice_version|cargo_track), label.
    """
    q = (q or "").strip().lower()
    if not q:
        return []

    resultados: list[dict[str, Any]] = []

    # Busca Document (Knowledge Engine)
    result = run_cli(["conhecimento", "listar", "--json"])
    if result["success"] and result["stdout"].strip():
        try:
            docs = json.loads(result["stdout"])
            if isinstance(docs, list):
                for d in docs:
                    if isinstance(d, dict):
                        nome = str(d.get("filename", "") or d.get("nome", "") or f"doc #{d.get('id')}")
                        if q in nome.lower():
                            resultados.append({
                                "id": d.get("id"),
                                "tipo": "document",
                                "label": f"📄 {nome}",
                            })
        except json.JSONDecodeError:
            pass

    # Busca NoticeVersion (editais)
    result = run_cli(["edital", "listar", "--json"])
    if result["success"] and result["stdout"].strip():
        try:
            editais = json.loads(result["stdout"])
            if isinstance(editais, list):
                for e in editais:
                    if isinstance(e, dict):
                        ident = e.get("identificacao") or e.get("chave") or f"edital #{e.get('id')}"
                        if q in str(ident).lower():
                            resultados.append({
                                "id": e.get("id"),
                                "tipo": "notice_version",
                                "label": f"📋 {ident}",
                            })
        except json.JSONDecodeError:
            pass

    # Busca CargoTrack (trilhas)
    result = run_cli(["trilha", "listar", "--json"])
    if result["success"] and result["stdout"].strip():
        try:
            trilhas = json.loads(result["stdout"])
            if isinstance(trilhas, list):
                for t in trilhas:
                    if isinstance(t, dict):
                        nome = str(t.get("nome", "") or f"trilha #{t.get('id')}")
                        if q in nome.lower():
                            resultados.append({
                                "id": t.get("id"),
                                "tipo": "cargo_track",
                                "label": f"🛤️ {nome}",
                            })
        except json.JSONDecodeError:
            pass

    # Busca Professores e Matérias (ADR-007)
    professores_lista: list[dict] = []
    result = run_cli(["conhecimento", "professor", "listar", "--json", "--so-ativos"])
    if result["success"] and result["stdout"].strip():
        try:
            professores_lista = json.loads(result["stdout"])
            if not isinstance(professores_lista, list):
                professores_lista = []
        except json.JSONDecodeError:
            pass

    if professores_lista:
        materias_vistas: set[str] = set()
        for p in professores_lista:
            if not isinstance(p, dict):
                continue
            nome_prof = p.get('nome', '')
            materia = p.get('materia', '')
            
            # Adicionar como professor
            if q in nome_prof.lower() or q in materia.lower():
                resultados.append({
                    "id": p.get("id"),
                    "tipo": "professor",
                    "label": f"👨‍🏫 {nome_prof} — {materia}",
                })
            
            # Adicionar como matéria (única por matéria)
            if materia and materia not in materias_vistas and q in materia.lower():
                materias_vistas.add(materia)
                resultados.append({
                    "id": p.get("id"),  # usa professor_id como referência para a matéria
                    "tipo": "materia",
                    "label": f"📚 {materia}",
                })

    # Limitar resultados
    return resultados[:20]


@app.get("/api/fontes/buscar")
async def api_fontes_buscar(q: str = ""):
    """Endpoint de autocomplete para menções @ no Professor.

    Query param: q (string de busca)
    Retorna: JSON array com objetos {id, tipo, label}
    """
    fontes = _buscar_fontes_autocomplete(q)
    return {"fontes": fontes}


@app.get("/health")
async def health():
    return {"status": "ok", "service": "athenai-gui"}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)
