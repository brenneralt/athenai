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
import json
import time
from collections.abc import Callable
from pathlib import Path

from athenai.contests import edital as mod_edital
from athenai.contests import monitor as mod_monitor
from athenai.contests import revisao as mod_revisao
from athenai.contests import servicos, telegram
from athenai.contests.models import NoticeVersion, Opportunity, SITUACOES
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


# ---------- edital (GEMINI 9.2) ----------


def _abrir_db():
    settings = Settings.from_env()
    engine = make_engine(settings.db_path)
    return make_session_factory(engine)


def cmd_edital_importar(
    args, escrever: Callable[[str], None] = print, *, Sessao=None
) -> int:
    Sessao = Sessao or _abrir_db()
    with Sessao() as db:
        try:
            resultado = mod_edital.importar_edital(
                db,
                args.arquivo,
                chave=args.chave,
            )
            db.commit()
        except mod_edital.ErroEdital as erro:
            escrever(f"Erro: {erro}")
            return 2
        if resultado.ja_conhecido:
            escrever(f"Edital já importado (hash idêntico): {resultado.versao.chave} v{resultado.versao.versao}")
        else:
            esc = " (escaneado — OCR necessário)" if resultado.versao.escaneado else ""
            escrever(f"Importado: {resultado.versao.chave} v{resultado.versao.versao}{esc}")
            escrever(f"  arquivo: {resultado.versao.arquivo}")
            escrever(f"  hash: {resultado.versao.hash_sha256[:16]}...")
            escrever(f"  páginas: {len(resultado.versao.texto_por_pagina)}")
            escrever(f"  estado: {resultado.versao.extracao_estado}")
    return 0


def cmd_edital_listar(
    args, escrever: Callable[[str], None] = print, *, Sessao=None
) -> int:
    Sessao = Sessao or _abrir_db()
    with Sessao() as db:
        editais = mod_edital.listar_editais(db)
        if not editais:
            escrever("Nenhum edital importado.")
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
            gateway = ModelGateway()  # usa rotas/provedores do .env
            extracao, resposta = extrair_edital(gateway, ev)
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


def cmd_edital_revisar(
    args,
    ler: Callable[[str], str] = input,
    escrever: Callable[[str], None] = print,
    *,
    Sessao=None,
) -> int:
    """Revisão humana lado a lado dos campos críticos."""
    Sessao = Sessao or _abrir_db()
    with Sessao() as db:
        ev = mod_edital.buscar_edital(db, args.chave, versao=args.versao)
        if ev is None:
            escrever(f"Edital não encontrado: {args.chave}")
            return 2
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
                # corrigir
                mod_revisao.aplicar_correcao(ev, caminho, resp)
                corrigidos += 1
                escrever(f"  ✓ corrigido para: {resp}")

        escrever("")
        escrever(f"Revisão concluída: {corrigidos} correção(ões) de {total} campo(s).")
        if args.finalizar or corrigidos > 0:
            escrever("Finalizar e materializar Position/Requirement? (sim/não)")
            if ler("> ").strip().lower() in {"sim", "s"}:
                mod_revisao.finalizar_revisao(db, ev)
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
        from athenai.contests import elegibilidade as mod_eleg
        from athenai.contests.models import NoticeVersion

        nv = db.query(NoticeVersion).filter_by(chave=args.chave).order_by(
            NoticeVersion.versao.desc()
        ).first()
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
        from athenai.contests.models import Discipline, NoticeVersion, Topic
        from sqlalchemy.orm import joinedload

        nv = db.query(NoticeVersion).filter_by(chave=args.chave).order_by(
            NoticeVersion.versao.desc()
        ).first()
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
        from athenai.contests.models import NoticeVersion

        nv = db.query(NoticeVersion).filter_by(chave=args.chave).order_by(
            NoticeVersion.versao.desc()
        ).first()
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
        from athenai.contests import planejamento as mod_plan
        from athenai.contests.models import NoticeVersion

        nv = db.query(NoticeVersion).filter_by(chave=args.chave).order_by(
            NoticeVersion.versao.desc()
        ).first()
        if nv is None:
            escrever(f"Edital não encontrado: {args.chave}")
            return 2
        if nv.extracao_estado != "conferido":
            escrever(f"Erro: edital deve estar 'conferido' (atual: {nv.extracao_estado})")
            return 2

        planos = mod_plan.gerar_plano_para_edital(db, nv.id)
        if not planos:
            escrever("Nenhuma posição materializada neste edital.")
            return 0

        for plano in planos:
            mod_plan.imprimir_plano(plano, escrever)
    return 0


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

    Sessao = Sessao or _abrir_db()
    with Sessao() as db:
        resumo = exportar_vault(db, vault)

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
        print(f"{ed['chave']} — v{data_str}")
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

    ed = sub.add_parser("edital", help="importação e revisão de edital (9.2)")
    sub_ed = ed.add_subparsers(dest="subcomando", required=True)
    imp = sub_ed.add_parser("importar", help="importar PDF do edital (PyMuPDF)")
    imp.add_argument("arquivo", type=Path, help="caminho do PDF")
    imp.add_argument("--chave", required=True, help="chave única (ex.: ibge-03-2026)")
    lst = sub_ed.add_parser("listar", help="listar editais importados")
    sho = sub_ed.add_parser("mostrar", help="mostrar detalhes de um edital")
    sho.add_argument("chave")
    sho.add_argument("--versao", type=int, default=None, help="versão específica (padrão: mais recente)")
    ext = sub_ed.add_parser("extrair", help="extrair estrutura via LLM (ou --json)")
    ext.add_argument("chave")
    ext.add_argument("--versao", type=int, default=None)
    ext.add_argument("--json", type=Path, default=None, help="caminho JSON manual (sem gateway)")
    rev = sub_ed.add_parser("revisar", help="revisão humana lado a lado dos campos críticos")
    rev.add_argument("chave")
    rev.add_argument("--versao", type=int, default=None)
    rev.add_argument("--finalizar", action="store_true", help="materializar Position/Requirement ao final")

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

    # Biblioteca de editais históricos (para comparação)
    sub_bib = sub.add_parser("biblioteca", help="gerenciar biblioteca de editais históricos")
    sub_bib_sub = sub_bib.add_subparsers(dest="subcomando", required=True)
    sub_bib_sub.add_parser("listar", help="listar concursos com editais armazenados")
    salvar = sub_bib_sub.add_parser("salvar", help="salvar edital atual na biblioteca")
    salvar.add_argument("chave", help="chave única do concurso (ex.: ibge-03-2026)")
    salvar.add_argument("--observacao", default="", help="observação sobre o edital")

    # Exportação para o Obsidian (GEMINI 5.7 e 11, tarefa 9)
    vault = sub.add_parser("vault", help="exportação de mão única para o Obsidian (5.7, tarefa 9)")
    vault_sub = vault.add_subparsers(dest="subcomando", required=True)
    exp = vault_sub.add_parser("exportar", help="escrever/atualizar notas no cofre (idempotente)")
    exp.add_argument("--vault", default=None, help="caminho do cofre (padrão: ATHENAI_VAULT_PATH)")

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

    if args.comando == "biblioteca":
        if args.subcomando == "listar":
            return cmd_biblioteca_listar()
        if args.subcomando == "salvar":
            return cmd_biblioteca_salvar(args)

    if args.comando == "disciplinas":
        return cmd_disciplinas_listar(args)

    if args.comando == "vault":
        return cmd_vault_exportar(args)

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
