"""CLI conversacional do AthenAI (GEMINI 6.1: terminal na Fase 1).

Comandos:
- `athenai entrevista` — entrevista de entrada (blocos A–G), uma pergunta
  por vez; estado salvo a cada resposta (pode interromper e retomar).
- `athenai oportunidade add|lista|mudar` — cadastro manual e acompanhamento
  de oportunidades (GEMINI 9.1).
- `athenai monitor` — verificação única do monitor envolvido (script original
  em `scripts/`, não modificado) com alerta em terminal e Telegram.

Entrada/saída são injetáveis (`ler`/`escrever`) para teste determinístico.
"""

from __future__ import annotations

import argparse
import time
from collections.abc import Callable

from athenai.contests import monitor as mod_monitor
from athenai.contests import servicos, telegram
from athenai.contests.models import SITUACOES, Opportunity
from athenai.core.config import Settings
from athenai.core.database import make_engine, make_session_factory
from athenai.interview.catalogo import NOMES_BLOCOS
from athenai.interview.motor import MotorEntrevista, nome_do_bloco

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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="athenai", description="AthenAI — mentor de estudos local-first"
    )
    sub = parser.add_subparsers(dest="comando", required=True)

    sub.add_parser("entrevista", help="entrevista de entrada (blocos A–G)")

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

    args = parser.parse_args(argv)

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
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
