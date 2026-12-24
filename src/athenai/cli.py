"""CLI conversacional do AthenAI (GEMINI 6.1: terminal na Fase 1).

Comandos:
- `athenai entrevista` — entrevista de entrada (blocos A–G), uma pergunta
  por vez; estado salvo a cada resposta (pode interromper e retomar).
- `athenai oportunidade add|lista|mudar` — cadastro manual e acompanhamento
  de oportunidades (GEMINI 9.1).
- `athenai monitor` — verificação única do monitor envolvido (script original
  em `scripts/`, não modificado) com alerta em terminal e Telegram.
- `athenai edital importar|listar|mostrar|extrair|revisar` — importação e revisão
  de edital PDF (GEMINI 9.2).
- `athenai elegibilidade` — avaliar elegibilidade para um edital (GEMINI 9.4).
- `athenai disciplinas` — listar disciplinas e tópicos de um edital (tarefa 6).
- `athenai compatibilidade` — avaliar adequação, prontidão, probabilidade (tarefa 7).
- `athenai plano` — gerar plano semanal reverso até a prova (tarefa 8).
- `athenai biblioteca listar|salvar` — gerenciar biblioteca de editais históricos.
- `athenai trilha criar|listar|adicionar-posicao|remover-posicao` — gerenciar
  trilhas de cargo (ADR-006).
- `athenai vault exportar` — exportação de mão única para o Obsidian (tarefa 9).
- `athenai questoes importar` — importar questões de JSON (Fase 2, ADR-003).
- `athenai questoes responder` — registrar tentativa em uma questão (Fase 2).
- `athenai questoes erro` — registrar causa de erro (Fase 2).
- `athenai questoes revisao` — listar/registrar revisões espaçadas (Fase 2).
- `athenai questoes desempenho` — relatórios de desempenho (Fase 2).
- `athenai diagnostico` — diagnóstico de entrada por disciplina (Fase 2).

Entrada/saída são injetáveis (`ler`/`escrever`) para teste determinístico.
"""

from __future__ import annotations

import argparse
import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from athenai.contests import edital as mod_edital
from athenai.contests import monitor as mod_monitor
from athenai.contests import revisao as mod_revisao
from athenai.contests import servicos, telegram
from athenai.contests.models import NoticeVersion, Opportunity, SITUACOES
from athenai.core.config import Settings
from athenai.core.database import make_engine, make_session_factory
from athenai.interview.catalogo import NOMES_BLOCOS
from athenai.interview.motor import MotorEntrevista, nome_do_bloco
from athenai.questions import (
    importar_questoes_json,
    ErroImportacao,
    registrar_tentativa,
    registrar_causa_erro,
    obter_revisoes_pendentes,
    registrar_revisao,
    calcular_desempenho_por_assunto,
    calcular_desempenho_por_disciplina,
    calcular_desempenho_por_banca,
    iniciar_diagnostico,
    buscar_questoes_para_diagnostico,
    registrar_item_diagnostico,
    concluir_diagnostico,
    gerar_relatorio_diagnostico,
    ErroTentativa,
    ErroVinculoSessao,
    ErroAnalise,
    ErroDiagnostico,
    NIVEL_ASSISTENCIA,
    CAUSA_ERRO,
    ORIGEM_CAUSA,
    TIPO_SESSAO,
    # Simulados
    gerar_simulado,
    iniciar_simulado,
    responder_item_simulado,
    concluir_simulado,
    gerar_relatorio_simulado,
    listar_simulados,
    obter_simulado,
    DisciplinaComposicao,
    ErroSimulado,
    ErroEstadoInvalido,
    ErroComposicaoInvalida,
    Simulado,
)

# Knowledge Engine CLI (Fase 3)
from athenai.knowledge.cli import main as conhecimento_main

CONFIRMA = {"sim", "s"}
REPROVA = {"não", "nao", "n"}
NAO_SEI_RESPOSTAS = {"não sei", "nao sei", "n sei", "ns"}
PULAR_RESPOSTAS = {"pular", "p"}


def cmd_entrevista(
    ler: Callable[[str], str] = input,
    escrever: Callable[[str], None] = print,
) -> int:
    """Conduz a entrevista no terminal. Devolve 0 (sucesso/interrompido)."""
    settings = Settings.from_env()
    engine = make_engine(settings.db_path)
    Sessao = make_session_factory(engine)

    with Sessao() as db:
        motor = MotorEntrevista(db)
        sessao = motor.iniciar()  # o motor audita "iniciada"/"retomada"
        escrever("AthenAI — entrevista de entrada")
        escrever(
            f"(sessão {sessao.id} — progresso salvo a cada resposta; "
            "digite 'pular' ou 'não sei' quando quiser)"
        )
        try:
            while not motor.concluida:
                pergunta = motor.pergunta_atual
                if pergunta is not None:
                    escrever("")
                    escrever(f"[{pergunta.id}] {pergunta.texto}")
                    linha = ler("> ").strip()
                    if not linha:
                        continue
                    baixo = linha.lower()
                    if baixo in PULAR_RESPOSTAS:
                        motor.pular()
                    elif baixo in NAO_SEI_RESPOSTAS:
                        motor.nao_sei()
                    else:
                        motor.responder(linha)
                    continue

                # bloco fechado → resumo + confirmação ou correção
                escrever("")
                escrever(
                    f"--- Resumo do bloco {motor.bloco_atual} "
                    f"({nome_do_bloco(motor.bloco_atual)}) ---"
                )
                for p, r in motor.resumo_bloco():
                    if r is None:
                        texto = "(não respondida)"
                    elif r.estado == "pulada":
                        texto = "(pulada — pendente)"
                    else:
                        texto = r.resposta
                    escrever(f"  {p.id}: {texto}")
                escrever("Confirma o resumo? (sim/não)")
                resposta = ler("> ").strip().lower()
                if resposta in CONFIRMA:
                    proximo = motor.confirmar_bloco()
                    if proximo:
                        escrever(
                            f"Próximo bloco: {proximo} — {NOMES_BLOCOS[proximo]}"
                        )
                elif resposta in REPROVA:
                    motor.refazer_bloco()
                    escrever("Bloco reaberto para correção.")
                # outra entrada → repete o resumo (sem induzir resposta)
        except EOFError:
            escrever("")
            escrever(
                "Entrada encerrada — progresso salvo. "
                "Retome com: athenai entrevista"
            )
            return 0

        escrever("")
        escrever("--- Entrevista concluída ---")
        for linha in motor.linhas_finais():
            escrever(f"  {linha}")
    return 0


def _sessao():
    """Fábrica de sessão a partir das Settings do ambiente."""
    settings = Settings.from_env()
    engine = make_engine(settings.db_path)
    return make_session_factory(engine)


# ---------- oportunidades (GEMINI 9.1) ----------


def cmd_oportunidade_add(
    args, escrever: Callable[[str], None] = print
) -> int:
    Sessao = _sessao()
    with Sessao() as db:
        try:
            op = servicos.cadastrar_oportunidade(
                db,
                orgao=args.orgao,
                localidade=args.localidade,
                situacao=args.situacao,
                cargo=args.cargo,
                banca=args.banca,
            )
            db.commit()
        except servicos.ErroOportunidade as erro:
            escrever(f"Erro: {erro}")
            return 2
        escrever(f"Oportunidade #{op.id} cadastrada: {op.orgao} — {op.situacao}")
    return 0


def cmd_oportunidade_lista(
    args, escrever: Callable[[str], None] = print
) -> int:
    Sessao = _sessao()
    with Sessao() as db:
        linhas = servicos.listar_oportunidades(
            db, apenas_serias=not args.todas
        )
        if not linhas:
            escrever("Nenhuma oportunidade cadastrada.")
            return 0
        for op in linhas:
            local = f" — {op.localidade}" if op.localidade else ""
            fontes = f" ({len(op.fontes)} fonte(s))" if op.fontes else ""
            escrever(f"#{op.id} [{op.situacao}] {op.orgao}{local}{fontes}")
    return 0


def cmd_oportunidade_mudar(
    args, escrever: Callable[[str], None] = print
) -> int:
    Sessao = _sessao()
    with Sessao() as db:
        op = db.get(Opportunity, args.id)
        if op is None:
            escrever(f"Erro: oportunidade #{args.id} não existe")
            return 2
        try:
            servicos.mudar_situacao(
                db, op, nova_situacao=args.situacao, descricao=args.descricao
            )
            db.commit()
        except servicos.ErroOportunidade as erro:
            escrever(f"Erro: {erro}")
            return 2
        escrever(f"#{op.id}: {op.situacao} (histórico atualizado)")
    return 0


# ---------- monitor envolvido (GEMINI 9.1) ----------


def cmd_monitor(
    args=None,
    escrever: Callable[[str], None] = print,
    *,
    intervalo_min: float | None = None,
    modulo=None,
    state_path=None,
) -> int:
    """Verificação única (ou em loop com `intervalo_min`) do monitor original.

    `modulo`, `state_path` e o canal Telegram são injetáveis nos testes.
    """
    Sessao = _sessao()
    settings = Settings.from_env()
    state_path = state_path or (settings.db_path.parent / "monitor_state.json")
    if modulo is None:
        modulo = mod_monitor.carregar_monitor(mod_monitor.caminho_padrao_monitor())

    enviar = None
    if telegram.configurado():
        enviar = telegram.enviar_alerta
    else:
        escrever(
            "Telegram não configurado — alertas só no terminal "
            "(defina TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID no .env)."
        )

    def um_ciclo() -> None:
        with Sessao() as db:
            resultado = mod_monitor.verificar_uma_vez(
                db,
                modulo=modulo,
                state_path=state_path,
                baseline_path=mod_monitor.baseline_padrao(),
                escrever=escrever,
                enviar=enviar,
            )
            db.commit()
        if resultado.inicial:
            escrever(
                f"Baseline registrado: {resultado.lidos} documento(s) conhecidos — "
                "sem alerta na primeira execução."
            )
        else:
            escrever(
                f"Verificação: {resultado.lidos} documento(s) lido(s), "
                f"{len(resultado.novidades)} novidade(s), "
                f"{len(resultado.falhas)} falha(s) de coleta."
            )
        for falha in resultado.falhas:
            escrever(f"  ⚠️ falha em {falha.fonte}: {falha.erro}")

    try:
        if intervalo_min is None:
            um_ciclo()
            return 0
        escrever(f"Monitor ativo — a cada {intervalo_min} min (Ctrl+C encerra).")
        while True:
            um_ciclo()
            time.sleep(intervalo_min * 60)
    except KeyboardInterrupt:
        escrever("Monitor encerrado.")
        return 0


# ---------- edital (GEMINI 9.2) ----------


def _abrir_db():
    settings = Settings.from_env()
    engine = make_engine(settings.db_path)
    return make_session_factory(engine)


def cmd_edital_importar(
    args, escrever: Callable[[str], None] = print, *, Sessao=None
) -> int:
    """Importa o PDF do edital (regras em `editais.servico`, 9.2 + ADR-006).

    - idempotente por SHA-256: o mesmo PDF nunca duplica versão;
    - `--conhecimento` envia também para o Knowledge Engine (chunking/FTS5);
    - `--extrair` roda o Edital Analyzer em seguida; falha de provedor é
      estado reportado, nunca desfaz a importação.
    """
    from athenai.editais.servico import ErroEnvio, chave_de_identificacao, enviar_edital

    Sessao = Sessao or _abrir_db()
    identificacao = getattr(args, "identificacao", None)
    chave = getattr(args, "chave", None) or chave_de_identificacao(
        identificacao or Path(args.arquivo).name
    )
    with Sessao() as db:
        try:
            enviar_edital(
                db,
                args.arquivo,
                chave=chave,
                identificacao=identificacao,
                nome_original=getattr(args, "nome_original", None),
                conhecimento=bool(getattr(args, "conhecimento", False)),
                extrair=bool(getattr(args, "extrair", False)),
                escrever=escrever,
            )
        except (mod_edital.ErroEdital, ErroEnvio) as erro:
            escrever(f"Erro: {erro}")
            return 2
    return 0


def _dados_acervo(db, versao_id: int) -> dict[str, Any]:
    """Estado REAL do documento no acervo para esta versão (nenhuma suposição)."""
    from sqlalchemy import select

    from athenai.knowledge.models import Document, DocumentStatus

    doc = db.scalars(
        select(Document).where(Document.notice_version_id == versao_id)
    ).first()
    if doc is None:
        return {"estado": "ausente", "trechos": 0}
    if doc.status == DocumentStatus.READY:
        estado = "indexado"
    elif doc.status == DocumentStatus.ERROR:
        estado = "falhou"
    else:
        estado = "pendente"
    return {"estado": estado, "trechos": int(doc.total_chunks or 0)}


def _dados_edital(ev) -> dict[str, Any]:
    """Linha de edital para a interface: rótulo, estado e acervo (sem IDs)."""
    extracao = ev.extracao or {}
    return {
        "chave": ev.chave,
        "versao": ev.versao,
        "identificacao": ev.identificacao,
        "nome_original": ev.nome_original,
        "escaneado": bool(ev.escaneado),
        "extracao_estado": ev.extracao_estado,
        "paginas": len(ev.texto_por_pagina or []),
        "correcoes": len(ev.correcoes or {}),
        "hash": ev.hash_sha256[:12],
        "alertas": list(extracao.get("alertas") or []),
    }


def _agregar_acervo_por_chave(linhas: list[dict]) -> None:
    """Acervo da **chave**, não de uma versão isolada (item de estabilização).

    O documento indexado pode estar numa versão anterior à mais recente — no
    banco real a v25 está `pendente` sem documento e a v11 tem 775 trechos.
    Mostrar "sem acervo" seria mentira. Prioridade: `indexado` > `pendente` >
    `falhou` > `ausente`; empate decide o maior número de trechos.
    """
    prioridade = {"indexado": 3, "pendente": 2, "falhou": 1, "ausente": 0}
    melhor: dict[str, dict] = {}
    for linha in linhas:
        acervo = linha.get("acervo") or {"estado": "ausente", "trechos": 0}
        atual = melhor.get(linha["chave"])
        if atual is None or (
            prioridade.get(acervo.get("estado"), 0),
            int(acervo.get("trechos") or 0),
        ) > (
            prioridade.get(atual.get("estado"), 0),
            int(atual.get("trechos") or 0),
        ):
            melhor[linha["chave"]] = dict(acervo)
    for linha in linhas:
        linha["acervo_chave"] = melhor.get(
            linha["chave"], {"estado": "ausente", "trechos": 0}
        )


def cmd_edital_listar(
    args, escrever: Callable[[str], None] = print, *, Sessao=None
) -> int:
    """Lista os editais importados (texto, ou `--json` para a interface)."""
    Sessao = Sessao or _abrir_db()
    como_json = bool(getattr(args, "json", False))
    with Sessao() as db:
        editais = mod_edital.listar_editais(db)
        if not editais:
            escrever("[]" if como_json else "Nenhum edital importado.")
            return 0
        if como_json:
            linhas = []
            for ev in editais:
                dados = _dados_edital(ev)
                dados["acervo"] = _dados_acervo(db, ev.id)
                linhas.append(dados)
            _agregar_acervo_por_chave(linhas)
            escrever(json.dumps(linhas, ensure_ascii=False))
            return 0
        for ev in editais:
            esc = " [escaneado]" if ev.escaneado else ""
            escrever(f"{ev.chave} v{ev.versao}{esc} — {ev.arquivo} — {ev.extracao_estado}")
    return 0


def cmd_edital_mostrar(
    args, escrever: Callable[[str], None] = print, *, Sessao=None
) -> int:
    Sessao = Sessao or _abrir_db()
    with Sessao() as db:
        ev = mod_edital.buscar_edital(db, args.chave, versao=args.versao)
        if ev is None:
            escrever(f"Edital não encontrado: {args.chave}" + (f" v{args.versao}" if args.versao else ""))
            return 2
        if bool(getattr(args, "json", False)):
            dados = _dados_edital(ev)
            dados["acervo"] = _dados_acervo(db, ev.id)
            dados["arquivo"] = ev.arquivo
            dados["versoes"] = [
                {
                    "versao": outra.versao,
                    "escaneado": bool(outra.escaneado),
                    "extracao_estado": outra.extracao_estado,
                    "hash": outra.hash_sha256[:12],
                    "identificacao": outra.identificacao,
                }
                for outra in mod_edital.listar_editais(db)
                if outra.chave == ev.chave
            ]
            escrever(json.dumps(dados, ensure_ascii=False))
            return 0
        escrever(f"{ev.chave} v{ev.versao}")
        escrever(f"  arquivo: {ev.arquivo}")
        escrever(f"  hash: {ev.hash_sha256}")
        escrever(f"  escaneado: {'sim' if ev.escaneado else 'não'}")
        escrever(f"  estado: {ev.extracao_estado}")
        if ev.extracao:
            escrever(f"  extração: {len(json.dumps(ev.extracao, ensure_ascii=False))} chars")
        if ev.correcoes:
            escrever(f"  correções: {len(ev.correcoes)} campo(s)")
    return 0


def cmd_edital_extrair(
    args, escrever: Callable[[str], None] = print, *, Sessao=None
) -> int:
    """Extração via Model Gateway (ou JSON manual com --json)."""
    import json
    from athenai.llm.gateway import ModelGateway, Rota

    Sessao = Sessao or _abrir_db()
    with Sessao() as db:
        ev = mod_edital.buscar_edital(db, args.chave, versao=args.versao)
        if ev is None:
            escrever(f"Edital não encontrado: {args.chave}")
            return 2
        if ev.extracao_estado == "conferido":
            escrever("Erro: edital já conferido; retifique criando nova versão")
            return 2

        if args.json:
            # caminho manual sem chave de API
            from athenai.contests.analisador import carregar_extracao
            texto_json = Path(args.json).read_text(encoding="utf-8")
            extracao = carregar_extracao(texto_json, ev)
            origem = "arquivo_json"
        else:
            # via gateway (precisa de configuração/provedor)
            from athenai.contests.analisador import extrair_edital
            from athenai.llm.gateway import ModelGateway
            from athenai.llm.provedores import criar_provedores_padrao
            try:
                gateway = ModelGateway(provedores=criar_provedores_padrao())
                extracao, resposta = extrair_edital(gateway, ev)
            except Exception as erro:  # noqa: BLE001 - provedor ausente/queda é estado
                import logging

                from athenai.core.audit import registrar_auditoria

                motivo = str(erro)[:300]
                logging.getLogger(__name__).warning(
                    "extração falhou (etapa: edital_analyzer) %s v%s: %s",
                    ev.chave, ev.versao, erro,
                )
                # Estado real: `falhou`, nunca pendente eterno. O motivo vai
                # para a auditoria; repetir é seguro — a extração regrava a
                # MESMA versão (só `conferido` é bloqueado), sem duplicar.
                ev.extracao_estado = "falhou"
                registrar_auditoria(
                    db,
                    ator="sistema",
                    acao="edital_extracao_falhou",
                    entrada={
                        "chave": ev.chave,
                        "versao": ev.versao,
                        "etapa": "extracao",
                        "motivo": motivo,
                    },
                    reversivel=True,
                )
                db.commit()
                escrever(f"Erro na extração: {motivo}")
                escrever(
                    "Estado registrado como 'falhou' (nada fica pendente). "
                    "Configure um provedor (GEMINI_API_KEY ou FreeLLMAPI) e "
                    "tente de novo — repetir não duplica nada."
                )
                return 3
            origem = "gateway"
            escrever(f"Tokens: {resposta.tokens_entrada} in / {resposta.tokens_saida} out")

        from athenai.contests.analisador import registrar_extracao
        registrar_extracao(db, ev, extracao, origem=origem)
        db.commit()
        escrever(f"Extração registrada — estado: {ev.extracao_estado}")
        escrever(f"Alertas: {len(extracao.alertas)}")
        for a in extracao.alertas:
            escrever(f"  ⚠️ {a}")
    return 0


def _dados_campos(ev, campos: list[dict]) -> list[dict]:
    """Campos críticos com estado de revisão e valor final (modelo + overlay)."""
    return [
        {
            "caminho": campo["caminho"],
            "valor_modelo": campo["valor_modelo"],
            "valor_final": mod_revisao.obter_valor_final(
                ev.extracao or {}, ev.correcoes, campo["caminho"]
            ),
            "pagina": campo["pagina"],
            "trecho_original": campo["trecho_original"],
            "confianca": campo["confianca"],
            "estado": mod_revisao.estado_campo(ev, campo["caminho"]),
        }
        for campo in campos
    ]


def _revisar_automatico(
    db,
    ev,
    *,
    listar: bool,
    como_json: bool,
    confirmar: list[str],
    correcoes_txt: str | None,
    confirmar_todos: bool,
    finalizar: bool,
    escrever: Callable[[str], None],
) -> int:
    """Modo não-interativo da revisão (interface e automação — ADR-006)."""
    from athenai.contests.analisador import ExtracaoEdital

    if ev.extracao:
        extracao = ExtracaoEdital.model_validate(ev.extracao)
        campos = mod_revisao.mostrar_lado_a_lado(extracao)
    else:
        campos = []
    resolvidos = sum(
        1
        for campo in campos
        if mod_revisao.estado_campo(ev, campo["caminho"]) != mod_revisao.ESTADO_PENDENTE
    )
    total = len(campos)

    if listar:
        if como_json:
            escrever(
                json.dumps(
                    {
                        "chave": ev.chave,
                        "versao": ev.versao,
                        "estado": ev.extracao_estado,
                        "resolvidos": resolvidos,
                        "total": total,
                        "campos": _dados_campos(ev, campos),
                    },
                    ensure_ascii=False,
                )
            )
            return 0
        escrever(f"Revisão de {ev.chave} v{ev.versao} — estado: {ev.extracao_estado}")
        escrever(f"Progresso: {resolvidos}/{total} campo(s) conferido(s)")
        for i, campo in enumerate(_dados_campos(ev, campos), 1):
            escrever(f"[{i}/{total}] {campo['caminho']} — {campo['estado']}")
        return 0

    if ev.extracao_estado != "extraido":
        escrever(
            f"Erro: edital deve estar em estado 'extraido' (atual: {ev.extracao_estado})"
        )
        return 2
    if not campos:
        escrever("Erro: sem campos críticos para revisar (extração ausente)")
        return 2

    conhecidos = {campo["caminho"] for campo in campos}

    for caminho in confirmar:
        if caminho not in conhecidos:
            escrever(f"Erro: campo crítico desconhecido: {caminho}")
            return 2
        mod_revisao.confirmar_campo(ev, caminho)

    if correcoes_txt:
        try:
            mapa = json.loads(correcoes_txt)
        except ValueError as erro:
            escrever(f"Erro: --correcoes precisa ser JSON válido: {erro}")
            return 2
        if not isinstance(mapa, dict):
            escrever("Erro: --correcoes deve ser um objeto {caminho: valor}")
            return 2
        originais = {campo["caminho"]: campo["valor_modelo"] for campo in campos}
        for caminho, valor in mapa.items():
            if caminho not in originais:
                escrever(f"Erro: campo crítico desconhecido: {caminho}")
                return 2
            try:
                valor_final = mod_revisao.normalizar_correcao(originais[caminho], valor)
            except mod_revisao.ErroCorrecao as erro:
                escrever(f"Erro em {caminho}: {erro}")
                return 2
            mod_revisao.aplicar_correcao(ev, caminho, valor_final)

    if confirmar_todos:
        for campo in campos:
            if (
                mod_revisao.estado_campo(ev, campo["caminho"])
                == mod_revisao.ESTADO_PENDENTE
            ):
                mod_revisao.confirmar_campo(ev, campo["caminho"])

    if finalizar:
        try:
            mod_revisao.finalizar_revisao(db, ev)
        except mod_revisao.RevisaoIncompleta as erro:
            db.commit()  # preserva o que já foi revisado nesta rodada
            escrever(f"Erro: {erro}")
            escrever("Nada foi materializado; revise os campos pendentes antes.")
            return 2
        db.commit()
        resolvidos, total = mod_revisao.progresso_revisao(ev)
        escrever(f"✓ Estado: conferido — {resolvidos}/{total} campo(s) revisado(s).")
        escrever("Position/Requirement materializados.")
        return 0

    db.commit()
    resolvidos, total = mod_revisao.progresso_revisao(ev)
    escrever(
        f"Revisão salva — progresso: {resolvidos}/{total} campo(s) conferido(s) "
        f"(estado ainda '{ev.extracao_estado}')."
    )
    return 0


def cmd_edital_revisar(
    args,
    ler: Callable[[str], str] = input,
    escrever: Callable[[str], None] = print,
    *,
    Sessao=None,
) -> int:
    """Revisão humana lado a lado dos campos críticos (GEMINI 9.2).

    Sem flags: modo interativo no terminal (inalterado). Com qualquer flag
    (`--listar`, `--confirmar`, `--correcoes`, `--confirmar-todos`,
    `--finalizar`): modo não-interativo, usado pela interface (ADR-006).
    """
    Sessao = Sessao or _abrir_db()
    listar = bool(getattr(args, "listar", False) or getattr(args, "json", False))
    confirmar = list(getattr(args, "confirmar", None) or [])
    correcoes_txt = getattr(args, "correcoes", None)
    confirmar_todos = bool(getattr(args, "confirmar_todos", False))
    finalizar = bool(getattr(args, "finalizar", False))
    # `--finalizar` sozinho continua pedindo confirmação no terminal; a
    # interface manda `--nao-interativo` junto (ADR-006).
    nao_interativo = bool(getattr(args, "nao_interativo", False))
    automatico = any(
        [listar, confirmar, correcoes_txt, confirmar_todos, nao_interativo]
    )

    with Sessao() as db:
        ev = mod_edital.buscar_edital(db, args.chave, versao=getattr(args, "versao", None))
        if ev is None:
            escrever(f"Edital não encontrado: {args.chave}")
            return 2

        if automatico:
            return _revisar_automatico(
                db,
                ev,
                listar=listar,
                como_json=bool(getattr(args, "json", False)),
                confirmar=confirmar,
                correcoes_txt=correcoes_txt,
                confirmar_todos=confirmar_todos,
                finalizar=finalizar,
                escrever=escrever,
            )

        if ev.extracao_estado != "extraido":
            escrever(f"Erro: edital deve estar em estado 'extraido' (atual: {ev.extracao_estado})")
            return 2

        from athenai.contests.analisador import ExtracaoEdital
        extracao = ExtracaoEdital.model_validate(ev.extracao)

        escrever(f"Revisão de {ev.chave} v{ev.versao}")
        escrever("Campos críticos — confirme (Enter), corrija (novo valor), pule (p).")
        escrever("")

        campos = mod_revisao.mostrar_lado_a_lado(extracao)
        total = len(campos)
        corrigidos = 0

        for i, campo in enumerate(campos, 1):
            caminho = campo["caminho"]
            valor = campo["valor_modelo"]
            pagina = campo["pagina"]
            trecho = campo["trecho_original"]
            conf = campo["confianca"]

            escrever(f"[{i}/{total}] {caminho}")
            if valor is None:
                escrever("  (ausente no edital — valor nulo)")
            else:
                escrever(f"  modelo: {valor}")
                if pagina:
                    escrever(f"  página: {pagina} | confiança: {conf:.0%}")
                if trecho:
                    t = trecho[:120] + ("..." if len(trecho) > 120 else "")
                    escrever(f"  trecho: {t}")
            escrever("  > confirmar [Enter] | corrigir [valor] | pular [p]")
            resp = ler("  > ").strip()

            if resp.lower() == "p":
                continue
            elif resp == "":
                # confirmar
                mod_revisao.confirmar_campo(ev, caminho)
            else:
                # corrigir — converte para o tipo original quando dá (4.3)
                try:
                    valor_final = mod_revisao.normalizar_correcao(valor, resp)
                except mod_revisao.ErroCorrecao as erro:
                    escrever(f"  ✗ {erro}")
                    continue
                mod_revisao.aplicar_correcao(ev, caminho, valor_final)
                corrigidos += 1
                escrever(f"  ✓ corrigido para: {resp}")

        escrever("")
        escrever(f"Revisão concluída: {corrigidos} correção(ões) de {total} campo(s).")
        if args.finalizar or corrigidos > 0:
            escrever("Finalizar e materializar Position/Requirement? (sim/não)")
            if ler("> ").strip().lower() in {"sim", "s"}:
                try:
                    mod_revisao.finalizar_revisao(db, ev)
                except mod_revisao.RevisaoIncompleta as erro:
                    db.commit()  # preserva o que já foi revisado
                    escrever(f"Erro: {erro}")
                    escrever("Nada foi materializado; revise os campos pendentes.")
                    return 2
                db.commit()
                escrever("✓ Estado: conferido — Position/Requirement materializados.")
        else:
            db.commit()
            escrever("Alterações salvas (estado ainda 'extraido').")
    return 0


def cmd_elegibilidade(
    args, escrever: Callable[[str], None] = print, *, Sessao=None
) -> int:
    """Avalia elegibilidade do usuário para um edital (tarefa 5)."""
    Sessao = Sessao or _abrir_db()
    with Sessao() as db:
        from athenai.contests import edital as mod_edital
        # nome real do módulo: `eligibilidade` (o import antigo dizia
        # "elegibilidade" e derrubava o comando com ImportError)
        from athenai.contests import eligibilidade as mod_eleg

        # Versão utilizável: conferida e com os cargos materializados
        nv = mod_edital.buscar_versao_util(db, args.chave, exigir_posicoes=True)
        if nv is None:
            escrever(f"Edital não encontrado: {args.chave}")
            return 2
        if nv.extracao_estado != "conferido":
            escrever(f"Erro: edital deve estar 'conferido' (atual: {nv.extracao_estado})")
            return 2

        resultados = mod_eleg.avaliar_edital(db, nv.id)
        if not resultados:
            escrever("Nenhuma posição materializada neste edital.")
            return 0

        for i, res in enumerate(resultados, 1):
            escrever(f"Posição {i}: {res.estado.upper()}")
            escrever(f"  {res.resumo}")
            for req in res.requisitos:
                escrever(f"  - [{req.estado}] {req.texto}")
                escrever(f"    página: {req.pagina} | dado: {req.dado_perfil or 'n/a'}")
                escrever(f"    justificativa: {req.justificativa}")
            escrever("")
    return 0


def cmd_disciplinas_listar(
    args, escrever: Callable[[str], None] = print, *, Sessao=None
) -> int:
    """Lista disciplinas e tópicos do conteúdo programático de um edital (tarefa 6)."""
    Sessao = Sessao or _abrir_db()
    with Sessao() as db:
        from athenai.contests import edital as mod_edital
        from athenai.contests.models import Discipline, Topic
        from sqlalchemy.orm import joinedload

        # Versão utilizável: conferida e com os cargos materializados
        nv = mod_edital.buscar_versao_util(db, args.chave, exigir_posicoes=True)
        if nv is None:
            escrever(f"Edital não encontrado: {args.chave}")
            return 2
        if nv.extracao_estado != "conferido":
            escrever(f"Erro: edital deve estar 'conferido' (atual: {nv.extracao_estado})")
            return 2

        for pos in nv.posicoes:
            escrever(f"Cargo: {pos.nome}")
            disciplinas = db.query(Discipline).filter_by(position_id=pos.id).all()
            if not disciplinas:
                escrever("  (sem disciplinas materializadas)")
                continue
            for disc in disciplinas:
                qtd = f" ({disc.quantidade_questoes} q)" if disc.quantidade_questoes else ""
                peso = f" [peso {disc.peso}]" if disc.peso else ""
                escrever(f"  Disciplina: {disc.nome}{qtd}{peso}")
                topicos = db.query(Topic).filter_by(discipline_id=disc.id).all()
                for topico in topicos:
                    pag = f" p.{topico.pagina}" if topico.pagina else ""
                    escrever(f"    - {topico.texto}{pag}")
                escrever("")
    return 0


def cmd_compatibilidade(
    args, escrever: Callable[[str], None] = print, *, Sessao=None
) -> int:
    """Avalia compatibilidade (adequação, prontidão, probabilidade) para um edital (tarefa 7)."""
    Sessao = Sessao or _abrir_db()
    with Sessao() as db:
        from athenai.contests import compatibilidade as mod_comp
        from athenai.contests import edital as mod_edital

        # Versão utilizável: conferida e com os cargos materializados
        nv = mod_edital.buscar_versao_util(db, args.chave, exigir_posicoes=True)
        if nv is None:
            escrever(f"Edital não encontrado: {args.chave}")
            return 2
        if nv.extracao_estado != "conferido":
            escrever(f"Erro: edital deve estar 'conferido' (atual: {nv.extracao_estado})")
            return 2

        resultados = mod_comp.avaliar_edital_completo(db, nv.id)
        if not resultados:
            escrever("Nenhuma posição materializada neste edital.")
            return 0

        # Ranking por adequação
        ranking = mod_comp.ranking_multi_edital(db, resultados)

        for i, res in enumerate(ranking, 1):
            escrever(f"#{i} {res.cargo} — Adequação: {res.indice_adequacao.valor}/100")
            escrever(f"    Elegibilidade: {res.elegibilidade.estado.upper()}")
            escrever(f"    Prontidão: {res.prontidao.valor if res.prontidao.valor is not None else 'sem diagnóstico'}")
            escrever(f"    Probabilidade: {res.probabilidade.estado} — {res.probabilidade.justificativa}")
            
            # Fatores de adequação
            if res.indice_adequacao.fatores_positivos:
                escrever("    Fatores positivos:")
                for f in res.indice_adequacao.fatores_positivos:
                    escrever(f"      + {f.nome}: {f.valor:.1f} ({f.descricao})")
            if res.indice_adequacao.fatores_negativos:
                escrever("    Fatores negativos:")
                for f in res.indice_adequacao.fatores_negativos:
                    escrever(f"      - {f.nome}: {f.valor:.1f} ({f.descricao})")
            escrever("")
    return 0


def cmd_plano(
    args, escrever: Callable[[str], None] = print, *, Sessao=None
) -> int:
    """Gera plano semanal reverso até a prova (tarefa 8)."""
    Sessao = Sessao or _abrir_db()
    with Sessao() as db:
        from athenai.contests import edital as mod_edital
        from athenai.contests import planejamento as mod_plan
        from athenai.contests.integracao_conhecimento import (
            gerar_plano_com_conhecimento,
            imprimir_plano_com_conhecimento,
        )

        # Versão utilizável: prefere `conferido` COM os cargos materializados
        # (sem isso a v18 — conferida, sem `Position` — vencia a v11).
        nv = mod_edital.buscar_versao_util(
            db, args.chave, versao=getattr(args, "versao", None), exigir_posicoes=True
        )

        if nv is None:
            escrever(f"Edital não encontrado: {args.chave}")
            return 2

        # Avisa quando não está usando a versão mais recente (ela pode estar
        # pendente): o usuário precisa saber qual versão gerou o plano.
        mais_recente = db.query(mod_edital.NoticeVersion).filter_by(chave=args.chave).order_by(
            mod_edital.NoticeVersion.versao.desc()
        ).first()
        if mais_recente is not None and mais_recente.versao > nv.versao:
            escrever(
                f"Usando {nv.chave} v{nv.versao} ({nv.extracao_estado}) — "
                f"a mais recente (v{mais_recente.versao}) está "
                f"{mais_recente.extracao_estado}."
            )

        if nv.extracao_estado != "conferido":
            escrever(f"Erro: edital deve estar 'conferido' (atual: {nv.extracao_estado})")
            return 2

        # Se --com-conhecimento, usa integração; senão, plano puro
        if getattr(args, "com_conhecimento", False):
            from athenai.contests.models import Position
            posicoes = db.query(Position).filter_by(notice_version_id=nv.id).all()
            if not posicoes:
                escrever(
                    f"Nenhuma posição materializada em {nv.chave} v{nv.versao} — "
                    "extraia e revise o edital antes de gerar o plano."
                )
                return 0

            for pos in posicoes:
                plano = gerar_plano_com_conhecimento(db, pos, notice_version_id=nv.id)
                imprimir_plano_com_conhecimento(plano, escrever, mostrar_materiais=True)
        else:
            planos = mod_plan.gerar_plano_para_edital(db, nv.id)
            if not planos:
                escrever(
                    f"Nenhuma posição materializada em {nv.chave} v{nv.versao} — "
                    "extraia e revise o edital antes de gerar o plano."
                )
                return 0

            for plano in planos:
                mod_plan.imprimir_plano(plano, escrever)
    return 0


# ---------- Ciclo contínuo de estudos (ADR-010, Etapa 1) ----------


def _resolver_posicao_ciclo(db, args) -> int:
    """Escolhe o cargo do ciclo pela chave do edital — o usuário não lida com ID."""
    from athenai.contests import ciclo as mod_ciclo

    posicoes = mod_ciclo.posicoes_do_edital(
        db, args.chave, getattr(args, "versao", None)
    )
    if not posicoes:
        raise mod_ciclo.ErroCiclo(
            f"edital não encontrado ou sem cargo materializado: {args.chave}"
        )
    nome = getattr(args, "cargo", None)
    if nome:
        alvo = [p for p in posicoes if nome.lower() in p.nome.lower()]
        if not alvo:
            disponiveis = ", ".join(p.nome for p in posicoes)
            raise mod_ciclo.ErroCiclo(
                f"cargo '{nome}' não encontrado neste edital. Disponíveis: {disponiveis}"
            )
        if len(alvo) > 1:
            ambiguos = ", ".join(p.nome for p in alvo)
            raise mod_ciclo.ErroCiclo(
                f"cargo '{nome}' é ambíguo ({ambiguos}) — especifique mais"
            )
        return alvo[0].id
    if len(posicoes) == 1:
        return posicoes[0].id
    disponiveis = ", ".join(p.nome for p in posicoes)
    raise mod_ciclo.ErroCiclo(
        f"este edital tem mais de um cargo — use --cargo. Disponíveis: {disponiveis}"
    )


def _imprimir_ciclo(db, args, escrever, mensagem: str | None = None,
                    resumo_sessao: dict | None = None,
                    aviso: str | None = None) -> None:
    """Mostra o estado do ciclo (JSON para a interface, texto para o terminal).

    `resumo_sessao` (lote 7): presente só no bloco-encerrar — no JSON
    vai como chave `resumo_sessao`; no texto vira a linha final.
    `aviso`: aviso honesto da própria ação (Etapa 1 da ADR-015, ex.:
    conclusão convertida em interrupção por falta de evidência) — no JSON
    vira a chave `aviso` (a GUI exibe em chip de alerta); no texto, a
    linha `Aviso:`.
    """
    from athenai.contests import ciclo as mod_ciclo

    estado = mod_ciclo.estado_ciclo(db, journey_id=getattr(args, "journey_id", None))
    if aviso:
        estado = {"aviso": aviso, **estado}
    if getattr(args, "json", False):
        if mensagem:
            estado = {"mensagem": mensagem, **estado}
        if resumo_sessao is not None:
            estado = {"resumo_sessao": resumo_sessao, **estado}
        escrever(json.dumps(estado, ensure_ascii=False, indent=2))
        return
    if mensagem:
        escrever(mensagem)
    if aviso:
        escrever(f"Aviso: {aviso}")
    escrever(mod_ciclo.resumo_texto(estado))
    if resumo_sessao is not None:
        escrever(mod_ciclo.resumo_sessao_texto(resumo_sessao))


def cmd_jornadas(args, escrever: Callable[[str], None] = print, *, Sessao=None) -> int:
    """Ranking determinístico de atenção entre jornadas (ADR-015 Etapa 3)."""
    from athenai.contests.ciclo import rankear_jornadas

    Sessao = Sessao or _abrir_db()
    with Sessao() as db:
        ranking = rankear_jornadas(db)
        if getattr(args, "json", False):
            escrever(json.dumps({"jornadas": ranking}, ensure_ascii=False, indent=2))
            return 0
        if not ranking:
            escrever("Nenhuma jornada ativa.")
            return 0
        escrever("Jornadas por prioridade de atenção:")
        for i, item in enumerate(ranking, 1):
            escrever(
                f"{i}. [{item['tipo']}] {item['nome']} — score {item['score']:.2f}"
                + (f" · prazo {item['prazo']}" if item["prazo"] else "")
            )
            for motivo in item["motivos"]:
                escrever(f"   - {motivo}")
        return 0


def cmd_ciclo(args, escrever: Callable[[str], None] = print, *, Sessao=None) -> int:
    """Conduz o ciclo contínuo: criar, ver estado e executar blocos (ADR-010)."""
    from athenai.contests import ciclo as mod_ciclo
    from athenai.questions.models import StudyBlock

    Sessao = Sessao or _abrir_db()
    sub = args.subcomando

    with Sessao() as db:
        try:
            if sub == "iniciar":
                pos_id = _resolver_posicao_ciclo(db, args)
                plano = mod_ciclo.criar_ciclo(
                    db, pos_id, duracao_padrao_min=args.duracao
                )
                db.commit()
                total = len(plano.sequencia)
                _imprimir_ciclo(
                    db,
                    args,
                    escrever,
                    f"Ciclo criado com {total} bloco(s) de {args.duracao} min.",
                )
                return 0

            if sub == "status":
                _imprimir_ciclo(db, args, escrever)
                return 0

            if sub == "bloco-iniciar":
                sessao = mod_ciclo.iniciar_bloco(db, getattr(args, "bloco", None))
                db.commit()
                bloco = db.get(StudyBlock, sessao.block_id)
                # Integração foco: ativa bloqueio junto ao bloco (se ligado)
                from athenai.focus.integracao import _msg_aplicacao, ativar_foco_no_bloco
                resumo_foco = ativar_foco_no_bloco(db, bloco.id)
                db.commit()
                _imprimir_ciclo(
                    db, args, escrever,
                    f"Sessão iniciada: {mod_ciclo._rotulo(bloco)}{_msg_aplicacao(resumo_foco)}",
                )
                return 0

            if sub == "bloco-encerrar":
                # Resumo da sessão que vai fechar (lote 7): captura a
                # sessão aberta DO BLOCO-ALVO antes — depois do
                # encerramento ela não está mais "aberta" para a
                # consulta usual. Sem sessão aberta, não há resumo.
                _plano_antes = mod_ciclo.plano_ativo(db)
                _sessao_antes = None
                _aviso_conclusao = None
                if _plano_antes is not None:
                    _alvo_antes = mod_ciclo._bloco_alvo(
                        db, _plano_antes, getattr(args, "bloco", None)
                    )
                    _sessao_antes = mod_ciclo._sessao_aberta_do_bloco(
                        db, _alvo_antes
                    )
                    if args.resultado == "concluido":
                        # Etapa 1 da ADR-015: o mesmo gate que
                        # `encerrar_bloco` aplica — aqui só para exibir o
                        # aviso honesto quando a conclusão for convertida
                        # em interrupção por falta de evidência mínima.
                        _aviso_conclusao = mod_ciclo.aviso_conclusao_sem_evidencia(
                            db, _alvo_antes
                        )
                bloco = mod_ciclo.encerrar_bloco(
                    db,
                    getattr(args, "bloco", None),
                    resultado=args.resultado,
                    motivo=getattr(args, "motivo", None),
                )
                db.commit()
                resumo_sessao = None
                if _sessao_antes is not None:
                    from athenai.questions.models import StudySession as _SS
                    _sessao_fechada = db.get(_SS, _sessao_antes.id)
                    if _sessao_fechada is not None:
                        resumo_sessao = mod_ciclo.resumir_sessao(db, _sessao_fechada)
                # Integração foco: desativa bloqueio ao fim do bloco
                from athenai.focus.integracao import _msg_aplicacao, desativar_foco_no_bloco
                resumo_foco = desativar_foco_no_bloco(db)
                db.commit()
                if args.resultado == "concluido" and bloco.estado == "concluido":
                    proximo = mod_ciclo.proximo_bloco(
                        db, mod_ciclo.plano_ativo(db)
                    )
                    msg = f"Bloco concluído: {mod_ciclo._rotulo(bloco)}."
                    if proximo is not None:
                        msg += f" Próximo: {mod_ciclo._rotulo(proximo)}."
                    else:
                        msg += " Não há próximo bloco em aberto."
                elif args.resultado == "concluido":
                    # Etapa 1 da ADR-015: o gate converteu `concluido` em
                    # `interrompido` — o motivo detalhado (com os números)
                    # está em `justificativa` e chega pelo aviso abaixo.
                    msg = (
                        f"Sem evidência mínima para concluir "
                        f"{mod_ciclo._rotulo(bloco)} — registrado como "
                        "interrompido; o ciclo continua neste bloco."
                    )
                else:
                    msg = (
                        f"Sessão interrompida em {mod_ciclo._rotulo(bloco)} — "
                        "o ciclo continua exatamente neste bloco."
                    )
                _imprimir_ciclo(
                    db, args, escrever, f"{msg}{_msg_aplicacao(resumo_foco)}",
                    resumo_sessao=resumo_sessao,
                    aviso=_aviso_conclusao,
                )
                return 0

            if sub == "bloco-adiar":
                bloco = mod_ciclo.adiar_bloco(
                    db, getattr(args, "bloco", None),
                    motivo=getattr(args, "motivo", None),
                )
                db.commit()
                from athenai.focus.integracao import _msg_aplicacao, desativar_foco_no_bloco
                resumo_foco = desativar_foco_no_bloco(db)
                db.commit()
                _imprimir_ciclo(
                    db, args, escrever,
                    f"Bloco adiado: {mod_ciclo._rotulo(bloco)}.{_msg_aplicacao(resumo_foco)}",
                )
                return 0

            if sub == "bloco-pular":
                bloco = mod_ciclo.pular_bloco(
                    db, getattr(args, "bloco", None), motivo=args.motivo
                )
                db.commit()
                from athenai.focus.integracao import _msg_aplicacao, desativar_foco_no_bloco
                resumo_foco = desativar_foco_no_bloco(db)
                db.commit()
                _imprimir_ciclo(
                    db, args, escrever,
                    f"Bloco pulado: {mod_ciclo._rotulo(bloco)}.{_msg_aplicacao(resumo_foco)}",
                )
                return 0

            if sub == "concluir":
                mod_ciclo.concluir_ciclo(db)
                db.commit()
                _imprimir_ciclo(db, args, escrever, "Ciclo encerrado.")
                return 0

            if sub == "dificuldade":
                dificuldade = mod_ciclo.registrar_dificuldade(
                    db,
                    getattr(args, "bloco", None),
                    motivo=args.motivo,
                    disciplina=getattr(args, "disciplina", None),
                    topico=getattr(args, "topico", None),
                )
                db.commit()
                alvo = dificuldade.topico_texto or dificuldade.disciplina_nome
                _imprimir_ciclo(
                    db,
                    args,
                    escrever,
                    f"Dificuldade registrada em «{alvo}» — recomendação de "
                    "reforço adicionada ao fim da sequência.",
                )
                return 0

            if sub == "revisoes":
                criados = mod_ciclo.sincronizar_revisoes(db)
                db.commit()
                if criados:
                    msg = f"{len(criados)} revisão(ões) SM-2 vencida(s) incluída(s) no ciclo."
                else:
                    msg = "Nenhuma revisão vencida a incluir."
                _imprimir_ciclo(db, args, escrever, msg)
                return 0

            # Etapa 3: Domínio, Priorização, Ajuste
            if sub == "dominio":
                plano = mod_ciclo.plano_ativo(db)
                if plano is None:
                    escrever("Nenhum ciclo ativo.")
                    return 2
                
                if args.topico is not None:
                    topico_id = args.topico
                    dominio = mod_ciclo.calcular_dominio_topico(db, topico_id)
                    if args.atualizar:
                        dominio = mod_ciclo.atualizar_dominio_topico(db, topico_id)
                    
                    if args.json:
                        import json
                        escrever(json.dumps({"topico_id": topico_id, "dominio": dominio}, ensure_ascii=False))
                    else:
                        if dominio is None:
                            escrever(f"Tópico {topico_id}: sem evidência suficiente para calcular domínio")
                        else:
                            escrever(f"Tópico {topico_id}: domínio = {dominio:.3f}")
                            if args.atualizar:
                                escrever("  → persistido no tópico")
                else:
                    # Todos os tópicos do ciclo
                    resultado = mod_ciclo.atualizar_dominio_todos_topicos(db, plano)
                    if args.json:
                        import json
                        escrever(json.dumps({str(k): v for k, v in resultado.items()}, ensure_ascii=False))
                    else:
                        for topico_id, dominio in resultado.items():
                            if dominio is None:
                                escrever(f"  Tópico {topico_id}: sem evidência")
                            else:
                                escrever(f"  Tópico {topico_id}: domínio = {dominio:.3f}")
                db.commit()
                return 0

            if sub == "prioridade":
                plano = mod_ciclo.plano_ativo(db)
                if plano is None:
                    escrever("Nenhum ciclo ativo.")
                    return 2
                
                if args.topico is not None:
                    # Calcular para um tópico específico
                    # Precisa obter disciplina e peso
                    from athenai.questions.models import Topic
                    topico = db.get(Topic, args.topico)
                    if topico is None:
                        escrever(f"Tópico {args.topico} não encontrado.")
                        return 2
                    
                    # Buscar peso da disciplina no plano
                    peso = 1.0
                    for disc in plano.position.disciplinas:
                        if disc.nome == topico.disciplina.nome:
                            peso = disc.peso or 1.0
                            break
                    
                    prioridade = mod_ciclo.calcular_prioridade_evidencia(db, plano, args.topico, topico.disciplina.nome, peso)
                    
                    if args.json:
                        import json
                        escrever(json.dumps({"topico_id": args.topico, "prioridade_evidencia": prioridade}, ensure_ascii=False))
                    else:
                        if prioridade is None:
                            escrever(f"Tópico {args.topico}: sem domínio calculado — prioridade não disponível")
                        else:
                            escrever(f"Tópico {args.topico}: prioridade_evidencia = {prioridade:.4f}")
                else:
                    # Todos os tópicos do ciclo
                    resultado = mod_ciclo.recalcular_prioridades_evidencia(db, plano)
                    if args.json:
                        import json
                        escrever(json.dumps({str(k): v for k, v in resultado.items()}, ensure_ascii=False))
                    else:
                        # Ordenar por prioridade decrescente
                        ordenados = sorted(
                            [(k, v) for k, v in resultado.items() if v is not None],
                            key=lambda x: x[1],
                            reverse=True
                        )
                        for topico_id, prioridade in ordenados:
                            topico = db.get(Topic, topico_id)
                            nome = topico.texto if topico else f"id:{topico_id}"
                            escrever(f"  {nome} (tópico {topico_id}): {prioridade:.4f}")
                        sem_prioridade = [k for k, v in resultado.items() if v is None]
                        if sem_prioridade:
                            escrever(f"  {len(sem_prioridade)} tópico(s) sem domínio calculado")
                db.commit()
                return 0

            if sub == "ajuste":
                plano = mod_ciclo.plano_ativo(db)
                if plano is None:
                    escrever("Nenhum ciclo ativo.")
                    return 2
                
                ajuste = mod_ciclo.ajustar_plano_desempenho_real(db, plano)
                
                if args.json:
                    import json
                    escrever(json.dumps(ajuste, ensure_ascii=False, default=str))
                else:
                    escrever("=== Ajuste de Plano (Desempenho Real) ===")
                    if ajuste["ritmo_real"] is not None:
                        escrever(f"Ritmo real: {ajuste['ritmo_real']:.1%}")
                    else:
                        escrever("Ritmo real: —")
                    
                    if ajuste["dominio_medio"] is not None:
                        escrever(f"Domínio médio tópicos estudados: {ajuste['dominio_medio']:.3f}")
                    else:
                        escrever("Domínio médio: —")
                    
                    escrever(f"Dias restantes até a prova: {ajuste['dias_restantes']}")
                    escrever(f"Dias necessários (projetados): {ajuste['dias_necessarios_projetados']:.1f}")
                    escrever(f"Horas restantes (planejado): {plano.horas_liquidas_total - sum(b.duracao_realizada_min for b in plano.sequencia if b.estado == 'concluido')/60:.1f}")
                    escrever(f"Horas necessárias (projetadas): {ajuste['horas_restantes_projetadas']:.1f}")
                    
                    if ajuste["alerta"]:
                        escrever(f"\n⚠ ALERTA: {ajuste['alerta']}")
                    else:
                        escrever("\n✓ Ritmo dentro do esperado")
                return 0

            if sub == "proximo-evidencia":
                plano = mod_ciclo.plano_ativo(db)
                if plano is None:
                    escrever("Nenhum ciclo ativo.")
                    return 2
                
                bloco = mod_ciclo.recomendar_proximo_bloco_evidencia(db, plano)
                
                if args.json:
                    import json
                    if bloco:
                        escrever(json.dumps({
                            "bloco_id": bloco.id,
                            "ordem": bloco.ordem,
                            "disciplina": bloco.disciplina_nome,
                            "topico": bloco.topico_texto,
                            "tipo": bloco.tipo,
                            "duracao_min": bloco.duracao_planejada_min,
                            "estado": bloco.estado,
                            "topico_dominio": bloco.topico.dominio if bloco.topico else None,
                            "topico_prioridade": bloco.topico.prioridade_evidencia if bloco.topico else None,
                        }, ensure_ascii=False))
                    else:
                        escrever(json.dumps({"bloco": None}, ensure_ascii=False))
                else:
                    if bloco:
                        escrever(f"Próximo bloco (por evidência):")
                        escrever(f"  #{bloco.ordem} — {bloco.disciplina_nome} — {bloco.topico_texto or '(sem tópico)'}")
                        escrever(f"  Tipo: {bloco.tipo} | {bloco.duracao_planejada_min} min | Estado: {bloco.estado}")
                        if bloco.topico:
                            if bloco.topico.dominio is not None:
                                escrever(f"  Domínio do tópico: {bloco.topico.dominio:.3f}")
                            if bloco.topico.prioridade_evidencia is not None:
                                escrever(f"  Prioridade evidência: {bloco.topico.prioridade_evidencia:.4f}")
                    else:
                        escrever("Nenhum bloco em aberto no ciclo.")
                return 0

        except mod_ciclo.ErroCiclo as erro:
            escrever(f"Erro: {erro}")
            return 2

    escrever(f"Subcomando de ciclo desconhecido: {sub}")
    return 2


def cmd_vault_exportar(
    args, escrever: Callable[[str], None] = print, *, Sessao=None
) -> int:
    """Exporta notas para o cofre Obsidian — mão única, idempotente (tarefa 9)."""
    from athenai.vault import exportar_vault

    settings = Settings.from_env()
    vault = Path(args.vault) if getattr(args, "vault", None) else settings.vault_path
    if vault is None:
        escrever(
            "Cofre do Obsidian não configurado: defina ATHENAI_VAULT_PATH "
            "no .env ou informe --vault."
        )
        return 2

    escopo = getattr(args, "escopo", None)
    Sessao = Sessao or _abrir_db()
    try:
        with Sessao() as db:
            resumo = exportar_vault(db, vault, escopo=escopo)
    except ValueError as exc:
        escrever(f"Erro no escopo: {exc}")
        return 2

    escrever(
        f"Cofre: {resumo.vault} — {len(resumo.notas)} nota(s): "
        f"{resumo.criadas} criada(s), {resumo.atualizadas} atualizada(s), "
        f"{resumo.inalteradas} inalterada(s)."
    )
    for nota in resumo.notas:
        if nota.acao != "inalterada":
            escrever(f"  [{nota.acao}] {nota.tipo}: {nota.caminho}")
    escrever("Exportação de mão única: o que você escrever fora das regiões geradas foi preservado.")
    return 0


def cmd_vault_sincronizar(
    args, escrever: Callable[[str], None] = print, *, Sessao=None
) -> int:
    """Processa a fila de sincronização (outbox) do cofre Obsidian."""
    from athenai.vault.sincronizar import sincronizar

    settings = Settings.from_env()
    vault = Path(args.vault) if getattr(args, "vault", None) else settings.vault_path
    if vault is None:
        escrever(
            "Cofre do Obsidian não configurado: defina ATHENAI_VAULT_PATH "
            "no .env ou informe --vault."
        )
        return 2

    Sessao = Sessao or _abrir_db()
    with Sessao() as db:
        resumo = sincronizar(
            db,
            vault,
            limite=args.limite,
            max_tentativas=args.max_tentativas,
        )

    escrever(
        f"Sincronização — processados: {resumo['processados']}, "
        f"falhas: {resumo['falhas']}, "
        f"pulados (backoff): {resumo['pulados_backoff']}, "
        f"restantes: {resumo['restantes']}, "
        f"órfãos recuperados: {resumo['orfaos']}"
    )
    if resumo.get("last_sync_at") is not None:
        escrever(f"Última sincronização bem-sucedida: {resumo['last_sync_at'].isoformat(sep=' ', timespec='seconds')}")
    else:
        escrever("Houve falhas — última sincronização bem-sucedida não atualizada.")
    return 0 if resumo["falhas"] == 0 else 1


def cmd_vault_status(
    args, escrever: Callable[[str], None] = print, *, Sessao=None
) -> int:
    """Mostra o estado da fila de sincronização do cofre."""
    from athenai.vault.sincronizar import resumo_fila

    Sessao = Sessao or _abrir_db()
    with Sessao() as db:
        resumo = resumo_fila(db)

    escrever("Fila de sincronização (vault_sync_outbox):")
    for estado in ("pending", "processing", "done", "failed"):
        escrever(f"  {estado}: {resumo[estado]}")
    escrever(f"  total: {resumo['total']}")
    return 0


def cmd_biblioteca_listar() -> int:
    """Lista concursos com editais armazenados."""
    from athenai.contests.biblioteca import listar_concursos

    editais = listar_concursos()
    if not editais:
        print("Nenhum edital armazenado na biblioteca.")
        return 0

    for ed in editais:
        ultima = ed.get('ultima')
        data_str = ultima.get('data', '')[:10] if ultima else 'n/a'
        obs_str = ultima.get('observacao', '') if ultima else ''
        
        # Informações da extração
        extracao = ed.get('extracao', {})
        orgao = extracao.get('orgao') or 'Desconhecido'
        cargos = extracao.get('cargos', [])
        banca = extracao.get('banca')
        data_prova = extracao.get('data_prova')
        
        print(f"{ed['chave']} — v{data_str}")
        print(f"  órgão: {orgao}")
        if cargos:
            print(f"  cargo(s): {', '.join(cargos)}")
        if banca:
            print(f"  banca: {banca}")
        if data_prova:
            print(f"  prova: {data_prova}")
        if obs_str:
            print(f"  obs: {obs_str}")
    return 0


def cmd_biblioteca_salvar(args, escrever: Callable[[str], None] = print) -> int:
    """Salva edital da base local para a biblioteca histórica."""
    from athenai.contests.biblioteca import registrar_edital, buscar_edital
    from athenai.contests import edital as mod_edital
    from athenai.core.config import Settings

    settings = Settings.from_env()

    with make_session_factory(make_engine(settings.db_path))() as db:
        ev = mod_edital.buscar_edital(db, args.chave)
        if ev is None:
            escrever(f"Edital não encontrado na base: {args.chave}")
            return 2

        # Tenta localizar o PDF originalmente importado (pode estar em vários lugares)
        caminhos_busca = [
            Path(ev.arquivo),  # caminho relativo do projeto
            settings.db_path.parent / ev.arquivo,  # no mesmo diretório do DB
            Path.cwd() / ev.arquivo,  # no diretório atual
        ]
        caminho_pdf = next((p for p in caminhos_busca if p.exists()), None)

        if not caminho_pdf:
            escrever("Aviso: PDF original não encontrado (usando extracao apenas)")
            escrever("  Salve a extração para comparação posterior")
            resultado = registrar_edital(
                chave_concurso=args.chave,
                extracao=ev.extracao,
                observacao=args.observacao,
            )
        else:
            resultado = registrar_edital(
                chave_concurso=args.chave,
                caminho_pdf=caminho_pdf,
                extracao=ev.extracao,
                observacao=args.observacao,
            )
            escrever(f"  PDF: {caminho_pdf.name}")

        escrever(f"Salvo na biblioteca: {resultado['chave']}")
        escrever(f"  hash: {resultado['hash_sha256'][:16]}...")
        escrever(f"  versões: {len(resultado['versoes'])}")
        if ev.extracao:
            escrever(f"  extração salva: {len(json.dumps(ev.extracao))} chars")
    return 0


def cmd_gui(args) -> int:
    """Abre a interface web local (FastAPI + HTMX). Requer extra 'gui'."""
    try:
        import uvicorn  # noqa: F401
        from athenai.gui.main import app
    except ImportError:
        print(
            "GUI requer dependências extras. Instale com:\n"
            "  uv sync --extra gui\n"
            "ou: uv pip install fastapi uvicorn jinja2 python-multipart"
        )
        return 1

    import uvicorn
    import webbrowser
    from threading import Timer

    url = f"http://{args.host}:{args.porta}"
    print(f"AthenAI GUI → {url}")
    if args.abrir:
        Timer(1.0, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host=args.host, port=args.porta)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="athenai", description="AthenAI — mentor de estudos local-first"
    )
    sub = parser.add_subparsers(dest="comando", required=True)

    sub.add_parser("entrevista", help="entrevista de entrada (blocos A–G)")

    gui = sub.add_parser("gui", help="abrir interface web local (FastAPI + HTMX)")
    gui.add_argument("--host", default="127.0.0.1", help="endereço de escuta (padrão: 127.0.0.1)")
    gui.add_argument("--porta", "-p", type=int, default=8000, help="porta (padrão: 8000)")
    gui.add_argument("--abrir", action="store_true", help="abrir o navegador automaticamente")

    resumo = sub.add_parser(
        "resumo",
        help="estado resumido em JSON para a interface (somente leitura)",
    )
    resumo.set_defaults(func=cmd_resumo)

    prof = sub.add_parser("professor", help="Professor: conversa tutorada com fontes")
    sub_prof = prof.add_subparsers(dest="subcomando", required=True)
    conv = sub_prof.add_parser(
        "conversar",
        help="tira uma dúvida: busca no Knowledge Engine e responde via Model Gateway",
    )
    conv.add_argument("pergunta", help="pergunta do aluno")
    conv.add_argument("--disciplina", default=None, help="disciplina em foco (contexto)")
    conv.add_argument("--assunto", default=None, help="assunto em foco (contexto)")
    conv.add_argument("--edital", default=None, help="chave do concurso/edital ativo")
    conv.add_argument("--questao", type=int, default=None, help="ID da questão em resolução")
    conv.add_argument("--top-k", type=int, default=5, help="trechos do acervo a recuperar")
    conv.add_argument(
        "--historico",
        default=None,
        help='JSON [{"papel": "aluno"|"professor", "texto": "..."}] das rodadas anteriores',
    )
    conv.add_argument(
        "--document-ids",
        type=int,
        nargs="*",
        default=None,
        help="IDs de documentos para restringir a busca (menções @)",
    )
    conv.add_argument(
        "--professor",
        type=int,
        default=None,
        help="ID do professor ativo (usa template, profundidade, estilo, limit_chunks, max_tokens do professor)",
    )
    conv.add_argument("--json", action="store_true", help="saída estruturada (para a GUI)")
    conv.set_defaults(func=cmd_professor_conversar)

    opp = sub.add_parser("oportunidade", help="cadastro e acompanhamento (9.1)")
    sub_opp = opp.add_subparsers(dest="subcomando", required=True)
    add = sub_opp.add_parser("add", help="cadastrar oportunidade manualmente")
    add.add_argument("--orgao", required=True)
    add.add_argument("--localidade", default=None)
    add.add_argument(
        "--situacao", required=True, choices=list(SITUACOES),
        help=f"uma de: {', '.join(SITUACOES)}",
    )
    add.add_argument("--cargo", default=None)
    add.add_argument("--banca", default=None)
    lista = sub_opp.add_parser("lista", help="listar oportunidades")
    lista.add_argument(
        "--todas", action="store_true",
        help="inclui as de fonte não séria (rumor/previsão/especulação)",
    )
    mudar = sub_opp.add_parser("mudar", help="avançar situação (histórico preservado)")
    mudar.add_argument("id", type=int)
    mudar.add_argument("--situacao", required=True, choices=list(SITUACOES))
    mudar.add_argument("--descricao", default=None)

    mon = sub.add_parser("monitor", help="verificar fontes do monitor_concursos.py")
    mon.add_argument(
        "--intervalo", type=float, default=None, metavar="MIN",
        help="repetir a cada MIN minutos (padrão: uma única verificação)",
    )

    ed = sub.add_parser("edital", help="importação e revisão de edital (9.2)")
    sub_ed = ed.add_subparsers(dest="subcomando", required=True)
    imp = sub_ed.add_parser("importar", help="importar PDF do edital (PyMuPDF)")
    imp.add_argument("arquivo", type=Path, help="caminho do PDF")
    imp.add_argument("--chave", default=None, help="chave única (ex.: ibge-03-2026); deriva da identificação quando omitida")
    imp.add_argument("--identificacao", default=None, help="rótulo exibido (ex.: IBGE — Recenseador 2026)")
    imp.add_argument("--nome-original", default=None, help="nome do arquivo como foi enviado (exibição)")
    imp.add_argument("--conhecimento", action="store_true", help="indexar também no Knowledge Engine (FTS5)")
    imp.add_argument("--extrair", action="store_true", help="rodar o Edital Analyzer logo após importar")
    lst = sub_ed.add_parser("listar", help="listar editais importados")
    lst.add_argument("--json", action="store_true", help="saída estruturada para a interface")
    sho = sub_ed.add_parser("mostrar", help="mostrar detalhes de um edital")
    sho.add_argument("chave")
    sho.add_argument("--versao", type=int, default=None, help="versão específica (padrão: mais recente)")
    sho.add_argument("--json", action="store_true", help="saída estruturada para a interface")
    ext = sub_ed.add_parser("extrair", help="extrair estrutura via LLM (ou --json)")
    ext.add_argument("chave")
    ext.add_argument("--versao", type=int, default=None)
    ext.add_argument("--json", type=Path, default=None, help="caminho JSON manual (sem gateway)")
    rev = sub_ed.add_parser("revisar", help="revisão humana lado a lado dos campos críticos")
    rev.add_argument("chave")
    rev.add_argument("--versao", type=int, default=None)
    rev.add_argument("--finalizar", action="store_true", help="materializar Position/Requirement ao final (exige revisão completa)")
    rev.add_argument("--listar", action="store_true", help="lista os campos críticos com estado e progresso")
    rev.add_argument("--json", action="store_true", help="saída estruturada (use com --listar)")
    rev.add_argument("--confirmar", nargs="+", metavar="CAMPO", default=None,
                     help="confirma campo(s) pelo caminho JSON (ex.: edital.orgao)")
    rev.add_argument("--correcoes", default=None, metavar="JSON",
                     help='aplica correções: {"edital.orgao": "IBGE"}')
    rev.add_argument("--confirmar-todos", action="store_true", help="confirma todos os campos pendentes")
    rev.add_argument("--nao-interativo", action="store_true",
                     help="não faça perguntas (modo interface/automação)")

    # Elegibilidade (GEMINI 9.4)
    eleg = sub.add_parser("elegibilidade", help="avaliar elegibilidade para um edital (9.4)")
    eleg.add_argument("chave", help="chave do edital (ex.: ibge-03-2026)")
    eleg.add_argument("--versao", type=int, default=None, help="versão específica")

    # Disciplinas e conteúdos programáticos (GEMINI 9.2, tarefa 6)
    disc = sub.add_parser("disciplinas", help="listar disciplinas e tópicos de um edital (9.2, tarefa 6)")
    disc.add_argument("chave", help="chave do edital")
    disc.add_argument("--versao", type=int, default=None, help="versão específica")

    # Compatibilidade e ranking (GEMINI 9.5, tarefa 7)
    comp = sub.add_parser("compatibilidade", help="avaliar compatibilidade: adequação, prontidão, probabilidade (9.5, tarefa 7)")
    comp.add_argument("chave", help="chave do edital")
    comp.add_argument("--versao", type=int, default=None, help="versão específica")

    # Planejamento reverso (GEMINI 5.5, Apêndice D, tarefa 8)
    plano = sub.add_parser("plano", help="gerar plano semanal reverso até a prova (5.5, tarefa 8)")
    plano.add_argument("chave", help="chave do edital")
    plano.add_argument("--versao", type=int, default=None, help="versão específica")
    plano.add_argument("--com-conhecimento", action="store_true", help="incluir referências de material do Knowledge Engine (Fase 3)")

    # Foco / Bloqueio de distrações (inspirado no open-turkey)
    from athenai.focus.cli import montar_parser_foco
    montar_parser_foco(sub)

    # Ciclo contínuo de estudos (ADR-010, Etapa 1)
    ciclo = sub.add_parser("ciclo", help="ciclo contínuo de estudos: sequência, retomada e execução (ADR-010)")
    sub_ciclo = ciclo.add_subparsers(dest="subcomando", required=True)

    c_iniciar = sub_ciclo.add_parser("iniciar", help="criar o ciclo para um edital")
    c_iniciar.add_argument("chave", help="chave do edital")
    c_iniciar.add_argument("--versao", type=int, default=None, help="versão específica")
    c_iniciar.add_argument("--cargo", default=None, help="nome do cargo (quando o edital tem mais de um)")
    c_iniciar.add_argument("--duracao", type=int, default=45, help="duração padrão do bloco em minutos")
    c_iniciar.add_argument("--json", action="store_true", help="saída estruturada para a interface")

    c_status = sub_ciclo.add_parser("status", help="mostrar ciclo, próximo bloco e sequência")
    c_status.add_argument("--json", action="store_true", help="saída estruturada para a interface")
    c_status.add_argument("--journey-id", type=int, default=None,
                          help="jornada específica (padrão: plano ativo global)")

    c_bloco_iniciar = sub_ciclo.add_parser("bloco-iniciar", help="iniciar sessão de estudo no próximo bloco")
    c_bloco_iniciar.add_argument("--bloco", type=int, default=None, help="ID interno do bloco (padrão: o próximo)")
    c_bloco_iniciar.add_argument("--json", action="store_true", help="saída estruturada para a interface")

    c_bloco_encerrar = sub_ciclo.add_parser("bloco-encerrar", help="concluir ou interromper o bloco atual")
    c_bloco_encerrar.add_argument("--bloco", type=int, default=None, help="ID interno do bloco (padrão: o atual)")
    c_bloco_encerrar.add_argument("--resultado", required=True, choices=["concluido", "interrompido"],
                                  help="concluido avança; interrompido NÃO avança")
    c_bloco_encerrar.add_argument("--motivo", default=None, help="justificativa (obrigatória na prática para interromper)")
    c_bloco_encerrar.add_argument("--json", action="store_true", help="saída estruturada para a interface")

    c_bloco_adiar = sub_ciclo.add_parser("bloco-adiar", help="adiar o bloco (volta para a fila depois dos pendentes)")
    c_bloco_adiar.add_argument("--bloco", type=int, default=None, help="ID interno do bloco (padrão: o atual)")
    c_bloco_adiar.add_argument("--motivo", default=None, help="justificativa do adiamento")
    c_bloco_adiar.add_argument("--json", action="store_true", help="saída estruturada para a interface")

    c_bloco_pular = sub_ciclo.add_parser("bloco-pular", help="pular o bloco (exige justificativa)")
    c_bloco_pular.add_argument("--bloco", type=int, default=None, help="ID interno do bloco (padrão: o atual)")
    c_bloco_pular.add_argument("--motivo", required=True, help="justificativa obrigatória")
    c_bloco_pular.add_argument("--json", action="store_true", help="saída estruturada para a interface")

    c_concluir = sub_ciclo.add_parser("concluir", help="encerrar o ciclo (exige todos os blocos resolvidos)")
    c_concluir.add_argument("--json", action="store_true", help="saída estruturada para a interface")

    c_dificuldade = sub_ciclo.add_parser(
        "dificuldade", help="registrar dificuldade na sessão aberta do bloco (Etapa 2)"
    )
    c_dificuldade.add_argument("--bloco", type=int, default=None, help="ID interno do bloco (padrão: o atual)")
    c_dificuldade.add_argument("--motivo", required=True, help="o que o estudante não entendeu")
    c_dificuldade.add_argument(
        "--disciplina", default=None,
        help="disciplina da dificuldade (padrão: a do bloco atual)",
    )
    c_dificuldade.add_argument(
        "--topico", default=None,
        help="tópico da dificuldade (padrão: o do bloco atual)",
    )
    c_dificuldade.add_argument("--json", action="store_true", help="saída estruturada para a interface")

    c_revisoes = sub_ciclo.add_parser(
        "revisoes", help="inclui revisões SM-2 vencidas como atividades do ciclo (Etapa 2)"
    )
    c_revisoes.add_argument("--json", action="store_true", help="saída estruturada para a interface")

    # Etapa 3: Domínio, Retenção, Transferência, Priorização, Ajuste
    c_dominio = sub_ciclo.add_parser(
        "dominio", help="calcular e mostrar domínio dos tópicos (Etapa 3)"
    )
    c_dominio.add_argument("--topico", type=int, default=None, help="ID do tópico específico (padrão: todos do ciclo)")
    c_dominio.add_argument("--atualizar", action="store_true", help="persistir o domínio calculado no tópico")
    c_dominio.add_argument("--json", action="store_true", help="saída estruturada para a interface")

    c_prioridade = sub_ciclo.add_parser(
        "prioridade", help="calcular e mostrar prioridade por evidência (Etapa 3)"
    )
    c_prioridade.add_argument("--topico", type=int, default=None, help="ID do tópico específico (padrão: todos do ciclo)")
    c_prioridade.add_argument("--json", action="store_true", help="saída estruturada para a interface")

    c_ajuste = sub_ciclo.add_parser(
        "ajuste", help="mostrar ajuste de plano baseado em desempenho real (Etapa 3)"
    )
    c_ajuste.add_argument("--json", action="store_true", help="saída estruturada para a interface")

    c_proximo_evidencia = sub_ciclo.add_parser(
        "proximo-evidencia", help="próximo bloco recomendado considerando prioridade por evidência (Etapa 3)"
    )
    c_proximo_evidencia.add_argument("--json", action="store_true", help="saída estruturada para a interface")

    # Biblioteca de editais históricos (para comparação)
    sub_bib = sub.add_parser("biblioteca", help="gerenciar biblioteca de editais históricos")
    sub_bib_sub = sub_bib.add_subparsers(dest="subcomando", required=True)
    sub_bib_sub.add_parser("listar", help="listar concursos com editais armazenados")
    salvar = sub_bib_sub.add_parser("salvar", help="salvar edital atual na biblioteca")
    salvar.add_argument("chave", help="chave única do concurso (ex.: ibge-03-2026)")
    salvar.add_argument("--observacao", default="", help="observação sobre o edital")

    # Trilhas de Cargo (ADR-006)
    trilha = sub.add_parser("trilha", help="gerenciar trilhas de cargo (ADR-006)")
    sub_trilha = trilha.add_subparsers(dest="subcomando", required=True)

    criar = sub_trilha.add_parser("criar", help="criar nova trilha")
    criar.add_argument("nome", help="nome da trilha")
    criar.add_argument("--escolaridade", default=None, help="escolaridade exigida (opcional)")
    criar.add_argument("--arquivada", action="store_true", default=False, help="criar como arquivada")

    listar_t = sub_trilha.add_parser("listar", help="listar trilhas")
    listar_t.add_argument("--arquivadas", nargs="?", const="true", default="false", choices=["false", "true", "only"], help="filtrar arquivadas: (sem valor/true)=todas, false=ativas, only=só arquivadas")
    listar_t.add_argument("--json", action="store_true", help="saída estruturada para a interface")

    add_pos = sub_trilha.add_parser("adicionar-posicao", help="associar posição a uma trilha")
    add_pos.add_argument("trilha", help="nome da trilha")
    add_pos.add_argument("posicao_id", type=int, help="ID da posição")
    add_pos.add_argument("--papel", default="principal", help="papel da posição na trilha (principal, historico, semelhante)")
    add_pos.add_argument("--estado", default="pendente", help="estado da associação (pendente, confirmado)")
    add_pos.add_argument("--observacao", default=None, help="observação sobre a associação")
    add_pos.add_argument("--origem", default="usuario", help="origem da associação (usuario, ia)")
    add_pos.add_argument("--json", action="store_true", help="saída estruturada para a interface")

    rem_pos = sub_trilha.add_parser("remover-posicao", help="remover associação de posição da trilha")
    rem_pos.add_argument("trilha", help="nome da trilha")
    rem_pos.add_argument("posicao_id", type=int, help="ID da posição a remover")
    rem_pos.add_argument("--json", action="store_true", help="saída estruturada para a interface")

    mostrar = sub_trilha.add_parser("mostrar", help="mostrar detalhes de uma trilha")
    mostrar.add_argument("nome", help="nome da trilha")
    mostrar.add_argument("--json", action="store_true", help="saída estruturada para a interface")

    editar = sub_trilha.add_parser("editar", help="editar trilha (nome e/ou escolaridade)")
    editar.add_argument("nome", help="nome atual da trilha")
    editar.add_argument("--nome", dest="novo_nome", default=None, help="novo nome da trilha")
    editar.add_argument("--escolaridade", default=None, help="nova escolaridade (vazio para limpar)")

    pos = sub_trilha.add_parser("posicoes", help="listar posições disponíveis para associar (ADR-006)")
    pos.add_argument("--json", action="store_true", help="saída estruturada para a interface")
    criar.set_defaults(func=cmd_trilha_criar)
    listar_t.set_defaults(func=cmd_trilha_listar)
    add_pos.set_defaults(func=cmd_trilha_adicionar_posicao)
    rem_pos.set_defaults(func=cmd_trilha_remover_posicao)
    mostrar.set_defaults(func=cmd_trilha_mostrar)
    editar.set_defaults(func=cmd_trilha_editar)
    pos.set_defaults(func=cmd_trilha_posicoes)

    # Exportação para o Obsidian (GEMINI 5.7 e 11, tarefa 9)
    vault = sub.add_parser("vault", help="exportação e sincronização do cofre Obsidian (5.7, tarefa 9)")
    vault_sub = vault.add_subparsers(dest="subcomando", required=True)
    exp = vault_sub.add_parser("exportar", help="escrever/atualizar notas no cofre (idempotente)")
    exp.add_argument("--vault", default=None, help="caminho do cofre (padrão: ATHENAI_VAULT_PATH)")
    exp.add_argument(
        "--escopo",
        nargs="+",
        default=None,
        help=(
            "tipos de nota a exportar (ex.: questoes erros); "
            "aceita plural (questoes, erros, assuntos, conceitos-fracos, "
            "materiais, revisoes, simulados, ciclos, historicos) e "
            "canônico (perfil, edital, cargo, plano, disciplina, indice, "
            "assunto, questao, erro, conceito_fraco, material, revisao, "
            "simulado, ciclo, historico); omitir = exportar tudo"
        ),
    )

    sync = vault_sub.add_parser("sincronizar", help="processar fila de sincronização (outbox)")
    sync.add_argument("--vault", default=None, help="caminho do cofre (padrão: ATHENAI_VAULT_PATH)")
    sync.add_argument("--limite", type=int, default=50, help="máx. itens a processar (padrão: 50)")
    sync.add_argument("--max-tentativas", type=int, default=5, help="teto de tentativas por item (padrão: 5)")

    status = vault_sub.add_parser("status", help="ver estado da fila de sincronização")

    # Simulados (Fase 2, GEMINI 10.4)
    sim = sub.add_parser("simulado", help="simulados: gerar, executar, corrigir, relatório (Fase 2)")
    sub_sim = sim.add_subparsers(dest="subcomando", required=True)

    sim_gerar = sub_sim.add_parser("gerar", help="gerar novo simulado baseado na composição do edital")
    sim_gerar.add_argument("edital_chave", help="chave do edital (ex.: ibge-03-2026)")
    sim_gerar.add_argument("cargo", help="nome do cargo (ex.: Recenseador)")
    sim_gerar.add_argument("nome", help="nome do simulado (ex.: Simulado 1)")
    sim_gerar.add_argument("--tempo", type=int, default=None, help="tempo limite em minutos")
    sim_gerar.add_argument("--seed", type=int, default=None, help="seed para reprodutibilidade")
    sim_gerar.add_argument("--versao", type=int, default=None, help="versão do edital (padrão: última)")

    sim_iniciar = sub_sim.add_parser("iniciar", help="iniciar simulado gerado")
    sim_iniciar.add_argument("simulado_id", type=int, help="ID do simulado")

    sim_responder = sub_sim.add_parser("responder", help="responder uma questão do simulado")
    sim_responder.add_argument("simulado_id", type=int)
    sim_responder.add_argument("ordem", type=int, help="ordem da questão no simulado (1, 2, 3...)")
    sim_responder.add_argument("resposta", help="A, B, C, D, E ou PULEI")
    sim_responder.add_argument("--tempo", type=int, default=None, help="tempo em segundos")
    sim_responder.add_argument("--confianca", type=int, default=None, help="0-100")

    sim_concluir = sub_sim.add_parser("concluir", help="finalizar simulado e calcular resultado")
    sim_concluir.add_argument("simulado_id", type=int)

    sim_relatorio = sub_sim.add_parser("relatorio", help="ver relatório detalhado do simulado")
    sim_relatorio.add_argument("simulado_id", type=int)

    sim_listar = sub_sim.add_parser("listar", help="listar simulados")
    sim_listar.add_argument("--edital", default=None, help="filtrar por edital")
    sim_listar.add_argument("--json", action="store_true", help="saída estruturada para a GUI")

    sim_arquivar = sub_sim.add_parser("arquivar", help="arquivar simulado (concluído ou rascunho)")
    sim_arquivar.add_argument("simulado_id", type=int)
    sim_arquivar.add_argument("--desarquivar", action="store_true", help="restaurar simulado arquivado")

    sim_item = sub_sim.add_parser("item", help="ver questão específica do simulado (navegação questão-a-questão)")
    sim_item.add_argument("simulado_id", type=int, help="ID do simulado")
    sim_item.add_argument("ordem", type=int, help="ordem da questão no simulado (1, 2, 3...)")
    sim_item.add_argument("--json", action="store_true", help="saída JSON para GUI")

    # Questões, tentativas, erros, revisão espaçada (Fase 2, GEMINI 10)
    quest = sub.add_parser("questoes", help="banco de questões, tentativas, erros, revisão (Fase 2)")
    sub_quest = quest.add_subparsers(dest="subcomando", required=True)

    imp_q = sub_quest.add_parser("importar", help="importar questões de arquivo JSON (ADR-003)")
    imp_q.add_argument("arquivo", type=Path, help="caminho do JSON")
    imp_q.add_argument("--origem", default="importado", choices=["oficial", "importado", "gerado_ia", "academica"])
    imp_q.add_argument("--academica", action="store_true",
                       help="questões de disciplina (sem banca/órgão/cargo/ano)")
    imp_q.add_argument("--banca-default", default=None)
    imp_q.add_argument("--ano-default", type=int, default=None)
    imp_q.add_argument("--orgao-default", default=None)
    imp_q.add_argument("--cargo-default", default=None)

    # P0-1 (ADR-013): importação direta de PDF de enunciados
    imp_pdf = sub_quest.add_parser(
        "importar-pdf",
        help="importar questões de PDF de enunciados (sem gabarito, ADR-013 P0-1)",
    )
    imp_pdf.add_argument("arquivo", type=Path, help="caminho do PDF")
    imp_pdf.add_argument("--disciplina", default="Não especificada", help="disciplina de todas as questões")
    imp_pdf.add_argument("--assunto", default="Não especificado", help="assunto de todas as questões")
    imp_pdf.add_argument("--banca-default", default=None)
    imp_pdf.add_argument("--ano-default", type=int, default=None)
    imp_pdf.add_argument("--orgao-default", default=None)
    imp_pdf.add_argument("--cargo-default", default=None)

    lst_q = sub_quest.add_parser("listar", help="listar questões do banco (a GUI consome --json)")
    lst_q.add_argument("--limite", type=int, default=50)
    lst_q.add_argument("--disciplina", default=None)
    lst_q.add_argument("--assunto", default=None,
                       help="filtra por assunto (case-insensitive, como --disciplina)")
    lst_q.add_argument("--todas", action="store_true",
                       help="inclui anuladas e sem gabarito (padrão: só praticáveis)")
    lst_q.add_argument("--json", action="store_true", help="saída estruturada para a interface")

    show_q = sub_quest.add_parser(
        "mostrar", help="mostrar uma questão com alternativas (a GUI consome --json; sem gabarito)"
    )
    show_q.add_argument("questao_id", type=int, help="ID da questão")
    show_q.add_argument("--json", action="store_true", help="saída estruturada para a interface")

    tent_q = sub_quest.add_parser("tentativas", help="listar tentativas recentes (a GUI consome --json)")
    tent_q.add_argument("--limite", type=int, default=20)
    tent_q.add_argument("--disciplina", default=None,
                        help="filtra pela disciplina da questão (case-insensitive)")
    tent_q.add_argument("--assunto", default=None,
                        help="filtra pelo assunto da questão (case-insensitive)")
    tent_q.add_argument("--apenas-erros", action="store_true", help="somente respostas erradas")
    tent_q.add_argument("--json", action="store_true", help="saída estruturada para a interface")

    # Conhecimento / Knowledge Engine (Fase 3, GEMINI 14.4)
    jorn = sub.add_parser("jornadas", help="jornadas simultâneas: ranking de atenção (ADR-015 Etapa 3)")
    sub_jorn = jorn.add_subparsers(dest="subcomando", required=True)
    jorn_listar = sub_jorn.add_parser("listar", help="listar jornadas ativas por prioridade de atenção")
    jorn_listar.add_argument("--json", action="store_true", help="saída estruturada para a interface")

    conhec = sub.add_parser("conhecimento", help="Knowledge Engine: ingestão, busca, Q&A (Fase 3)")
    sub_conhec = conhec.add_subparsers(dest="subcomando", required=True)

    imp_k = sub_conhec.add_parser("importar", help="importar arquivo ou diretório")
    imp_k.add_argument("caminho", type=Path, help="caminho do arquivo ou diretório")
    imp_k.add_argument("--oportunidade", type=int, default=None, help="ID da oportunidade")
    imp_k.add_argument("--edital", type=int, default=None, help="ID do edital")
    imp_k.add_argument("--disciplina", default=None,
                       help="etiqueta de disciplina dos documentos (ADR-014 Decisão 1)")
    imp_k.add_argument("--assunto", default=None,
                       help="etiqueta de assunto dos documentos (ADR-014 Decisão 1)")
    imp_k.add_argument("--recursivo", action="store_true", default=True, help="buscar recursivamente")

    lst_k = sub_conhec.add_parser("listar", help="listar documentos importados")
    lst_k.add_argument("--oportunidade", type=int, default=None)
    lst_k.add_argument("--edital", type=int, default=None)
    lst_k.add_argument("--status", choices=["pending", "processing", "ready", "error"])
    lst_k.add_argument("--limite", type=int, default=50)
    lst_k.add_argument("--json", action="store_true", help="saída estruturada para a interface")

    pop_k = sub_conhec.add_parser(
        "popular-competencias",
        help="criar conceitos/competências propostos dos tópicos do edital conferido (Fase 3.0b)",
    )
    pop_k.add_argument("chave", help="chave do edital (ex.: ibge-03-2026)")

    val_k = sub_conhec.add_parser(
        "validar-competencias",
        help="validar propostas de conceitos/competências pendentes (aprovação do usuário)",
    )

    show_k = sub_conhec.add_parser("mostrar", help="mostrar detalhes de um documento")
    show_k.add_argument("doc_id", type=int)
    show_k.add_argument("--chunks", action="store_true", help="listar chunks")

    rm_k = sub_conhec.add_parser("remover", help="remover documento")
    rm_k.add_argument("doc_id", type=int)
    rm_k.add_argument("--forcar", "-f", action="store_true")

    search_k = sub_conhec.add_parser("buscar", help="buscar nos documentos (FTS5)")
    search_k.add_argument("termo", help="termo de busca (operadores FTS5)")
    search_k.add_argument("--oportunidade", type=int, default=None)
    search_k.add_argument("--edital", type=int, default=None)
    search_k.add_argument("--limite", type=int, default=10)
    search_k.add_argument("--offset", type=int, default=0)

    ask_k = sub_conhec.add_parser("perguntar", help="perguntar sobre os documentos")
    ask_k.add_argument("pergunta", help="pergunta a ser respondida")
    ask_k.add_argument("--oportunidade", type=int, default=None)
    ask_k.add_argument("--edital", type=int, default=None)
    ask_k.add_argument("--top-k", type=int, default=5)

    reindex_k = sub_conhec.add_parser("reindexar", help="reindexar todos os chunks no FTS5")

    tg_k = sub_conhec.add_parser(
        "importar-telegram",
        help="importar exportação JSON do Telegram Desktop (ADR-008)",
    )
    tg_k.add_argument("caminho", type=Path, help="pasta da exportação (com result.json) ou o result.json")
    tg_k.add_argument("--oportunidade", type=int, default=None, help="ID da oportunidade")
    tg_k.add_argument("--edital", type=int, default=None, help="ID do edital")
    tg_k.add_argument("--privados", action="store_true", help="incluir grupos e canais privados")
    tg_k.add_argument(
        "--termos",
        default="curso,apostila,material,edital,concurso,videoaula,pdf",
        help="indexar só mensagens com um destes termos (vírgula; vazio = todas)",
    )
    tg_k.add_argument("--sem-arquivos", action="store_true", help="não importar mídia (PDF/TXT/MD) da pasta")
    tg_k.add_argument("--chunk", type=int, default=1000)
    tg_k.add_argument("--sobreposicao", type=int, default=200)

    # professor (ADR-007) — casca de validação do parser principal; a
    # execução é delegada a athenai.knowledge.cli.main no despacho abaixo
    # (mesmo padrão dos subcomandos acima)
    prof_k = sub_conhec.add_parser(
        "professor",
        help="gerenciar professores configuráveis por matéria (ADR-007)",
    )
    sub_prof_k = prof_k.add_subparsers(dest="subcomando_prof", required=True)

    p_list_k = sub_prof_k.add_parser("listar", help="listar professores")
    p_list_k.add_argument("--materia", default=None)
    p_list_k.add_argument("--so-ativos", action="store_true")
    p_list_k.add_argument("--json", action="store_true")

    p_criar_k = sub_prof_k.add_parser("criar", help="criar novo professor")
    p_criar_k.add_argument("nome")
    p_criar_k.add_argument("materia")
    p_criar_k.add_argument("--profundidade", choices=["basico", "medio", "avancado"], default="medio")
    p_criar_k.add_argument("--estilo", choices=["direto", "pistas", "socratico"], default="direto")
    p_criar_k.add_argument("--instrucoes", default=None)
    p_criar_k.add_argument("--limit-chunks", type=int, default=8)
    p_criar_k.add_argument("--max-tokens", type=int, default=3000)

    p_mostrar_k = sub_prof_k.add_parser("mostrar", help="mostrar detalhes de um professor")
    p_mostrar_k.add_argument("professor_id", type=int)
    p_mostrar_k.add_argument("--json", action="store_true")

    p_editar_k = sub_prof_k.add_parser("editar", help="editar professor")
    p_editar_k.add_argument("professor_id", type=int)
    p_editar_k.add_argument("--nome", default=None)
    p_editar_k.add_argument("--materia", default=None)
    p_editar_k.add_argument("--profundidade", choices=["basico", "medio", "avancado"], default=None)
    p_editar_k.add_argument("--estilo", choices=["direto", "pistas", "socratico"], default=None)
    p_editar_k.add_argument("--ativo", type=lambda x: x.lower() == "true", default=None)
    p_editar_k.add_argument("--limit-chunks", type=int, default=None)
    p_editar_k.add_argument("--max-tokens", type=int, default=None)
    p_editar_k.add_argument("--instrucoes", default=None)

    p_remover_k = sub_prof_k.add_parser("remover", help="remover professor")
    p_remover_k.add_argument("professor_id", type=int)
    p_remover_k.add_argument("--forcar", "-f", action="store_true")

    p_vinc_k = sub_prof_k.add_parser("vincular-doc", help="vincular documento ao professor")
    p_vinc_k.add_argument("professor_id", type=int)
    p_vinc_k.add_argument("document_id", type=int)

    p_desvinc_k = sub_prof_k.add_parser("desvincular-doc", help="desvincular documento do professor")
    p_desvinc_k.add_argument("professor_id", type=int)
    p_desvinc_k.add_argument("document_id", type=int)

    resp = sub_quest.add_parser("responder", help="registrar tentativa em uma questão")
    resp.add_argument("question_id", type=int)
    resp.add_argument("resposta", help="A, B, C, D, E ou PULEI")
    resp.add_argument("--tempo", type=int, default=None, help="tempo em segundos")
    resp.add_argument("--confianca", type=int, default=None, help="0-100")
    resp.add_argument("--assistencia", default="independente", choices=list(NIVEL_ASSISTENCIA))
    resp.add_argument("--sessao", default="estudo", choices=list(TIPO_SESSAO))
    resp.add_argument(
        "--study-session-id",
        type=int,
        default=None,
        help="ID da StudySession aberta para vincular a tentativa "
        "(ADR-010 §7); sem vínculo, a tentativa fica independente",
    )

    erro_cmd = sub_quest.add_parser("erro", help="registrar causa de erro de uma tentativa")
    erro_cmd.add_argument("attempt_id", type=int)
    erro_cmd.add_argument("causa", choices=list(CAUSA_ERRO))
    erro_cmd.add_argument("--origem", default="inferida", choices=list(ORIGEM_CAUSA))
    erro_cmd.add_argument("--obs", default=None, help="observação livre")

    rev = sub_quest.add_parser("revisao", help="listar ou registrar revisões espaçadas")
    rev.add_argument("--listar", action="store_true", help="listar revisões pendentes")
    rev.add_argument("--registrar", type=int, help="ID do cartão para registrar revisão")
    rev.add_argument("--qualidade", type=int, help="0-5 (escala SM-2)")

    des = sub_quest.add_parser("desempenho", help="relatórios de desempenho por assunto/disciplina/banca")
    des.add_argument("--assunto", action="store_true", help="por assunto (padrão)")
    des.add_argument("--disciplina", action="store_true", help="por disciplina")
    des.add_argument("--banca", action="store_true", help="por banca")
    des.add_argument("--filtrar-disciplina", default=None, help="filtrar por disciplina")
    des.add_argument("--filtrar-banca", default=None, help="filtrar por banca")
    des.add_argument("--todas-assistencias", action="store_true", help="incluir não-independentes")

    grafo_cmd = sub_quest.add_parser("grafo", help="grafo de conhecimento: nós, arestas, conceitos fracos (5.8, 11)")
    grafo_cmd.add_argument("--filtrar-disciplina", default=None, help="filtrar por disciplina")
    grafo_cmd.add_argument("--filtrar-banca", default=None, help="filtrar por banca")
    grafo_cmd.add_argument("--fracos", action="store_true", help="listar conceitos fracos")
    grafo_cmd.add_argument("--exportar", action="store_true", help="exportar grafo como Markdown (links [[...]])")

    del_q = sub_quest.add_parser("deletar", help="remover uma questão do banco")
    del_q.add_argument("questao_id", type=int, help="ID da questão a remover")
    del_q.add_argument("--forcar", "-f", action="store_true", help="não perguntar confirmação")

    prof_cmd = sub_quest.add_parser("professor", help="professor adaptativo: aula, resolução guiada, desafio (10.4, 12)")
    prof_cmd.add_argument("modo", choices=["aula", "guiada", "desafio", "dependencia", "isomorfica"],
                          help="aula estruturada | resolução guiada | desafio deliberado | dependência de ajuda | questão isomórfica")
    prof_cmd.add_argument("--salvar", action="store_true",
                          help="isomorfica: grava a candidata gerada após revisão (padrão: só exibe)")
    prof_cmd.add_argument("--disciplina", required=True, help="disciplina")
    prof_cmd.add_argument("--assunto", default=None, help="assunto (para aula/dependência)")
    prof_cmd.add_argument("--questao", type=int, default=None, help="ID da questão (para guiada/desafio)")
    prof_cmd.add_argument("--tipo-desafio", default="tentar_antes",
                          choices=["tentar_antes", "variacao", "inversao", "sem_pista"],
                          help="tipo de desafio deliberado")
    prof_cmd.add_argument("--edital", default="ibge-03-2026", help="chave do edital-alvo (padrão: ibge-03-2026)")

    # Diagnóstico de entrada (Fase 2, GEMINI 5.3, 10.1)
    diag = sub.add_parser("diagnostico", help="diagnóstico de entrada por disciplina dos editais-alvo")
    diag.add_argument("chave", nargs="?", default=None, help="chave do edital-alvo (ex.: ibge-03-2026)")
    diag.add_argument("--versao", type=int, default=None, help="versão específica")
    diag.add_argument("--disciplinas", nargs="+", default=None, help="disciplinas (padrão: todas do edital)")
    diag.add_argument("--qtd", type=int, default=5, help="questões por disciplina")
    diag.add_argument("--iniciar", action="store_true", help="iniciar nova sessão")
    diag.add_argument("--criar-itens", action="store_true", help="criar itens automaticamente (modo não-interativo)")
    diag.add_argument("--continuar", type=int, default=None, help="continuar sessão pelo ID")
    diag.add_argument("--relatorio", type=int, default=None, help="gerar relatório da sessão pelo ID")
    diag.add_argument("--concluir", type=int, default=None, help="concluir sessão pelo ID")
    diag.add_argument("--listar", action="store_true", help="listar sessões")
    diag.add_argument("--sessao", type=int, default=None, help="ID da sessão (para --item)")
    diag.add_argument("--item", type=int, default=None, help="ver item específico do diagnóstico (navegação questão-a-questão)")
    diag.add_argument("--responder", type=int, default=None, help="responder item pelo ID (requer --sessao)")
    diag.add_argument("--resposta", type=str, default=None, help="resposta: A/B/C/D/E/PULEI")
    diag.add_argument("--tempo", type=int, default=None, help="tempo em segundos (opcional)")
    diag.add_argument(
        "--confianca",
        type=str,
        choices=["chutei", "acho", "certeza"],
        default=None,
        help="confiança declarada (opcional)",
    )
    diag.add_argument("--json", action="store_true", help="saída JSON para GUI")

    # Coordenador de estudos (ADR-011, etapa 1 aprovada em 12/12/2026)
    coord = sub.add_parser("coordenador", help="coordenador de estudos: detecta pendências e propõe ações (ADR-011)")
    sub_coord = coord.add_subparsers(dest="subcomando", required=True)

    c_rodar = sub_coord.add_parser("rodar", help="executar um tick do Coordenador")
    c_rodar.add_argument("--dry-run", action="store_true", help="mostra as propostas sem gravar nada (ADR-011 §6)")
    c_rodar.add_argument("--json", action="store_true", help="saída estruturada para a interface")

    c_caixa = sub_coord.add_parser("caixa", help="caixa de entrada: propostas e painel de saúde")
    c_caixa.add_argument(
        "--estado",
        default="pendente",
        choices=["pendente", "aprovada", "adiada", "aplicada", "recusada",
                 "desfeita", "expirada", "falhou", "obsoleta", "todos"],
        help="filtrar propostas por estado (padrão: pendente)",
    )
    c_caixa.add_argument("--json", action="store_true", help="saída estruturada para a interface")

    c_pausar = sub_coord.add_parser("pausar", help="pausar ações autônomas do Coordenador (ADR-011 §10.4)")
    c_pausar.add_argument("--motivo", default=None, help="motivo opcional, exibido no painel")
    c_pausar.add_argument("--json", action="store_true", help="saída estruturada para a interface")

    c_retomar = sub_coord.add_parser("retomar", help="retomar o Coordenador após pausa")
    c_retomar.add_argument("--json", action="store_true", help="saída estruturada para a interface")

    c_responder = sub_coord.add_parser(
        "responder",
        help="responder a uma pergunta do Coordenador (ADR-011 §3.5): texto, --nao-sei ou --pular",
    )
    c_responder.add_argument("id", type=int, help="ID da proposta-pergunta (veja `coordenador caixa`)")
    c_responder.add_argument("--resposta", default=None, help="sua resposta substantiva")
    c_responder.add_argument("--nao-sei", action="store_true", help="não sei (sem criar fato)")
    c_responder.add_argument("--pular", action="store_true", help="pular por 14 dias (sem criar fato)")
    c_responder.add_argument("--json", action="store_true", help="saída estruturada para a interface")

    c_desfazer = sub_coord.add_parser(
        "desfazer",
        help="desfaz proposta nível 2 aplicada, se nada mudou depois (ADR-011 §10.6)",
    )
    c_desfazer.add_argument("id", type=int, help="ID da proposta aplicada (veja `coordenador caixa`)")
    c_desfazer.add_argument("--json", action="store_true", help="saída estruturada para a interface")

    args = parser.parse_args(argv)

    if args.comando == "gui":
        return cmd_gui(args)

    if args.comando == "coordenador":
        from athenai.coordenador.cli import executar_coordenador
        return executar_coordenador(args)

    if args.comando == "resumo":
        return cmd_resumo(args)

    if args.comando == "professor":
        if args.subcomando == "conversar":
            return cmd_professor_conversar(args)

    if args.comando == "entrevista":
        return cmd_entrevista()
    if args.comando == "oportunidade":
        if args.subcomando == "add":
            return cmd_oportunidade_add(args)
        if args.subcomando == "lista":
            return cmd_oportunidade_lista(args)
        return cmd_oportunidade_mudar(args)
    if args.comando == "monitor":
        return cmd_monitor(intervalo_min=args.intervalo)

    if args.comando == "edital":
        if args.subcomando == "importar":
            return cmd_edital_importar(args)
        if args.subcomando == "listar":
            return cmd_edital_listar(args)
        if args.subcomando == "mostrar":
            return cmd_edital_mostrar(args)
        if args.subcomando == "extrair":
            return cmd_edital_extrair(args)
        if args.subcomando == "revisar":
            return cmd_edital_revisar(args)

    if args.comando == "elegibilidade":
        return cmd_elegibilidade(args)

    if args.comando == "compatibilidade":
        return cmd_compatibilidade(args)

    if args.comando == "plano":
        return cmd_plano(args)

    if args.comando == "foco":
        from athenai.focus.cli import executar_foco
        return executar_foco(args)

    if args.comando == "ciclo":
        return cmd_ciclo(args)

    if args.comando == "jornadas":
        return cmd_jornadas(args)

    if args.comando == "biblioteca":
        if args.subcomando == "listar":
            return cmd_biblioteca_listar()
        if args.subcomando == "salvar":
            return cmd_biblioteca_salvar(args)

    if args.comando == "disciplinas":
        return cmd_disciplinas_listar(args)

    if args.comando == "vault":
        if args.subcomando == "exportar":
            return cmd_vault_exportar(args)
        if args.subcomando == "sincronizar":
            return cmd_vault_sincronizar(args)
        if args.subcomando == "status":
            return cmd_vault_status(args)

    if args.comando == "simulado":
        if args.subcomando == "gerar":
            return cmd_simulado_gerar(args)
        if args.subcomando == "iniciar":
            return cmd_simulado_iniciar(args)
        if args.subcomando == "responder":
            return cmd_simulado_responder(args)
        if args.subcomando == "concluir":
            return cmd_simulado_concluir(args)
        if args.subcomando == "relatorio":
            return cmd_simulado_relatorio(args)
        if args.subcomando == "listar":
            return cmd_simulado_listar(args)
        if args.subcomando == "arquivar":
            return cmd_simulado_arquivar(args)
        if args.subcomando == "item":
            return cmd_simulado_item(args)

    if args.comando == "questoes":
        if args.subcomando == "importar":
            return cmd_questoes_importar(args)
        if args.subcomando == "importar-pdf":
            return cmd_questoes_importar_pdf(args)
        if args.subcomando == "listar":
            return cmd_questoes_listar(args)
        if args.subcomando == "mostrar":
            return cmd_questoes_mostrar(args)
        if args.subcomando == "tentativas":
            return cmd_questoes_tentativas(args)
        if args.subcomando == "responder":
            return cmd_questoes_responder(args)
        if args.subcomando == "erro":
            return cmd_questoes_erro(args)
        if args.subcomando == "revisao":
            return cmd_questoes_revisao(args)
        if args.subcomando == "desempenho":
            return cmd_questoes_desempenho(args)
        if args.subcomando == "grafo":
            return cmd_questoes_grafo(args)
        if args.subcomando == "deletar":
            return cmd_questoes_deletar(args)
        if args.subcomando == "professor":
            return cmd_questoes_professor(args)

    if args.comando == "diagnostico":
        return cmd_diagnostico(args)

    if args.comando == "conhecimento":
        # Delegar para o CLI do knowledge
        import sys
        return conhecimento_main(sys.argv[2:])

    if args.comando == "trilha":
        if args.subcomando == "criar":
            return cmd_trilha_criar(args)
        if args.subcomando == "listar":
            return cmd_trilha_listar(args)
        if args.subcomando == "mostrar":
            return cmd_trilha_mostrar(args)
        if args.subcomando == "editar":
            return cmd_trilha_editar(args)
        if args.subcomando == "posicoes":
            return cmd_trilha_posicoes(args)
        if args.subcomando == "adicionar-posicao":
            return cmd_trilha_adicionar_posicao(args)
        if args.subcomando == "remover-posicao":
            return cmd_trilha_remover_posicao(args)

    return 2


def _rotulo_questao(q) -> str:
    """Rótulo legível da questão: disciplina/assunto, contexto da banca e enunciado.

    A GUI exibe este rótulo no lugar do ID numérico (o ID continua sendo o
    valor enviado; só quem lê a página não precisa saber que ele existe).
    """
    enunciado = " ".join((q.enunciado or "").split())
    if len(enunciado) > 70:
        enunciado = enunciado[:70] + "…"
    contexto = " · ".join(
        p for p in (q.banca, str(q.ano) if q.ano else None, q.orgao) if p
    )
    base = " · ".join(p for p in (q.disciplina, q.assunto) if p) or "questão sem disciplina"
    if contexto:
        base += f" — {contexto}"
    return f"{base}: {enunciado}" if enunciado else base


def cmd_questoes_listar(
    args, escrever: Callable[[str], None] = print, *, Sessao=None
) -> int:
    """Lista questões do banco (somente leitura; a GUI consome --json)."""
    from sqlalchemy import select

    from athenai.questions.models import Question

    Sessao = Sessao or _abrir_db()
    with Sessao() as db:
        stmt = select(Question).order_by(Question.id.desc()).limit(args.limite)
        if args.disciplina:
            stmt = stmt.where(Question.disciplina.ilike(args.disciplina))
        if getattr(args, "assunto", None):
            stmt = stmt.where(Question.assunto.ilike(args.assunto))
        if not getattr(args, "todas", False):
            # Praticáveis só (prompt 01/02): anuladas pela banca e sem
            # gabarito divulgado não podem ser avaliadas — responder sem
            # gabarito não tem como comparar. `--todas` mantém a leitura
            # de gestão (ex.: revisar o acervo) disponível.
            stmt = stmt.where(
                Question.anulada.is_(False), Question.gabarito.is_not(None)
            )
        questoes = db.execute(stmt).scalars().all()
        linhas = [
            {
                "id": q.id,
                # id_externo: coluna opcional (Lote B); ausente = None sem quebrar
                "id_externo": getattr(q, "id_externo", None),
                "label": _rotulo_questao(q),
                "disciplina": q.disciplina,
                "assunto": q.assunto,
                "banca": q.banca,
                "ano": q.ano,
                "orgao": q.orgao,
                "cargo": q.cargo,
                # alternativas para a GUI montar o formulário de resposta.
                # NUNCA gabarito aqui: o usuário responderia olhando a resposta.
                "alternativas": q.alternativas,
                # ADR-013 Fase 2: somente com --todas, para a seção "leitura"
                # (não aparece em Responder/ métricas).
            }
            for q in questoes
        ]
        if getattr(args, "todas", False):
            for linha in linhas:
                q_obj = next(q for q in questoes if q.id == linha["id"])
                linha["gabarito"] = q_obj.gabarito
                linha["fonte_arquivo"] = q_obj.fonte_arquivo

    if args.json:
        escrever(json.dumps(linhas, ensure_ascii=False))
        return 0
    if not linhas:
        escrever("Nenhuma questão no banco.")
        escrever("Importe um JSON: athenai questoes importar <arquivo>.json")
        return 0
    escrever(f"Questões ({len(linhas)}):")
    for linha in linhas:
        escrever(f"  #{linha['id']} {linha['label']}")
    return 0


def cmd_questoes_mostrar(
    args, escrever: Callable[[str], None] = print, *, Sessao=None
) -> int:
    """Mostra uma questão (rótulo, enunciado e alternativas) em JSON.

    Consome a GUI (rota de alternativas). Não expõe `gabarito`: o usuário
    escolhe a alternativa antes de ver a resposta correta (GEMINI 5.6).
    """
    from athenai.questions.models import Question

    Sessao = Sessao or _abrir_db()
    with Sessao() as db:
        questao = db.get(Question, args.questao_id)
        if not questao:
            escrever(f"Questão {args.questao_id} não encontrada")
            return 2
        dados = {
            "id": questao.id,
            "id_externo": getattr(questao, "id_externo", None),
            "anulada": bool(getattr(questao, "anulada", False)),
            "label": _rotulo_questao(questao),
            "enunciado": questao.enunciado,
            "alternativas": questao.alternativas,
            "texto_apoio": questao.texto_apoio,
        }
    escrever(json.dumps(dados, ensure_ascii=False))
    return 0


def cmd_questoes_tentativas(
    args, escrever: Callable[[str], None] = print, *, Sessao=None
) -> int:
    """Lista tentativas recentes (somente leitura; a GUI consome --json)."""
    from sqlalchemy import select

    from athenai.questions.models import Attempt, Question

    Sessao = Sessao or _abrir_db()
    with Sessao() as db:
        stmt = select(Attempt).order_by(Attempt.id.desc()).limit(args.limite)
        if args.apenas_erros:
            stmt = stmt.where(Attempt.acerto.is_(False))
        # Filtro por disciplina/assunto DA QUESTÃO (prompt 02, lote 5):
        # mesmo ilike do `questoes listar` — igualdade case-insensitive,
        # via join. Sem filtro, nenhum join (comportamento anterior).
        disciplina_f = getattr(args, "disciplina", None)
        assunto_f = getattr(args, "assunto", None)
        if disciplina_f or assunto_f:
            stmt = stmt.join(Question, Attempt.question_id == Question.id)
            if disciplina_f:
                stmt = stmt.where(Question.disciplina.ilike(disciplina_f))
            if assunto_f:
                stmt = stmt.where(Question.assunto.ilike(assunto_f))
        tentativas = db.execute(stmt).scalars().all()
        linhas = []
        for t in tentativas:
            resultado = "PULEI" if t.acerto is None else ("ACERTO" if t.acerto else "ERRO")
            quando = t.data.strftime("%d/%m/%Y %H:%M") if t.data else ""
            rotulo_q = (
                _rotulo_questao(t.questao)
                if t.questao is not None
                else f"questão #{t.question_id}"
            )
            erro = t.erro
            if t.acerto is not False:
                # acerto e pulo não têm análise de causa (só erros têm)
                causa_txt, causa, origem_causa = "", None, None
            elif erro is None:
                causa_txt, causa, origem_causa = " · causa pendente", None, None
            else:
                causa, origem_causa = erro.causa, erro.origem_causa
                causa_txt = f" · causa: {causa} ({origem_causa})"
            linhas.append(
                {
                    "id": t.id,
                    "questao_id": t.question_id,
                    "questao_label": rotulo_q,
                    "label": (
                        f"#{t.id} · {resultado}"
                        + (f" · {quando}" if quando else "")
                        + causa_txt
                        + f" · {rotulo_q}"
                    ),
                    "resultado": resultado,
                    "causa": causa,
                    "origem_causa": origem_causa,
                    "data": quando,
                    # estruturados (lote 5): a interface filtra/monta
                    # sem parsear o rótulo textual
                    "disciplina": t.questao.disciplina if t.questao is not None else None,
                    "assunto": t.questao.assunto if t.questao is not None else None,
                }
            )

    if args.json:
        escrever(json.dumps(linhas, ensure_ascii=False))
        return 0
    if not linhas:
        escrever("Nenhuma tentativa registrada.")
        return 0
    escrever(f"Tentativas ({len(linhas)}):")
    for linha in linhas:
        escrever(f"  {linha['label']}")
    return 0


def cmd_questoes_importar(
    args, escrever: Callable[[str], None] = print, *, Sessao=None
) -> int:
    """Importa questões de arquivo JSON (ADR-003)."""
    from pathlib import Path

    from sqlalchemy.exc import IntegrityError

    Sessao = Sessao or _abrir_db()
    with Sessao() as db:
        try:
            resultado = importar_questoes_json(
                db,
                Path(args.arquivo),
                origem=args.origem,
                banca_default=args.banca_default,
                ano_default=args.ano_default,
                orgao_default=args.orgao_default,
                cargo_default=args.cargo_default,
                academica=getattr(args, "academica", False),
            )
            db.commit()
        except ErroImportacao as e:
            escrever(f"Erro: {e}")
            return 2
        except UnicodeDecodeError:
            # Arquivo binário/não-UTF-8 não é JSON: erro claro, sem traceback
            # (R2, auditoria C1).
            escrever(
                "Erro: o arquivo não pôde ser lido como texto UTF-8 — "
                "provavelmente não é o JSON esperado. Exporte as questões "
                "em JSON (UTF-8) e tente de novo."
            )
            return 2
        except IntegrityError:
            # Falha de constraint no flush/commit: nada é mantido (rollback) e
            # o usuário vê motivo, não stacktrace (R2, auditoria C1).
            db.rollback()
            escrever(
                "Erro: conflito de integridade no banco ao importar "
                "(registro duplicado ou referência inválida). Nada foi "
                "gravado — corrija o arquivo e importe de novo."
            )
            return 2
        except OSError as e:
            # Arquivo inexistente, sem permissão, etc. (R2).
            escrever(f"Erro: não foi possível ler o arquivo: {e}")
            return 2

        escrever(
            f"Importação concluída: {resultado['importadas']} importada(s), "
            f"{resultado['ignoradas_duplicadas']} ignorada(s) (duplicatas), "
            f"{resultado.get('atualizadas', 0)} atualizada(s) (anulada sincronizada)."
        )
        if resultado["erros"]:
            escrever("Erros:")
            for err in resultado["erros"]:
                escrever(f"  - {err}")
    return 0


def cmd_questoes_importar_pdf(
    args, escrever: Callable[[str], None] = print, *, Sessao=None
) -> int:
    """Importa questões de PDF de enunciados (ADR-013, P0-1).

    Extrai questões numeradas com alternativas A–E do PDF; gabarito é
    sempre None (documento de enunciados não tem resposta).
    """
    from pathlib import Path

    from athenai.questions.importador import (
        importar_questoes_pdf,
        ErroImportacao,
    )

    Sessao = Sessao or _abrir_db()
    with Sessao() as db:
        try:
            resultado = importar_questoes_pdf(
                db,
                Path(args.arquivo),
                disciplina=args.disciplina,
                assunto=args.assunto,
                banca=args.banca_default,
                ano=args.ano_default,
                orgao=args.orgao_default,
                cargo=args.cargo_default,
            )
            db.commit()
        except ErroImportacao as e:
            escrever(f"Erro: {e}")
            return 2
        except OSError as e:
            escrever(f"Erro: não foi possível ler o arquivo: {e}")
            return 2

        escrever(
            f"Importação de PDF concluída: {resultado['importadas']} importada(s), "
            f"{resultado['ignoradas_duplicadas']} ignorada(s) (duplicatas)."
        )
        escrever(
            "Nota: as questões importadas vêm sem gabarito (enunciados apenas) "
            "— fora do 'Responder'; para consulta, veja a seção "
            "'No acervo, sem gabarito (leitura)' na página /questoes."
        )
        # As questões de PDF vêm sem gabarito (enunciados apenas) — não entram
        # no seletor "Responder Questão" nem nas métricas. Para consultá-las,
        # use `questoes listar --todas` (seção "No acervo, sem gabarito (leitura)"
        # na página /questoes). Praticar sem correção será avaliado pós-freeze (ADR-013 §7.2).
        if resultado["erros"]:
            escrever("Erros:")
            for err in resultado["erros"]:
                escrever(f"  - {err}")
    return 0


def cmd_questoes_responder(
    args, escrever: Callable[[str], None] = print, *, Sessao=None
) -> int:
    """Registra uma tentativa em uma questão."""
    Sessao = Sessao or _abrir_db()
    with Sessao() as db:
        try:
            tentativa = registrar_tentativa(
                db,
                args.question_id,
                args.resposta,
                tempo_segundos=args.tempo,
                confianca_declarada=args.confianca,
                nivel_assistencia=args.assistencia,
                tipo_sessao=args.sessao,
                study_session_id=getattr(args, "study_session_id", None),
            )
            db.commit()
        except ErroVinculoSessao as e:
            # Vínculo recusado, resposta não registrada (ADR-010 §7):
            # a modalidade independente continua possível — o motivo é
            # dito com clareza em vez de gravar silenciosamente errado.
            escrever(f"Vínculo de sessão recusado: {e}")
            escrever(
                "Nada foi registrado. Reenvie sem --study-session-id para "
                "responder pela modalidade independente."
            )
            return 2
        except ErroTentativa as e:
            escrever(f"Erro: {e}")
            return 2

        if tentativa.acerto is None:
            escrever("Tentativa registrada: PULEI — não conta como acerto nem erro e não cria fato.")
        elif tentativa.acerto:
            escrever("Tentativa registrada: ACERTO ✓")
        else:
            escrever("Tentativa registrada: ERRO ✗")

        # Correção pós-resposta (GEMINI 5.6): a tentativa já está registrada,
        # então o gabarito pode aparecer — sem este passo o fluxo
        # "tentativa → correção → próximo passo" não existia (validação de
        # uso real 13/12/2026: a saída era só "ACERTO ✓/ERRO ✗").
        if tentativa.acerto is not None:
            from sqlalchemy import select

            from athenai.questions.models import Question, SpacedRepetitionCard

            questao = db.get(Question, tentativa.question_id)
            if questao is not None:
                escrever(
                    f"Gabarito: {questao.gabarito} · você respondeu {tentativa.resposta}"
                )
                if questao.pagina_fonte:
                    origem = questao.fonte_arquivo or ""
                    escrever(f"Fonte: {origem} — pág. {questao.pagina_fonte}")
                if tentativa.acerto is False:
                    # O placeholder JÁ existe (registrar_tentativa o cria como
                    # "desconhecimento"/inferida); a mensagem antiga dizia
                    # "análise de erro pendente", contradizendo o banco.
                    escrever(
                        "Causa provisória: desconhecimento (inferida, ainda não "
                        "confirmada) — confirme ou corrija em 'Registrar Erro' "
                        "(GUI) ou em `athenai questoes erro <tentativa> <causa>`."
                    )
                card = db.execute(
                    select(SpacedRepetitionCard).where(
                        SpacedRepetitionCard.escopo_tipo == "assunto",
                        SpacedRepetitionCard.escopo_chave
                        == f"assunto:{questao.disciplina}:{questao.assunto}",
                    )
                ).scalar_one_or_none()
                if card is not None:
                    escrever(
                        f"Revisão do assunto '{questao.assunto}' agendada para "
                        f"{card.proxima_revisao}."
                    )
                else:
                    escrever(
                        "Sem cartão de revisão para este assunto (só tentativas "
                        "independentes ou de avaliação criam cartão)."
                    )
    return 0


def cmd_questoes_erro(
    args, escrever: Callable[[str], None] = print, *, Sessao=None
) -> int:
    """Registra a causa de erro de uma tentativa."""
    Sessao = Sessao or _abrir_db()
    with Sessao() as db:
        try:
            erro = registrar_causa_erro(
                db,
                args.attempt_id,
                args.causa,
                origem_causa=args.origem,
                observacao=args.obs,
            )
            db.commit()
        except ErroAnalise as e:
            escrever(f"Erro: {e}")
            return 2

        escrever(f"Causa registrada: {erro.causa} ({erro.origem_causa})")
    return 0


def cmd_questoes_revisao(
    args, escrever: Callable[[str], None] = print, *, Sessao=None
) -> int:
    """Lista ou registra revisões espaçadas."""
    Sessao = Sessao or _abrir_db()
    with Sessao() as db:
        if args.listar:
            pendentes = obter_revisoes_pendentes(db)
            if not pendentes:
                escrever("Nenhuma revisão pendente.")
                return 0
            escrever(f"Revisões pendentes ({len(pendentes)}):")
            for card in pendentes:
                # escopo_chave já começa com o tipo ("assunto:Disciplina:Assunto");
                # prefixar de novo virava "assunto:assunto:..." na tela.
                escrever(
                    f"  #{card.id} [{card.escopo_chave}] "
                    f"próxima: {card.proxima_revisao} "
                    f"(intervalo: {card.intervalo_dias}d, EF: {card.facilidade:.1f}, reps: {card.repeticoes})"
                )
            return 0

        if args.registrar is not None:
            if args.qualidade is None:
                escrever("Erro: --qualidade é obrigatório com --registrar")
                return 2
            from sqlalchemy import select
            from athenai.questions.models import SpacedRepetitionCard

            stmt = select(SpacedRepetitionCard).where(SpacedRepetitionCard.id == args.registrar)
            card = db.execute(stmt).scalar_one_or_none()
            if card is None:
                escrever(f"Cartão {args.registrar} não encontrado")
                return 2

            try:
                registrar_revisao(db, card, args.qualidade)
                db.commit()
            except ErroAnalise as e:
                escrever(f"Erro: {e}")
                return 2

            escrever(
                f"Revisão registrada: qualidade {args.qualidade} — "
                f"próxima em {card.proxima_revisao} (intervalo {card.intervalo_dias}d)"
            )
            return 0

        escrever("Use --listar para ver pendentes ou --registrar ID --qualidade 0-5")
        return 2


def cmd_questoes_desempenho(
    args, escrever: Callable[[str], None] = print, *, Sessao=None
) -> int:
    """Relatórios de desempenho por assunto/disciplina/banca."""
    Sessao = Sessao or _abrir_db()
    with Sessao() as db:
        apenas_ind = not args.todas_assistencias

        if args.disciplina:
            res = calcular_desempenho_por_disciplina(
                db, banca=args.filtrar_banca, apenas_independentes=apenas_ind
            )
            if args.filtrar_disciplina:
                res = [r for r in res if r["disciplina"] == args.filtrar_disciplina]
            escrever("Desempenho por disciplina:")
            for r in res:
                escrever(
                    f"  {r['disciplina']}: {r['acertos']}/{r['total']} = {r['taxa']}% "
                    f"(amostra: {r['amostra']})"
                )
        elif args.banca:
            res = calcular_desempenho_por_banca(
                db, disciplina=args.filtrar_disciplina, apenas_independentes=apenas_ind
            )
            escrever("Desempenho por banca:")
            for r in res:
                escrever(
                    f"  {r['banca']}: {r['acertos']}/{r['total']} = {r['taxa']}% "
                    f"(amostra: {r['amostra']})"
                )
        else:  # assunto (padrão)
            res = calcular_desempenho_por_assunto(
                db, disciplina=args.filtrar_disciplina, banca=args.filtrar_banca, apenas_independentes=apenas_ind
            )
            escrever("Desempenho por assunto:")
            for r in res:
                escrever(
                    f"  {r['disciplina']} / {r['assunto']}: {r['acertos']}/{r['total']} = {r['taxa']}% "
                    f"(amostra: {r['amostra']})"
                )
    return 0


def cmd_questoes_grafo(
    args, escrever: Callable[[str], None] = print, *, Sessao=None
) -> int:
    """Grafo de conhecimento: resumo, conceitos fracos ou exportação Markdown (GEMINI 5.8, 11)."""
    from athenai.questions.grafo import (
        construir_grafo,
        exportar_grafo_para_obsidian,
    )

    Sessao = Sessao or _abrir_db()
    with Sessao() as db:
        grafo = construir_grafo(
            db, disciplina=args.filtrar_disciplina, banca=args.filtrar_banca
        )

        if args.exportar:
            escrever(exportar_grafo_para_obsidian(grafo))
            return 0

        stats = grafo.estatisticas()
        escrever(
            f"Grafo de conhecimento: {stats['total_nos']} nós, "
            f"{stats['total_arestas']} arestas."
        )
        for tipo, n in sorted(stats["nos_por_tipo"].items()):
            escrever(f"  nós {tipo}: {n}")
        for tipo, n in sorted(stats["arestas_por_tipo"].items()):
            escrever(f"  arestas {tipo}: {n}")

        if args.fracos:
            escrever("")
            escrever("Conceitos fracos (desempenho abaixo do limiar):")
            fracos = grafo.conceitos_fracos()
            if not fracos:
                escrever("  Nenhum conceito fraco identificado.")
            for f in fracos:
                escrever(
                    f"  {f['disciplina']} / {f['assunto']}: "
                    f"{f['taxa_acerto']}% de acerto "
                    f"(amostra {f['amostra']}, confiança {f['confianca']})"
                )
    return 0


def cmd_questoes_deletar(
    args, escrever: Callable[[str], None] = print, *, Sessao=None
) -> int:
    """Remove uma questão do banco (com confirmação, a menos que --forcar)."""
    from sqlalchemy import select

    from athenai.questions.models import Question, Attempt

    Sessao = Sessao or _abrir_db()
    with Sessao() as db:
        questao = db.get(Question, args.questao_id)
        if not questao:
            escrever(f"Erro: questão {args.questao_id} não encontrada.")
            return 2

        # Verificar se há tentativas associadas
        tentativas = db.execute(
            select(Attempt).where(Attempt.question_id == args.questao_id)
        ).scalars().all()

        # Preservação histórica: apagar a questão cascateia Attempt e
        # ErrorAnalysis (e, no modelo-alvo, classificações/snapshots). Uma
        # questão que já gerou evidência não pode ser removida nem com
        # --forcar: a decisão correta é arquivar/manter, não apagar o passado.
        if tentativas:
            escrever(
                f"Erro: questão {args.questao_id} tem {len(tentativas)} "
                "tentativa(s) registrada(s) e não pode ser removida — "
                "isso apagaria o histórico de aprendizagem."
            )
            return 2

        db.delete(questao)
        db.commit()
        escrever(f"Questão {args.questao_id} removida com sucesso.")
    return 0


# --- Professor: fontes reais do Knowledge Engine (GEMINI 10.4, 4.7) ---
#
# Correção de bug: o modo `aula` chamava `gerar_aula_estruturada` SEM
# `buscar_fn`, e `_encontrar_fontes_para_assunto` devolvia `[]` — a aula
# saía sempre sem fontes, silenciosamente. Aqui o CLI monta a busca real
# (FTS5 do Knowledge Engine, escopada ao edital) e a passa para as funções
# de ensino que aceitam busca.


class _FonteProfessor:
    """Fonte adaptada do `SearchResult` do Knowledge Engine.

    `questions.teaching.professor` lê `.documento`, `.pagina` e `.trecho`;
    `knowledge.search.search_chunks` devolve `document_filename`,
    `page_start`/`page_end` e `text_clean`. Este adaptador é o contrato
    entre os dois mundos (GEMINI 4.3: acoplamento explícito e testável).
    """

    __slots__ = ("documento", "pagina", "trecho")

    def __init__(self, documento: str, pagina: str, trecho: str) -> None:
        self.documento = documento
        self.pagina = pagina
        self.trecho = trecho


def _ids_documentos_do_edital(db, edital_chave: str | None) -> list[int] | None:
    """Escopo de documentos por edital para a busca do Professor.

    - edital encontrado: documentos daquele edital (qualquer versão — edital
      retificado cria nova versão) MAIS o material sem edital vinculado
      (`notice_version_id` nulo, ex.: apostila/lei genérica). Documentos de
      OUTROS editais nunca entram;
    - edital não encontrado no banco: `None` = busca global, o mesmo
      comportamento do chat do Professor (não se finge um escopo que não
      existe no banco).
    """
    from sqlalchemy import or_, select

    from athenai.knowledge.models import Document

    if not edital_chave:
        return None

    versoes = list(
        db.execute(
            select(NoticeVersion.id).where(NoticeVersion.chave == edital_chave)
        ).scalars()
    )
    if not versoes:
        return None

    return list(
        db.execute(
            select(Document.id).where(
                or_(
                    Document.notice_version_id.in_(versoes),
                    Document.notice_version_id.is_(None),
                )
            )
        ).scalars()
    )


def _buscar_fontes_professor(
    db, edital_chave: str | None, disciplina: str, assunto: str, limite: int = 3
) -> list:
    """Busca REAL no Knowledge Engine (FTS5) para o Professor.

    Usa a mesma função canônica do chat do Professor
    (`athenai.knowledge.search.search_chunks`), com a mesma cascata de
    recall (consulta natural → consulta relaxada em OR), mantendo o escopo
    do edital. Devolve objetos com `.documento`, `.pagina` e `.trecho`,
    que é o que `questions.teaching.professor` consome.
    """
    from athenai.knowledge import search as busca_knowledge

    consulta = " ".join(
        t for t in (disciplina or "", assunto or "") if t and t.strip()
    ).strip()
    if not consulta:
        return []

    document_ids = _ids_documentos_do_edital(db, edital_chave)

    try:
        resultados = busca_knowledge.search_chunks(
            db, consulta, document_ids=document_ids, limit=max(1, limite)
        )
        if not resultados:
            # Mesma cascata do chat: consulta relaxada (OR) melhora o recall de
            # pergunta natural; o escopo (document_ids) continua o mesmo.
            alternativa = busca_knowledge.consulta_relaxada(consulta)
            if alternativa:
                resultados = busca_knowledge.search_chunks(
                    db, alternativa, document_ids=document_ids, limit=max(1, limite)
                )
    except Exception as erro:  # ex.: banco sem tabela FTS5 (falha de infra)
        # Motivo nos logs (GEMINI 6.4); o Professor avisa o usuário de que NÃO
        # conseguiu consultar o acervo (GEMINI 4.7) — nunca finge "sem fonte".
        import logging

        logging.getLogger(__name__).warning(
            "busca do Professor falhou (etapa: busca FTS5): %s", erro
        )
        return []

    fontes: list[_FonteProfessor] = []
    for r in resultados:
        pagina = (
            str(r.page_start)
            if r.page_start == r.page_end
            else f"{r.page_start}-{r.page_end}"
        )
        fontes.append(
            _FonteProfessor(
                documento=r.document_filename,
                pagina=pagina,
                # `text_clean` sem as marcações <mark> do snippet.
                trecho=r.text_clean or r.snippet or "",
            )
        )
    return fontes


def _buscar_fn_professor(db):
    """Devolve `buscar_fn(edital_chave, disciplina, assunto, limite)`.

    Assinatura exigida por `questions.teaching.professor` (injeção de
    dependência): o primeiro argumento é a chave do edital vinda do
    `ProfessorContext` (no CLI, `args.edital`).
    """

    def buscar_fn(edital_chave, disciplina, assunto, limite):
        return _buscar_fontes_professor(db, edital_chave, disciplina, assunto, limite)

    return buscar_fn


def cmd_questoes_professor(
    args, escrever: Callable[[str], None] = print, *, Sessao=None
) -> int:
    """Professor adaptativo: aula estruturada, resolução guiada, desafio, dependência (GEMINI 10.4, 12)."""
    from athenai.questions.teaching.professor import (
        ProfessorContext,
        gerar_aula_estruturada,
        gerar_resolucao_guiada,
        propor_desafio_deliberado,
        calcular_dependencia_ajuda,
        gerar_questao_isomorfica,
        salvar_questao_isomorfica,
    )
    from athenai.questions.models import Question

    Sessao = Sessao or _abrir_db()
    with Sessao() as db:
        contexto = ProfessorContext(
            edital_chave=args.edital,
            disciplinas=[args.disciplina],
            prioridades={},
            data_atual=None,
        )

        # Busca real do Knowledge Engine (GEMINI 10.4): sem `buscar_fn` a
        # aula saía SEM fontes — bug corrigido. `propor_desafio_deliberado`
        # e `calcular_dependencia_ajuda` NÃO recebem `buscar_fn` (texto e
        # métrica pura, sem consulta ao acervo — assinatura verificada);
        # `gerar_resolucao_guiada` recebe.
        buscar_fn = _buscar_fn_professor(db)

        def _imprimir_fontes(fontes) -> None:
            # Proveniência visível no CLI/GUI (prompt 01, lote 5): documento,
            # página e trecho recuperados — sem isto a guiada mostrava só a
            # mensagem (que cita doc/pág. da 1ª fonte) e perdia os trechos.
            if fontes:
                escrever("")
                escrever("Fontes consultadas:")
                for f in fontes:
                    escrever(
                        f"  - {f.get('documento')}, pág. {f.get('pagina')}: "
                        f"{f.get('trecho', '')}"
                    )

        if args.modo == "aula":
            aula = gerar_aula_estruturada(
                contexto, args.disciplina, args.assunto or "",
                buscar_fn=buscar_fn, db=db,
            )
            escrever(aula.teoria)
            if aula.exemplos:
                escrever("")
                escrever("Exemplos resolvidos:")
                for ex in aula.exemplos:
                    escrever(f"  - {ex['enunciado']} (gabarito: {ex['gabarito']})")
            if aula.exercicios:
                escrever("")
                escrever(f"Exercícios sugeridos: {', '.join(map(str, aula.exercicios))}")
            _imprimir_fontes(aula.fontes)
            return 0

        if args.modo == "guiada":
            if args.questao is None:
                escrever("Erro: --questao é obrigatório para resolução guiada.")
                return 2
            questao = db.get(Question, args.questao)
            if questao is None:
                escrever(f"Erro: questão {args.questao} não encontrada.")
                return 2
            resposta = gerar_resolucao_guiada(contexto, questao, buscar_fn=buscar_fn)
            escrever(resposta.mensagem)
            _imprimir_fontes(resposta.fontes)
            return 0

        if args.modo == "isomorfica":
            if args.questao is None:
                escrever("Erro: --questao é obrigatório para questão isomórfica.")
                return 2
            questao = db.get(Question, args.questao)
            if questao is None:
                escrever(f"Erro: questão {args.questao} não encontrada.")
                return 2
            from athenai.llm.gateway import ModelGateway
            from athenai.llm.provedores import criar_provedores_padrao
            from athenai.llm.registro import gravar_llm_usage

            gateway = ModelGateway(
                provedores=criar_provedores_padrao(),
                registrar_uso=lambda uso: gravar_llm_usage(db, uso),
            )
            try:
                gerada = gerar_questao_isomorfica(questao, gateway)
            except Exception as e:
                escrever(f"Erro ao gerar questão isomórfica: {e}")
                return 2
            escrever("Questão isomórfica gerada (revisão humana necessária):")
            escrever(gerada.enunciado)
            for letra in sorted(gerada.alternativas):
                escrever(f"  {letra}) {gerada.alternativas[letra]}")
            escrever(f"Gabarito gerado: {gerada.gabarito}")
            escrever(f"Justificativa: {gerada.justificativa}")
            if getattr(args, "salvar", False):
                nova = salvar_questao_isomorfica(db, questao, gerada)
                db.commit()
                escrever(
                    f"✓ Salva como questão {nova.id} (origem gerado_ia; "
                    "revise o gabarito antes de usar como medição)."
                )
            else:
                escrever(
                    "Candidata NÃO salva — revise o gabarito e rode de novo "
                    "com --salvar para gravar."
                )
            return 0

        if args.modo == "desafio":
            if args.questao is None:
                escrever("Erro: --questao é obrigatório para desafio deliberado.")
                return 2
            questao = db.get(Question, args.questao)
            if questao is None:
                escrever(f"Erro: questão {args.questao} não encontrada.")
                return 2
            desafio = propor_desafio_deliberado(
                contexto, questao, tipo=args.tipo_desafio
            )
            escrever(f"Desafio deliberado ({desafio.tipo}):")
            escrever(f"  {desafio.descricao}")
            escrever(f"  Objetivo: {desafio.objetivo}")
            return 0

        if args.modo == "dependencia":
            dep = calcular_dependencia_ajuda(
                contexto, args.disciplina, args.assunto or "", db=db
            )
            escrever(
                f"Dependência de ajuda — {dep.disciplina} / {dep.assunto}: "
                f"{dep.taxa_sem_ajuda * 100:.0f}% sem ajuda "
                f"({dep.sem_ajuda}/{dep.total_tentativas} tentativas)."
            )
            escrever(f"  Tendência: {dep.tendencia}")
            escrever(f"  Recomendação: {dep.recomendacao}")
            return 0

    return 0


# --- Professor: conversa tutorada (GEMINI 10.4, 12) ---


def cmd_professor_conversar(
    args, escrever: Callable[[str], None] = print, *, Sessao=None
) -> int:
    """Conversa com o Professor: busca no acervo e responde via Model Gateway.

    Sai com código 0 em qualquer resposta gerada; 3 quando não foi possível
    gerar (provedor ausente ou falha), para a interface distinguir estados.
    """
    from athenai.questions.teaching.chat import conversar, resposta_para_json

    historico = None
    if getattr(args, "historico", None):
        try:
            bruto = json.loads(args.historico)
            if isinstance(bruto, list):
                historico = [
                    {"papel": i.get("papel"), "texto": str(i.get("texto", ""))}
                    for i in bruto[-12:]
                    if isinstance(i, dict)
                ]
        except (json.JSONDecodeError, TypeError, AttributeError):
            historico = None  # histórico ilegível não pode derrubar a pergunta

    Sessao = Sessao or _abrir_db()
    with Sessao() as db:
        resposta = conversar(
            db,
            args.pergunta,
            disciplina=args.disciplina,
            assunto=args.assunto,
            edital_chave=args.edital,
            questao_id=args.questao,
            top_k=args.top_k,
            historico=historico,
            document_ids=args.document_ids,
            professor_id=args.professor,
        )
        db.commit()

    if args.json:
        escrever(json.dumps(resposta_para_json(resposta), ensure_ascii=False))
    else:
        escrever(resposta.resposta)
        if resposta.fontes:
            escrever("")
            escrever(f"Fontes consultadas ({len(resposta.fontes)}):")
            for i, fonte in enumerate(resposta.fontes, 1):
                escrever(
                    f"  [{i}] {fonte.documento} — Pág. {fonte.pagina_inicio}-{fonte.pagina_fim}"
                )
        if resposta.status == "sem_provedor":
            escrever("")
            escrever(resposta.detalhe or "")

    return 0 if resposta.status in ("ok", "sem_documentos") else 3


# --- Resumo para a interface (somente leitura) ---


def _leitura(fn, padrao, erros: list[str], rotulo: str):
    """Executa uma leitura isolada: falha vira aviso, não derruba o resumo."""
    try:
        return fn()
    except Exception as erro:  # tabela ausente, consulta inválida
        # Extrair mensagem amigável sem SQL/parâmetros internos
        msg = str(erro)
        # SQLAlchemy OperationalError costuma vir com formato: "(sqlite3.OperationalError) mensagem\n[SQL: ...]\n[parameters: ...]"
        if "\n[SQL:" in msg:
            msg = msg.split("\n[SQL:")[0]
        # Remover prefixo do driver se houver
        if ") " in msg and msg.startswith("("):
            msg = msg.split(") ", 1)[1]
        erros.append(f"{rotulo}: {msg}")
        return padrao


def cmd_resumo(args, escrever: Callable[[str], None] = print, *, Sessao=None) -> int:
    """Consolida o estado real em JSON para o Dashboard (GEMINI 4.7, 3.6).

    Somente leitura. Cada valor vem de uma contagem ou de uma função de
    desempenho já existente — nada é estimado, simulado ou inventado.
    Ausência de dado vira `null`/lista vazia para a interface exibir estado vazio.
    """
    from datetime import date

    from sqlalchemy import func

    from athenai.contests.models import CargoTrack, NoticeVersion, Position
    from athenai.knowledge.models import Document, DocumentChunk
    from athenai.profile.models import Goal
    from athenai.questions.models import (
        Attempt,
        PlanBlock,
        PreparationPlan,
        Question,
        SpacedRepetitionCard,
    )
    from athenai.questions.simulados import Simulado
    from athenai.questions.tentativas import (
        calcular_desempenho_por_disciplina,
        obter_revisoes_pendentes,
    )

    Sessao = Sessao or _abrir_db()
    erros: list[str] = []
    hoje = date.today()

    with Sessao() as db:

        def _concurso():
            plano = (
                db.query(PreparationPlan)
                .filter(PreparationPlan.estado == "ativo")
                .order_by(PreparationPlan.atualizado_em.desc())
                .first()
            )
            if plano is not None:
                pos = db.get(Position, plano.position_id)
                edital = (
                    db.get(NoticeVersion, pos.notice_version_id) if pos is not None else None
                )
                return {
                    "chave": edital.chave if edital is not None else None,
                    "versao": edital.versao if edital is not None else None,
                    "estado": edital.extracao_estado if edital is not None else None,
                    "cargo": pos.nome if pos is not None else None,
                    "data_prova": plano.data_prova.isoformat(),
                    "dias_restantes": plano.dias_restantes,
                    "origem": "plano",
                }
            # Edital conhecido = versão UTILIZÁVEL (conferida e com cargos),
            # nunca a última importada — que pode ser um duplicado pendente.
            from athenai.contests import edital as mod_edital

            nv = mod_edital.melhor_versao_util(db, exigir_posicoes=True)
            if nv is None:
                return None
            return {
                "chave": nv.chave,
                "versao": nv.versao,
                "estado": nv.extracao_estado,
                "cargo": None,
                "data_prova": None,
                "dias_restantes": None,
                "origem": "edital",
            }

        def _desempenho():
            total_questoes = db.query(func.count(Question.id)).scalar() or 0
            avaliadas = (
                db.query(func.count(Attempt.id))
                .filter(Attempt.acerto.is_not(None))
                .scalar()
                or 0
            )
            acertos = (
                db.query(func.count(Attempt.id))
                .filter(Attempt.acerto.is_(True))
                .scalar()
                or 0
            )
            tentativas = db.query(func.count(Attempt.id)).scalar() or 0
            tempo = (
                db.query(func.coalesce(func.sum(Attempt.tempo_segundos), 0)).scalar() or 0
            )
            por_disciplina = calcular_desempenho_por_disciplina(db)
            return {
                "questoes_no_banco": total_questoes,
                "tentativas": tentativas,
                "avaliadas": avaliadas,
                "acertos": acertos,
                "taxa_acerto": round(acertos / avaliadas * 100, 1) if avaliadas else None,
                "tempo_registrado_segundos": int(tempo),
                "por_disciplina": por_disciplina,
            }

        def _revisoes():
            pendentes = obter_revisoes_pendentes(db)
            proxima = pendentes[0].proxima_revisao if pendentes else None
            return {
                "pendentes": len(pendentes),
                "proxima": proxima.isoformat() if proxima else None,
            }

        def _simulados():
            total = db.query(func.count(Simulado.id)).scalar() or 0
            concluidos = (
                db.query(func.count(Simulado.id))
                .filter(Simulado.estado == "concluido")
                .scalar()
                or 0
            )
            em_andamento = (
                db.query(func.count(Simulado.id))
                .filter(Simulado.estado.in_(["iniciado", "em_andamento"]))
                .scalar()
                or 0
            )
            ultimo = db.query(Simulado).order_by(Simulado.criado_em.desc()).first()
            return {
                "total": total,
                "concluidos": concluidos,
                "em_andamento": em_andamento,
                "ultimo": (
                    {
                        "id": ultimo.id,
                        "nome": ultimo.nome,
                        "estado": ultimo.estado,
                        "taxa_acerto": ultimo.taxa_acerto,
                        "total_questoes": ultimo.total_questoes,
                    }
                    if ultimo is not None
                    else None
                ),
            }

        def _conhecimento():
            documentos = db.query(func.count(Document.id)).scalar() or 0
            trechos = db.query(func.count(DocumentChunk.id)).scalar() or 0
            return {"documentos": documentos, "trechos": trechos}

        def _plano():
            plano = (
                db.query(PreparationPlan)
                .filter(PreparationPlan.estado.in_(["ativo", "rascunho"]))
                .order_by(PreparationPlan.atualizado_em.desc())
                .first()
            )
            if plano is None:
                return None
            blocos_hoje = (
                db.query(PlanBlock)
                .filter(PlanBlock.data_inicio <= hoje, PlanBlock.data_fim >= hoje)
                .all()
            )
            return {
                "estado": plano.estado,
                "data_inicio": plano.data_inicio.isoformat(),
                "data_prova": plano.data_prova.isoformat(),
                "dias_restantes": plano.dias_restantes,
                "horas_liquidas_total": plano.horas_liquidas_total,
                "deficit_horas": plano.deficit_horas,
                "aviso_deficit": plano.aviso_deficit,
                "blocos_hoje": [
                    {
                        "semana": b.semana,
                        "horas_por_disciplina": b.horas_por_disciplina,
                        "horas_revisao": b.horas_revisao,
                        "horas_simulados": b.horas_simulados,
                    }
                    for b in blocos_hoje
                ],
            }

        def _metas():
            ativas = (
                db.query(Goal)
                .filter(Goal.estado == "ativa")
                .order_by(Goal.prioridade.asc())
                .all()
            )
            return {
                "ativas": len(ativas),
                "lista": [
                    {
                        "descricao": g.descricao,
                        "prazo": g.prazo.isoformat() if g.prazo else None,
                        "prioridade": g.prioridade,
                    }
                    for g in ativas[:5]
                ],
            }

        def _trilhas():
            total = db.query(func.count(CargoTrack.id)).filter(CargoTrack.arquivada.is_(False)).scalar() or 0
            return {"total": total}

        def _evolucao():
            """Acerto por dia — só dias com tentativa avaliada registrada."""
            from sqlalchemy import Integer

            linhas = (
                db.query(
                    func.date(Attempt.data),
                    func.count(Attempt.id),
                    func.coalesce(func.sum(func.cast(Attempt.acerto, Integer)), 0),
                )
                .filter(Attempt.acerto.is_not(None))
                .group_by(func.date(Attempt.data))
                .order_by(func.date(Attempt.data))
                .all()
            )
            return [
                {
                    "data": str(dia),
                    "avaliadas": int(total),
                    "acertos": int(acertos),
                    "taxa": round(acertos / total * 100, 1) if total else 0.0,
                }
                for dia, total, acertos in linhas
            ]

        def _sistema():
            import os as _os

            # Settings.from_env() carrega o `.env`; precisa rodar antes da leitura.
            settings = Settings.from_env()
            return {
                "gemini_configurado": bool(_os.environ.get("GEMINI_API_KEY", "").strip()),
                "freellm_configurado": bool(_os.environ.get("FREELLM_API_KEY", "").strip()),
                "modelos": {
                    "gemini": _os.environ.get("ATHENAI_GEMINI_MODELO", "gemini-2.5-flash"),
                    "freellmapi": _os.environ.get("FREELLM_MODELO", ""),
                },
                "banco": str(settings.db_path),
            }

        payload = {
            "data": hoje.isoformat(),
            "concurso": _leitura(_concurso, None, erros, "concurso"),
            "desempenho": _leitura(_desempenho, None, erros, "desempenho"),
            "revisoes": _leitura(_revisoes, None, erros, "revisões"),
            "simulados": _leitura(_simulados, None, erros, "simulados"),
            "conhecimento": _leitura(_conhecimento, None, erros, "conhecimento"),
            "plano": _leitura(_plano, None, erros, "plano"),
            "metas": _leitura(_metas, None, erros, "metas"),
            "trilhas": _leitura(_trilhas, None, erros, "trilhas"),
            "evolucao": _leitura(_evolucao, [], erros, "evolução"),
            "sistema": _leitura(_sistema, None, erros, "sistema"),
            "erros": erros,
        }

    escrever(json.dumps(payload, ensure_ascii=False, default=str))
    return 0


# --- Simulados (GEMINI 10.4) ---


def _obter_composicao_edital(db, edital_chave: str, versao: int | None, cargo: str) -> list[DisciplinaComposicao]:
    """Obtém a composição da prova a partir do edital materializado."""
    from athenai.contests import edital as mod_edital
    from athenai.contests.models import Discipline, Position

    # Versão utilizável: conferida e com os cargos materializados — a simples
    # "mais recente" (v25, pendente) não tem `Position` e o cargo não aparecia.
    edital = mod_edital.buscar_versao_util(
        db, edital_chave, versao=versao or None, exigir_posicoes=True
    )
    if not edital:
        raise ErroSimulado(f"Edital '{edital_chave}' não encontrado")

    # Buscar disciplinas do cargo
    posicao = db.query(Position).filter_by(notice_version_id=edital.id, nome=cargo).first()
    if not posicao:
        disponiveis = [
            p.nome
            for p in db.query(Position).filter_by(notice_version_id=edital.id).all()
        ]
        if not disponiveis:
            raise ErroSimulado(
                f"Cargo '{cargo}' não encontrado: {edital_chave} v{edital.versao} "
                f"({edital.extracao_estado}) não tem cargos materializados"
            )
        raise ErroSimulado(
            f"Cargo '{cargo}' não encontrado no edital '{edital_chave}' "
            f"(disponíveis: {', '.join(disponiveis)})"
        )

    disciplinas = db.query(Discipline).filter_by(position_id=posicao.id).all()
    if not disciplinas:
        raise ErroSimulado(f"Nenhuma disciplina materializada para o cargo '{cargo}'")

    composicao = []
    for d in disciplinas:
        # Usar quantidade_questoes e peso do edital, se disponível
        qtd = d.quantidade_questoes or 0
        peso = d.peso or 1.0
        if qtd > 0:
            composicao.append(DisciplinaComposicao(
                disciplina=d.nome,
                qtd=qtd,
                peso=peso,
                assuntos=None  # todos os assuntos
            ))

    if not composicao:
        raise ErroSimulado(f"Nenhuma disciplina com quantidade de questões definida para o cargo '{cargo}'")

    return composicao


def cmd_simulado_gerar(
    args, escrever: Callable[[str], None] = print, *, Sessao=None
) -> int:
    """Gera um novo simulado baseado na composição do edital."""
    Sessao = Sessao or _abrir_db()
    with Sessao() as db:
        try:
            composicao = _obter_composicao_edital(db, args.edital_chave, args.versao, args.cargo)
        except ErroSimulado as e:
            escrever(f"Erro: {e}")
            return 2

        # Mostrar composição
        escrever(f"Composição do simulado '{args.nome}' para {args.cargo} ({args.edital_chave}):")
        total = 0
        for d in composicao:
            escrever(f"  {d.disciplina}: {d.qtd} questões (peso {d.peso})")
            total += d.qtd
        escrever(f"  Total: {total} questões")

        if args.tempo:
            escrever(f"  Tempo limite: {args.tempo} minutos")

        try:
            simulado = gerar_simulado(
                db,
                edital_chave=args.edital_chave,
                cargo=args.cargo,
                nome=args.nome,
                composicao=composicao,
                tempo_limite_minutos=args.tempo,
                seed=args.seed,
            )
        except ErroComposicaoInvalida as e:
            escrever(f"Erro ao gerar simulado: {e}")
            return 2

        for aviso in getattr(simulado, "avisos", []):
            escrever(f"  ⚠ {aviso}")

        escrever(f"\n✅ Simulado #{simulado.id} gerado com {simulado.total_questoes} questões (estado: rascunho)")
        escrever("Use 'athenai simulado iniciar <ID>' para começar.")
    return 0


def cmd_simulado_iniciar(
    args, escrever: Callable[[str], None] = print, *, Sessao=None
) -> int:
    """Inicia um simulado gerado."""
    Sessao = Sessao or _abrir_db()
    with Sessao() as db:
        try:
            simulado = iniciar_simulado(db, args.simulado_id)
        except ErroSimulado as e:
            escrever(f"Erro: {e}")
            return 2
        except ErroEstadoInvalido as e:
            escrever(f"Erro: {e}")
            return 2

        escrever(f"🚀 Simulado #{simulado.id} '{simulado.nome}' iniciado!")
        escrever(f"   {simulado.total_questoes} questões | {simulado.tempo_limite_minutos or 'sem'} min de limite")
        escrever("\nUse 'athenai simulado responder <ID> <ordem> <resposta> [--tempo SEG] [--confianca 0-100]'")
        escrever("Respostas: A, B, C, D, E ou PULEI")
    return 0


def cmd_simulado_responder(
    args, escrever: Callable[[str], None] = print, *, Sessao=None
) -> int:
    """Responde uma questão do simulado."""
    Sessao = Sessao or _abrir_db()
    with Sessao() as db:
        try:
            item = responder_item_simulado(
                db,
                args.simulado_id,
                args.ordem,
                args.resposta.upper(),
                tempo_segundos=args.tempo,
                confianca_declarada=args.confianca,
            )
        except ErroSimulado as e:
            escrever(f"Erro: {e}")
            return 2
        except ErroEstadoInvalido as e:
            escrever(f"Erro: {e}")
            return 2

        # O banco guarda "pulei" minúsculo (contrato do serviço); a comparação
        # anterior com "PULEI" nunca batia e o pulo saía como erro (❌).
        status = "✅" if item.acerto else ("⏭️" if item.resposta == "pulei" else "❌")
        gab = f" (gabarito: {item.gabarito})" if item.resposta != "pulei" else ""
        escrever(f"{status} Questão {item.ordem}/{item.simulado.total_questoes}: {item.resposta}{gab}")
        if item.tempo_segundos:
            escrever(f"   ⏱️  {item.tempo_segundos}s")
        if item.confianca_declarada is not None:
            escrever(f"   🎯 Confiança: {item.confianca_declarada}%")
    return 0


def cmd_simulado_concluir(
    args, escrever: Callable[[str], None] = print, *, Sessao=None
) -> int:
    """Finaliza o simulado e mostra resultado resumido."""
    Sessao = Sessao or _abrir_db()
    with Sessao() as db:
        try:
            simulado = concluir_simulado(db, args.simulado_id)
        except ErroSimulado as e:
            escrever(f"Erro: {e}")
            return 2
        except ErroEstadoInvalido as e:
            escrever(f"Erro: {e}")
            return 2

        escrever(f"🏁 Simulado #{simulado.id} '{simulado.nome}' concluído!")
        escrever(f"   Acertos: {simulado.acertos}/{simulado.total_questoes} = {simulado.taxa_acerto}%")
        if simulado.nota_ponderada is not None:
            escrever(f"   Nota ponderada: {simulado.nota_ponderada}%")
        escrever("\nUse 'athenai simulado relatorio <ID>' para ver o detalhado.")
    return 0


def cmd_simulado_relatorio(
    args, escrever: Callable[[str], None] = print, *, Sessao=None
) -> int:
    """Mostra relatório detalhado do simulado."""
    Sessao = Sessao or _abrir_db()
    with Sessao() as db:
        try:
            rel = gerar_relatorio_simulado(db, args.simulado_id)
        except ErroSimulado as e:
            escrever(f"Erro: {e}")
            return 2
        except ErroEstadoInvalido as e:
            escrever(f"Erro: {e}")
            return 2

        escrever(f"📊 Relatório — {rel.nome} (#{rel.simulado_id})")
        escrever(f"   Concluído em: {rel.concluido_em.strftime('%d/%m/%Y %H:%M') if rel.concluido_em else 'N/A'}")
        escrever(f"   Total: {rel.total_questoes} questões | Acertos: {rel.acertos} | Taxa: {rel.taxa_acerto}%")
        if rel.nota_ponderada is not None:
            escrever(f"   Nota ponderada: {rel.nota_ponderada}%")
        if rel.tempo_total_segundos:
            min_total = rel.tempo_total_segundos // 60
            seg_total = rel.tempo_total_segundos % 60
            escrever(f"   Tempo total: {min_total}m {seg_total}s")

        escrever("\n--- Por disciplina ---")
        for d in rel.por_disciplina:
            escrever(f"\n  {d['disciplina']} (peso {d['peso']}): {d['acertos']}/{d['qtd']} = {d['taxa_acerto']}%")
            for a in d.get("assuntos", []):
                if a["qtd"] > 0:
                    escrever(f"    • {a['assunto']}: {a['acertos']}/{a['qtd']} = {a['taxa_acerto']}%")

    return 0


def cmd_simulado_listar(
    args, escrever: Callable[[str], None] = print, *, Sessao=None
) -> int:
    """Lista simulados (o texto é para leitura; `--json` alimenta os seletors da GUI)."""
    Sessao = Sessao or _abrir_db()
    with Sessao() as db:
        simulados = listar_simulados(db, args.edital)
        if not simulados:
            escrever("[]" if args.json else "Nenhum simulado encontrado.")
            return 0

        if args.json:
            dados = [
                {
                    "id": s.id,
                    "nome": s.nome,
                    "estado": s.estado,
                    "total_questoes": s.total_questoes,
                    # taxa_acerto só é significativa depois de concluído
                    "taxa_acerto": s.taxa_acerto if s.estado == "concluido" else None,
                }
                for s in simulados
            ]
            escrever(json.dumps(dados, ensure_ascii=False))
            return 0

        for s in simulados:
            status_icon = {"rascunho": "📝", "em_andamento": "🚀", "concluido": "🏁", "arquivado": "📦"}.get(s.estado, "❓")
            escrito = f"  #{s.id} {status_icon} {s.nome} ({s.cargo}) — {s.total_questoes} q — {s.estado}"
            if s.estado == "concluido":
                escrito += f" | {s.acertos}/{s.total_questoes} = {s.taxa_acerto}%"
            escrever(escrito)
    return 0


def cmd_simulado_arquivar(
    args, escrever: Callable[[str], None] = print, *, Sessao=None
) -> int:
    """Arquiva ou desarquiva um simulado."""
    Sessao = Sessao or _abrir_db()
    with Sessao() as db:
        from athenai.questions.simulados import Simulado, ErroSimulado, ErroEstadoInvalido

        simulado = db.get(Simulado, args.simulado_id)
        if not simulado:
            escrever(f"Simulado {args.simulado_id} não encontrado")
            return 2

        if args.desarquivar:
            if simulado.estado != "arquivado":
                escrever(f"Simulado está em '{simulado.estado}', não está arquivado")
                return 2
            simulado.estado = "rascunho"
            db.commit()
            escrever(f"Simulado #{args.simulado_id} restaurado (rascunho)")
        else:
            if simulado.estado not in ("rascunho", "concluido"):
                escrever(f"Simulado está em '{simulado.estado}', só pode arquivar rascunho ou concluído")
                return 2
            simulado.estado = "arquivado"
            db.commit()
            escrever(f"Simulado #{args.simulado_id} arquivado")
    return 0


def cmd_simulado_item(
    args, escrever: Callable[[str], None] = print, *, Sessao=None
) -> int:
    """Mostra questão específica do simulado (navegação questão-a-questão)."""
    Sessao = Sessao or _abrir_db()
    with Sessao() as db:
        from athenai.questions.simulados import obter_item_simulado, Simulado, ErroSimulado

        simulado = db.get(Simulado, args.simulado_id)
        if not simulado:
            escrever(f"Simulado {args.simulado_id} não encontrado")
            return 2

        item = obter_item_simulado(db, args.simulado_id, args.ordem)
        if not item:
            escrever(f"Questão {args.ordem} não encontrada no simulado {args.simulado_id} (total: {simulado.total_questoes})")
            return 2

        if args.json:
            import json
            resposta_usuario = item.resposta if item.resposta else ""
            acerto = item.acerto
            if resposta_usuario == "pulei":
                # o template espera "pulou" (badge próprio); "pendente" era
                # indistinguível de não-respondida (auditoria QA lote 1)
                acerto_str = "pulou"
            elif acerto is None:
                acerto_str = "pendente"
            elif acerto:
                acerto_str = "acerto"
            else:
                acerto_str = "erro"

            dados = {
                "simulado_id": simulado.id,
                "simulado_nome": simulado.nome,
                "ordem": item.ordem,
                "total": simulado.total_questoes,
                "disciplina": item.disciplina,
                "assunto": item.assunto,
                "peso": item.peso,
                "enunciado": item.enunciado,
                # gabarito só depois da resposta: no JSON pré-resposta ele
                # vazava para qualquer consumidor (a GUI é só um deles)
                "gabarito": item.gabarito if item.resposta else None,
                # texto real das alternativas para a GUI renderizar rádios;
                # o gabarito só é exibido pelo template depois da resposta
                "alternativas": item.questao.alternativas if item.questao else None,
                "texto_apoio": item.texto_apoio,
                "resposta_usuario": resposta_usuario,
                "acerto": acerto_str,
                "tempo_segundos": item.tempo_segundos,
                "confianca_declarada": item.confianca_declarada,
            }
            escrever(json.dumps(dados, ensure_ascii=False))
        else:
            # Formato texto legível
            status = "⏳ pendente"
            if item.resposta:
                if item.acerto is True:
                    status = "✅ acerto"
                elif item.acerto is False:
                    status = "❌ erro"
                elif item.resposta == "pulei":
                    status = "⏭️ pulou"
            escrever(f"Simulado: {simulado.nome} (#{simulado.id})")
            escrever(f"Questão {item.ordem}/{simulado.total_questoes} — {item.disciplina} / {item.assunto} (peso {item.peso})")
            escrever(f"Status: {status}")
            escrever(f"")
            escrever(item.enunciado)
            if item.texto_apoio:
                escrever(f"")
                escrever(f"[Apoio] {item.texto_apoio}")
            if item.resposta:
                if item.resposta != "pulei":
                    escrever(f"")
                    escrever(f"Gabarito: {item.gabarito}")
                    if item.tempo_segundos:
                        escrever(f"Tempo: {item.tempo_segundos}s")
                    if item.confianca_declarada is not None:
                        escrever(f"Confiança: {item.confianca_declarada}%")
    return 0


def cmd_diagnostico(
    args, escrever: Callable[[str], None] = print, *, Sessao=None
) -> int:
    """Diagnóstico de entrada por disciplina dos editais-alvo."""
    from sqlalchemy import select

    Sessao = Sessao or _abrir_db()
    with Sessao() as db:
        if args.listar:
            from sqlalchemy import select
            from athenai.questions.models import DiagnosticSession

            stmt = select(DiagnosticSession).order_by(DiagnosticSession.criado_em.desc())
            sessoes = list(db.execute(stmt).scalars())
            if not sessoes:
                escrever("Nenhuma sessão de diagnóstico.")
                return 0
            for s in sessoes:
                status = "✓" if s.estado == "concluido" else "⏳"
                escrever(f"  #{s.id} {status} {s.edital_chave} — {', '.join(s.disciplinas)}")
            return 0

        if args.relatorio is not None:
            try:
                rel = gerar_relatorio_diagnostico(db, args.relatorio)
                db.commit()
            except ErroDiagnostico as e:
                escrever(f"Erro: {e}")
                return 2

            escrever(f"Relatório diagnóstico — {rel['edital_chave']}")
            for d in rel["disciplinas"]:
                escrever(
                    f"  {d['disciplina']}: {d['acertos']}/{d['total']} = {d['taxa_acerto']}% "
                    f"(puladas: {d.get('pulados', 0)}, pendentes: {d.get('pendentes', 0)}, {d['nivel_evidencia']})"
                )
            if rel.get("assuntos"):
                escrever("  Por assunto:")
                for assunto in rel["assuntos"]:
                    escrever(
                        f"    {assunto['assunto']}: {assunto['acertos']}/{assunto['total']} "
                        f"= {assunto['taxa_acerto']}% "
                        f"(puladas: {assunto.get('pulados', 0)}, pendentes: {assunto.get('pendentes', 0)})"
                    )
            g = rel["resumo_geral"]
            escrever(f"  Geral: {g['acertos']}/{g['total']} = {g['taxa']}%")
            return 0

        if getattr(args, "concluir", None) is not None:
            try:
                sessao = concluir_diagnostico(db, args.concluir)
                db.commit()
            except ErroDiagnostico as e:
                escrever(f"Erro: {e}")
                return 2

            if args.json:
                import json
                escrever(json.dumps({
                    "sessao_id": sessao.id,
                    "estado": sessao.estado,
                }, ensure_ascii=False))
            else:
                escrever(f"Sessão #{sessao.id} concluída.")
            return 0

        if args.iniciar:
            from athenai.contests.models import Discipline

            if args.disciplinas is None:
                # Mesma regra de versão de iniciar_diagnostico: explícita
                # (--versao) ou a última "conferido" — as disciplinas do plano
                # não podem vir de outra versão que a da sessão.
                from athenai.contests.models import NoticeVersion

                q = select(NoticeVersion).where(NoticeVersion.chave == args.chave)
                if args.versao is not None:
                    q = q.where(NoticeVersion.versao == args.versao)
                else:
                    q = q.where(NoticeVersion.extracao_estado == "conferido")
                nv = db.execute(
                    q.order_by(NoticeVersion.versao.desc()).limit(1)
                ).scalar_one_or_none()
                if nv is None:
                    escrever(
                        f"Edital {args.chave}"
                        + (f" versão {args.versao}" if args.versao is not None else "")
                        + " não encontrado (ou sem extração 'conferido')"
                    )
                    return 2
                disciplinas = [d.nome for d in nv.posicoes[0].disciplinas] if nv.posicoes else []
            else:
                disciplinas = args.disciplinas

            # Se --criar-itens ou --json (GUI), criar itens automaticamente sem loop interativo
            modo_nao_interativo = args.criar_itens or args.json

            sessao = iniciar_diagnostico(
                db, args.chave, disciplinas, args.qtd, versao=args.versao, criar_itens=modo_nao_interativo
            )
            db.commit()

            avisos_criacao = list(getattr(sessao, "avisos", None) or [])
            if args.json:
                import json
                escrever(json.dumps({
                    "sessao_id": sessao.id,
                    "edital_chave": sessao.edital_chave,
                    "disciplinas": disciplinas,
                    "itens_criados": len(sessao.itens) if modo_nao_interativo else None,
                    "avisos": avisos_criacao,
                }, ensure_ascii=False))
            else:
                escrever(f"Sessão #{sessao.id} iniciada para {args.chave} — disciplinas: {', '.join(disciplinas)}")
                for aviso in avisos_criacao:
                    escrever(f"Aviso: {aviso}")

            if modo_nao_interativo:
                return 0

            # Modo interativo: buscar questões e loop de resposta
            questoes, avisos = buscar_questoes_para_diagnostico(db, disciplinas, args.qtd)
            for aviso in avisos:
                escrever(f"Aviso: {aviso}")
            if not questoes:
                escrever("Aviso: nenhuma questão encontrada para estas disciplinas no banco.")
                return 0

            escrever(f"Encontradas {len(questoes)} questão(ões). Responda uma por vez:")
            for q in questoes:
                escrever(f"\n--- Questão #{q.id} [{q.disciplina} / {q.assunto}] ---")
                escrever(q.enunciado[:500] + ("..." if len(q.enunciado) > 500 else ""))
                resp = input("Resposta (A/B/C/D/E/PULEI): ").strip().upper()
                tempo = None
                conf = None
                registrar_item_diagnostico(db, sessao.id, q.id, resp, tempo_segundos=tempo, confianca_declarada=conf)

            concluir_diagnostico(db, sessao.id)
            db.commit()
            escrever("\nDiagnóstico concluído. Use --relatorio para ver o resultado.")
            return 0

        if args.continuar is not None:
            # Continuar sessão existente de diagnóstico
            from athenai.questions.models import DiagnosticSession, DiagnosticItem
            from sqlalchemy import select

            sessao = db.get(DiagnosticSession, args.continuar)
            if not sessao:
                escrever(f"Sessão {args.continuar} não encontrada")
                return 2
            if sessao.estado != "em_andamento":
                escrever(f"Sessão #{args.continuar} está em '{sessao.estado}', não pode continuar")
                return 2

            # Obter IDs das questões já respondidas
            stmt = select(DiagnosticItem.question_id).where(DiagnosticItem.sessao_id == args.continuar)
            respondidos = set(db.execute(stmt).scalars().all())

            # Buscar novas questões excluindo as já respondidas
            questoes, avisos = buscar_questoes_para_diagnostico(
                db, sessao.disciplinas, sessao.questoes_por_disciplina, excluir_ids=list(respondidos)
            )
            for aviso in avisos:
                escrever(f"Aviso: {aviso}")
            if not questoes:
                escrever("Nenhuma questão nova disponível para esta sessão.")
                return 0

            escrever(f"Continuando sessão #{args.continuar} — {len(questoes)} questão(ões) nova(s):")
            for q in questoes:
                escrever(f"\n--- Questão #{q.id} [{q.disciplina} / {q.assunto}] ---")
                escrever(q.enunciado[:500] + ("..." if len(q.enunciado) > 500 else ""))
                resp = input("Resposta (A/B/C/D/E/PULEI): ").strip().upper()
                tempo = None
                conf = None
                registrar_item_diagnostico(db, sessao.id, q.id, resp, tempo_segundos=tempo, confianca_declarada=conf)

            db.commit()
            escrever("\nRespostas registradas. Use --relatorio para ver o resultado ou --continuar para mais.")
            return 0

        if args.item is not None:
            # Ver item específico do diagnóstico (navegação questão-a-questão)
            from athenai.questions.tentativas import obter_item_diagnostico
            from athenai.questions.models import DiagnosticSession

            sessao_id = args.sessao or args.chave
            if sessao_id is None:
                escrever("Erro: informe --sessao ID ou use o ID como argumento posicional")
                return 2

            sessao = db.get(DiagnosticSession, sessao_id)
            if not sessao:
                escrever(f"Sessão {sessao_id} não encontrada")
                return 2

            item = obter_item_diagnostico(db, sessao.id, args.item)
            if not item:
                escrever(f"Item {args.item} não encontrado na sessão {sessao.id}")
                return 2

            from athenai.questions.models import Question
            questao = db.get(Question, item.question_id)
            if not questao:
                escrever(f"Questão {item.question_id} não encontrada")
                return 2

            if args.json:
                import json
                resposta_usuario = item.resposta if item.resposta else ""
                acerto = item.acerto
                if acerto is None:
                    acerto_str = "pendente"
                elif acerto:
                    acerto_str = "acerto"
                else:
                    acerto_str = "erro"

                dados = {
                    "sessao_id": sessao.id,
                    "edital_chave": sessao.edital_chave,
                    "item_id": item.id,
                    "ordem": args.item,
                    "total_questoes": len(sessao.itens),
                    "disciplina": item.disciplina,
                    "assunto": questao.assunto,
                    "enunciado": questao.enunciado,
                    "alternativas": questao.alternativas,
                    "texto_apoio": questao.texto_apoio,
                    "gabarito": questao.gabarito if item.resposta else None,
                    "resposta_usuario": resposta_usuario,
                    "acerto": acerto_str,
                    "tempo_segundos": item.tempo_segundos,
                    "confianca_declarada": item.confianca_declarada,
                    "confianca": getattr(item, "confianca", None),
                }
                escrever(json.dumps(dados, ensure_ascii=False))
            else:
                status = "⏳ pendente"
                if item.resposta:
                    if item.acerto is True:
                        status = "✅ acerto"
                    elif item.acerto is False:
                        status = "❌ erro"
                    elif item.resposta == "PULEI":
                        status = "⏭️ pulou"
                escrever(f"Sessão diagnóstico: #{sessao.id} — {sessao.edital_chave}")
                escrever(f"Item #{item.id} — {item.disciplina}")
                escrever(f"Status: {status}")
                escrever(f"")
                escrever(questao.enunciado)
                if item.resposta:
                    if item.resposta != "PULEI":
                        escrever(f"")
                        escrever(f"Gabarito: {questao.gabarito}")
                        if item.tempo_segundos:
                            escrever(f"Tempo: {item.tempo_segundos}s")
                        if item.confianca_declarada is not None:
                            escrever(f"Confiança: {item.confianca_declarada}%")
            return 0

        if args.responder is not None:
            # Responder um item específico do diagnóstico
            if args.sessao is None:
                escrever("Erro: --responder requer --sessao ID")
                return 2
            if args.resposta is None:
                escrever("Erro: --responder requer --resposta (A/B/C/D/E/PULEI)")
                return 2

            from athenai.questions.models import DiagnosticSession, Question
            # registrar_item_diagnostico já vem do import de módulo (topo);
            # importá-lo aqui o tornava local à função inteira (F823 +
            # UnboundLocalError no loop interativo). Saneamento prompt 01.
            from athenai.questions.tentativas import obter_item_diagnostico

            sessao = db.get(DiagnosticSession, args.sessao)
            if not sessao:
                escrever(f"Sessão {args.sessao} não encontrada")
                return 2
            if sessao.estado != "em_andamento":
                escrever(f"Sessão #{args.sessao} está em '{sessao.estado}', não pode responder")
                return 2

            # args.responder pode ser a ordem (1-based) ou o ID do banco
            # Tentar primeiro como ID do banco
            from athenai.questions.models import DiagnosticItem
            item = db.get(DiagnosticItem, args.responder)
            if not item or item.sessao_id != sessao.id:
                # Se não encontrou por ID, tentar como ordem (1-based)
                item = obter_item_diagnostico(db, sessao.id, args.responder)
            if not item:
                escrever(f"Item {args.responder} não encontrado na sessão {sessao.id}")
                return 2

            if item.resposta:
                escrever(f"Item #{item.id} já respondido ({item.resposta})")
                return 2

            # Validar resposta
            resposta_norm = args.resposta.upper().strip()
            validos = {"A", "B", "C", "D", "E", "PULEI"}
            if resposta_norm not in validos:
                escrever(f"Resposta inválida: {resposta_norm}. Use A/B/C/D/E/PULEI")
                return 2

            registrar_item_diagnostico(
                db,
                sessao.id,
                item.question_id,
                resposta_norm,
                tempo_segundos=args.tempo,
                confianca=args.confianca,
            )
            db.commit()

            if args.json:
                import json
                questao = db.get(Question, item.question_id)
                acerto = None
                if resposta_norm != "PULEI":
                    acerto = (resposta_norm == questao.gabarito.upper().strip())
                acerto_str = "pendente" if acerto is None else ("acerto" if acerto else "erro")
                escrever(json.dumps({
                    "sessao_id": sessao.id,
                    "item_id": item.id,
                    "disciplina": item.disciplina,
                    "resposta": resposta_norm,
                    "acerto": acerto_str,
                    "tempo_segundos": args.tempo,
                    "confianca": args.confianca,
                }, ensure_ascii=False))
            else:
                escrever(f"Item #{item.id} registrado: {resposta_norm}")
            return 0

        escrever("Use --iniciar para nova sessão, --listar para ver, --relatorio ID para resultado")
        return 2


# ---------- trilhas de cargo (ADR-006) ----------


def cmd_trilha_criar(
    args, escrever: Callable[[str], None] = print, *, Sessao=None
) -> int:
    """Cria uma nova trilha de cargo."""
    from athenai.contests import trilhas

    Sessao = Sessao or _sessao()
    with Sessao() as db:
        try:
            trilha = trilhas.criar_trilha(
                db,
                nome=args.nome,
                escolaridade=args.escolaridade,
                arquivada=args.arquivada,
            )
            db.commit()
        except trilhas.ErroTrilha as erro:
            escrever(f"Erro: {erro}")
            return 2
        escrever(
            f"Trilha criada: {trilha.nome}"
            + (f" (escolaridade: {trilha.escolaridade})" if trilha.escolaridade else "")
            + (" — arquivada" if trilha.arquivada else "")
        )
    return 0


def cmd_trilha_listar(
    args, escrever: Callable[[str], None] = print, *, Sessao=None
) -> int:
    """Lista trilhas (ativas por padrão, ou todas com --arquivadas)."""
    from athenai.contests import trilhas

    Sessao = Sessao or _sessao()
    como_json = bool(getattr(args, "json", False))
    # args.arquivadas pode ser: bool (testes), "false"/"true"/"only" (CLI)
    arquivadas_arg = args.arquivadas
    if isinstance(arquivadas_arg, bool):
        arquivadas_val = arquivadas_arg  # True=todas, False=ativas
    elif arquivadas_arg == "true":
        arquivadas_val = True
    elif arquivadas_arg == "only":
        arquivadas_val = "only"
    else:
        arquivadas_val = False

    with Sessao() as db:
        trilhas_lista = trilhas.listar_trilhas(db, arquivadas=arquivadas_val)
        if como_json:
            linhas = [trilhas._dados_trilha(t) for t in trilhas_lista]
            escrever(json.dumps(linhas, ensure_ascii=False))
            return 0

        if not trilhas_lista:
            escrever("Nenhuma trilha encontrada.")
            if arquivadas_val is False:
                escrever("Use --arquivadas true ou --arquivadas only para ver arquivadas.")
            return 0

        for t in trilhas_lista:
            status = "[arquivada]" if t.arquivada else "[ativa]"
            total = len(t.posicoes) if t.posicoes else 0
            escrever(
                f"{status} {t.nome}"
                + (f" (escolaridade: {t.escolaridade})" if t.escolaridade else "")
                + f" — {total} posição(ões)"
            )
    return 0


def cmd_trilha_mostrar(
    args, escrever: Callable[[str], None] = print, *, Sessao=None
) -> int:
    """Mostra detalhes de uma trilha específica."""
    from sqlalchemy import select
    from athenai.contests import trilhas
    from athenai.contests.models import CargoTrack

    Sessao = Sessao or _sessao()
    como_json = bool(getattr(args, "json", False))
    with Sessao() as db:
        trilha = db.scalars(
            select(CargoTrack).where(CargoTrack.nome.ilike(args.nome))
        ).first()
        if trilha is None:
            escrever(f"Erro: trilha '{args.nome}' não encontrada")
            return 2

        if como_json:
            dados = trilhas._dados_trilha(trilha)
            escrever(json.dumps(dados, ensure_ascii=False))
        else:
            total = len(trilha.posicoes) if trilha.posicoes else 0
            escrever(
                f"Trilha: {trilha.nome}"
                + (f" (escolaridade: {trilha.escolaridade})" if trilha.escolaridade else "")
                + (" — arquivada" if trilha.arquivada else "")
                + f"\nPosições: {total}"
            )
    return 0


def cmd_trilha_editar(
    args, escrever: Callable[[str], None] = print, *, Sessao=None
) -> int:
    """Edita nome e/ou escolaridade de uma trilha."""
    from sqlalchemy import select
    from athenai.contests import trilhas
    from athenai.contests.models import CargoTrack

    Sessao = Sessao or _sessao()
    with Sessao() as db:
        # Busca a trilha pelo nome atual
        trilha = db.scalars(
            select(CargoTrack).where(CargoTrack.nome.ilike(args.nome))
        ).first()
        if trilha is None:
            escrever(f"Erro: trilha '{args.nome}' não encontrada")
            return 2

        # Verifica se há algo para editar
        if args.novo_nome is None and args.escolaridade is None:
            escrever("Erro: informe --nome e/ou --escolaridade para editar")
            return 2

        try:
            trilha = trilhas.editar_trilha(
                db,
                trilha,
                nome=args.novo_nome,
                escolaridade=args.escolaridade,
            )
            db.commit()
            escrever(f"Trilha editada: {trilha.nome}"
                     + (f" (escolaridade: {trilha.escolaridade})" if trilha.escolaridade else ""))
        except trilhas.ErroTrilha as e:
            escrever(f"Erro: {e}")
            return 2
    return 0


def cmd_trilha_adicionar_posicao(
    args, escrever: Callable[[str], None] = print, *, Sessao=None
) -> int:
    """Associa uma posição a uma trilha."""
    from sqlalchemy import select
    from athenai.contests import trilhas
    from athenai.contests.models import CargoTrack, Position

    Sessao = Sessao or _sessao()
    como_json = bool(getattr(args, "json", False))
    with Sessao() as db:
        # Busca a trilha pelo nome
        trilha = db.scalars(
            select(CargoTrack).where(CargoTrack.nome.ilike(args.trilha))
        ).first()
        if trilha is None:
            escrever(f"Erro: trilha '{args.trilha}' não encontrada")
            return 2

        # Busca a posição pelo ID
        posicao = db.get(Position, args.posicao_id)
        if posicao is None:
            escrever(f"Erro: posição #{args.posicao_id} não encontrada")
            return 2

        try:
            assoc = trilhas.adicionar_posicao(
                db,
                trilha,
                posicao,
                papel=args.papel,
                estado=args.estado,
                observacao=args.observacao,
                origem=args.origem,
            )
            db.commit()
        except trilhas.ErroTrilha as erro:
            escrever(f"Erro: {erro}")
            return 2

        if como_json:
            dados = trilhas._dados_trilha(trilha)
            escrever(json.dumps(dados, ensure_ascii=False))
        else:
            escrever(
                f"Posição '{posicao.nome}' associada à trilha '{trilha.nome}'"
                + f" ({args.papel}, {args.estado})"
            )
    return 0


def cmd_trilha_remover_posicao(
    args, escrever: Callable[[str], None] = print, *, Sessao=None
) -> int:
    """Remove uma posição de uma trilha."""
    from sqlalchemy import select
    from athenai.contests import trilhas
    from athenai.contests.models import CargoTrack, Position

    Sessao = Sessao or _sessao()
    como_json = bool(getattr(args, "json", False))
    with Sessao() as db:
        # Busca a trilha pelo nome
        trilha = db.scalars(
            select(CargoTrack).where(CargoTrack.nome.ilike(args.trilha))
        ).first()
        if trilha is None:
            escrever(f"Erro: trilha '{args.trilha}' não encontrada")
            return 2

        # Busca a posição pelo ID
        posicao = db.get(Position, args.posicao_id)
        if posicao is None:
            escrever(f"Erro: posição #{args.posicao_id} não encontrada")
            return 2

        assoc = trilhas.remover_posicao(db, trilha, args.posicao_id)
        if assoc is None:
            escrever(
                f"Erro: posição '{posicao.nome}' não está associada à trilha '{trilha.nome}'"
            )
            return 2

        db.commit()

        if como_json:
            dados = trilhas._dados_trilha(trilha)
            escrever(json.dumps(dados, ensure_ascii=False))
        else:
            escrever(f"Posição '{posicao.nome}' removida da trilha '{trilha.nome}'")
    return 0


def cmd_trilha_posicoes(
    args, escrever: Callable[[str], None] = print, *, Sessao=None
) -> int:
    """Lista posições disponíveis para associar a uma trilha (ADR-006).

    É o dado consumido pela interface (`GET /trilhas/posicoes`): a GUI chama
    este subcomando via `run_cli` em vez de consultar o banco diretamente.
    """
    from athenai.contests import trilhas

    Sessao = Sessao or _sessao()
    como_json = bool(getattr(args, "json", False))
    with Sessao() as db:
        posicoes = trilhas.listar_posicoes_disponiveis(db)
        if como_json:
            escrever(json.dumps(posicoes, ensure_ascii=False))
            return 0
        if not posicoes:
            escrever("Nenhuma posição disponível.")
            return 0
        for p in posicoes:
            escrever(
                f"{p['id']} — {p['nome']} — {p['edital']} v{p['versao']}"
                + (
                    f" ({p['escolaridade_exigida']})"
                    if p["escolaridade_exigida"]
                    else ""
                )
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
