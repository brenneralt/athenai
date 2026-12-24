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
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.concurrency import run_in_threadpool
from markupsafe import Markup

from athenai.core.config import repo_root, salvar_env_var

app = FastAPI(title="AthenAI GUI", version="0.4.0")

# Detalhe técnico de falha do CLI vai para o log do processo (terminal onde a
# GUI abriu); a tela mostra só mensagem amigável (R2, auditoria C1).
logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).parent

# Definir filtros antes de criar o objeto templates
def _escape_html(text: str) -> str:
    """Escapa HTML básico sem reinterpretação.

    Só `&<>`: o apóstrofo é mantido literal (as saídas do CLI em `<pre>`
    mostram o texto exatamente como veio). Aspas são escapadas onde viram
    atributo — no link do Markdown.
    """
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def _markdown_link(m: "re.Match[str]") -> str:
    """Link só para http/https; aspas escapadas (atributo inquebrável)."""
    rotulo, url = m.group(1), m.group(2)
    if not url.startswith(("http://", "https://")):
        return m.group(0)
    # `_escape_html` mantém aspas literais; aqui a URL vira valor de atributo.
    url_segura = url.replace('"', "&quot;").replace("'", "&#39;")
    return f'<a href="{url_segura}" target="_blank" rel="noopener">{rotulo}</a>'


def _markdown_inline(texto: str) -> str:
    """Formatação inline: código `...`, negrito, itálico e links.

    O conteúdo entre crases é processado isolado — código nunca vira negrito.
    """
    partes = texto.split("`")
    for indice in range(0, len(partes), 2):
        pedaco = re.sub(r"\[([^\]]+)\]\((https?://[^\s)]+)\)", _markdown_link, partes[indice])
        pedaco = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", pedaco)
        pedaco = re.sub(r"(?<![*\w])\*([^*\n]+)\*(?!\*)", r"<em>\1</em>", pedaco)
        partes[indice] = pedaco
    return "".join(
        pedaco if indice % 2 == 0 else f"<code>{pedaco}</code>"
        for indice, pedaco in enumerate(partes)
    )


_RE_TITULO = re.compile(r"^(#{1,6})\s+(.*)$")
_RE_CITACAO = re.compile(r"^\s*&gt;\s?(.*)$")
_RE_ITEM = re.compile(r"^\s*[-*]\s+(.*)$")
_RE_ITEM_ORD = re.compile(r"^\s*\d+[.)]\s+(.*)$")
_RE_PARADA_PARAGRAFO = re.compile(
    r"^\s*(&gt;|[-*]|\d+[.)]|#{1,6}\s|```)"
)


def renderizar_markdown(texto: str) -> Markup:
    """Converte Markdown básico para HTML **já seguro** (XSS prevenido).

    Suporta: títulos (h1-h6), negrito, itálico, código inline e em bloco,
    listas ordenadas e não ordenadas, citação e links http/https.

    O texto é escapado ANTES de qualquer transformação: nenhuma tag vinda do
    modelo sobrevive. O retorno é `Markup`, então o Jinja não re-escapa a
    saída (sem `|safe` no template — o HTML renderizado aparece de verdade).
    """
    if not texto:
        return Markup("")

    texto = _escape_html(texto)

    # Blocos de código extraídos antes do laço: um ``` que começa no meio de
    # uma linha continua virando <pre> (senão as crases viram código inline).
    blocos_codigo: list[str] = []

    def _guardar_codigo(m: "re.Match[str]") -> str:
        blocos_codigo.append("<pre><code>" + m.group(1) + "</code></pre>")
        return f"\x00C{len(blocos_codigo) - 1}\x00"

    texto = re.sub(r"```(.*?)```", _guardar_codigo, texto, flags=re.DOTALL)

    linhas = texto.split("\n")
    blocos: list[str] = []
    indice = 0

    while indice < len(linhas):
        linha = linhas[indice]

        # Bloco de código já extraído (ou ``` sem fechar: vai até o fim)
        if "\x00" in linha:
            partes_marcador = re.split(r"(\x00C\d+\x00)", linha)
            blocos.append(
                "".join(
                    parte if parte.startswith("\x00") else _markdown_inline(parte)
                    for parte in partes_marcador
                )
            )
            indice += 1
            continue

        if linha.strip().startswith("```"):
            corpo: list[str] = []
            indice += 1
            while indice < len(linhas) and not linhas[indice].strip().startswith("```"):
                corpo.append(linhas[indice])
                indice += 1
            indice += 1  # delimitador final (ou fim do texto)
            blocos.append("<pre><code>" + "\n".join(corpo) + "</code></pre>")
            continue

        # Título
        titulo = _RE_TITULO.match(linha)
        if titulo:
            nivel = min(len(titulo.group(1)), 6)
            blocos.append(
                f"<h{nivel}>{_markdown_inline(titulo.group(2).strip())}</h{nivel}>"
            )
            indice += 1
            continue

        # Citação
        citacao = _RE_CITACAO.match(linha)
        if citacao:
            partes: list[str] = []
            while indice < len(linhas):
                atual = _RE_CITACAO.match(linhas[indice])
                if atual is None:
                    break
                partes.append(atual.group(1))
                indice += 1
            blocos.append(
                "<blockquote>"
                + "<br>".join(_markdown_inline(p) for p in partes)
                + "</blockquote>"
            )
            continue

        # Lista não ordenada
        item = _RE_ITEM.match(linha)
        if item:
            itens: list[str] = []
            while indice < len(linhas):
                atual = _RE_ITEM.match(linhas[indice])
                if atual is None:
                    break
                itens.append(atual.group(1))
                indice += 1
            blocos.append(
                "<ul>"
                + "".join(f"<li>{_markdown_inline(i)}</li>" for i in itens)
                + "</ul>"
            )
            continue

        # Lista ordenada
        item_ord = _RE_ITEM_ORD.match(linha)
        if item_ord:
            itens_ord: list[str] = []
            while indice < len(linhas):
                atual = _RE_ITEM_ORD.match(linhas[indice])
                if atual is None:
                    break
                itens_ord.append(atual.group(1))
                indice += 1
            blocos.append(
                "<ol>"
                + "".join(f"<li>{_markdown_inline(i)}</li>" for i in itens_ord)
                + "</ol>"
            )
            continue

        # Linha em branco separa blocos
        if not linha.strip():
            indice += 1
            continue

        # Parágrago: linhas seguidas que não abrem outro bloco
        paragrafo: list[str] = [linha]
        indice += 1
        while (
            indice < len(linhas)
            and linhas[indice].strip()
            and "\x00" not in linhas[indice]
            and _RE_PARADA_PARAGRAFO.match(linhas[indice]) is None
        ):
            paragrafo.append(linhas[indice])
            indice += 1
        # Processa o parágrafo inteiro: negrito/itálico podem atravessar
        # a quebra de linha ("**uma\nlinha**").
        blocos.append(
            "<p>" + _markdown_inline("\n".join(paragrafo)).replace("\n", "<br>") + "</p>"
        )

    html = "\n".join(blocos)
    for numero, bloco in enumerate(blocos_codigo):
        html = html.replace(f"\x00C{numero}\x00", bloco)
    return Markup(html)


def renderizar_com_rollback(texto: str) -> Markup:
    """Renderiza Markdown; se algo falhar, devolve texto escapado com `<br>`.

    Nunca lança exceção para a tela e nunca devolve tag viva.
    """
    try:
        return renderizar_markdown(texto)
    except Exception:  # pragma: no cover - defesa
        return Markup(_escape_html(texto or "").replace("\n", "<br>\n"))


templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")

# Registrar filtros personalizados para os templates
templates.env.filters["markdown"] = renderizar_markdown
templates.env.filters["markdown_safe"] = renderizar_com_rollback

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


def run_cli(args: list[str], timeout: int = 120, *, etapa: str | None = None) -> dict[str, Any]:
    """Executa o comando `athenai` e devolve exit_code/stdout/stderr.

    `timeout` sobe para importações com extração (PDF grande + LLM), onde
    120 s não bastam; o estado continua honesto: estourou = erro claro.
    `etapa` nomeia a operação para a mensagem de tempo esgotado (o usuário
    precisa saber o que parou e que repetir é seguro).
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
        rotulo = etapa or "operação"
        return {
            "exit_code": -1,
            "stdout": "",
            "timeout": True,
            "stderr": (
                f"Tempo esgotado na {rotulo}: não terminou em {timeout}s e foi "
                "interrompida. Motivo nos logs do processo; tentar de novo é "
                "seguro — nada é duplicado (idempotência por SHA-256)."
            ),
            "success": False,
        }
    except FileNotFoundError:
        return {"exit_code": -1, "stdout": "", "stderr": "Comando 'athenai' não encontrado no PATH", "success": False}
    except Exception as exc:  # pragma: no cover - defesa
        return {"exit_code": -1, "stdout": "", "stderr": str(exc), "success": False}


def _texto(result: dict[str, Any]) -> str:
    """Texto a exibir: stdout se houver, senão stderr."""
    return result["stdout"].strip() or result["stderr"].strip() or "(sem saída)"


# Termos que denunciam saída técnica (SQL, traceback, jargão de instalação).
# Nenhum deles é informação de uso para quem está aprendendo o app.
_MARCADORES_TECNICOS = (
    "traceback (most recent call last)",
    "no such table",
    "sqlalchemy",
    "sqlite3",
    "fts5",
    "operationalerror",
    "syntaxerror",
    "module not found",
    ".env",
    "api_key",
)


def _mensagem_de_uso(texto: str, contexto: str) -> str:
    """Mensagem que pode ir para a página/balão, em linguagem de uso (ADR-013 P0-2).

    Páginas GET e o Professor mostram o que o CLI devolve — erro cru (SQL,
    traceback, jargão de configuração) não é o que a pessoa precisa ler.
    Se o texto parecer técnico, troca por uma frase de uso e manda o
    original para o log do processo; texto já amigável passa intacto.
    """
    if any(marcador in texto.lower() for marcador in _MARCADORES_TECNICOS):
        logger.error("Saída técnica do CLI em %s: %s", contexto, texto[:500])
        return (
            "Alguns dados não puderam ser lidos agora. O detalhe técnico "
            "foi registrado no log do processo — tente novamente."
        )
    return texto


def cmd_result(result: dict[str, Any]) -> HTMLResponse:
    """Fragmento HTML (para o HTMX injetar no alvo).

    Em falha: a mensagem principal é amigável (linguagem de uso) e o
    detalhe técnico (exit code + stderr completo, inclusive traceback)
    vai para um `<details>` "ver detalhes" — acessível, mas fora do
    caminho de leitura (R2 + ADR-013 P0-2, A3-CONHECIMENTO-02). Tudo é
    registrado no log do processo; stderr cru nunca aparece na mensagem
    principal.
    """
    body = _escape_html(_texto(result))
    ok = result["success"]
    detalhes = ""
    if not ok:
        stderr = (result.get("stderr") or "").strip()
        logger.error(
            "CLI falhou (exit=%s): %s",
            result.get("exit_code"),
            stderr or result.get("stdout") or "(sem saída)",
        )
        if "Traceback (most recent call last)" in stderr or any(
            marcador in body.lower() for marcador in _MARCADORES_TECNICOS
        ):
            logger.error("Mensagem exibida continha saída técnica: %s", body[:300])
            body = _escape_html(
                "Ocorreu um erro inesperado ao executar a operação. "
                "O detalhe técnico foi registrado no log do processo — "
                "tente novamente."
            )
        # Detalhe técnico acessível: quem precisar abre; ninguém é
        # obrigado a ler traceback para entender o que aconteceu.
        tecnico = _escape_html(
            f"exit={result.get('exit_code')}\n{stderr or '(sem detalhe)'}"
        )
        detalhes = (
            '<details class="detalhes-tecnicos">'
            '<summary>ver detalhes</summary>'
            f'<pre class="saida">{tecnico}</pre>'
            "</details>"
        )
    # Sem "(exit N)": código de saída é jargão de desenvolvedor, não informação
    # de uso — o motivo em caso de falha está no corpo abaixo (validação 13/12).
    html = (
        f'<div class="saida-status {"ok" if ok else "erro"}">'
        f'{"concluído" if ok else "falhou"}</div>'
        f'<pre class="saida">{body}</pre>'
        f"{detalhes}"
    )
    return HTMLResponse(content=html)


def _aviso_erro(mensagem: str) -> HTMLResponse:
    """Aviso amigável no alvo do HTMX (mesmo visual dos resultados do CLI)."""
    return HTMLResponse(
        f'<div class="saida-status erro">{_escape_html(mensagem)}</div>'
    )


def _lista_cli(args: list[str]) -> tuple[list[dict[str, Any]], str | None]:
    """Lista real via CLI (`--json`): a GUI nunca consulta o banco direto."""
    result = run_cli(args)
    saida = result["stdout"].strip()
    if not saida:
        # falha sem saída: stderr cru (traceback/SQL) nunca vira texto de tela
        return [], None if result["success"] else _mensagem_de_uso(
            _texto(result), " ".join(args[:3])
        )
    try:
        dados = json.loads(saida)
    except json.JSONDecodeError:
        # pode ser mensagem de uso do CLI (ex.: validação) — mantém; saída
        # técnica (traceback/SQL) é trocada por frase de uso + log
        return [], _mensagem_de_uso(saida[:300], " ".join(args[:3]))
    return (dados if isinstance(dados, list) else []), None


def _resumo() -> dict[str, Any]:
    """Estado real consolidado pelo CLI `athenai resumo` (somente leitura)."""
    result = run_cli(["resumo"])
    if result["stdout"].strip():
        try:
            payload = json.loads(result["stdout"])
            if isinstance(payload, dict) and isinstance(payload.get("erros"), list):
                payload["erros"] = [
                    _mensagem_de_uso(str(e), "resumo") for e in payload["erros"]
                ]
            return payload
        except json.JSONDecodeError:
            pass
    return {"erros": [_mensagem_de_uso(_texto(result), "resumo")]}


def _proximo_passo(
    resumo: dict[str, Any],
    ciclo: dict[str, Any],
    jornada_prioritaria: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Um único próximo passo de estudo, derivado só do que já existe.

    Prioridade determinística: sessão em andamento do ciclo → revisões
    vencidas → próximo bloco do ciclo → disciplina mais fraca. Sem base
    em nenhuma fonte, devolve `None` (o dashboard declara a ausência —
    lacuna D1 da validação de uso real 13/12/2026).
    """
    sessao = ciclo.get("sessao_em_andamento") if isinstance(ciclo, dict) else None
    if sessao:
        return {
            "titulo": f"Continue a sessão: {sessao.get('rotulo') or 'bloco em andamento'}",
            "detalhe": (
                f"em andamento desde {sessao['inicio']} — é de lá que você continua."
                if sessao.get("inicio")
                else "é de lá que você continua."
            ),
            # prompt 02, lote 8: o destino de estudo é o /estudar
            # (espaço único da sessão) — o /ciclo segue gestão da sequência
            "href": "/estudar",
            "acao": "Continuar estudando",
        }
    revisoes = resumo.get("revisoes") or {}
    pendentes = revisoes.get("pendentes") or 0
    if pendentes > 0:
        detalhe = "Revisão espaçada vencida"
        if revisoes.get("proxima"):
            detalhe += f" · próxima em {revisoes['proxima']}"
        detalhe += "."
        return {
            "titulo": f"Faça {pendentes} revisão(ões) vencida(s)",
            "detalhe": detalhe,
            "href": "/questoes",
            "acao": "Revisar questões",
        }
    proximo = ciclo.get("proximo") if isinstance(ciclo, dict) else None
    if proximo:
        minutos = proximo.get("duracao_planejada_min")
        detalhe = f"{minutos} min planejados." if minutos else "Bloco pendente na sequência do ciclo."
        if proximo.get("motivo"):
            detalhe = f"{proximo['motivo']} {detalhe}"
        if jornada_prioritaria and jornada_prioritaria.get("nome"):
            _motivos = jornada_prioritaria.get("motivos") or []
            _porque = f" — {_motivos[0]}" if _motivos else ""
            detalhe = (
                f"Jornada prioritária: {jornada_prioritaria['nome']}{_porque}. "
                + detalhe
            )
        return {
            "titulo": f"Próximo bloco: {proximo.get('rotulo') or 'bloco do ciclo'}",
            "detalhe": detalhe,
            "href": "/estudar",
            "acao": "Estudar agora",
        }
    disciplinas = (resumo.get("desempenho") or {}).get("por_disciplina") or []
    com_taxa = [d for d in disciplinas if isinstance(d, dict) and d.get("taxa") is not None]
    if com_taxa:
        fraca = min(com_taxa, key=lambda d: d["taxa"])
        return {
            "titulo": f"Reforce {fraca.get('disciplina')}: {fraca.get('taxa')}% de acerto",
            "detalhe": f"Menor taxa entre as disciplinas com tentativa · amostra {fraca.get('amostra')} questão(ões).",
            "href": "/questoes",
            "acao": "Resolver questões",
        }
    return None


# ===== Dashboard =====


def _tour_primeiro_acesso(resumo: dict[str, Any], ciclo: dict[str, Any]) -> dict | None:
    """Tour "comece aqui" para quem abre a app pela primeira vez (ADR-013 P0-3).

    Três passos com destino real e estado derivado só do que existe no
    banco — nenhum dado inventado. Devolve ``None`` quando todos os
    passos já foram cumpridos (o tour some sozinho; não repete para
    usuário existente). O usuário também pode fechar pelo botão — o
    app.js guarda a decisão em localStorage.
    """
    conc = resumo.get("concurso")
    trilhas = (resumo.get("trilhas") or {}).get("total") or 0
    plano = resumo.get("plano")
    desempenho = resumo.get("desempenho") or {}
    tentativas = desempenho.get("tentativas") or 0
    docs = (resumo.get("conhecimento") or {}).get("documentos") or 0

    sessao = ciclo.get("sessao_em_andamento") if isinstance(ciclo, dict) else None
    proximo = ciclo.get("proximo") if isinstance(ciclo, dict) else None

    passos = [
        {
            "id": "objetivo",
            "titulo": "Diga seu objetivo",
            "detalhe": (
                "Importe o edital do concurso (ou crie uma trilha de estudo livre). "
                "É daí que sai sua sequência de estudos."
            ),
            "href": "/editais",
            "acao": "Importar edital",
            "concluido": conc is not None or trilhas > 0,
        },
        {
            "id": "materiais",
            "titulo": "Leve seus materiais",
            "detalhe": (
                "PDFs de aula e de questões viram a base que o Professor cita "
                "e as buscas usam. Sem material, o sistema organiza mas não ensina."
            ),
            "href": "/conhecimento",
            "acao": "Adicionar materiais",
            "concluido": docs > 0,
        },
        {
            "id": "primeiro-bloco",
            "titulo": "Comece o primeiro bloco",
            "detalhe": (
                "Com edital e material, o plano monta sua sequência. "
                "Abra o ciclo e faça o primeiro bloco de verdade."
            ),
            "href": "/estudar" if (sessao or proximo) else "/plano",
            "acao": "Estudar agora" if (sessao or proximo) else "Ver o plano",
            "concluido": tentativas > 0,
        },
    ]

    if all(p["concluido"] for p in passos):
        return None
    # Usuário existente não vê: quem já estudou de verdade (tem tentativa
    # avaliada) não precisa mais do tour — as pendências dele são outras.
    if tentativas > 0:
        return None
    return {"passos": passos, "concluidos": sum(1 for p in passos if p["concluido"])}


@app.get("/", response_class=HTMLResponse)
async def dashboard(request: Request):
    resumo = _resumo()
    ranking = _jornadas_ranking()
    topo = ranking[0] if ranking else None
    # Fase 5 (ADR-015 Etapa 3): o passo vem da jornada prioritária do
    # ranking quando ela tem plano; sem ranking, vale o ciclo global.
    ciclo = _ciclo_status(topo.get("journey_id") if topo and topo.get("plano_id") else None)
    return templates.TemplateResponse(
        request,
        "dashboard.html",
        {
            "r": resumo,
            "passo": _proximo_passo(resumo, ciclo, jornada_prioritaria=topo),
            "tour": _tour_primeiro_acesso(resumo, ciclo),
        },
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
    assunto: str = "",
    questao: str = "",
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
            "assunto": assunto,
            "questao": questao,
            "edital": edital,
        },
    )


def _questao_contexto_valida(bruto: object) -> str:
    """ID de questão do contexto: só inteiro positivo vira contexto.

    Qualquer outra coisa (texto, zero, negativo) é ignorada — o contexto
    opcional nunca derruba a conversa nem vaza para o CLI como lixo.
    """
    try:
        valor = int(str(bruto).strip())
    except (TypeError, ValueError):
        return ""
    return str(valor) if valor > 0 else ""


def _id_opcional(bruto: object) -> int | None:
    """ID opcional de formulário (R3): vazio ou inválido vira `None`.

    Aceita `""` vindo do HTMX — campo opcional nunca gera 422 silencioso.
    """
    if bruto is None:
        return None
    try:
        valor = int(str(bruto).strip())
    except (TypeError, ValueError):
        return None
    return valor if valor > 0 else None


def _inteiro_valido(bruto: object, *, padrao: int, nome: str) -> tuple[int, str | None]:
    """Inteiro de formulário com validação explícita (ADR-013 P0-2).

    Devolve ``(valor, None)`` quando o campo está vazio (usa o padrão) ou
    é um inteiro válido. Devolve ``(padrao, mensagem)`` quando o usuário
    digitou algo impossível (não numérico ou ≤ 0) — a mensagem é para a
    tela, em linguagem de uso, não jargão. Antes o valor inválido caía no
    padrão silenciosamente e a busca devolvia "0 resultados" sem explicação
    (A3-CONHECIMENTO-03).
    """
    bruto_str = "" if bruto is None else str(bruto).strip()
    if not bruto_str:
        return padrao, None
    try:
        valor = int(bruto_str)
    except ValueError:
        return padrao, (
            f"{nome} precisa ser um número inteiro (você digitou "
            f"“{bruto_str}”). Corrija o valor e tente de novo."
        )
    if valor < 1:
        return padrao, (
            f"{nome} precisa ser pelo menos 1 (você digitou {valor}). "
            f"Corrija o valor e tente de novo."
        )
    if valor > 100:
        return padrao, (
            f"{nome} aceita no máximo 100 (você digitou {valor}). "
            f"Corrija o valor e tente de novo."
        )
    return valor, None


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
async def professor_page(
    request: Request, disciplina: str = "", assunto: str = "", questao: str = ""
):
    """Conversa com contexto opcional (prompt 02, lote 4).

    O /estudar chega aqui com ?disciplina/&assunto do bloco; ?questao=
    liga a conversa a uma questão em resolução. O contexto é só
    preenchimento dos campos — nada é enviado ao modelo na abertura.
    """
    return _pagina_professor(
        request,
        [],
        disciplina=disciplina.strip()[:120],
        assunto=assunto.strip()[:120],
        questao=_questao_contexto_valida(questao),
    )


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
    assunto: str = Form(""),
    questao: str = Form(""),
    edital: str = Form(""),
    historico: str = Form(""),
    fontes_json: str = Form(""),
    professor_id: int = Form(None),  # Professor ativo (ADR-007)
):
    texto = (pergunta or "").strip() or (sugestao or "").strip()
    texto = texto[:_MAX_PERGUNTA]
    disciplina = (disciplina or "").strip()[:120]
    assunto = (assunto or "").strip()[:120]
    questao_ctx = _questao_contexto_valida(questao)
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
            # Buscar professor ativo por nome (subprocesso em thread — R5)
            result = await run_in_threadpool(
                run_cli, ["conhecimento", "professor", "listar", "--json", "--so-ativos"]
            )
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
    # (subprocesso em thread — R5, auditoria C1)
    if professor_id_ativo is not None and match is not None:
        result_prof = await run_in_threadpool(
            run_cli, ["conhecimento", "professor", "mostrar", str(professor_id_ativo), "--json"]
        )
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
            assunto=assunto,
            questao=questao_ctx,
            edital=edital,
        )

    # Resolver fontes_json para document_ids
    # Resolução de fontes e chamada ao LLM rodam em thread (R5, auditoria C1):
    # sem isso a rota síncrona congelava o event loop e o servidor inteiro
    # respondia só depois da resposta do modelo.
    document_ids, erro_fontes = await run_in_threadpool(
        _resolver_fontes_json, fontes_json
    )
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
            assunto=assunto,
            questao=questao_ctx,
            edital=edital,
        )

    # Se fontes_json foi informado mas resolveu a lista vazia (seleção feita, sem docs),
    # responde explicitamente "sem trechos na seleção" — não cai para busca global
    if document_ids is not None and len(document_ids) == 0:
        dados = {
            "pergunta": texto,
            "resposta": (
                "Sem trechos na seleção: as fontes mencionadas não possuem "
                "documentos indexados. Confira os IDs das fontes ou remova "
                "a seleção para buscar no acervo do professor ativo."
            ),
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
            assunto=assunto,
            questao=questao_ctx,
            edital=edital,
        )

    args = ["professor", "conversar", texto, "--json"]
    if disciplina:
        args += ["--disciplina", disciplina]
    if assunto:
        args += ["--assunto", assunto]
    if questao_ctx:
        args += ["--questao", questao_ctx]
    if edital:
        args += ["--edital", edital]
    if historico_limpo:
        args += ["--historico", json.dumps(historico_limpo, ensure_ascii=False)]
    if document_ids is not None:
        args += ["--document-ids", *[str(d) for d in document_ids]]
    # Passar professor_id ativo (ADR-007 fase 7.4)
    if professor_id_ativo is not None:
        args += ["--professor", str(professor_id_ativo)]

    # LLM em thread: a GUI continua servindo outras abas/páginas durante a
    # espera (R5, auditoria C1 — padrão já usado em /estudar e /ciclo).
    result = await run_in_threadpool(run_cli, args)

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
            "resposta": _mensagem_de_uso(_texto(result), "professor conversar"),
            "status": "erro" if not result["success"] else "sem_documentos",
            "fontes": [],
            "consultou_documentos": False,
            "provedor": None,
            "modelo": None,
            "tokens": 0,
            "latencia_ms": 0,
            "detalhe": None,
        }

    if dados.get("status") == "erro":
        # Resposta de erro do CLI: se vier técnica (SQL, jargão de
        # configuração), o balão mostra frase de uso e o original vai ao log
        # (ADR-013 P0-2 — o Professor fala com quem está aprendendo).
        dados["resposta"] = _mensagem_de_uso(
            str(dados.get("resposta") or ""), "professor conversar"
        )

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
        assunto=assunto,
        questao=questao_ctx,
        edital=edital,
    )


# ===== Simulados =====

@app.get("/simulado", response_class=HTMLResponse)
async def simulado_page(request: Request):
    # Texto para leitura (lista atual) + estrutura para os seletor sem ID digitado
    lista = run_cli(["simulado", "listar"])
    estruturada, aviso_json = _lista_cli(["simulado", "listar", "--json"])
    contexto: dict[str, Any] = {
        "simulados": {"raw": _texto(lista) if lista["success"] else ""},
        "simulados_lista": estruturada,
    }
    if aviso_json:
        contexto["aviso"] = aviso_json
    return templates.TemplateResponse(request, "simulado.html", contexto)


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
    request: Request,
    simulado_id: int = Form(...),
    ordem: int = Form(...),
    resposta: str = Form(...),
    tempo_segundos: int | None = Form(None),
    confianca: str | int | None = Form(None),
):
    args = ["simulado", "responder", str(simulado_id), str(ordem), resposta]
    if tempo_segundos is not None:
        args += ["--tempo", str(tempo_segundos)]
    if confianca is not None:
        mapa = {"chutei": 25, "acho": 60, "certeza": 100}
        confianca_efetiva = mapa.get(str(confianca), confianca)
        args += ["--confianca", str(confianca_efetiva)]
    resultado = run_cli(args)
    if not resultado["success"]:
        return cmd_result(resultado)

    # Re-ler o item atualizado para manter o container vivo (navegação anterior/próxima)
    item_result = run_cli(["simulado", "item", str(simulado_id), str(ordem), "--json"])
    import json
    item = json.loads(_texto(item_result))
    return templates.TemplateResponse(
        request,
        "_questao_tela.html",
        {
            "item": item,
            "modo": "simulado",
            "simulado_id": simulado_id,
            "ordem": ordem,
        },
    )


@app.post("/simulado/concluir")
async def simulado_concluir(simulado_id: int = Form(...)):
    return cmd_result(run_cli(["simulado", "concluir", str(simulado_id)]))


@app.post("/simulado/relatorio")
async def simulado_relatorio(simulado_id: int = Form(...)):
    return cmd_result(run_cli(["simulado", "relatorio", str(simulado_id)]))


@app.get("/simulado/{simulado_id}/item/{ordem}", response_class=HTMLResponse)
async def simulado_item(request: Request, simulado_id: int, ordem: int):
    """Obtém questão específica do simulado para navegação questão-a-questão."""
    resultado = run_cli(["simulado", "item", str(simulado_id), str(ordem), "--json"])
    if not resultado["success"]:
        return templates.TemplateResponse(
            request,
            "_simulado_item.html",
            {"erro": _texto(resultado)},
            status_code=404,
        )

    import json
    item = json.loads(_texto(resultado))
    return templates.TemplateResponse(
        request,
        "_questao_tela.html",
        {
            "item": item,
            "modo": "simulado",
            "simulado_id": simulado_id,
            "ordem": ordem,
        },
    )


# ===== Diagnóstico =====

@app.get("/diagnostico", response_class=HTMLResponse)
async def diagnostico_page(request: Request):
    lista = run_cli(["diagnostico", "--listar"])
    texto_lista = _texto(lista) if lista["success"] else ""
    return templates.TemplateResponse(
        request,
        "diagnostico.html",
        {
            "sessoes": {"raw": texto_lista},
            "sessao_em_andamento": "⏳" in texto_lista,
        },
    )


@app.post("/diagnostico/comecar", response_class=HTMLResponse)
async def diagnostico_comecar(request: Request):
    """Começa ou continua o diagnóstico sem exigir IDs ou campos técnicos.

    - Se existe sessão em andamento, continua a próxima questão não respondida.
    - Se não existe, cria sessão nova com o edital conferido mais recente e
      suas disciplinas, 5 questões por disciplina.
    """
    import json

    from sqlalchemy import select

    from athenai.core.database import make_engine, make_session_factory
    from athenai.questions.models import DiagnosticSession, DiagnosticItem

    engine = make_engine(_DB_PATH)
    Sessao = make_session_factory(engine)
    with Sessao() as db:
        sessoes = list(db.execute(
            select(DiagnosticSession)
            .where(DiagnosticSession.estado == "em_andamento")
            .order_by(DiagnosticSession.criado_em.asc(), DiagnosticSession.id.asc())
        ).scalars())

        for sessao in sessoes:
            itens = list(db.execute(
                select(DiagnosticItem)
                .where(DiagnosticItem.sessao_id == sessao.id)
                .order_by(DiagnosticItem.id)
            ).scalars())

            for idx, item in enumerate(itens, start=1):
                if not item.resposta:
                    return RedirectResponse(
                        url=f"/diagnostico/{sessao.id}/item/{idx}",
                        status_code=303,
                    )

    resultado = run_cli([
        "diagnostico",
        "--iniciar",
        "--qtd",
        "5",
        "--criar-itens",
        "--json",
    ])
    if not resultado["success"]:
        return templates.TemplateResponse(
            request,
            "diagnostico.html",
            {"sessoes": {"raw": ""}, "erro": _texto(resultado), "sessao_em_andamento": False},
            status_code=400,
        )

    dados = json.loads(_texto(resultado))
    sessao_id = int(dados["sessao_id"])
    return RedirectResponse(
        url=f"/diagnostico/{sessao_id}/item/1",
        status_code=303,
    )


@app.post("/diagnostico/iniciar")
async def diagnostico_iniciar(
    edital_chave: str = Form(...),
    disciplinas: list[str] = Form(default=[]),
    qtd: int = Form(5),
):
    import json
    disc_list: list[str] = []
    for valor in disciplinas:
        texto = (valor or "").strip()
        if not texto:
            continue
        if texto.startswith("["):
            try:
                parsed = json.loads(texto)
                if isinstance(parsed, list):
                    disc_list.extend(str(item).strip() for item in parsed if str(item).strip())
                    continue
            except json.JSONDecodeError:
                pass
        disc_list.append(texto)
    args = ["diagnostico", edital_chave, "--iniciar", "--qtd", str(qtd), "--criar-itens", "--json"]
    if disc_list:
        args += ["--disciplinas"] + disc_list
    return cmd_result(run_cli(args))


@app.get("/diagnostico/{sessao_id}/item/{ordem}", response_class=HTMLResponse)
async def diagnostico_item(request: Request, sessao_id: int, ordem: int):
    """Obtém uma questão pela posição 1-based da sessão."""
    resultado = run_cli(["diagnostico", "--sessao", str(sessao_id), "--item", str(ordem), "--json"])
    if not resultado["success"]:
        return templates.TemplateResponse(
            request,
            "diagnostico_qconcursos.html",
            {"erro": _texto(resultado)},
            status_code=404,
        )

    import json
    item = json.loads(_texto(resultado))
    return templates.TemplateResponse(
        request,
        "diagnostico_qconcursos.html",
        {
            "item": item,
            "sessao_id": sessao_id,
            "questao_atual": item.get("ordem", ordem),
            "total_questoes": item.get("total_questoes", 5),
        },
    )


@app.post("/diagnostico/responder")
async def diagnostico_responder(
    sessao_id: int = Form(...),
    item_id: int = Form(...),
    resposta: str = Form(...),
    tempo_segundos: int = Form(None),
    confianca: str | None = Form(None),
):
    """Registra resposta de um item do diagnóstico."""
    args = [
        "diagnostico",
        "--responder",
        str(item_id),
        "--sessao",
        str(sessao_id),
        "--resposta",
        resposta,
    ]
    if tempo_segundos is not None:
        args += ["--tempo", str(tempo_segundos)]
    if confianca:
        args += ["--confianca", confianca]
    args += ["--json"]

    resultado = run_cli(args)
    if not resultado["success"]:
        return JSONResponse(status_code=400, content={"erro": _texto(resultado)})

    import json
    dados = json.loads(_texto(resultado))
    return JSONResponse(content=dados)


@app.post("/diagnostico/concluir", response_class=JSONResponse)
async def diagnostico_concluir(sessao_id: int = Form(...)):
    from sqlalchemy import select

    from athenai.core.database import make_engine, make_session_factory
    from athenai.questions.models import DiagnosticItem

    engine = make_engine(_DB_PATH)
    Sessao = make_session_factory(engine)
    with Sessao() as db:
        pendentes = list(db.execute(
            select(DiagnosticItem)
            .where(
                DiagnosticItem.sessao_id == sessao_id,
                DiagnosticItem.resposta.is_(None),
            )
        ).scalars())

    if pendentes:
        return JSONResponse(status_code=409, content={
            "erro": f"Ainda há {len(pendentes)} questão(ões) pendente(s). Responda ou pule todas antes de concluir.",
            "pendentes": len(pendentes),
        })

    resultado = run_cli(["diagnostico", "--concluir", str(sessao_id), "--json"])
    if not resultado["success"]:
        return JSONResponse(status_code=400, content={"erro": _texto(resultado)})

    import json
    return JSONResponse(content=json.loads(_texto(resultado)))


@app.get("/diagnostico/{sessao_id}/resultado", response_class=HTMLResponse)
async def diagnostico_resultado(request: Request, sessao_id: int):
    resultado = run_cli(["diagnostico", "--relatorio", str(sessao_id)])
    if not resultado["success"]:
        return templates.TemplateResponse(
            request,
            "diagnostico.html",
            {"sessoes": {"raw": ""}, "erro": _texto(resultado)},
            status_code=404,
        )

    return templates.TemplateResponse(
        request,
        "diagnostico_resultado.html",
        {
            "sessao_id": sessao_id,
            "relatorio_texto": _texto(resultado),
        },
    )


# ===== Questões =====

@app.get("/questoes", response_class=HTMLResponse)
async def questoes_page(request: Request, disciplina: str = "", assunto: str = ""):
    """Lista de questões — com filtro opcional de disciplina/assunto.

    O filtro chega por query string (ex.: link do /estudar apontando para
    o assunto do bloco em execução) e é repassado ao CLI — a página não
    filtra por conta própria. Sem filtro, comportamento anterior.
    """
    args_listar = ["questoes", "listar", "--json", "--limite", "200"]
    disciplina = disciplina.strip()
    assunto = assunto.strip()
    if disciplina:
        args_listar += ["--disciplina", disciplina]
    if assunto:
        args_listar += ["--assunto", assunto]

    # Leitura: questões sem gabarito (importadas de PDF) — apenas para
    # consulta, não aparecem em "Responder Questão" nem em métricas.
    args_leitura = ["questoes", "listar", "--json", "--todas", "--limite", "200"]
    if disciplina:
        args_leitura += ["--disciplina", disciplina]
    if assunto:
        args_leitura += ["--assunto", assunto]

    desempenho = run_cli(["questoes", "desempenho"])
    questoes, erro_q = _lista_cli(args_listar)
    leitura, erro_l = _lista_cli(args_leitura)
    tentativas, erro_t = _lista_cli(
        ["questoes", "tentativas", "--json", "--apenas-erros", "--limite", "20"]
    )
    # Filtrar apenas questões importadas de PDF (sem gabarito, com fonte_arquivo)
    # para a seção "leitura" — não inclui questões JSON sem gabarito.
    leitura_sem_gabarito = [
        q for q in leitura
        if q.get("gabarito") is None and q.get("fonte_arquivo")
    ] if leitura else []
    contexto: dict[str, Any] = {
        "desempenho": {"raw": _texto(desempenho) if desempenho["success"] else ""},
        "questoes": questoes,
        "leitura": leitura_sem_gabarito,
        "tentativas": tentativas,
    }
    if disciplina or assunto:
        contexto["filtro"] = {"disciplina": disciplina, "assunto": assunto}
    aviso = erro_q or erro_t or erro_l
    if aviso:
        contexto["aviso"] = aviso
    return templates.TemplateResponse(request, "questoes.html", contexto)


@app.get("/questoes/{questao_id}/alternativas", response_class=HTMLResponse)
async def questoes_alternativas(request: Request, questao_id: int):
    """Partial HTMX: radio buttons com o texto real das alternativas da questão.

    A identificação é pelo rótulo legível; o ID só existe no value enviado.
    O JSON do CLI não traz gabarito — o usuário escolhe antes de ver a resposta.
    """
    resultado = run_cli(["questoes", "mostrar", str(questao_id), "--json"])
    if not resultado["success"]:
        return templates.TemplateResponse(
            request,
            "_questao_alternativas.html",
            {"erro": _mensagem_de_uso(_texto(resultado), "questoes mostrar")},
            status_code=404,
        )

    import json
    dados = json.loads(_texto(resultado))
    dados_tela = {
        "enunciado": dados.get("enunciado", ""),
        "alternativas": dados.get("alternativas"),
        "texto_apoio": dados.get("texto_apoio"),
        "anulada": bool(dados.get("anulada", False)),
        "resposta_usuario": None,
        "acerto": None,
    }
    return templates.TemplateResponse(
        request,
        "_questao_tela.html",
        {"item": dados_tela, "modo": "questoes", "questao_id": questao_id},
    )


@app.post("/questoes/desempenho")
async def questoes_desempenho():
    return cmd_result(run_cli(["questoes", "desempenho"]))


@app.get("/questoes/template")
def questoes_template():
    """Download do JSON de exemplo (ADR-013, P0-1)."""
    from fastapi.responses import Response

    from athenai.questions.importador import obter_template_questoes

    conteudo = obter_template_questoes()
    return Response(
        content=conteudo,
        media_type="application/json",
        headers={
            "Content-Disposition": 'attachment; filename="questoes_exemplo.json"'
        },
    )


@app.post("/questoes/importar")
async def questoes_importar(
    arquivo: UploadFile = File(...),
    banca: str | None = Form(None),
    ano: int | None = Form(None),
    orgao: str | None = Form(None),
    cargo: str | None = Form(None),
    disciplina: str = Form("Não especificada"),
    assunto: str = Form("Não especificada"),
    academica: bool | None = Form(None),
):
    """Importa questões de JSON ou PDF (upload de arquivo, ADR-013 P0-1).

    Detecta o tipo pelo nome do arquivo: .pdf → extração de PDF;
    .json → importação JSON. Salva em temporário e despacha para o CLI.
    """
    from pathlib import Path as _Path
    import tempfile

    nome = (arquivo.filename or "").lower()
    if not nome.endswith((".json", ".pdf")):
        return cmd_result(
            {
                "exit_code": 1,
                "stdout": "",
                "stderr": "Formato não suportado. Envie um arquivo .json ou .pdf.",
                "success": False,
            }
        )

    # Salva upload em arquivo temporário
    conteudo = await arquivo.read()
    suffix = ".pdf" if nome.endswith(".pdf") else ".json"
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(conteudo)
        caminho_tmp = tmp.name

    try:
        if suffix == ".pdf":
            args = [
                "questoes", "importar-pdf", caminho_tmp,
                "--disciplina", disciplina,
                "--assunto", assunto,
            ]
        else:
            args = ["questoes", "importar", caminho_tmp]
            if academica:
                args.append("--academica")

        if banca:
            args += ["--banca-default", banca]
        if ano is not None:
            args += ["--ano-default", str(ano)]
        if orgao:
            args += ["--orgao-default", orgao]
        if cargo:
            args += ["--cargo-default", cargo]

        return cmd_result(run_cli(args))
    finally:
        # Limpa temporário
        try:
            _Path(caminho_tmp).unlink(missing_ok=True)
        except OSError:
            pass


def _opcoes_tentativas_erro_oob() -> str:
    """<select> de erros atualizado para swap OOB após responder (saneamento).

    Sem isto, o dropdown "Registrar Erro" só refrescava no reload da página
    — a tentativa recém-registrada não aparecia (lacuna registrada na
    validação de uso real 13/12/2026). Mesma fonte da página (`_lista_cli`
    tentativas apenas-erros), só remontada e marcada para troca fora do
    alvo principal do HTMX.
    """
    tentativas, _erro = _lista_cli(
        ["questoes", "tentativas", "--json", "--apenas-erros", "--limite", "20"]
    )
    if tentativas:
        opcoes = '<option value="" selected>Selecione a tentativa…</option>' + "".join(
            '<option value="{}">{}</option>'.format(
                _escape_html(str(t.get("id", ""))),
                _escape_html(str(t.get("label", ""))),
            )
            for t in tentativas
        )
    else:
        opcoes = '<option value="" selected>Nenhuma resposta errada registrada</option>'
    return (
        '<select class="form-select" name="attempt_id" id="erro-aid" '
        f'hx-swap-oob="true">{opcoes}</select>'
    )


@app.post("/questoes/responder")
async def questoes_responder(
    questao_id: str = Form(""),
    resposta: str = Form(""),
    assistencia: str = Form("independente"),
    tempo: int | None = Form(None),
    tempo_segundos: int | None = Form(None),
    confianca: str | int | None = Form(None),
):
    # Aceita string para devolver aviso amigável (em vez de 422) quando a
    # pessoa ainda não escolheu a questão (ou a alternativa) no formulário.
    try:
        qid = int(questao_id.strip())
    except ValueError:
        return _aviso_erro("Selecione uma questão antes de enviar a resposta.")
    if not resposta.strip():
        return _aviso_erro("Marque uma alternativa antes de enviar a resposta.")
    args = ["questoes", "responder", str(qid), resposta.strip(), "--assistencia", assistencia]
    tempo_efetivo = tempo if tempo is not None else tempo_segundos
    if tempo_efetivo is not None:
        args += ["--tempo", str(tempo_efetivo)]
    if confianca is not None:
        mapa = {"chutei": 25, "acho": 60, "certeza": 100}
        confianca_efetiva = mapa.get(str(confianca), confianca)
        args += ["--confianca", str(confianca_efetiva)]
    resultado = run_cli(args)
    resposta_http = cmd_result(resultado)
    if resultado["success"]:
        corpo = resposta_http.body
        if isinstance(corpo, bytes):
            corpo = corpo.decode()
        return HTMLResponse(content=corpo + _opcoes_tentativas_erro_oob())
    return resposta_http


@app.post("/questoes/erro")
async def questoes_erro(
    attempt_id: str = Form(""),
    causa: str = Form(...),
    origem: str = Form("inferida"),
):
    try:
        aid = int(attempt_id.strip())
    except ValueError:
        return _aviso_erro("Selecione uma tentativa antes de registrar a causa.")
    return cmd_result(run_cli(["questoes", "erro", str(aid), causa, "--origem", origem]))


@app.post("/questoes/revisao")
async def questoes_revisao(listar: bool = Form(True), registrar: int | None = Form(None), qualidade: int | None = Form(None)):
    """Lista revisões pendentes (--listar) ou registra revisão (--registrar ID --qualidade 0-5)."""
    args = ["questoes", "revisao"]
    if listar:
        args.append("--listar")
    if registrar is not None:
        args.extend(["--registrar", str(registrar)])
        if qualidade is not None:
            args.extend(["--qualidade", str(qualidade)])
    return cmd_result(run_cli(args))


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
    # Geração pelo LLM em thread — não congela o servidor (R5, C1).
    return cmd_result(await run_in_threadpool(run_cli, args))


@app.post("/questoes/deletar")
async def questoes_deletar(questao_id: int = Form(...)):
    # A confirmação real acontece no navegador (hx-confirm nomeando a questão,
    # ADR-013 P0-2); `--forcar` apenas informa ao CLI que a pergunta foi
    # respondida — ele AINDA recusa questões com tentativas, para não apagar
    # histórico de aprendizagem, e a GUI mostra essa recusa ao usuário.
    args = ["questoes", "deletar", str(questao_id), "--forcar"]
    return cmd_result(run_cli(args))


# ===== Plano =====

@app.get("/plano", response_class=HTMLResponse)
async def plano_page(request: Request):
    return templates.TemplateResponse(request, "plano.html", {"r": _resumo()})


@app.post("/plano/gerar")
async def plano_gerar(
    edital_chave: str = Form(""),
    versao: str | None = Form(None),
    com_conhecimento: bool = Form(False),
):
    # edital_chave vazio → 422 no formato FastAPI; o app.js (mensagemDeFalha)
    # extrai o nome do campo, marca o input com aria-invalid e foca.
    if not edital_chave or not edital_chave.strip():
        return JSONResponse(
            status_code=422,
            content={
                "detail": [
                    {
                        "type": "value_error",
                        "loc": ["body", "edital_chave"],
                        "msg": "selecione ou digite a chave do edital.",
                    }
                ]
            },
        )
    # `plano` não tem --horas no CLI; horas vêm do perfil/entrevista.
    # Versão vazia = deixar o resolvedor escolher a melhor utilizável.
    args = ["plano", edital_chave.strip()]
    if versao and versao.strip():
        args += ["--versao", versao.strip()]
    if com_conhecimento:
        args.append("--com-conhecimento")
    return cmd_result(run_cli(args))


# ===== Ciclo de estudos (ADR-010) =====

def _jornadas_ranking() -> list[dict[str, Any]]:
    """Ranking de atenção entre jornadas via CLI (`jornadas listar --json`)."""
    result = run_cli(["jornadas", "listar", "--json"])
    saida = result["stdout"].strip()
    if saida:
        try:
            dados = json.loads(saida)
            if isinstance(dados, dict) and isinstance(dados.get("jornadas"), list):
                return dados["jornadas"]
        except json.JSONDecodeError:
            pass
    return []


def _ciclo_status(journey_id: int | None = None) -> dict[str, Any]:
    """Estado do ciclo via `athenai ciclo status --json` (fonte única: o CLI)."""
    args = ["ciclo", "status", "--json"]
    if journey_id is not None:
        args += ["--journey-id", str(journey_id)]
    result = run_cli(args)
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


async def _acao_ciclo(request: Request, args: list[str]) -> HTMLResponse:
    """Executa uma ação do ciclo e devolve o painel atualizado.

    O CLI devolve JSON com a mensagem da ação; quando recusa (exit 2) o
    motivo vem como texto simples e vira alerta de erro — nada é engolido.

    Assíncrono com CLI em thread (`run_in_threadpool`): o caminho
    `bloco-encerrar` despacha a remoção do foco, que pode pedir senha
    (sudo/pkexec) e levar minutos — rodar isso síncrono congelava a GUI
    inteira (validação de uso real 13/12/2026: GET / não respondia durante
    o POST do "Concluir bloco").
    """
    result = await run_in_threadpool(run_cli, [*args, "--json"])
    stdout = result["stdout"].strip()
    if result["success"] and stdout:
        try:
            dados = json.loads(stdout)
            return _painel_ciclo(
                request,
                mensagem=dados.get("mensagem"),
                # aviso honesto da ação (Etapa 1 da ADR-015) em chip de alerta
                erro=dados.get("aviso"),
            )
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
    return await _acao_ciclo(request, args)


@app.post("/ciclo/bloco/iniciar")
async def ciclo_bloco_iniciar(request: Request):
    return await _acao_ciclo(request, ["ciclo", "bloco-iniciar"])


@app.post("/ciclo/bloco/encerrar")
async def ciclo_bloco_encerrar(request: Request, resultado: str = Form(...),
                               motivo: str = Form("")):
    args = ["ciclo", "bloco-encerrar", "--resultado", resultado]
    if motivo.strip():
        args += ["--motivo", motivo.strip()]
    return await _acao_ciclo(request, args)


@app.post("/ciclo/bloco/adiar")
async def ciclo_bloco_adiar(request: Request, motivo: str = Form("")):
    args = ["ciclo", "bloco-adiar"]
    if motivo.strip():
        args += ["--motivo", motivo.strip()]
    return await _acao_ciclo(request, args)


@app.post("/ciclo/bloco/pular")
async def ciclo_bloco_pular(request: Request, motivo: str = Form("")):
    return await _acao_ciclo(request, ["ciclo", "bloco-pular", "--motivo", motivo.strip()])


@app.post("/ciclo/concluir")
async def ciclo_concluir(request: Request):
    return await _acao_ciclo(request, ["ciclo", "concluir"])


def _args_dificuldade(
    motivo: str, disciplina: str = "", topico: str = ""
) -> list[str]:
    args = ["ciclo", "dificuldade", "--motivo", motivo.strip()]
    if disciplina.strip():
        args += ["--disciplina", disciplina.strip()]
    if topico.strip():
        args += ["--topico", topico.strip()]
    return args


@app.post("/ciclo/dificuldade")
async def ciclo_dificuldade(
    request: Request,
    motivo: str = Form(...),
    disciplina: str = Form(""),
    topico: str = Form(""),
):
    """Registra dificuldade na sessão aberta (Etapa 2, cenário 7)."""
    return await _acao_ciclo(
        request, _args_dificuldade(motivo, disciplina, topico)
    )


@app.post("/ciclo/revisoes")
async def ciclo_revisoes(request: Request):
    """Inclui revisões SM-2 vencidas no ciclo (Etapa 2, cenário 9)."""
    return await _acao_ciclo(request, ["ciclo", "revisoes"])


# ===== Estudar agora — espaço único da sessão (prompt 02, lote 1) =====

def _ctx_estudar(mensagem: str | None = None, erro: str | None = None,
                 resumo_sessao: dict[str, Any] | None = None) -> dict[str, Any]:
    """Contexto do /estudar: estado do ciclo + erros recentes do assunto.

    O status do ciclo vem PRIMEIRO (ordem importa para o contrato dos
    testes e para ler o contexto já atualizado pós-ação); só então os
    erros recentes do assunto do bloco são buscados via CLI — a GUI
    nunca lê o banco direto. Sem contexto (Situação B/erro), nenhuma
    busca extra é feita.
    """
    ciclo = _ciclo_status()
    erros_recentes: list[dict[str, Any]] = []
    if ciclo.get("ciclo"):
        contexto = ciclo.get("sessao_em_andamento") or ciclo.get("proximo")
        if contexto and contexto.get("disciplina"):
            args_erros = [
                "questoes", "tentativas", "--json", "--apenas-erros",
                "--limite", "5", "--disciplina", contexto["disciplina"],
            ]
            if contexto.get("topico"):
                args_erros += ["--assunto", contexto["topico"]]
            erros_recentes, _ = _lista_cli(args_erros)
    return {
        "ciclo": ciclo,
        "mensagem": mensagem,
        "erro": erro,
        "erros_recentes": erros_recentes,
        # resumo da sessão recém-encerrada (lote 7): só existe na
        # resposta imediata do encerrar; abertura normal vem None
        "resumo_sessao": resumo_sessao,
    }


def _pagina_estudar(
    request: Request, *, mensagem: str | None = None, erro: str | None = None
) -> HTMLResponse:
    """Página completa `/estudar` (Situações A/B/C do ADR-010).

    Cabeçalho só com rótulos legíveis (disciplina — tópico, horário):
    IDs técnicos (block_id, session_id) ficam no JSON do CLI, nunca no
    HTML. Sem item novo no menu — a página é alcançável pelo card do
    dashboard e pelo painel do ciclo.
    """
    return templates.TemplateResponse(
        request, "estudar.html", _ctx_estudar(mensagem, erro)
    )


def _fragmento_estudar(
    request: Request, *, mensagem: str | None = None, erro: str | None = None,
    resumo_sessao: dict[str, Any] | None = None,
) -> HTMLResponse:
    """Fragmento `#estudar-estado` — é o que as ações HTMX devolvem."""
    return templates.TemplateResponse(
        request, "_estudar_estado.html",
        _ctx_estudar(mensagem, erro, resumo_sessao=resumo_sessao),
    )


async def _acao_estudar(request: Request, args: list[str]) -> HTMLResponse:
    """Executa ação do ciclo e devolve o fragmento `/estudar` atualizado.

    Mesmo contrato de `_acao_ciclo` (CLI em thread; JSON com `mensagem`;
    exit 2 vira alerta honesto), mas renderizando `_estudar_estado.html`:
    os botões miram `#estudar-estado`, então estado + seções são trocados
    juntos e nada fica desatualizado após a ação.
    """
    result = await run_in_threadpool(run_cli, [*args, "--json"])
    stdout = result["stdout"].strip()
    if result["success"] and stdout:
        try:
            dados = json.loads(stdout)
            return _fragmento_estudar(
                request, mensagem=dados.get("mensagem"),
                # aviso honesto da ação (Etapa 1 da ADR-015, ex.: conclusão
                # convertida em interrupção) — chip de alerta, não status ok
                erro=dados.get("aviso"),
                resumo_sessao=dados.get("resumo_sessao"),
            )
        except json.JSONDecodeError:
            pass
    return _fragmento_estudar(request, erro=_texto(result))


@app.get("/estudar", response_class=HTMLResponse)
async def estudar_page(request: Request):
    return _pagina_estudar(request)


@app.post("/estudar/sessao/iniciar")
async def estudar_sessao_iniciar(request: Request):
    return await _acao_estudar(request, ["ciclo", "bloco-iniciar"])


@app.post("/estudar/sessao/encerrar")
async def estudar_sessao_encerrar(
    request: Request, resultado: str = Form(...), motivo: str = Form("")
):
    args = ["ciclo", "bloco-encerrar", "--resultado", resultado]
    if motivo.strip():
        args += ["--motivo", motivo.strip()]
    return await _acao_estudar(request, args)


@app.post("/estudar/dificuldade")
async def estudar_dificuldade(
    request: Request,
    motivo: str = Form(...),
    disciplina: str = Form(""),
    topico: str = Form(""),
):
    """Registra dificuldade na sessão aberta (passo 3 do fluxo)."""
    return await _acao_estudar(
        request, _args_dificuldade(motivo, disciplina, topico)
    )


@app.post("/estudar/revisoes")
async def estudar_revisoes(request: Request):
    """Inclui revisões SM-2 vencidas no ciclo (passo 4 do fluxo)."""
    return await _acao_estudar(request, ["ciclo", "revisoes"])


# ===== Foco (bloqueio de distrações, integrado ao ciclo) =====

def _foco_estado() -> dict[str, Any]:
    """Estado do foco via CLI (`--json`): status, perfis e daemon.

    A GUI nunca toca no banco nem no /etc/hosts direto — ela só exibe o que o
    CLI reporta e dispara ações dele (mesma regra das demais páginas).
    """
    result = run_cli(["foco", "status", "--json"])
    estado: dict[str, Any] = {"status": {}, "perfis": [], "daemon": {"rodando": False}}
    saida = result["stdout"].strip()
    if saida:
        try:
            estado["status"] = json.loads(saida)
        except json.JSONDecodeError:
            estado["erro"] = f"saída ilegível do CLI: {saida[:200]}"
    elif not result["success"]:
        estado["erro"] = _texto(result)

    result = run_cli(["foco", "perfil", "listar", "--json"])
    saida = result["stdout"].strip()
    if saida:
        try:
            dados = json.loads(saida)
            estado["perfis"] = dados.get("perfis", [])
        except json.JSONDecodeError:
            pass

    result = run_cli(["foco", "daemon", "status", "--json"])
    saida = result["stdout"].strip()
    if saida:
        try:
            estado["daemon"] = json.loads(saida)
        except json.JSONDecodeError:
            pass
    return estado


def _foco_mensagem_ativacao(dados: dict[str, Any]) -> str:
    """Resumo curto do resultado do `foco ativar` para o chip de status."""
    partes = [f"Foco ativado — perfil {dados.get('perfil', '?')}"]
    resultados = dados.get("resultados") or {}
    camadas = []
    precisa_reiniciar = False
    for nome, res in resultados.items():
        if not isinstance(res, dict):
            continue
        if res.get("ok"):
            camadas.append(f"{nome} ✓")
            if res.get("precisa_reiniciar"):
                precisa_reiniciar = True
        else:
            motivo = res.get("erro") or res.get("msg") or "falhou"
            camadas.append(f"{nome} ✗ ({str(motivo)[:60]})")
    if camadas:
        partes.append("; ".join(camadas))
    if precisa_reiniciar:
        partes.append("⚠ Reinicie Chrome/Firefox para aplicar")
    return " — ".join(partes)


def _foco_mensagem_desativacao(dados: dict[str, Any]) -> str:
    """Resumo do `foco desativar` para o chip de status.

    O JSON devolve o mesmo `resultados` do ativar; a mensagem antiga era
    `_foco_mensagem_ativacao` e dizia "Foco ativado" após uma desativação
    (validação de uso real 13/12/2026).
    """
    partes = ["Foco desativado"]
    resultados = dados.get("resultados") or {}
    camadas = []
    falhas = []
    precisa_reiniciar = False
    for nome, res in resultados.items():
        if not isinstance(res, dict):
            continue
        if res.get("ok"):
            camadas.append(f"{nome} ✓")
            if res.get("precisa_reiniciar"):
                precisa_reiniciar = True
        else:
            falhas.append(nome)
            motivo = res.get("erro") or res.get("msg") or "falhou"
            camadas.append(f"{nome} ✗ ({str(motivo)[:60]})")
    if camadas:
        partes.append("; ".join(camadas))
    if precisa_reiniciar:
        partes.append("⚠ Reinicie Chrome/Firefox para aplicar")
    if falhas:
        partes.append(
            "bloqueio permanece — rode `athenai foco desativar` no terminal"
        )
    return " — ".join(partes)


def _painel_foco(request: Request, *, mensagem: str | None = None,
                 erro: str | None = None) -> HTMLResponse:
    """Fragmento do foco — é o que as ações HTMX devolvem."""
    return templates.TemplateResponse(
        request,
        "_foco_painel.html",
        {"foco": _foco_estado(), "mensagem": mensagem, "erro": erro},
    )


async def _acao_foco(request: Request, args: list[str], *, timeout: int = 200) -> HTMLResponse:
    """Executa uma ação do foco e devolve o painel atualizado.

    O bloqueio pode pedir senha (sudo/pkexec) e levar mais que o padrão —
    timeout maior, com falha honesta quando estoura. CLI em thread para o
    event loop da GUI continuar respondendo durante a espera (validação
    13/12/2026).
    """
    result = await run_in_threadpool(run_cli, [*args, "--json"], timeout=timeout)
    stdout = result["stdout"].strip()
    if result["success"] and stdout:
        try:
            dados = json.loads(stdout)
            if isinstance(dados, dict) and "resultados" in dados:
                if "perfil" in dados:
                    return _painel_foco(request, mensagem=_foco_mensagem_ativacao(dados))
                # `foco desativar` devolve o mesmo "resultados" sem "perfil"
                # — dizer "Foco ativado" aqui seria mentira (validação 13/12).
                return _painel_foco(
                    request, mensagem=_foco_mensagem_desativacao(dados)
                )
            if isinstance(dados, dict) and "mensagem" in dados:
                return _painel_foco(request, mensagem=dados.get("mensagem"))
        except json.JSONDecodeError:
            pass
    return _painel_foco(request, erro=_texto(result))


@app.get("/foco", response_class=HTMLResponse)
async def foco_page(request: Request):
    return templates.TemplateResponse(request, "foco.html", {"foco": _foco_estado()})


@app.post("/foco/ativar")
async def foco_ativar(request: Request, perfil: int | None = Form(None),
                      duracao: int | None = Form(None)):
    """Ativa o modo foco (nível 3: o formulário pede confirmação no navegador)."""
    args = ["foco", "ativar"]
    if perfil:
        args += ["--perfil", str(perfil)]
    if duracao:
        args += ["--duracao", str(duracao)]
    return await _acao_foco(request, args)


@app.post("/foco/desativar")
async def foco_desativar(request: Request):
    return await _acao_foco(request, ["foco", "desativar"])


@app.post("/foco/perfil/criar")
async def foco_perfil_criar(
    request: Request,
    nome: str = Form(...),
    descricao: str = Form(""),
    dominios: str = Form(""),
    processos: str = Form(""),
    bloquear_chrome: str = Form(""),
    bloquear_firefox: str = Form(""),
):
    args = ["foco", "perfil", "criar", nome.strip()]
    if descricao.strip():
        args += ["--descricao", descricao.strip()]
    if dominios.strip():
        args += ["--dominios", dominios.strip()]
    if processos.strip():
        args += ["--processos", processos.strip()]
    if not bloquear_chrome:
        args += ["--sem-chrome"]
    if not bloquear_firefox:
        args += ["--sem-firefox"]
    return await _acao_foco(request, args)


@app.post("/foco/perfil/remover")
async def foco_perfil_remover(request: Request, id: int = Form(...)):
    """Remover perfil (nível 3 — destrutivo, pede confirmação no navegador)."""
    return await _acao_foco(request, ["foco", "perfil", "remover", str(id), "--forcar"])


@app.post("/foco/config/ciclo")
async def foco_config_ciclo(request: Request, estado: str = Form(...)):
    if estado not in ("ligar", "desligar"):
        return _painel_foco(request, erro="estado inválido (use ligar ou desligar)")
    return await _acao_foco(request, ["foco", "config", "ciclo", estado])


@app.post("/foco/config/whitelist")
async def foco_config_whitelist(request: Request, dominios: str = Form(...)):
    return await _acao_foco(request, ["foco", "config", "whitelist", "--adicionar", dominios.strip()])


@app.post("/foco/config/definir-padrao")
async def foco_config_definir_padrao(request: Request, id: int = Form(...)):
    return await _acao_foco(request, ["foco", "config", "definir-padrao", str(id)])


# ===== Conhecimento =====

@app.get("/conhecimento", response_class=HTMLResponse)
async def conhecimento_page(request: Request):
    documentos, erro_documentos = _lista_cli(
        ["conhecimento", "listar", "--json", "--limite", "200"]
    )
    return templates.TemplateResponse(
        request,
        "conhecimento.html",
        {"r": _resumo(), "documentos": documentos, "erro_documentos": erro_documentos},
    )


@app.post("/conhecimento/importar")
async def conhecimento_importar(
    arquivo: str = Form(...),
    disciplina: str | None = Form(None),
    assunto: str | None = Form(None),
    oportunidade: str | None = Form(None),
    edital: str | None = Form(None),
):
    # IDs opcionais chegam como string (campo vazio = sem filtro): normaliza
    # aqui para nunca estourar 422 em campo opcional (R3, auditoria C1).
    oportunidade_id = _id_opcional(oportunidade)
    edital_id = _id_opcional(edital)
    args = ["conhecimento", "importar", arquivo]
    if oportunidade_id is not None:
        args += ["--oportunidade", str(oportunidade_id)]
    if edital_id is not None:
        args += ["--edital", str(edital_id)]
    # Tags ADR-014: campo vazio/whitespace do HTMX vira flag ausente —
    # nunca `--disciplina ""` (tag vazia não existe; CLI normaliza de novo).
    if (disciplina or "").strip():
        args += ["--disciplina", disciplina.strip()]
    if (assunto or "").strip():
        args += ["--assunto", assunto.strip()]
    return cmd_result(run_cli(args))


@app.post("/conhecimento/buscar")
async def conhecimento_buscar(
    query: str = Form(...),
    top_k: str | None = Form(None),
    oportunidade: str | None = Form(None),
):
    limite, erro = _inteiro_valido(top_k, padrao=10, nome="Top-K")
    if erro:
        return _aviso_erro(erro)
    oportunidade_id = _id_opcional(oportunidade)
    args = ["conhecimento", "buscar", query, "--limite", str(limite)]
    if oportunidade_id is not None:
        args += ["--oportunidade", str(oportunidade_id)]
    return cmd_result(run_cli(args))


@app.post("/conhecimento/perguntar")
async def conhecimento_perguntar(
    query: str = Form(...),
    top_k: str | None = Form(None),
    oportunidade: str | None = Form(None),
):
    top, erro = _inteiro_valido(top_k, padrao=5, nome="Top-K")
    if erro:
        return _aviso_erro(erro)
    oportunidade_id = _id_opcional(oportunidade)
    args = ["conhecimento", "perguntar", query, "--top-k", str(top)]
    if oportunidade_id is not None:
        args += ["--oportunidade", str(oportunidade_id)]
    return cmd_result(run_cli(args))


@app.post("/conhecimento/remover")
async def conhecimento_remover(doc_id: int = Form(...)):
    # A confirmação real acontece no navegador (hx-confirm nomeando o
    # arquivo e seus trechos); aqui o `--forcar` só informa ao CLI que a
    # pergunta interativa já foi respondida — a GUI não é interativa.
    return cmd_result(run_cli(["conhecimento", "remover", str(doc_id), "--forcar"]))


# ===== Editais e Trilhas (ADR-006) =====

def _lista_editais() -> tuple[list[dict[str, Any]], str | None]:
    """Lista real de editais (`athenai edital listar --json`)."""
    return _lista_cli(["edital", "listar", "--json"])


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
        etapa="importação do edital (validação, acervo e extração)",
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
    result = run_cli(
        ["edital", "extrair", chave],
        timeout=300,
        etapa="extração estruturada do edital",
    )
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


@app.get("/trilhas/_form-editar/{nome}", response_class=HTMLResponse)
async def trilhas_form_editar(request: Request, nome: str):
    """Formulário de edição de trilha (para carregar via HTMX)."""
    dados, erro = _dados_trilha_json(nome)
    if erro:
        return templates.TemplateResponse(request, "_trilha_form_editar.html", {"trilha": {"nome": nome, "escolaridade": ""}, "mensagem": "erro", "tipo": "erro", "icone": "alert-triangle", "texto": erro, "csrf_token": ""})
    return templates.TemplateResponse(request, "_trilha_form_editar.html", {"trilha": dados, "csrf_token": ""})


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


@app.post("/trilhas/{nome}/editar", response_class=HTMLResponse)
async def trilhas_editar(
    request: Request,
    nome: str,  # path parameter (nome atual da URL)
    nome_atual: str = Form(...),  # hidden field com nome atual
    novo_nome: str = Form(..., alias="nome"),  # campo do form com novo nome
    escolaridade: str | None = Form(None),
):
    """Editar uma trilha existente.

    Mesmo padrão de `trilhas_criar`: página completa recarregada com a
    lista atualizada e alerta de sucesso/erro. Devolver o fragmento cru
    de `cmd_result` como resposta deixava o usuário numa página sem
    navegação após salvar (validação prompt 01, lote 1.2).
    """
    args = ["trilha", "editar", nome_atual]
    if novo_nome != nome_atual:
        args += ["--nome", novo_nome]
    if escolaridade is not None:
        args += ["--escolaridade", escolaridade]
    result = run_cli(args)
    texto = _texto(result)

    contexto = _contexto_trilhas()
    if result["success"]:
        contexto["mensagem"] = "sucesso"
        contexto["tipo"] = "sucesso"
        contexto["icone"] = "check-circle"
    else:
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
    return templates.TemplateResponse(
        request,
        "config.html",
        {"r": _resumo(), "vault": _vault_estado()},
    )


def _vault_estado() -> dict[str, Any]:
    """Estado do cofre para a página — **leitura pura** (GET nunca escreve)."""
    from athenai.core.database import get_session
    from athenai.vault.config import formatar_ultima_sync, obter_config

    try:
        with get_session() as db:
            config = obter_config(db, criar=False)
    except Exception as exc:  # página nunca pode quebrar por isso
        return {"erro": f"não consegui ler a configuração do cofre: {exc}"}
    if config is None:
        return {"vault_path": "", "auto_sync": False, "intervalo": None,
                "ultima_sync": "nunca"}
    return {
        "vault_path": config.vault_path or "",
        "auto_sync": bool(config.auto_sync),
        "intervalo": config.sync_interval_minutes,
        "ultima_sync": formatar_ultima_sync(config.last_sync_at),
    }


def _resposta_cfg(corpo: str) -> HTMLResponse:
    """Fragmento HTMX padrão da página de configuração."""
    return HTMLResponse(content=f'<pre class="saida">{_escape_html(corpo)}</pre>')


def _testar_cofre(caminho: str) -> str:
    """Valida o caminho do usuário SEM escrever nele (auditoria A4, B-rotas).

    Antes esta rota rodava `athenai vault exportar --vault <caminho>` direto —
    ou seja, exportava para o cofre REAL do usuário só de "testar". Agora:
    1. valida o caminho informado (não destrutivo, sem tocar no disco);
    2. roda a exportação **real** num cofre temporário (`mkdtemp`) e apaga;
    3. diz o que aconteceu e que NADA foi gravado no cofre do usuário.

    Exportar de verdade é decisão do usuário, pelo CLI
    `athenai vault exportar --vault ...` — esta página nunca faz isso.
    """
    from athenai.vault.config import dirs_proibidos, validar_vault_path

    try:
        alvo = validar_vault_path(caminho, proibidos=dirs_proibidos())
    except ValueError as erro:
        return (
            f"caminho INVÁLIDO: {erro}\n"
            "nada foi gravado no seu cofre (a validação não escreve em lugar nenhum)"
        )

    temporario = Path(tempfile.mkdtemp(prefix="athenai-vault-teste-"))
    try:
        # prova de escrita + exportação de verdade, só no cofre temporário
        (temporario / ".athenai-prova-de-escrita").write_text("ok", encoding="utf-8")
        try:
            r = run_cli(["vault", "exportar", "--vault", str(temporario)])
        except Exception as erro:  # subprocesso indisponível: honesto, sem inventar
            r = {"exit_code": -1, "stdout": "", "stderr": str(erro), "success": False}
        arquivos = sum(1 for p in temporario.rglob("*") if p.is_file())
        if r["success"]:
            escrita = (
                "escrita funcionou: exportação real concluída no cofre temporário "
                f"({arquivos} arquivo(s))"
            )
        else:
            escrita = (
                "o caminho é válido e aceita escrita, mas a exportação falhou: "
                f"{_texto(r)}"
            )
    finally:
        shutil.rmtree(temporario, ignore_errors=True)

    return (
        f"caminho válido: {alvo}\n"
        f"{escrita}\n"
        f"NADA foi gravado no seu cofre ({alvo}) — o teste roda num cofre "
        "temporário que foi apagado ao final.\n"
        f"Para exportar de verdade, use o CLI: athenai vault exportar --vault {alvo}"
    )


@app.post("/config/testar")
async def config_testar(
    vault_path: str | None = Form(None),
    telegram_token: str | None = Form(None),
    telegram_chat: str | None = Form(None),
    gemini_key: str | None = Form(None),
):
    results: dict[str, Any] = {}
    if vault_path and vault_path.strip():
        # Nunca escreve no cofre informado: teste em cofre temporário.
        results["vault"] = _testar_cofre(vault_path.strip())
    if telegram_token and telegram_chat:
        results["telegram"] = "credenciais fornecidas (envio real requer monitor)"
    if gemini_key and gemini_key.strip():
        # Validação de verdade: uma chamada mínima ao Gemini com a chave
        # informada (mesmo caminho de /config/salvar). Sem chave, nada é
        # testado — nunca se afirma validação que não foi feita.
        try:
            results["gemini"] = _validar_gemini(gemini_key.strip())
        except Exception as exc:  # o teste nunca pode derrubar a página
            results["gemini"] = f"não foi possível testar a chave: {exc}"
    if not results:
        results["aviso"] = "nada para testar (informe a chave do Gemini para validá-la)"
    body = "\n".join(f"{k}: {v}" for k, v in results.items())
    return HTMLResponse(content=f'<pre class="saida">{_escape_html(body)}</pre>')


def _validar_gemini(chave: str) -> str:
    """Valida a chave com uma chamada **real mínima** ao Gemini (honesto).

    Mensagem nunca contém a chave; em recusa (401, cota, rede) devolve o motivo
    exato do provedor — o usuário vê por que não valeu, sem mistério.
    """
    from athenai.llm.erros import ErroProvedor
    from athenai.llm.provedores import GeminiProvedor

    provedor = GeminiProvedor(api_key=chave)
    try:
        resposta = provedor.gerar(
            modelo="gemini-2.5-flash",
            prompt="Responda apenas: ok",
            sistema=None,
            timeout_s=20.0,
        )
    except ErroProvedor as erro:
        return f"chave recusada pelo Gemini: {erro}"
    segundos = resposta.latencia_ms / 1000
    return f"chave válida — gemini-2.5-flash respondeu em {segundos:.1f}s"


# valores aceitos para o checkbox `auto_sync` (HTML envia "on")
_SYNC_LIGADO = {"on", "true", "1", "sim", "yes"}


@app.post("/config/salvar")
async def config_salvar(request: Request):
    """Salva a configuração do cofre no banco e a chave Gemini no `.env`.

    Cofre (`vault_config`, id=1): caminho validado sem escrever nele, checkbox
    de sincronização automática e intervalo — persistidos no banco para a fase
    A3 (worker) usar. Chave Gemini: mantém o comportamento anterior inalterado
    (`.env` preservando as demais linhas, aplicada no processo e validada com
    chamada real ao provedor).

    Campos ausentes não são tocados: um POST só com `gemini_key` continua
    salvando só a chave, como antes. O formulário é lido da `Request` porque
    Pydantic/FastAPI convertem `""` em `None` em `str | None` — e aqui importa
    a diferença entre "campo enviado vazio" (recusar com clareza) e "campo não
    enviado" (não mexer).
    """
    form = await request.form()

    def enviado(nome: str) -> bool:
        return nome in form

    def texto(nome: str) -> str:
        valor = form.get(nome)
        return valor if isinstance(valor, str) else ""

    gemini_enviado = enviado("gemini_key")
    gemini_key = texto("gemini_key")
    vault_enviado = enviado("vault_path")
    vault_path = texto("vault_path")
    auto_enviado = enviado("auto_sync")
    auto_sync = texto("auto_sync")
    intervalo_enviado = enviado("sync_interval_minutes")
    sync_interval_minutes = texto("sync_interval_minutes")

    linhas: list[str] = []

    # ----- cofre Obsidian: banco, nunca o .env -----
    tem_cofre = vault_enviado or auto_enviado or intervalo_enviado
    if tem_cofre:
        from athenai.core.database import get_session
        from athenai.vault.config import (
            dirs_proibidos,
            formatar_ultima_sync,
            obter_config,
            salvar_config,
            validar_vault_path,
        )

        campos: dict[str, Any] = {}
        if vault_enviado:
            try:
                campos["vault_path"] = str(
                    validar_vault_path(vault_path, proibidos=dirs_proibidos())
                )
            except ValueError as erro:
                return _resposta_cfg(f"cofre recusado: {erro}\nnada foi salvo.")

        # Checkbox desmarcado NÃO vem no formulário (regra do HTMX). Como o
        # botão "Salvar cofre" envia sempre os três campos, dentro deste bloco
        # a ausência de `auto_sync` significa desligar — assim o toggle funciona
        # nos dois sentidos.
        ligado = auto_enviado and auto_sync.strip().lower() in _SYNC_LIGADO
        campos["auto_sync"] = ligado

        if intervalo_enviado and sync_interval_minutes.strip():
            try:
                intervalo = int(sync_interval_minutes.strip())
            except ValueError:
                intervalo = 0
            if intervalo < 1:
                return _resposta_cfg(
                    "intervalo de sincronização inválido: use um número de "
                    "minutos maior que zero (ex.: 60)\nnada foi salvo."
                )
            campos["sync_interval_minutes"] = intervalo

        try:
            with get_session() as db:
                atual = obter_config(db, criar=False)
                caminho_final = campos.get(
                    "vault_path", atual.vault_path if atual else None
                )
                if ligado and not caminho_final:
                    return _resposta_cfg(
                        "informe o caminho do cofre antes de ligar a "
                        "sincronização automática\nnada foi salvo."
                    )
                config = salvar_config(db, **campos)
                caminho = config.vault_path or "não configurado"
                ultima = formatar_ultima_sync(config.last_sync_at)
        except ValueError as erro:
            return _resposta_cfg(f"cofre recusado: {erro}\nnada foi salvo.")
        except Exception as erro:  # banco indisponível: dizer, não inventar
            return _resposta_cfg(
                f"não consegui salvar a configuração do cofre: {erro}\n"
                "nada foi salvo."
            )

        linhas.append(f"cofre salvo no banco (vault_config): {caminho}")
        linhas.append(
            "sincronização automática: "
            f"{'ligada' if config.auto_sync else 'desligada'} — "
            f"intervalo {config.sync_interval_minutes} min"
        )
        linhas.append(f"última sincronização: {ultima}")

    # ----- chave Gemini: .env (comportamento original preservado) -----
    chave = gemini_key.strip()
    if not chave:
        if not tem_cofre:
            return _resposta_cfg("nenhuma chave informada")
        if gemini_enviado:
            linhas.append(
                "GEMINI_API_KEY: nenhuma chave informada (o .env não foi alterado)"
            )
        return _resposta_cfg("\n".join(linhas))

    caminho_env = repo_root() / ".env"
    try:
        salvar_env_var(caminho_env, "GEMINI_API_KEY", chave)
    except OSError as erro:
        linhas.append(f"não consegui gravar {caminho_env}: {erro}")
        return _resposta_cfg("\n".join(linhas))

    os.environ["GEMINI_API_KEY"] = chave  # processo atual + subprocessos do run_cli
    linhas.append(
        f"GEMINI_API_KEY salva em {caminho_env} (permissão 0600, fora do Git)"
    )
    try:
        linhas.append(f"validação: {_validar_gemini(chave)}")
    except Exception as exc:  # o teste nunca pode derrubar a página
        linhas.append(f"validação: não foi possível testar a chave: {exc}")
    return _resposta_cfg("\n".join(linhas))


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
async def professores_page(request: Request, materia_filtro: str = ""):
    """Página de gerenciamento de professores.

    O filtro de matéria é aplicado **no servidor**: o HTMX envia
    `materia_filtro` e recebe de volta só o conteúdo de `#listaProfessores`
    (antes o parâmetro era ignorado e a lista nunca filtrava).
    """
    result = run_cli(["conhecimento", "professor", "listar", "--json", "--so-ativos"])
    professores = []
    if result["success"] and result["stdout"].strip():
        try:
            dados = json.loads(result["stdout"])
            if isinstance(dados, list):
                professores = dados
        except json.JSONDecodeError:
            pass

    filtro = (materia_filtro or "").strip()
    if filtro:
        alvo = filtro.lower()
        professores = [
            p for p in professores if alvo in str(p.get("materia") or "").lower()
        ]

    contexto: dict[str, Any] = {
        "professores": professores,
        "materia_filtro": filtro,
        "r": _resumo(),
    }
    if (request.headers.get("hx-request") or "").lower() == "true":
        return templates.TemplateResponse(request, "_professores_lista.html", contexto)
    return templates.TemplateResponse(request, "professores.html", contexto)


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


# ===== Coordenador (ADR-011, etapa 1) =====
# Camada fina: a página só exibe o que `athenai coordenador` reporta e
# dispara o tick dele — mesma regra das demais páginas, sem regra duplicada.

def _coordenador_dados() -> dict[str, Any]:
    """Estado da caixa de entrada via CLI `--json` (nunca toca no banco)."""
    result = run_cli(["coordenador", "caixa", "--json", "--estado", "todos"])
    saida = result["stdout"].strip()
    if result["success"] and saida:
        try:
            dados = json.loads(saida)
            dados.setdefault("saude", {})
            dados.setdefault("propostas", [])
            return dados
        except json.JSONDecodeError:
            pass
    return {
        "saude": {"ultima_execucao": None, "pendentes": 0, "erros_recentes": []},
        "propostas": [],
        "erro": _texto(result) or "não foi possível ler a caixa de entrada",
    }


def _coordenador_acao(request: Request, args: list[str]) -> HTMLResponse:
    """Executa um tick e re-renderiza a página com o resultado honesto."""
    result = run_cli(args, timeout=60)
    texto = _texto(result).strip()
    if result["success"]:
        contexto: dict[str, Any] = {
            "dados": _coordenador_dados(),
            "mensagem": texto or "tick executado",
            "erro": None,
        }
    else:
        contexto = {
            "dados": _coordenador_dados(),
            "mensagem": None,
            "erro": texto or "falha ao executar o tick",
        }
    return templates.TemplateResponse(request, "coordenador.html", contexto)


@app.get("/coordenador", response_class=HTMLResponse)
async def coordenador_page(request: Request):
    return templates.TemplateResponse(
        request, "coordenador.html", {"dados": _coordenador_dados()}
    )


@app.post("/coordenador/rodar")
async def coordenador_rodar(request: Request):
    return _coordenador_acao(request, ["coordenador", "rodar"])


@app.post("/coordenador/rodar/dry-run")
async def coordenador_rodar_dry_run(request: Request):
    return _coordenador_acao(request, ["coordenador", "rodar", "--dry-run"])


@app.post("/coordenador/pausar")
async def coordenador_pausar(request: Request):
    return _coordenador_acao(request, ["coordenador", "pausar"])


@app.post("/coordenador/retomar")
async def coordenador_retomar(request: Request):
    return _coordenador_acao(request, ["coordenador", "retomar"])


@app.post("/coordenador/pergunta/responder")
async def coordenador_pergunta_responder(
    request: Request,
    id: int = Form(...),
    acao: str = Form("responder"),
    resposta: str = Form(""),
):
    """Responde a uma pergunta (etapa 3) via CLI — mesma regra do terminal."""
    args = ["coordenador", "responder", str(id), "--json"]
    if acao == "nao_sei":
        args.append("--nao-sei")
    elif acao == "pular":
        args.append("--pular")
    elif resposta.strip():
        args += ["--resposta", resposta.strip()]
    else:
        return _coordenador_acao(request, ["coordenador", "responder", str(id), "--json"])
    return _coordenador_acao(request, args)


@app.post("/coordenador/desfazer")
async def coordenador_desfazer(request: Request, id: int = Form(...)):
    """Desfaz proposta nível 2 (etapa 4) via CLI — recusa honesta se houve conflito."""
    return _coordenador_acao(
        request, ["coordenador", "desfazer", str(id), "--json"]
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)
