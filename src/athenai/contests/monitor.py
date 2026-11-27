"""Adapter do `monitor_concursos.py` (GEMINI 9.1: "inspecione, entenda,
envolva em uma interface, não reescreva sem motivo").

O script original é copiado integralmente para `scripts/` (sem alterações) e
usado como módulo: este adaptador reaproveita `CONCURSOS` e `fetch_links`
(regras de relevância e parsing) e acrescenta o que falta:

- comparação de estado com cache em `storage/monitor_state.json` (mesmo
  formato do original; baseline automático a partir do estado do original);
- registro no banco: `opportunity`/`opportunity_update` (mudança de status:
  novo edital, retificação, prorrogação) e falhas de coleta em `audit_log`
  (nunca silenciadas — 9.1);
- alerta apenas quando algo mudou, em terminal e Telegram (9.1);
- avanço de situação apenas para frente (regra determinística, testada).

Páginas baixadas são dados não confiáveis (12.1): este módulo só as trata
como texto — nunca executa instruções contidas nelas.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy.orm import Session

from athenai.contests import servicos
from athenai.contests.models import SITUACOES
from athenai.contests.servicos import buscar_por_orgao
from athenai.contests.telegram import ErroTelegram
from athenai.core.audit import registrar_auditoria

# (palavra-chave no texto do documento, situação alvo) — 9.1: detecção de status
PALAVRAS_SITUACAO: tuple[tuple[str, str], ...] = (
    ("encerra", "encerrado"),
    ("inscri", "inscricoes_abertas"),
    ("edital", "edital_publicado"),
)


class ErroMonitor(Exception):
    """Falha ao carregar ou executar o monitor original."""


@dataclass
class Novidade:
    """Documentos novos em uma fonte monitorada."""

    concurso: str
    pagina: str
    itens: list[tuple[str, str]]  # (texto, url)


@dataclass
class Falha:
    fonte: str
    erro: str


@dataclass
class ResultadoVerificacao:
    novidades: list[Novidade] = field(default_factory=list)
    falhas: list[Falha] = field(default_factory=list)
    inicial: bool = False  # primeira execução: só registra baseline, sem alerta
    lidos: int = 0


def carregar_monitor(caminho: Path) -> object:
    """Importa o script original como módulo (sem executar o loop dele)."""
    caminho = Path(caminho)
    if not caminho.is_file():
        raise ErroMonitor(f"script do monitor não encontrado: {caminho}")
    espec = importlib.util.spec_from_file_location("monitor_concursos_original", caminho)
    if espec is None or espec.loader is None:
        raise ErroMonitor(f"não foi possível criar spec para {caminho}")
    modulo = importlib.util.module_from_spec(espec)
    sys.modules[espec.name] = modulo
    try:
        espec.loader.exec_module(modulo)
    except Exception as erro:  # bs4 ausente, erro de sintaxe etc.
        raise ErroMonitor(f"falha ao importar {caminho}: {erro}") from erro
    if not hasattr(modulo, "CONCURSOS") or not hasattr(modulo, "fetch_links"):
        raise ErroMonitor(f"{caminho} não expõe CONCURSOS/fetch_links")
    return modulo


def proxima_situacao(atual: str, texto: str) -> str | None:
    """Situação alvo mais à frente dentre as palavras-chave presentes no texto.

    Só avança (nunca volta); se nada avança, devolve None (alerta sem troca).
    """
    baixo = texto.lower()
    alvos = {
        alvo for palavra, alvo in PALAVRAS_SITUACAO if palavra in baixo
    }
    avancos = [
        alvo for alvo in alvos
        if SITUACOES.index(alvo) > SITUACOES.index(atual)
    ]
    if not avancos:
        return None
    return max(avancos, key=SITUACOES.index)


def tem_retificacao(texto: str) -> bool:
    return "retifica" in texto.lower()


def formatar_alerta(novidades: list[Novidade]) -> str:
    """Texto do alerta (terminal e Telegram) — determinístico e testado."""
    if not novidades:
        return ""
    linhas = ["🚨 AthenAI — novos documentos em concurso(s):"]
    for novidade in novidades:
        linhas.append(f"\n📌 {novidade.concurso}:")
        for texto, url in novidade.itens[:4]:
            linhas.append(f"  • {texto}\n    {url}")
        if len(novidade.itens) > 4:
            linhas.append(f"  (+{len(novidade.itens) - 4} outros)")
    return "\n".join(linhas)


def _carregar_estado(caminho: Path) -> dict | None:
    if not caminho.is_file():
        return None
    try:
        dados = json.loads(caminho.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return dados if isinstance(dados, dict) else None


def _salvar_estado(caminho: Path, estado: dict) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    caminho.write_text(
        json.dumps(estado, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def verificar_uma_vez(
    db: Session,
    *,
    modulo,
    state_path: Path,
    baseline_path: Path | None = None,
    escrever=None,
    enviar=None,
) -> ResultadoVerificacao:
    """Uma verificação: coleta, compara, registra no banco e alerta.

    - `modulo`: objeto com `CONCURSOS` e `fetch_links` (o script original ou
      um falso nos testes).
    - `baseline_path`: estado anterior do script original, usado uma única vez
      como ponto de partida (evita alertas falsos na primeira execução).
    - `enviar`: canal opcional (Telegram); falha é registrada, nunca silenta.
    """
    resultado = ResultadoVerificacao()
    estado = _carregar_estado(Path(state_path))
    if estado is None and baseline_path is not None:
        estado = _carregar_estado(Path(baseline_path))
    if estado is None:
        estado = {}
        resultado.inicial = True

    novo_estado: dict = {}
    for nome, info in modulo.CONCURSOS.items():
        chave, url = info["key"], info["url"]
        try:
            links = modulo.fetch_links(url, chave)
        except Exception as erro:  # página fora do ar, timeout, HTML quebrado
            falha = Falha(fonte=nome, erro=str(erro)[:300])
            resultado.falhas.append(falha)
            servicos.registrar_falha_coleta(db, fonte=nome, erro=falha.erro)
            if chave in estado:
                novo_estado[chave] = estado[chave]  # mantém o último estado bom
            continue

        novo_estado[chave] = links
        resultado.lidos += len(links)
        anteriores = estado.get(chave)
        if anteriores is None:
            continue  # registro inicial: sem alerta
        itens = [
            (texto, destino)
            for destino, texto in links.items()
            if destino not in anteriores
        ]
        if itens:
            resultado.novidades.append(
                Novidade(concurso=nome, pagina=url, itens=itens)
            )

    _salvar_estado(Path(state_path), novo_estado)

    for novidade in resultado.novidades:
        _processar_novidade(db, novidade)
        registrar_auditoria(
            db, ator="sistema", acao="monitor_novidade_detectada",
            entrada={
                "concurso": novidade.concurso,
                "itens": len(novidade.itens),
                "pagina": novidade.pagina,
            },
            reversivel=True,
        )
        texto = formatar_alerta([novidade])
        if escrever:
            escrever(texto)
        if enviar is not None:
            try:
                enviar(texto)
            except ErroTelegram as erro:
                servicos.registrar_falha_coleta(  # reutiliza registro de falha
                    db, fonte="telegram", erro=str(erro)
                )
                if escrever:
                    escrever(f"⚠️ Telegram indisponível: {erro}")

    return resultado


def _processar_novidade(db: Session, novidade: Novidade) -> None:
    """Registra a novidade: histórico de status e/ou nova oportunidade."""
    for texto, _url in novidade.itens:
        oportunidade = buscar_por_orgao(db, novidade.concurso)
        alvo = proxima_situacao(
            oportunidade.situacao if oportunidade else "previsto", texto
        )

        if oportunidade is None:
            if alvo is None:
                continue  # sem mudança de status e sem oportunidade → só alerta
            oportunidade = servicos.cadastrar_oportunidade(
                db, orgao=novidade.concurso, localidade=None, situacao=alvo,
            )
            servicos.registrar_fonte(
                db, oportunidade, url=novidade.pagina, tipo="oficial"
            )
            continue

        if alvo is not None and alvo != oportunidade.situacao:
            servicos.mudar_situacao(
                db, oportunidade, nova_situacao=alvo,
                descricao=f"documento detectado: {texto}",
            )
        elif tem_retificacao(texto):
            servicos.registrar_retificacao(
                db, oportunidade, descricao=f"retificação detectada: {texto}"
            )


def caminho_padrao_monitor() -> Path:
    """`scripts/monitor_concursos.py` na raiz do repositório."""
    return Path(__file__).resolve().parents[3] / "scripts" / "monitor_concursos.py"


def baseline_padrao() -> Path | None:
    """Estado do script original, se existir (bootstrap anti-alerta-falso).

    Prioridade: variável `ATHENAI_MONITOR_BASELINE`, depois o estado ao lado
    da cópia em `scripts/`, depois o estado original no scratch (só se existir).
    """
    variavel = os.environ.get("ATHENAI_MONITOR_BASELINE", "").strip()
    if variavel:
        return Path(variavel).expanduser()
    junto = caminho_padrao_monitor().with_name("concursos_state.json")
    if junto.is_file():
        return junto
    original = Path.home() / ".gemini/antigravity/scratch/concursos_state.json"
    return original if original.is_file() else None
