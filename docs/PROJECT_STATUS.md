# PROJECT_STATUS — AthenAI

> Formato: Apêndice E do `GEMINI.md`.

## Sessão e fase

- **Data da sessão:** 23/11 a 03/12/2026 — Fase 0 concluída (23/11); **Fase 1 concluída** (tarefas 1a–9 entregues, 203 testes passando); **Fase 2 concluída** (modelos, migração 0005, importador, regras de negócio, CLI e testes de integração — 241 testes totais passando); **Fase 3 concluída** (Knowledge Engine: modelos, migração 0006, ingestão, chunking, busca FTS5, Q&A com citações, CLI integrada — 270 testes totais passando); **Fase 2 — Simulados + Planejamento Reverso Fase 2 concluídos** (29/11/2026); **GUI local concluída** (30/11/2026 — FastAPI + HTMX, 7 páginas, chat do Professor real); **restauração do banco e busca do Professor corrigida** (01/12/2026); **menções `@` no Professor (ADR-006 item 5) implementadas** (03/12/2026 — **471 testes totais passando**); **Importação de exportação JSON do Telegram Desktop (ADR-008 revisado)** implementada e testada (03/12/2026 — **508 testes totais passando**); **ADR-007 Fase 7.4 concluída** (03/12/2026 — `chat.conversar` aceita `professor_id`, usa template pedagógico, `limit_chunks`, `max_tokens` do professor ativo; CLI `--professor` e GUI `/professor/conversar` passam o professor ativo; **508 testes passando**); **ADR-007 Fase 7.5 concluída** (03/12/2026 — histórico particionado por `professor_id` via localStorage, seletor de professor ativo na GUI, endpoint `/professores/lista-ativos`; **508 testes passando**); **ADR-007 Fase 7.6 concluída** (03/12/2026 — 13 testes de integração multi-professor criados (`test_professor_multi.py`); **521 testes totais passando**); **ADR-007 Fase 7.7 concluída** (03/12/2026 — migração 0011 criou "Professor IBGE - Geral" e vinculou documento existente; **521 testes passando**); **Auditoria de escopo do Professor concluída** (03/12/2026 — Opção A aprovada pelo usuário: professor ativo agora é o escopo padrão da busca, menções cumulativas e restritivas com interseção (`D_final = D_professor ∩ D_@menções`), `@Professor` mencionado tem prioridade e é validado, semântica do resolvedor: filtros ∩ / documentos individuais ∪, 19 testes novos; **540 testes totais passando**); **ADR-009 proposto** (03/12/2026 — memória de aprendizagem derivada de `attempt`/`error_analysis` sem tabelas novas, aguardando aprovação do usuário); **Correção da página /professores** (04/12/2026 — dois bugs: include de balão de chat sem variável `m` no template dava 500 em toda chamada; subcomando `conhecimento professor` ausente do parser principal fazia a página listar "Nenhum professor configurado" com 2 professores no banco; commits `d2fe4f2` e `7212369`; **540 testes passando**); **Etapa 1 do Ciclo de Estudos Adaptativo (ADR-010)** (06/12/2026 — auditoria completa do planejamento existente; `study_block`/`study_session` + `preparation_plan.bloco_atual_id` (migração `0012ciclo`, só aditiva), serviço `contests/ciclo.py`, CLI `athenai ciclo …`, GUI `/ciclo`; cenários 1–6, 15 e 17 cobertos por 28 testes novos; **568 testes passando**; **sem commit — aguardando autorização**); **Etapa 2 do Ciclo de Estudos Adaptativo (ADR-010)** (06/12/2026 — migração `0013etapa2` com `topic.estado_pedagogico`, `study_difficulty` e `study_block.card_id` (batch_alter_table para FK em SQLite), serviço `sincronizar_revisoes` e `_recomendar_reforco`, CLI `ciclo dificuldade|revisoes`, GUI `/ciclo/dificuldade` e `/ciclo/revisoes`; cenários 7–9 cobertos por 21 testes novos; **589 testes passando**; **sem commit — aguardando autorização**).
- **Data da sessão (estabilização dos fluxos existentes para a GUI — Fases 0–7):** **07/12/2026** — fazer o que já existe funcionar de ponta a ponta, **sem novos módulos nem roadmap**: Fase 0 = proteção integral (nada destruído, bancos temporários, sem commit/push); Fase 1 = estado `falhou` honesto + retry sem duplicar, limite do prompt medido, OCR local no acervo; Fase 2 = busca FTS5 com falha amigável; Fase 3 = área de Questões sem IDs técnicos; Fase 4 = botão de trilha corrigido; Fase 5 = hierarquia da lista de editais + timeout com etapa; Fase 6 = E2E A–F **39/39 verificações OK** em banco temporário; Fase 7 = este relatório. **Suíte completa: 639 passed, 0 failed, 0 skips. Sem commit/push (aguardando autorização).**
- **Data da sessão (plano de 4 correções de uso real):** **08/12/2026** — versão utilizável do edital (`buscar_versao_util` com `exigir_posicoes` em plano/simulado/ciclo/elegibilidade/disciplinas/compatibilidade + `melhor_versao_util` no resumo), correção do typo `elegibilidade`→`eligibilidade` no import da elegibilidade, Markdown seguro do Professor no servidor (`Markup` + CSS + histórico localStorage sem `innerHTML` cru), Professor com dedupe/orçamento de contexto/busca multi-disciplina, acervo agregado por chave, botão Extrair na lista e plano sem versão cravada. **Suíte completa: 675 passed, 0 failed** + E2E na cópia do banco real (CLI + GUI). **Sem commit/push (aguardando autorização).**
- **Data da sessão (auditoria funcional multiagente — somente leitura):** **09/12/2026** — primeira auditoria real do produto com delegação automática em 3 fases: **Explore** (mapa ponta-a-ponta de Professor, Questões, Simulados e Trilhas), **QA** (suíte completa + classificação do que está realmente validado vs. "parece implementado") e **Build** (consolidação, dependências e ordem de correção), seguida de **verificação complementar do bloqueio da v25**. **Zero correções implementadas, zero migrations, zero commits; banco real não foi tocado** (leituras só em cópia com `mode=ro`). **Suíte: 687 passed, 0 failed** (213 s). Achados consolidados e ordem recomendada registrados na seção "Auditoria funcional consolidada" abaixo; relatórios brutos em `/tmp/opencode/auditoria_{explore,qa,mapeamento2,build,edital_v25}.md`. **Fase 3 (Documentos) acionada apenas para este registro.**
- **Data da sessão (correções da auditoria funcional — Lote 1 + Lote 2 + CLI/GUI trilha editar):** **09/12/2026** — branch `fix/auditoria-funcional` (HEAD `b1d79c7`, **5 commits à frente de `main` `e271bd0`**). **Lote 1** (commit `f580885`): B1 normaliza `PULEI`→`pulei` no serviço; B2 corrige `hx-target="#listaProfessores"` inexistente no detalhe do professor; B3 implementa handler do botão "adicionar posição" nas Trilhas; B4 aplica `materia_filtro` no servidor; B5 `/config/testar` passa a validar chave Gemini real. **Lote 2** (commit `638ab5e`): I2 — estado `arquivado` do simulado (`arquivar_simulado` + CLI `simulado arquivar [--desarquivar]`); I3 — `listar_trilhas(arquivadas='only')` + filtro GUI; B8 — 7 partials órfãos de trilha removidos; B9/B10 — `/questoes/revisao` aceita `--registrar/--qualidade` e importador sem default hardcoded. **CLI `trilha editar`** (commit `51d15ac`): `athenai trilha editar <nome> [--nome NOVO] [--escolaridade ESC]` com validação e unicidade. **GUI trilha editar** (commits `3c2829e` + `b1d79c7`): template `_trilha_form_editar.html`, rotas `GET /trilhas/_form-editar/{nome}` + `POST /trilhas/{nome}/editar`, botões 🖋️ na lista e detalhe; **fix** captura correta de `novo_nome` via `alias="nome"`. **Suite completa: 687 testes passam. Push realizado na `fix/auditoria-funcional` (sem push em `main`).**
- **Lote 3 (T2-T5): testes GUI simulados, questões, professores, trilhas** (commit `304ed30`):
  - **T2:** novo `test_gui_simulado.py` (22 testes) cobrindo 5 POSTs (`/simulado/gerar`, `/iniciar`, `/responder`, `/concluir`, `/relatorio`) + validação seleção vazia + caminhos erro CLI
  - **T3:** `test_gui_questoes.py` expandido (25 testes) para 4 POSTs questões (`/desempenho`, `/importar`, `/revisao`, `/grafo`) + `/api/fontes/buscar` (sucesso + erro)
  - **T3:** novo `test_gui_professores.py` (19 testes) CRUD professores (criar, editar, remover, vincular/desvincular doc, listagem com filtro, erros CLI)
  - **T4:** 8 testes fracos em `test_gui_trilhas.py` endurecidos (removido `or`, `try/except: pass`, status codes amplos; adicionadas verificações de chamada ao CLI)
  - **T5:** testes de erro CLI já cobertos em `test_gui_questoes.py` para 4 rotas + API fontes
  - **Lote 2 pendente implementado:** `test_questions_fase2.py` (I1 `diagnostico --continuar`, B6 atômico, B7 avisos) + `test_simulados_fase2.py` (B6 atômico)
  - **Suite completa: 749 testes passam (+56). Push realizado na `fix/auditoria-funcional`.**
- **Lote 4 (com aprovação do usuário) — CONCLUÍDO em 09/12/2026 (branch `fix/auditoria-funcional`, 3 commits):**
  - **I5/I6 (commit `4e27516`):** parâmetro `--edital` ao comando `questoes professor` — edital dinâmico em vez de hardcoded `ibge-03-2026`; `buscar_fn` injetada; 6 testes de integração em `test_cli_questoes_professor.py`
  - **U1 (commit `...`):** comando `simulado item` para navegação questão-a-questão (`--simulado ID --item N [--json]`); rota GUI `/simulado/{id}/item/{ordem}` + template `_simulado_item.html` com navegação anterior/próxima; 6 testes de integração em `test_cli_simulado_item.py` + 22 testes GUI em `test_gui_simulado.py`
  - **U3 (commit `9bab220`):** CLI `diagnostico --sessao ID --item N [--json]` implementado em `cmd_diagnostico`; rota GUI `/diagnostico/{sessao_id}/item/{item_id}` + template `_diagnostico_item.html` com navegação questão-a-questão, resposta e formulário de envio; página `diagnostico.html` principal; 6 testes de integração em `test_cli_diagnostico_item.py`
  - **Suite completa: 767 testes passam (+18 vs baseline 749). Push realizado na `fix/auditoria-funcional`.**
- ~~GUI trilha editar — botão não submete~~ — **CORRIGIDO** (commits `3c2829e` + `b1d79c7`: template `_trilha_form_editar.html`, rotas GET/POST, alias `nome`/`novo_nome`; verificado no código — `main.py:1606`).
- **ADR-010 (Ciclo Adaptativo) — Etapas 1, 2 e 3:** ✅ **CONCLUÍDAS e commitadas** na `feat/consolidacao-sistema-estudos` (Etapa 3 = cenários 10–14: domínio/retenção/transferência/priorização/ajuste; migração `0018etapa3`).
- **ADR-009 (memória de aprendizagem):** Mantido como **PROPOSTA**, não implementado. **ADR-011 (Coordenador de estudos / Chefinho):** Mantido como **PROPOSTA**, não implementado — documentos reconciliados em 12/12/2026 (ver `ROADMAP.md` e `docs/decisions/ADR-011-coordenador-de-estudos.md`).
- **Data de congelamento de funcionalidades:** **20/12/2026** (6 semanas antes da prova de 31/01/2027 — GEMINI 3.4; data provável da prova conforme item 10.1 e Anexo IV do Edital IBGE nº 03/2026, a confirmar pelo usuário).
- **Teto semanal de horas de desenvolvimento:** **SEM TETO desde 27/11/2026** (decisão do usuário; histórico: 5 h → 10 h ≈30 h → ilimitado) — ver time-box abaixo.
- **Data da sessão (consolidação da base — antes de novas features):** **10/12/2026** — branch `feat/consolidacao-sistema-estudos` (19 commits à frente de `main`); objetivo: deixar a base fixa (sem bug conhecido, docs = código, rede de segurança externa). **Evidência:** suíte completa `pytest` → **871 passed, 0 failed** (142 s). Correções entregues:
  - **Bug real — Professor sem fontes:** `athenai questoes professor` (modos `aula` e `guiada`) chamava `gerar_aula_estruturada`/`gerar_resolucao_guiada` **sem `buscar_fn`** → `_encontrar_fontes_para_assunto` retornava `[]` e a aula saía sem referências (o commit `4e27516` só havia adicionado `--edital`). Agora usa a busca FTS5 real (`knowledge.search.search_chunks`, a mesma do chat) escopada ao edital via `_buscar_fn_professor`; a ausência de acervo vira falha honesta com motivo + ação. **+9 testes** de regressão (`tests/unit/test_professor.py`).
  - **Inconsistência semântica — `DOMINIO_PADRAO = 0.5`:** o planejamento reverso assumia 50% de domínio quando não havia medição (violava ADR-010). Agora tópico sem medição → `None` = "não medido" → **lacuna total** (prioridade = peso × 1.0, agenda estudo); `DisciplinaPlano.dominio: float | None`; `exportador.py` trata `None` (evitava `TypeError`). Teste antigo que codificava o bug substituído; **+4 testes** (`tests/unit/test_planejamento.py`).
  - **Rede de segurança externa:** adicionado **`ruff`** (lint, `ruff check src tests` limpo) e **GitHub Actions CI** (`.github/workflows/ci.yml`: push/PR em `main` e `feat/*`, Python 3.12, `ruff check` + `pytest`, sem Docker/serviços). **3 bugs reais F821 corrigidos** pelo lint: `knowledge/qa.py` (`ask_question_with_context` usava `LLMMessage`/`gateway.chat` — API inexistente → `NameError` em runtime; portado para `gateway.gerar`) e `questions/models.py` (`Mapped["Topic"]` sem import → `TYPE_CHECKING`).
  - **`_simulado_item.html` + `test_cli_simulado_item.py`** estavam **untracked** (referenciados pela rota `/simulado/{id}/item/{ordem}`) — commitados.
  - **pytest** ganhou `--import-mode=importlib` (evita colisão de basename entre `tests/unit/test_professor.py` e `tests/unit/questions/test_professor.py`).
  - Banco real `storage/athenai.db` em **`0018etapa3`** (head) — consistente; não foi tocado nesta sessão.
- **Data da sessão (Lote B + C, correção da geração de simulado + Lote F OpenRouter):** **11/12/2026** — branch `feat/consolidacao-sistema-estudos` (30 commits à frente de `main`). Entregas:
  - **Lote B — contrato de questões** (commit `0387cd6`): migração `0019loteb` com `question.id_externo` (índice único parcial), `question.gabarito`/`simulado_item.gabarito` nullable; importador com gabarito opcional, `alternativas` e dedup por ID externo; `gerar_simulado` exclui questão sem gabarito.
  - **Lote C — GUI de simulados sem IDs digitados** (commit `7191cec`): `simulado listar/item --json` e `questoes listar/mostrar --json` com `alternativas`/`id_externo`; macro `seletor_simulado` no template; radio buttons reais; rota HTMX `GET /questoes/{id}/alternativas`.
  - **Bug real — `falhou (exit 1)` na geração de simulado:** `question.alternativas` entrou no modelo ORM na Etapa 3 (`4f79cbd`) **sem migração** (os testes usam `create_all` e nunca pegaram); o banco real sem a coluna quebrava toda SELECT em `Question`. Coluna incluída na migração 0019 (editável) + **novo teste de derivação** `tests/unit/test_schema_drift.py` (migra banco temporário até o head e compara coluna a coluna com o modelo — essa classe de bug não passa mais). **Migração `0019loteb` aplicada no banco real com backup** (`storage/backups/athenai-20261211-165918.db`), integridade `ok` (commit `68f137a`).
  - **Regra nova — gerar parcial com aviso** (decisão do usuário de 11/12/2026, commit `28aba0e`): com 14 questões no banco e composição pedindo 60, a recusa total impedia qualquer simulado. Agora `gerar_simulado` usa o disponível por disciplina, registra o que faltou em `simulado.avisos` (atributo transitório), pula disciplina vazia com aviso e só falha (`ErroComposicaoInvalida`) com banco totalmente vazio; CLI imprime os `⚠` e a GUI os repassa. +6 testes (3 domínio + 3 CLI em `test_cli_simulado_gerar.py`).
  - **Lote F — OpenRouter** (autorizado pelo usuário em 11/12/2026): adaptador `OpenRouterProvedor` (API compatível OpenAI, `OPENROUTER_API_KEY`, modelo padrão **`openrouter/free`** = Free Models Router, só gratuitos — Free First), terceira rota de fallback em `rotas_padrao()` (Gemini → Freellmapi → OpenRouter), POST OpenAI fatorado em `_post_chat_openai` (compartilhado com Freellmapi), atribuição `X-OpenRouter-Title`/`HTTP-Referer` opcional, `.env.example` atualizado. **MCP permanece no backlog (ADR-001).** +11 testes (`tests/unit/test_llm_openrouter.py`); para ativar, o usuário coloca `OPENROUTER_API_KEY` no `.env`.
  - **Evidência:** suíte completa **928 passed, 0 failed** (297 s); `ruff check src tests` limpo; migração 0019 validada upgrade→downgrade→re-upgrade; reprodução real da geração com exit 0 e avisos explícitos.
- **Data da sessão (Fase 0 — reconciliação dos documentos do Chefinho/Coordenador):** **12/12/2026** — estudo de integração do Chefinho (coordenador pessoal) e reconciliação documental. Entregas:
  - `ROADMAP.md` trazido da branch `fix/auditoria-funcional` — visão de produto do Chefinho (widget flutuante, papéis Analista/Contraponto/Planejador/Executor como funções, contrato de comportamento crítico, referência técnica OpenBot com licença **PolyForm Noncommercial**: só conceitos, nunca código).
  - `docs/decisions/ADR-011-coordenador-de-estudos.md` + `docs/ROADMAP_ORGANIZADOR_ADAPTATIVO.md` trazidos da branch `docs/adr-011-coordenador-estudos`; `AGENTS.md` ampliado para as regras operacionais do agente (leitura obrigatória, política de status de ADR, condições de commit/push, paradas de segurança, congelamento 20/12/2026); `README.md` linka os documentos novos.
  - **Reconciliação de numeração:** ADR-011 = Coordenador de estudos (não memória de aprendizagem); a memória permanece ADR-009 — linha desatualizada deste arquivo corrigida, com nota no ROADMAP e no ADR-011.
  - **Status: PROPOSTO — não autoriza implementação.** Próxima etapa: Fase 1 (tick em dry-run + detectores determinísticos + tabelas `coordinator_*`) mediante aprovação explícita do ADR-011. Só documentação; nenhum código ou migration alterado.
- **Data da sessão (ADR-011 Fase 1 — Coordenador: detectores, tick e caixa de entrada):** **12/12/2026** — etapa 1 aprovada implementada (aprovação registrada no commit `1fadd1d`). Entregas:
  - Pacote `athenai.coordenador`: `models.py` (`coordinator_run`/`coordinator_proposal` com allowlists fechadas de tipo/nível/estado), `detectores.py` (4 detectores puros — revisões vencidas, blocos adiados, lacuna de perfil, edital novo — sobre retrato somente-leitura, evidências com origem/data/confiança/amostra), `tick.py` (trava única de execução, deduplicação por chave, fingerprint SHA-256 das evidências, reavaliação de pendentes, obsolescência, auditoria `coordenador_tick`, falha sempre registrada como `falhou` com erro sanitizado, dry-run sem nenhuma escrita), `cli.py` (`rodar [--dry-run] [--json]`, `caixa [--estado] [--json]`, mensagem limpa em vez de traceback).
  - Migration **`0023_coordinator`**: `down_revision` auditado = `0022_diagnostic_item_resposta_nullable` (cadeia real verificada por teste, nunca presumida); aditiva, sem backfill; `migrations/env.py` importa os novos modelos. **NÃO aplicada ao banco real** (exige autorização; `storage/athenai.db` segue em 0022).
  - GUI: página `/coordenador` (painel de saúde, propostas por estado com evidências e ação "não executada", botões **Rodar agora** e **dry-run**), 2 rotas POST, item de nav no `base.html`, template `coordenador.html` — camada fina via `run_cli`, a GUI nunca toca no banco.
  - Testes novos: `tests/unit/test_coordenador.py` (24), `tests/unit/test_gui_coordenador.py` (5), `tests/integration/test_migracao_coordenador.py` (4) = **33 novos**; cenários §10 do ADR-011 cobertos: 1, 2, 3, 8, 12, 14, 16, 17. **Suíte completa: 1004 passed, 0 failed**; `ruff` limpo em todo o escopo da etapa.
  - Validação funcional real (não só teste): migration + tick + caixa de ponta a ponta em banco temporário; GUI em 127.0.0.1:8000 — GET/POST `/coordenador` renderizam e, contra o banco real não migrado, exibem banner honesto `no such table` (nunca sucesso falso). Bug real pego nessa validação e corrigido (atributo em dict no modo texto do `caixa`), com teste de regressão.
  - **Pendências:** (1) autorização do usuário para `alembic upgrade head` no banco real (0023); (2) etapa 2 do ADR-011 (ações nível 1, pausa global) não iniciada; (3) F823 em `cli.py:3664` pertence ao trabalho paralelo de diagnóstico não commitado (import local sombreia o import de módulo) — não foi alterado aqui.

## Decisões do usuário (seção 18) — respondidas em 24/11/2026

| # | Pergunta | Decisão |
|---|---|---|
| 1 | Data da prova-alvo | **IBGE 03/2026 (Recenseador)** — prova em **31/01/2027** (oficial, item 10.1/Anexo IV); inscrições 06–25/11/2026 |
| 2 | Teto semanal de horas | **5 h/semana** → **10 h/semana** em 25/11/2026 (opção a) → **SEM TETO (horas ilimitadas)** em 27/11/2026, decisão do usuário |
| 3 | SO principal | **Linux Mint** (este) — reforça SQLite (ADR-002) |
| 4 | Cargos/órgãos iniciais | **Começar pelo edital IBGE 03/2026** |
| 5 | Fixtures reais | **IBGE 03/2026**, com extração esperada escrita **junto com o usuário** |
| 6 | Destino do Concursando | **Manter separado + importar por arquivo** → [ADR-003](decisions/ADR-003-banco-de-questoes-concursando.md) |
| 7 | Provedores/dados externos | **Só conteúdo público + Gemini free tier** (registrado em `.env.example`) |
| 8 | Cofre Obsidian + Telegram | Usuário vai informar vault e criar o bot — **pendente** (caminho, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `GEMINI_API_KEY`)

## Concluído nesta sessão (com evidência)

| Entrega | Evidência |
|---|---|
| Inspeção de ambiente | `uname`, `free -h`, `df -h`, `uv --version`, `python3 --version` — Linux Mint 22.3, i5-1235U, 7,5 GiB RAM (1,6 livres), 82 GB livres, Python 3.12.3, uv 0.13.7, Node 22.14, git 2.43, **sem Docker/Postgres** |
| Código existente lido, nada alterado | `monitor_concursos.py` (255 linhas: 3 fontes, estado em JSON, alertas zenity/notify-send/som/navegador, **sem Telegram**, SSL sem verificação); Concursando/ConcursoQuestões (React+Vite+**Supabase**, 17.698 questões em JSON — diverge da "FastAPI+SQLite" citada na seção 2.1) |
| Repositório localizado e clonado | `github.com/brenneralt/athenai` (2 commits, ADR-001 antigo da era v3.0) → clonado em `Documentos/Projeto Padrão/athenai`; clone antigo em `~/.gemini/antigravity/scratch/athenai` **não modificado** |
| Avaliação de viabilidade | Ver "Problemas e riscos" abaixo |
| Estrutura mínima (seção 7) | `src/athenai/__init__.py`, `tests/unit/`, `docs/decisions/`, `pyproject.toml`, `.python-version`, `.env.example`, `AGENTS.md`, `GEMINI.md` — só com conteúdo real, sem pastas vazias |
| `GEMINI.md` | Cópia integral da especificação v4.0 congelada (961 linhas, seções 0–19 + apêndices A–F) |
| `ARCHITECTURE.md`, `README.md` | Escritos e sincronizados com o que existe (README anterior era a especificação v3.0 e foi substituído) |
| ADR-001 (atualizado) | [`ADR-001-orquestracao-e-mcp.md`](decisions/ADR-001-orquestracao-e-mcp.md) — funções simples na Fase 1; LangGraph/Hermes/MCP só com PoC; substitui o ADR-001 antigo (renomeado por `git mv`) |
| ADR-002 | [`ADR-002-sqlite-vs-postgresql.md`](decisions/ADR-002-sqlite-vs-postgresql.md) — SQLite WAL+FTS5, gatilhos de migração medidos |
| Ambiente + teste trivial | `uv sync` → `.venv` com Python 3.12.3 do sistema; **`uv run pytest -q` → 2 passed in 0.01s** (importação do pacote + FTS5 operacional) |
| **Skill de orquestração `athenai-development-orchestrator`** | ✅ **criada em 29/11/2026** | `.opencode/skills/athenai-development-orchestrator/SKILL.md` com 4 subagentes (Orchestrator, Architect/Auditor, Developer, Independent Reviewer/Tester), flow Diagnóstico → Planejamento → Execução → Verificação → Correção → Relatório |
| **Correções de auditoria pós-Fase 3** | ✅ **concluídas em 29/11/2026** | 1) Overlay de listas em `revisao.py`: `obter_valor_final` agora aceita chaves com e sem sufixo `.valor` (compatibilidade retroativa); 2) Modelos verificados — contratos completos conforme GEMINI.md Apêndice B, sem campos faltando; 3) Biblioteca de editais: `listar_concursos` agora mostra órgão, cargos, banca, data da prova extraídos da `extracao.json` |
| **Integração Knowledge Engine ↔ Planejamento Reverso** | ✅ **concluída em 29/11/2026** | `src/athenai/contests/integracao_conhecimento.py` (novo módulo); `athenai plano --com-conhecimento`; validação completa com documento do edital: busca por disciplina/tópico, plano semanal com referências de material (chunk, página, snippet) |
| **Professor adaptativo (Fase 3b/4, GEMINI 10.4)** | ✅ **concluída em 29/11/2026** | Módulo `src/athenai/questions/teaching/` criado: `ProfessorContext`, `RespostaProfessor`, `gerar_explicacao` (nível 1 - demonstração com fontes), `gerar_pista_progresiva` (níveis 2-3 - pistas progressivas), `corrigir_com_feedback` (nível 5-6 - independente/avaliação com análise de erro), `estimar_dominio_habilidade` (taxa de acerto + confiança por volume de tentativas); 12 testes unitários em `tests/unit/questions/test_professor.py` passando; **Total 304 testes passando** (292 + 12 novos) |
| **Knowledge Graph (Fase 3b, GEMINI 5.8, seção 11)** | ✅ **concluída em 29/11/2026** | Módulo `src/athenai/questions/grafo.py` criado: `No`, `Aresta`, `KnowledgeGraph`, `construir_grafo` (disciplina/assunto/questão/erro_recorrente/conceito_fraco/material; arestas pertence_a, testa, tem_pre_requisito, similar_a, fraco_em, erro_em com origem/evidência/confiança/estado), `exportar_grafo_para_obsidian` (links `[[...]]`); CLI `athenai questoes grafo`; 18 testes unitários em `tests/unit/questions/test_grafo.py` passando; **Total 322 testes passando** (304 + 18 novos) |
| **Professor avançado (Fase 3b/4, GEMINI 10.4, 12)** | ✅ **concluída em 29/11/2026** | Módulo `src/athenai/questions/teaching/professor.py` expandido: `gerar_aula_estruturada` (teoria + exemplos + exercícios com fontes), `gerar_resolucao_guiada` (nível 4 - passo a passo), `propor_desafio_deliberado` (tentar_antes, variação, inversão, sem_pista — configuráveis, transparentes), `calcular_dependencia_ajuda` (taxa sem ajuda + tendência + recomendação por disciplina/assunto), `gerar_revisao_sm2` (integração SM-2 pendentes → nível "revisao"); novos tipos `AulaEstruturada`, `DesafioDeliberado`, `DependenciaAjuda`; CLI `athenai questoes professor {aula|guiada|desafio|dependencia}`; 11 novos testes unitários (23 total em `test_professor.py`); **Total 333 testes passando** (322 + 11 novos) |
| **GUI local — FastAPI + HTMX (ADR-005 §11)** | ✅ **concluída em 30/11/2026** | `gui/main.py` (rotas + `run_cli` → CLI como única fonte de verdade), 7 templates com nova identidade visual, `app.css`/`app.js` vanilla (reveal, contadores, barras, anel, gaveta, autosize do thread — delegados e com guarda `prefers-reduced-motion`), assets 100% locais em `static/vendor/` (**zero CDN**, testado), navegação utilizável **sem JS**, responsiva validada em 1440/1366/768/390 px; **Professor chat real** (`POST /professor/conversar` → `questions/teaching/chat.py` → FTS5 + Model Gateway; fontes só quando consultadas; sem provedor → erro com `base_url`; histórico de 12 rodadas client-side; fallback POST de página inteira sem JS); **25 novos testes** (`test_gui.py` + `test_professor_chat.py`) → **Total 358 testes passando** |
| **Correção de fixture que apagava o banco real** | ✅ **concluída em 30/11/2026** | `tests/unit/test_planejamento.py` (`db_session`) usava o banco real do projeto e rodava `Base.metadata.drop_all` ao final, reduzindo `storage/athenai.db` a 7 tabelas; agora usa `tmp_path` — banco real recriado com **36 tabelas** e dados zerados (estados vazios honestos na GUI) |
| **Atalho gráfico da GUI** | ✅ **concluída em 01/12/2026** | `scripts/athenai-gui.sh` (resolve o `.venv`, fixa `ATHENAI_DB_PATH`, `gui --abrir`) + `docs/athenai.svg`; registrado em `~/.local/share/applications/athenai-gui.desktop` (validado com `desktop-file-validate`) e `~/Desktop/athenai.desktop`; testado com `gtk-launch` → 200 |
| **Restauração do banco + busca do Professor** | ✅ **concluída em 01/12/2026** | 1) Banco restaurado de `storage/backups/athenai-20261129-211939.db` (íntegro, 34 tabelas) + `alembic upgrade head` (0007) — **edital IBGE com 775 chunks, extração e perfil de volta**; 2) 14 questões reimportadas da fixture; 3) **índice FTS órfão eliminado** (775 = 775); 4) defeito real: pergunta natural virava AND de todas as palavras (um "diz" fora da lista de stopwords zerava a busca) → `consulta_relaxada()` em `knowledge/search.py` com fallback em OR no `chat.py`; 4 testes novos → **362 testes passando**; 5) validação real: resposta do Professor **com fontes** (`edital_n_03_2026_1707078.pdf — Pág. 137–139`) |
| **Menções `@` no Professor (ADR-006 item 5)** | ✅ **implementada em 03/12/2026** | 1) Composer com autocomplete `@` na GUI (`professor.html`: `<select multiple>` + input hidden `fontes_json`, JS vanilla via `GET /api/fontes/buscar`); 2) `_resolver_fontes_json` em `gui/main.py`: valida e resolve tipos `document`/`notice_version`/`cargo_track` → `document_ids` (trilha: só posições `confirmadas` → `Position.notice_version_id` → documentos); 3) `professor conversar --document-ids` no CLI; 4) `search_chunks(document_ids=)`: filtro real no FTS5 — **defeito corrigido**: `IN :tuple` não é expandido pelo `text()` do SQLAlchemy (dava `near "?": syntax error`) → placeholders nomeados individuais; **semântica ADR-006**: `None` = acervo global, `[]` = seleção vazia → `[]` resultado, nunca fallback global; 5) `chat.conversar`: seleção vazia responde "Sem trechos na seleção…" sem LLM; consulta relaxada (OR) mantém o filtro de escopo; mensagem final distingue seleção de acervo; 6) testes: 11 unitários (`test_professor_fontes_json.py`) + 9 de integração (`test_professor_mencoes.py`) → **Total 471 testes passando** |
| **Histórico do chat persistente (GUI)** | ✅ **corrigido em 03/12/2026** | `localStorage` + evento `pageshow` (bfcache) restauram a conversa ao trocar de aba/recarregar; limite de 12 mensagens (ADR-005) mantido no armazenamento e no envio ao servidor. |
| **Importação de exportação JSON do Telegram Desktop (ADR-008)** | ✅ **entregue em 03/12/2026** | `knowledge/telegram_import.py`: parser do `result.json` → `Document` TXT por chat público + chunks FTS5; mídia PDF/TXT/MD via `ingest_file` com dedup por hash; links `t.me/...` coletados e listados (não seguidos); filtro por termos (padrão: `curso,apostila,material,edital,concurso,videoaula,pdf`); `--privados` para grupos privados; re-importação idempotente (upsert por caminho estável `storage/telegram/`). CLI `athenai conhecimento importar-telegram <pasta>` com flags `--termos`, `--privados`, `--sem-arquivos`, `--chunk`, `--sobreposicao`. 37 testes novos (25 unit + 12 integração). **Suíte completa: 508 passed**. |
| **ADR-007 Fase 7.4 — Professor ativo no chat** | ✅ **concluída em 03/12/2026** | `chat.conversar` em `src/athenai/questions/teaching/chat.py` modificado: parâmetro `professor_id` opcional; `_carregar_professor` busca professor ativo; usa `instrucoes_pedagogicas` (JSON com `system_prompt` + `regras`) como template do system prompt, renderizando variáveis `materia`, `profundidade`, `estilo_explicacao`; usa `limit_chunks` e `max_tokens` do professor na busca e montagem do contexto; mantém honestidade epistêmica (sem fallback global). CLI `athenai professor conversar --professor <id>` adicionado. GUI `/professor/conversar` passa `professor_id` do formulário e aceita menção `@Professor <id|nome>` no texto. Teste unitário atualizado (`test_professor_chat.py`). **Suíte completa: 508 testes passando**. |
| **ADR-007 Fase 7.5 — Histórico particionado por professor_id** | ✅ **concluída em 03/12/2026** | `professor.html` atualizado com seletor de professor ativo (dropdown carregado via `/professores/lista-ativos`); input hidden `professor_id` sincronizado no formulário; JavaScript implementa localStorage com chave `athenai_professor_chat_{professor_id}` (ou `athenai_professor_chat` para Professor Geral); `salvarHistorico()` persiste após cada resposta; `restaurarHistoricoNoDom()` carrega ao iniciar página e via `pageshow` (bfcache); ao trocar professor, histórico é salvo e novo carregado; endpoint `/professores/lista-ativos` adicionado no GUI. **Suíte completa: 508 testes passando**. |
| **ADR-007 Fase 7.6 — Testes de integração multi-professor** | ✅ **concluída em 03/12/2026** | Novo arquivo `tests/integration/test_professor_multi.py` com 13 testes cobrindo: `chat.conversar` com `professor_id` (template pedagógico renderizado com variáveis `{materia}`, `{profundidade}`, `{estilo_explicacao}`); `limit_chunks` e `max_tokens` do professor aplicados na busca; múltiplos professores com diferentes configs e escopos de busca; professor sem documentos vinculados retorna `sem_documentos`; professor inativo não é usado (prompt padrão); histórico particionado por `professor_id` (chaves localStorage); endpoint `/professores/lista-ativos`. **Suíte completa: 521 testes passando** (508 + 13 novos). |
| **ADR-007 Fase 7.7 — Migração Professor IBGE** | ✅ **concluída em 03/12/2026** | Migração `0011professor_ibge` criada: cria "Professor IBGE - Geral" (matéria = "Geral") se não existir; vincula todos os documentos existentes a este professor; opcionalmente cria professores por subject detectada nos tópicos do edital (quando a tabela `topic` tem `subject_name`). Migração idempotente — pode ser executada múltiplas vezes. Testada com banco real: 1 documento vinculado ao Professor IBGE - Geral. **Suíte completa: 521 testes passando**. |
| **ADR-007 Auditoria — Escopo do professor e interseção de fontes (Opção A)** | ✅ **concluída em 03/12/2026** | Problemas corrigidos: (1) o professor selecionado **não** restringia a busca aos documentos vinculados (busca continuava global) — `_carregar_professor` agora retorna `document_ids` e `chat.conversar` os usa como escopo padrão; (2) `_resolver_fontes_json` acumulava por união — agora: filtros (`professor`/`materia`/`notice_version`/`cargo_track`) são **interseccionados** e documentos individuais marcados são **união**, com `D_final = (∩ filtros) ∩ (∪ documentos)`; (3) interseção vazia responde `escopos_incompativeis`/`professor_sem_documentos` sem fallback global e sem LLM; (4) menção `@Professor` no texto tem prioridade sobre o seletor e é validada (id/nome inexistente ou inativo → erro explícito). ADR-007 atualizado com a regra formal. Testes: `tests/integration/test_professor_escopo.py` (14 cenários) + `TestSemanticaInterseccao` no unitário (5). **Suíte completa: 540 testes passando** (521 + 19). |
| **Ciclo de Estudos Adaptativo — Etapa 1 (ADR-010)** | ✅ **concluída em 06/12/2026** | **Auditoria (Etapa 0):** `planejamento.py` é cálculo puro em memória; `PreparationPlan`/`PlanBlock` só eram lidos, nunca criados; não existia nenhum modelo de sessão/estudo; `revisao.py` é revisão de edital (não de estudo). **Implementação:** modelos `StudyBlock`/`StudySession` + `PreparationPlan.bloco_atual_id`; migração `0012ciclo` (`down_revision=0011`, somente aditiva, com `downgrade`); serviço `contests/ciclo.py` (sequência por rodízio entre disciplinas, `proximo_bloco` determinístico, **interromper nunca avança**, pular com justificativa, tempo planejado × realizado separados); CLI `athenai ciclo iniciar|status|bloco-*|concluir` (`--json`); GUI `/ciclo` (rota + partial HTMX + item no menu). **Testes (28 novos):** `tests/unit/test_ciclo.py` (13 — cenários 1–6 e 15), `tests/integration/test_ciclo_cli.py` (11 — cenários 1, 2 e 17: migração real sobre dados legados em banco temporário, `PRAGMA foreign_key_check`, downgrade e regressão do planejamento reverso), 4 novos em `test_gui.py` (+`/ciclo` em `ROTAS` e `ORDEM_MENU`). **Banco real `storage/athenai.db` não foi tocado** (sem commit — aguardando autorização). **Suíte completa: 568 testes passando.** Documentação: [ADR-010](decisions/ADR-010-ciclo-de-estudos-adaptativo.md), `ARCHITECTURE.md` §8. **Pendências (não implementadas de propósito):** cenários 7–14 e 16 = Etapas 2 e 3; risco `DOMINIO_PADRAO = 0.5` em `planejamento.py` fica para a Etapa 3. |
| **Ciclo de Estudos Adaptativo — Etapa 2 (ADR-010)** | ✅ **concluída em 06/12/2026** | **Implementação:** migração `0013etapa2` (somente aditiva, `down_revision=0012ciclo`): `topic.estado_pedagogico` (default `novo`), `study_difficulty` (histórico ligado a bloco/sessão/tópico, nada apaga), `study_block.card_id` (FK `spaced_repetition_card` via `batch_alter_table` — SQLite não aceita FK em ALTER); serviço `_recomendar_reforco` (acrescenta `tipo="reforco"` no fim sem travar ciclo) e `sincronizar_revisoes` (reaproveita `obter_revisoes_pendentes`, idempotente por vigência); CLI `athenai ciclo dificuldade|revisoes`; GUI `POST /ciclo/dificuldade` e `/ciclo/revisoes`. **Testes (21 novos):** `tests/unit/test_ciclo.py` (+16, cenários 7–9), `tests/integration/test_ciclo_cli.py` (+4, `dificuldade`, `revisoes`, idempotência, exit 2 sem ciclo), `tests/unit/test_gui.py` (+1, rotas `/ciclo/dificuldade` e `/ciclo/revisoes`). **Banco real `storage/athenai.db` não foi tocado** (sem commit — aguardando autorização). **Suíte completa: 589 testes passando.** Documentação: [ADR-010](decisions/ADR-010-ciclo-de-estudos-adaptativo.md) §5, `ARCHITECTURE.md` §8. **Pendências (não implementadas de propósito):** cenários 10–14 e 16 = Etapa 3; risco `DOMINIO_PADRAO = 0.5` em `planejamento.py` fica para a Etapa 3. |

## Estabilização dos fluxos existentes — Fases 0–7 (07/12/2026)

Objetivo da sessão: fazer o que já existe funcionar de ponta a ponta pela GUI, sem novos módulos. **Banco real não foi tocado em nenhum teste**; todos os E2E usaram bancos temporários em `/tmp/opencode/`.

| Fase | Entrega | Evidência |
|---|---|---|
| **0 — Proteção** | Nada destruído: sem reset/clean/stash, sem commit/push, sem migration no banco real, sem exibir `.env`/credenciais, sem refatorações amplas | branch `main`, HEAD `112d714`, 15+ arquivos modificados preservados + 2 migrations untracked; banco real `0014etapa2_estado_nao_avaliado`, `integrity_check: ok` |
| **1(a) — Extração honesta** | `extracao_estado = "falhou"` persistido nos dois caminhos de falha (`editais/servico.py` com `logger.warning` + auditoria `edital_extracao_falhou` + commit após rollback; `cli.py` idem); retry liberado em `falhou` (só `conferido` bloqueia) sem duplicar (SHA-256); chips + botão "Tentar extração novamente" na GUI; motivo vai para auditoria, nunca cru ao aluno | testes novos: `test_editais_servico.py` 10 passed, `test_cli_edital.py` + `test_gui_editais.py` 26 passed; E2E cenário B (9 verificações) |
| **1(b) — Limite do prompt medido** | Extração estruturada do IBGE v25 numérica: 507.810 chars ≈ 145k tokens numa única chamada; lotes de ~30 páginas (5 chamadas + merge) **não implementados** — exige provedor disponível e é escopo novo | registrado como item 7 em "Problemas conhecidos e riscos" |
| **1(c) — OCR local no acervo** | `ocr_paginas_pdf()` em `knowledge/ingestion.py` via PyMuPDF `get_textpage_ocr(dpi=200)` + Tesseract 5.3.4 **já instalado** (zero dependência nova, nunca serviço externo); `extract_text` usa OCR só com < 100 chars de texto; falha → `logger.warning` com motivo + `DocumentStatus.ERROR` honesto | E2E PDF escaneado sintético: `status=READY, chunks=10, chars=7480` em 6,1 s, busca FTS5 com `<mark>` e página correta, reingestão deduplica; 4 testes novos em `test_knowledge_fase3.py` (40 no arquivo, 0 skip); medições: dpi=150 → 1,96 s/pág, dpi=200 → 2,13 s/pág (144 págs ≈ 283–307 s) |
| **2 — Busca FTS5 amigável** | Sanitização em `knowledge/search.py` com candidatos em cascata; falha de busca → `logger.warning("… etapa: busca FTS5")` + mensagem com motivo + ação; `sem_documentos` com motivo + ação de recuperação | 11 + 4 testes novos; E2E cenário A/F (`consultou_documentos: True`, `fontes: 1`) |
| **3 — Questões sem IDs técnicos** | CLI `questoes listar\|tentativas --json` monta rótulos (`_rotulo_questao`); GUI usa IDs só como `value` de `<select>`; importador aceita envelope `{"banca":…, "questoes":[…]}` | página real porta 8000 sem placeholder de ID; E2E cenário D (14 questões, rótulos `Disciplina · assunto — banca`) |
| **4 — Botão de trilha** | `hx-get="/trilhas/_form-criar"` + `hx-target="#criar-trilha"` (modal inexistente removido), POST normal | testes `test_gui_trilhas` |
| **5 — Hierarquia da lista de editais** | `_editais_lista.html` agrupa por `chave`: versão mais recente em destaque (`vN de M`), versões anteriores recuadas com estado, chip "M versões"; contagem do topo usa chaves únicas | testes novos `test_lista_agrupa_versoes_repetidas_do_mesmo_edital` |
| **5b — Timeout amigável** | `run_cli(..., etapa=)` devolve "Tempo esgotado na {etapa}: … Motivo nos logs … nada é duplicado (idempotência por SHA-256)" em vez de `Timeout (300s)` cru; `etapa=` passada em upload e `/editais/{chave}/extrair` | teste `test_timeout_do_cli_vira_mensagem_amigável_com_etapa` + asserção de `etapa` no upload |
| **6 — E2E cenários A–F** | `/tmp/opencode/athenai_fase6/e2e_fase6.py` contra 2 bancos temporários + GUI HTTP real (porta 8017): A) edital → acervo → busca → Professor com fontes; B) extração sem provedor → `falhou` + auditoria → retry sem duplicar; C) escaneado → OCR → indexação; D) questões → rótulos → tentativa; E) trilha criada com alerta de sucesso via POST real; F) falhas amigáveis (timeout com etapa, acervo vazio com motivo + ação) | **39/39 verificações OK, exit=0**; correção feita durante a Fase 6: `_mensagem_de_falha` do Professor (`status=erro`) agora traz etapa + ação de recuperação e `logger.warning` com o motivo (`chat.py`) |
| **7 — Relatório** | Este documento (Apêndice E) | — |

**Suíte completa após a Fase 6:** `uv run pytest -q` → **639 passed, 0 failed, 0 skips** (exit=0). Artefato conhecido e tratado: o `fileConfig` do Alembic (`disable_existing_loggers=True`) desliga loggers em sessões de teste — os testes de log reabilitam o logger no próprio teste.

## Plano de estabilização aplicado — 4 correções de uso real (08/12/2026)

Mesma filosofia da Fases 0–7: fazer o que existe funcionar de ponta a ponta pela GUI, sem módulos novos e sem tocar no banco real (E2E em cópia em `/tmp/opencode/athenai_e2e/`). Nenhum commit — tudo continua uncommitted no branch `main`.

| Item | Entrega | Evidência |
|---|---|---|
| **1 — Versão utilizável do edital** | `buscar_versao_util(db, chave, versao, exigir_posicoes=)` em `contests/edital.py` (com `_tem_posicoes`): prioriza versão exata → `conferido` **com `Position` materializada** → `conferido` → `extraido` → mais recente com estado honesto; `melhor_versao_util()` para o `resumo` (nunca cai no duplicado pendente). Usado em `cmd_plano`, `cmd_elegibilidade`, `cmd_disciplinas_listar`, `cmd_compatibilidade`, `_obter_composicao_edital` (simulado) e `ciclo.posicoes_do_edital` | **7 testes novos** em `tests/unit/test_versao_util.py`; E2E na cópia: `resumo` → `ibge-03-2026 v11 conferido` (não v25/`ibge-2026`), `plano` → "Usando v11 (conferido) — a mais recente (v25) está pendente" + plano do Recenseador, `disciplinas` → 3 disciplinas da v11, `compatibilidade` → Recenseador 48/100, `ciclo status` → "Cargo disponível: ibge-03-2026 — Recenseador", `simulado gerar` → composição resolvida (falha honesta por questões insuficientes: 8 vs 15) |
| **1(b) — Correção do import de elegibilidade** | `cmd_elegibilidade` importava `contests.elegibilidade` (typo — o módulo é `eligibilidade.py`) e morria com `ImportError`; corrigido | teste de regressão `test_cmd_elegibilidade_importa_o_modulo_correto`; E2E: `athenai elegibilidade ibge-03-2026` → "Posição 1: INDETERMINADO" com 3 requisitos honestos (dado ausente no perfil) |
| **2 — Formulário de trilha** | Container `#criar-trilha` limpo (sem `hx-get`), gatilho só no botão "Nova Trilha"; POST normal | E2E GET `/trilhas` na cópia: `hx-get` único + container vazio; `test_gui_trilhas` |
| **3 — Markdown do Professor no servidor** | `renderizar_markdown()` escapa HTML **antes** de qualquer transformação e devolve `Markup` (Jinja não re-escapa — sem `|safe`); suporta h1–h6, negrito/itálico, código inline e em bloco (``` extraído antes do laço), listas ordenadas/não ordenadas, citação e links http/https (aspas escapadas no atributo; `javascript:` fica texto); `renderizar_com_rollback` nunca lança. CSS de `h1–h6`, `blockquote`, `pre`, `a` em `app.css` (`msg-corpo` virou `white-space: normal`) | **10 testes novos** em `tests/unit/test_gui_markdown.py` + **2 testes** de renderização na conversa em `test_gui.py`; E2E: resposta com `**negrito**` → `<strong>` real, `<script>` → `&lt;script&gt;` |
| **3(b) — Histórico do Professor (localStorage)** | `salvarHistorico` guarda também o HTML renderizado (`renderado: true`); `restaurarHistoricoNoDom` usa o HTML do servidor quando existe e **escapa** o texto antigo (`escaparTexto`) — eliminado o `innerHTML` com texto cru (XSS armazenado via resposta do modelo); rótulo do autocomplete via `textContent` | teste `test_professor_historico_restaura_escapando_e_nao_injeta_html`; E2E GET `/professor` na cópia |
| **4 — Professor: dedupe, contexto e multi-disciplina** | `_deduplicar_chunks` (mesmo PDF indexado 2× não gasta o orçamento); orçamento de contexto **separado** de `max_tokens` (`_orcamento_contexto`: 1 token ≈ 4 chars, piso 4000 / teto 16000 — antes `max_chars=max_tokens` cortava o contexto em 3000 chars, e 500 "tokens" viravam 500 chars); 3ª tentativa de busca incluindo disciplina/assunto na consulta relaxada (mesmo escopo `document_ids`); nome de arquivo longo (SHA-256) truncado na citação | **6 testes novos** em `test_professor_chat.py` (dedupe ×2, orçamento ×1, contexto ×1, busca multi-disciplina ×1, sem-disciplina ×1) |
| **5 — Acervo por chave** | `_agregar_acervo_por_chave()` em `cmd_edital_listar --json`: prioridade `indexado` > `pendente` > `falhou` > `ausente`, desempate por nº de trechos; template usa `acervo_chave` | **3 testes novos** (2 puros + 1 integração com `Document` na v1); E2E na cópia: v25 pendente → `acervo_chave: indexado 775` (o próprio continua `ausente`), duplicado `ibge-2026` mantém 772 separado |
| **6 — Botão Extrair na lista** | Linha `pendente`/`falhou` ganha `hx-post="/editais/{chave}/extrair"` com resposta no container da própria linha (`hx-target="#extrair-{chave}"`) + indicador HTMX; `conferido`/`extraído` não têm botão | **2 testes novos** em `test_gui_editais.py`; E2E GET `/editais` na cópia: botão presente com target correto |
| **7 — Plano sem versão cravada** | Campo `versao` do formulário fica em branco ("em branco = melhor versão utilizável"); `POST /plano/gerar` aceita versão vazia (`str`, sem `--versao`) e passa `--versao` só quando preenchida | **4 testes novos** em `test_gui.py`; E2E: `<input name="versao" value="">` e POST sem versão → `["plano", "ibge-03-2026"]` |

**Suíte completa após o plano:** `pytest -p no:cacheprovider` → **675 passed, 0 failed** (exit=0, 88 s; artefato `/tmp/opencode/suite_plano_final.txt`). Testes: 639 + 36 novos. **E2E na cópia do banco real** (`/tmp/opencode/athenai_e2e/`, `integrity_check: ok`): CLI `resumo`/`plano`/`elegibilidade`/`disciplinas`/`compatibilidade`/`ciclo status`/`simulado gerar`/`edital listar --json` + GUI HTTP real (porta 8010) nas páginas `/plano`, `/plano/gerar`, `/editais`, `/trilhas`, `/professor` — todos os itens acima verificados. GUI real reiniciada no ar em `127.0.0.1:8000` com o código novo.

**Decisões registradas nesta rodada (reversíveis):** (a) `max_tokens` do professor passa a orçar o **contexto** convertido em chars (o `ModelGateway.gerar` não expõe limite de saída) — se depois quiser limite de resposta real, é mudança de API do gateway; (b) acervo da lista = melhor estado **por chave** (o acervo da versão segue disponível em `edital mostrar`); (c) `_escape_html` mantém apóstrofo literal (comportamento original das saídas do CLI); aspas são escapadas só onde viram atributo (link do Markdown).

## Correção do timeout da extração de edital (09/12/2026)

**Sintoma (GUI):** botão "Extrair estrutura"/"Tentar extração novamente" → `falhou (exit 3)` com "freellmapi/auto: falha de rede/timeout em http://127.0.0.1:31415/v1: timed out".

**Diagnóstico medido (cópia do banco em `/tmp/opencode/athenai_e2e/`, nada gravado):**
- freellmapi **no ar e funcionando**: `GET /v1/models` → 401 (exige chave, normal); chat trivial → resposta em **1,6 s**.
- Extração real da v11 (prompt 7.735 chars): freellmapi respondeu em **108,8 s** (2.821 tokens in / 2.994 out) — mas o `ModelGateway` tinha **timeout fixo de 30 s** → sempre `timed out`. A mensagem de "falha de rede" era só a tradução do timeout do urllib.
- Rota Gemini falha porque `GEMINI_API_KEY` está vazia (esperado) — todo cai no freellmapi.

**Correção (item A, escolhido pelo usuário):** `Rota` ganhou `timeout_s: float | None` (None = usa o do gateway); `rotas_padrao()` passou a definir a tarefa `edital_analyzer` com **300 s** (gemini e freellmapi); `gateway.gerar` usa o timeout da rota quando definido. As demais tarefas seguem com 30 s.

**Evidência:**
- **3 testes novos** em `tests/unit/test_llm_gateway.py` (timeout da rota sobrescreve o do gateway; rota sem timeout usa o do gateway; `rotas_padrao` dá 300 s ao `edital_analyzer` e mantém 30 s no `default`).
- **E2E real:** extração da v11 completa em **161,9 s via freellmapi/auto**, JSON válido (órgão IBGE extraído, `alertas=[]`, nada gravado).
- **Suíte completa:** `pytest -p no:cacheprovider` → **678 passed, 0 failed** (exit=0; artefato `/tmp/opencode/suite_timeout.txt`). GUI reiniciada em `127.0.0.1:8000` (health 200).

**Limitação honesta (item 7 segue pendente):** o edital real **v25 (144 págs, 507.828 chars ≈ 127 mil tokens de entrada)** e o duplicado `ibge-2026 v1` (122 mil tokens) **não cabem numa chamada só** — nem com timeout maior. A extração deles continua pendente de **batching por páginas** (escopo novo, fora do aprovado). As versões v1–v24 têm texto quase vazio (94–312 chars) e extrairiam pouco conteúdo.

## Configuração: salvar chave Gemini no .env e validar (09/12/2026)

**Sintomas (GUI):** (1) usuário colou a chave Gemini em Configuração → "Testar Configurações" devolvia só "chave fornecida (validação real requer chamada API)" e **nada era persistido** — a extração seguia com `GEMINI_API_KEY não configurada`; (2) extração via freellmapi → **HTTP 502** do roteador local: "All 2 routed attempt(s) failed with upstream provider errors (timeout x2)" — upstream não aguenta o prompt gigante (v25/ibge-2026 ≈ 122–127 mil tokens).

**Diagnóstico da chave colada:** validação real com a chave do screenshot → **HTTP 401 `API key not valid`** (`ACCESS_TOKEN_TYPE_UNSUPPORTED`) — não era chave de Gemini (formato `AQ.Ab8...`; chave Gemini é `AIza...`).

**Correções:**
- **`salvar_env_var(path, chave, valor)` em `core/config.py`:** grava/atualiza `CHAVE=valor` no `.env` preservando comentários, ordem e outras chaves; nunca duplica a linha; permissão **0600**.
- **`POST /config/salvar` na GUI:** salva `GEMINI_API_KEY` no `.env` (raiz do projeto), aplica em `os.environ` (o `run_cli` copia o ambiente → extração enxerga na hora, sem reiniciar) e **valida com chamada real mínima** ao `gemini-2.5-flash` ("Responda apenas: ok", 20 s) via `_validar_gemini` — devolve "chave válida — … respondeu em X s" ou "chave recusada pelo Gemini: <motivo exato>". A resposta **nunca ecoa a chave**.
- **`config.html`:** botão "Salvar Gemini no .env e testar" + textos explicando o que persiste e o que não; "Testar Configurações" continua só testando.

**Evidência:** **4 testes novos** em `tests/unit/test_config.py` (cria com 0600, atualiza preservando, adiciona no fim, remove duplicatas) + **4 testes novos** em `tests/unit/test_gui.py` (persiste e valida sem ecoar a chave, sem chave avisa, recusa mostra o motivo, validador nunca lança). **Suíte completa: 686 passed, 0 failed** (exit=0; artefato `/tmp/opencode/suite_config.txt`). GUI reiniciada em `127.0.0.1:8000` com o botão novo.

**Pendente do usuário:** colar chave Gemini **válida** (`AIza...` do https://aistudio.google.com/apikey) em Configuração → "Salvar Gemini no .env e testar"; depois testar a extração da **v25** pela rota Gemini (janela de 1M de tokens pode aceitar o edital inteiro numa chamada — se aceitar, o batching fica para depois; se não, segue como item 7).

### Chave válida + modelo da extração (09/12/2026 — tarde)

**Chave:** a segunda chave do usuário (`AQ.Ab8...`) passou na autenticação (erro mudou de 401 para 404) — **mas `gemini-2.5-flash` não existe mais para contas novas**. Teste de modelos: `gemini-3.5-flash-lite` (1,8 s) e `gemini-3.5-flash` (2,1 s) funcionam; `2.5-flash`/`2.5-flash-lite` → 404; `3.1-flash-lite`/`3.8-flash` → 503. Salvos no `.env` via `salvar_env_var`: `GEMINI_API_KEY` + `ATHENAI_GEMINI_MODELO=gemini-3.5-flash` (permissão 0600; CLI lê no subprocesso, sem reiniciar).

**Extração da v25 (edital real, 144 págs, 507.828 chars = 270.544 tokens medidos):**

| Rota/modelo | Resultado |
|---|---|
| `gemini-3.5-flash` | 503 "high demand" (1× após 243 s), depois **429 quota** no prompt grande; chamadas pequenas/médias OK |
| `freellmapi/auto` | 502 "2 routed attempt(s) failed (timeout ×2)" — upstream não aguenta |
| **`gemini-3.5-flash-lite`** | **OK em 11,7 s e 15,0 s (2×), JSON validado, `alertas=[]`** |

**Correção aplicada:** `modelo_extracao()` em `gateway.py` (env `ATHENAI_GEMINI_MODELO_EXTRACAO`, padrão `gemini-3.5-flash-lite`) usado pela rota `edital_analyzer` (gemini lite + freellmapi fallback, 300 s cada). **2 testes novos/atualizados** em `test_llm_gateway.py` (rota usa o lite; variável sobrescreve). **Suíte: 687 passed, 0 failed** (exit=0; artefato `/tmp/opencode/suite_gemini.txt`). GUI reiniciada: `GEMINI_API_KEY: presente`.

**Limitações honestas:** (a) plano gratuito tem cota de tokens/**minuto** — cada extração de edital inteiro consome ~270k tokens; clicar "Tentar extração novamente" logo após outro pode dar **429** → esperar ~1 minuto e repetir (é seguro, nada duplica); (b) o freellmapi-desk morreu no reinício do servidor e voltou sozinho depois — se a porta 31415 estiver fechada, a rota fallback falha (o Gemini resolve sozinho); (c) qualidade do lite: schema validado 2× sem alertas, mas a **revisão humana** (`edital revisar` → `conferido`) continua obrigatória antes de usar a composição.

## Auditoria funcional consolidada — Professor, Questões, Simulados, Trilhas (09/12/2026)

**Escopo:** primeira auditoria real do produto, em 3 fases com delegação automática (Explore → QA → Build) + verificação complementar do bloqueio da v25. **Somente leitura:** nenhum código, banco ou migration alterado; nenhum commit; **banco real `storage/athenai.db` não foi acessado para escrita** (as leituras de dados usaram a cópia `/tmp/opencode/athenai_e2e/athenai.db` em modo `ro`). Nenhuma correção foi implementada — este registro é a Fase 3 (Documentos).

**Evidência de teste:** suíte completa `.venv/bin/python -m pytest -p no:cacheprovider` → **687 passed, 0 failed, 0 errors** em 213,67 s (exit=0; artefato `/tmp/opencode/auditoria_qa_suit.txt`). Os testes usam bancos temporários — nenhum tocou no banco real.

### O que foi validado vs. o que só "parece" (achado central)

- **Validado de verdade (ORM real em banco temporário, FTS5 real):** serviço do Professor (chat, escopo ADR-007, 4 estados honestos, `llm_usage`), Questões (importador, tentativas, SM-2, desempenho, grafo, pipeline completo), Simulados **no nível serviço** (fluxo gerar→iniciar→responder→concluir→relatório com asserts numéricos), Trilhas **no nível CLI** (22 testes via `main()` com migrations alembic).
- **Lacuna sistemática:** **nenhum dos 4 módulos tem teste E2E GUI→CLI→serviço→persistência** — todos os fixtures de GUI substituem `run_cli` por falso; a fronteira subprocesso nunca é testada (T1).
- **Simulados é o módulo mais fraco em cobertura:** CLI `athenai simulado *` com **zero** testes `main([...])`, 5 POSTs da GUI sem teste (T2). **Trilhas tem 6 testes fracos** que passariam se a feature fosse apagada (`status in [200,422]`, `try/except: pass`) (T4).
- Rotas sem teste além de smoke: CRUD de professores, 4 POSTs de questões, `/api/fontes/buscar`, 2 rotas de posições de trilhas (T3).

### Bugs de uso real confirmados no código (nenhum corrigido ainda)

| ID | Sev. | Achado | Local |
|----|------|--------|-------|
| B1 | alto | `PULEI` maiúsculo rejeitado no simulado (CLI faz `.upper()`, serviço só aceita `"pulei"`; placeholder/help incentivam o erro) | `cli.py:2770`, `simulados.py:271` |
| B2 | alto | `hx-target="#listaProfessores"` inexistente no detalhe do professor → vincular/desvincular doc não atualiza nada | `professor_detalhe.html:93,118` |
| B3 | alto | Botão "adicionar posição" das Trilhas **sem handler JS** (só remover funciona) | `trilhas.html:146,233` |
| B4 | médio | Filtro `materia_filtro` enviado mas sempre ignorado | `main.py:1691–1704` |
| B5 | médio | `/config/testar` ecoa "validação real requer chamada API" embora `_validar_gemini` real exista | `main.py:1614` vs `1621–1641` |
| B6 | médio | `concluir_simulado` não atômico (commit antes do espelhamento de `Attempt`s) | `simulados.py:346,350,362` |
| B7 | médio | Diagnóstico com amostra insuficiente gera `pass` silencioso (viola estados honestos) | `tentativas.py:452–454` |
| B8 | médio | 7 partials órfãos de trilha chamam rotas inexistentes (`/api/posicoes`, URL com id) | `_trilhas_buscar_posicoes.html:51,82` |
| B9/B10 | médio/baixo | `/questoes/revisao` descarta flags (só lista); importador de questões com fixture hardcoded | `main.py:981`, `questoes.html:25` |

**Stubs declarados:** `diagnostico --continuar` só imprime "implementar" (`cli.py:2950`); estado `arquivado` do simulado inalcançável; `arquivadas='only'` não implementado; `questoes professor` com edital hardcoded `ibge-03-2026` + `buscar_fn=None`.

### Correção do diagnóstico da v25 (importante — corrige o relatório da Fase 2)

O Build classificou X1 (edital v25 sem `conferido`) como bloqueante de Simulados **e** Diagnóstico. **A verificação na cópia do banco mostrou que isso é parcialmente errado:**

- **Simulados, Plano, Ciclo, elegibilidade, disciplinas e compatibilidade NÃO estão bloqueados:** usam `buscar_versao_util(exigir_posicoes=True)` (`edital.py:212`), que aceita `conferido` **ou** `extraido` com `Position` — e a **v11** (`conferido`, 1 Position "Recenseador", 3 disciplinas/60 questões, 3 requirements) satisfaz tudo. O resolvedor já escolhe v11 e ignora a v18 (`conferido` sem cargos). **Essas funcionalidades funcionam hoje, mas com a v11 antiga — o conteúdo novo da v25 (144 págs) está inutilizado.**
- **O bloqueio real é restrito a dois casos:** (1) **Diagnóstico** — `iniciar_diagnostico` (`tentativas.py:411–417`) pega a versão **mais recente** da chave (v25) e exige `conferido` estrito, **não usa o resolvedor** → bloqueado mesmo existindo a v11; (2) qualquer operação explícita com `--versao 25`.
- **Duplicado:** `ibge-2026` v1 (id 31, 143 págs, `falhou`, sem hash duplicado) — nunca extraído; decisão segue: ocultar/ignorar, nunca apagar.

**Estado da v25 — NÃO CONFIRMADO (cópia desatualizada):** a cópia consultada foi criada às **10:42** de 09/12, enquanto o banco real foi modificado às **12:55** (após o clique do usuário na GUI). Na cópia a v25 está `falhou` (eventos de 08/12: chave não configurada / freellmapi caído), **sem extração gravada**. O screenshot da sessão anterior mostrou "estado: extraido" seguido de erro 429 numa segunda tentativa — **o estado atual (`extraido` ou `falhou`) não foi verificado**, porque a regra desta auditoria era usar só a cópia. **Antes de qualquer ação sobre a v25, confirmar o estado no banco real (leitura).**

**Operações necessárias para tornar a v25 utilizável (NÃO executadas):** 1) confirmar estado real; 2) se `falhou`, re-extrair **uma vez** (retry seguro, não duplica — `servico.py:227–233`; cota Gemini: esperar ~1 min se 429); 3) revisão humana campo a campo → `--finalizar` (= `conferido` + materializa Positions, `revisao.py:551–576`); 4) não tocar no duplicado. Efeito automático esperado: o resolvedor prefere a v25 (mais recente com cargos) → Diagnóstico destravado e Plano/Simulados/Ciclo migram para o conteúdo novo.

### Ordem recomendada de implementação (Build — aguardando aprovação)

- **Lote 1 (pequeno, uso real, cada um com seu teste):** X1 conferência da v25 → B1 PULLEI (normalizar no serviço) → B2 hx-target → B3 botão de trilha → B5 `/config/testar` → B4 `materia_filtro`.
- **Lote 2 (integridade/honestidade):** B6 atômico, B7 aviso de amostra, I1 `diagnostico --continuar`, decisões pontuais (B8 partials órfãos, I2/I3 arquivados).
- **Lote 3 (cobertura):** T2 CLI/GUI de simulados → T3 rotas sem teste → T4 endurecer 6 testes fracos → T5 caminhos de erro → **T1 E2E por último** (depende de rotas estáveis + B1 + provedor falso, sem cota).
- **Lote 4 (com aprovação):** U1 simulado com navegação questão-a-questão, I5/I6 `questoes professor`, U3 GUI de diagnóstico.
- **Riscos ao corrigir:** contrato `ROTAS`/`ROTAS_POST`/`ORDEM_MENU` em `test_gui.py` (linhas 29–41/44–46/48–59); working tree sujo (~30 arquivos — commits pequenos e separados, por cima do que já existe); nunca sobrescrever `conferido` nem tocar no duplicado; cota Gemini (429) em qualquer validação real.

**Artefatos (fora do repositório):** `/tmp/opencode/auditoria_explore.md`, `auditoria_qa.md`, `auditoria_mapeamento2.md`, `auditoria_build.md`, `auditoria_edital_v25.md`, `auditoria_qa_suit.txt`.

## Em andamento

- **Fase 4 — Empacotamento, executável standalone, métricas finais de performance, documentação (GEMINI 13, 14.5, 14.6):** ✅ **CONCLUÍDA (29/11/2026)**
- **Lote 4 da auditoria funcional (I5/I6, U1, U3):** ✅ **CONCLUÍDO (09/12/2026)** — branch `fix/auditoria-funcional` (HEAD `9bab220`, 8 commits à frente de `main` `e271bd0`). 3 commits do Lote 4: I5/I6 (`4e27516`), U1 (CLI + GUI simulado item), U3 (CLI + GUI diagnóstico item). **767 testes totais passam. Push realizado na `fix/auditoria-funcional`.**
  - ✅ **Configuração de build (`pyproject.toml`):** `hatchling` como backend, entry point `athenai = athenai.cli:app`, extra `build` com `pyinstaller`
  - ✅ **Spec PyInstaller (`athenai.spec`):** hidden-imports para todos os módulos internos, datas (migrations, fixtures), `exclude` para reduzir tamanho (matplotlib, numpy, pandas, etc.)
  - ✅ **Script de build (`scripts/build_executable.py`):** compila, verifica execução (`--help`, subcomandos), mede tamanho
  - ✅ **Executável standalone gerado:** `dist/athenai` (~40 MB), todos os subcomandos funcionam
  - ✅ **Benchmark suite (`src/athenai/core/benchmark.py`):** 7 benchmarks cobrindo inicialização DB/memória, importação JSON (14 questões), busca FTS5, planejamento reverso, construção do grafo de conhecimento, estimativa de domínio do professor, simulado completo (geração + execução + conclusão)
  - ✅ **Resultados salvos em `benchmark_results.json`:** 7/7 sucessos, tempo total 0.15s, pico de memória 3.3 MB

- **Fase 2 — Banco de questões, tentativas, análise de erros, revisão espaçada, desempenho, diagnóstico e simulados (GEMINI 10.1–10.4):** ✅ **CONCLUÍDA**
  - ✅ **Modelos e Migração 0005:** `Question`, `Attempt`, `ErrorAnalysis`, `SpacedRepetitionCard`, `DiagnosticSession`, `DiagnosticItem`, `ExamStage`, `PreparationPlan`, `PlanBlock` — `uv run alembic current` → `b5285441d506 (head)`
  - ✅ **Importador JSON:** `importar_questoes_json` (origem "importado", defaults, deduplicação por enunciado+gabarito+disciplina+assunto)
  - ✅ **Regras de negócio:** `registrar_tentativa`, `registrar_causa_erro`, SM-2 simplificado, desempenho por assunto/disciplina/banca, diagnóstico de entrada
  - ✅ **CLI Fase 2:** `athenai questoes importar|responder|erro|revisao|desempenho` e `athenai diagnostico`
  - ✅ **Testes Fase 2:** 32 testes unitários + 6 testes de integração passando (total 241)
  - ✅ **Fixtures reais:** `tests/fixtures/questoes_ibge_recenseador_2026.json` (14 questões do IBGE Recenseador 2026)
  - ✅ **Simulados (GEMINI 10.4) — concluído em 29/11/2026:**
    - **Modelos e Migração 0007:** `Simulado`, `SimuladoItem` — `uv run alembic current` → `9fdf554d5554 (head)`
    - **Lógica em `src/athenai/questions/simulados.py`:** `gerar_simulado` (seleção por edital/disciplinas, balanceamento, embaralhamento com seed), `iniciar_simulado`, `responder_item_simulado`, `concluir_simulado` (agregados + registro de tentativas no nível "avaliacao"), `gerar_relatorio_simulado` (por disciplina/assunto, nota ponderada), `listar_simulados`
    - **CLI:** `athenai simulado gerar|iniciar|responder|concluir|relatorio|listar`
    - **9 testes de integração** em `tests/integration/test_simulados_fase2.py` passando
    - **Total 286 testes passando** (277 originais + 9 novos)
  - ✅ **Planejamento reverso Fase 2 — integração com banco de questões/desempenho (concluído em 29/11/2026):**
    - **`_buscar_dominio_por_disciplina` implementada em `src/athenai/contests/planejamento.py`:** combina sessões de diagnóstico concluídas (`DiagnosticItem`) com desempenho contínuo de tentativas independentes/avaliação (`Attempt`)
    - **Lógica de combinação:** diagnóstico tem peso maior (evidência direta do edital-alvo); tentativas ponderadas pela amostra (peso máx. 2); média ponderada quando ambos existem
    - **Filtros:** apenas tentativas com nível "independente" ou "avaliacao"; amostra mínima de 3 questões
    - **6 testes de integração** em `tests/unit/test_planejamento.py::TestBuscarDominioPorDisciplina` passando
    - **Total 292 testes passando** (286 + 6 novos)

- **Fase 3 — Knowledge Engine: ingestão, chunking, busca FTS5, Q&A com citações (GEMINI 14.4):** ✅ **CONCLUÍDA**
  - ✅ **Modelos e Migração 0006:** `Document`, `DocumentChunk`, `KnowledgeSource` + tabela virtual FTS5 `document_chunk_fts` com triggers de sincronização automática — `uv run alembic current` → `596a2416cc87 (head)`
  - ✅ **Ingestão e Chunking:** `ingest_file` / `ingest_directory` (PDF via PyMuPDF, TXT, MD), chunking por frases com sobreposição, hash SHA-256 para idempotência
  - ✅ **Busca FTS5:** `search_chunks` com operadores AND/OR/NOT/phrase/prefix, filtros por oportunidade/edital/documento/páginas, ranking BM25 nativo, snippet com destaque
  - ✅ **Q&A com Citações:** `ask_question` via Model Gateway (fallback sem LLM real), citações com snippet, página, documento
  - ✅ **CLI Fase 3:** `athenai conhecimento importar|listar|mostrar|remover|buscar|perguntar|reindexar` integrado ao CLI principal
  - ✅ **Testes Fase 3:** 21 testes unitários + 8 testes de integração passando (total 270)
  - ✅ **Integração Knowledge Engine ↔ Planejamento Reverso (GEMINI 14.5):** ✅ **CONCLUÍDA em 29/11/2026**
    - ✅ Módulo `integracao_conhecimento.py` criado: `buscar_materiais_por_disciplina`, `enriquecer_plano_com_conhecimento`, `gerar_plano_com_conhecimento`, `imprimir_plano_com_conhecimento`
    - ✅ CLI `athenai plano --com-conhecimento` implementado
    - ✅ **Bug crítico corrigido em `chunk_text` (loop infinito → OOM):** quando a quebra de frase caía entre `min_chunk_size` (100) e `chunk_overlap` (200), `end - chunk_overlap` ficava ≤ `start`, fazendo o ponteiro voltar e gerar loop infinito que estourava a RAM (era a causa real do "fechamento" ao importar PDFs — não o tamanho do arquivo). Corrigido com garantia de avanço; adicionado teste de regressão `test_chunk_text_garante_avanco_sem_loop_infinito`
    - ✅ **Validação completa com PDF real do edital IBGE 03/2026:** `edital_n_03_2026_1707078.pdf` (4.1 MB, **144 páginas**) importado → **804 chunks**, status READY, sem travar
    - ✅ **Busca FTS5 validada no PDF real:** "Matemática", "números", "porcentagem", "Regência", "concordância" retornam chunks das páginas 137-139 (Anexo III — Conteúdo Programático)
    - ✅ **Plano enriquecido validado:** `athenai plano ibge-03-2026 --versao 11 --com-conhecimento` exibe seção "MATERIAL DE ESTUDO" com referências reais (arquivo, página, snippet) — Língua Portuguesa com 4 referências da pág. 138-139
    - ✅ **Observação de conteúdo:** o edital real do Recenseador cobre **Língua Portuguesa, Matemática e Conhecimentos Técnicos** (não Raciocínio Lógico/Informática) — disciplinas sem material retornam lista vazia corretamente
    - ✅ **Disciplinas da v11 corrigidas (29/11/2026):** a extração anterior refletia "Raciocínio Lógico" (inexistente na prova). Corrigido para a composição real (pág. 32): **Língua Portuguesa** (15 questões, peso 1), **Matemática** (15 questões, peso 1), **Conhecimentos Técnicos** (30 questões, peso 1) — tópicos do Anexo III (pág. 138) materializados; `extracao` JSON também atualizada
    - ✅ **Bug fix adicional em `search_chunks`/integração:** nomes de tópicos com aspas/hífens (ex.: `Conhecimentos Técnicos "..." - www...`) quebravam o FTS5 (`syntax error near "-"`). Adicionado `_sanitizar_termo_busca` em `integracao_conhecimento.py` + 5 testes (`test_integracao_conhecimento.py`)
    - ✅ **Limpeza do texto extraído (29/11/2026):** marca d'água `pcimarkpci <base64>` e rodapé `www.pciconcursos.com.br` (1x por página = 144 ocorrências) removidos em `clean_text` → 775 chunks limpos (antes 804), 480k chars (antes 500k); snippets do plano enriquecido agora mostram apenas conteúdo real do edital; adicionado teste `test_clean_text_remove_marca_dagua_pciconcursos`
    - ✅ **277 testes passando** (276 + 1 novo do clean_text)

- Pendências do usuário (não bloqueiam desenvolvimento, mas necessárias para uso real):
  1. Confirmação de **inscrição no IBGE 03/2026** (encerraram 25/11/2026; pagamento até 27/11)
  2. ~~`GEMINI_API_KEY` para validar Model Gateway com chamada real~~ — **superado em 30/11/2026**: FreeLLMAPI local (`127.0.0.1:31415`, modelo `auto`) respondeu o chat do Professor de ponta a ponta; `GEMINI_API_KEY` segue opcional para o provedor Gemini
  3. `TELEGRAM_BOT_TOKEN`/`TELEGRAM_CHAT_ID` para alertas reais
  4. ✅ **`ATHENAI_VAULT_PATH` configurado** — `/home/brenneralt/Documentos/ATHENAI_VAULT_PATH` testado e funcional (29/11/2026: 4 notas criadas na 1ª exportação)

- **ADR-006 — estado (03/12/2026):** itens 1–5 (seção Editais e Trilhas, `CargoTrack`, upload visual, revisão na GUI, **menções `@` no Professor**) **commitados**; item 6 (comparação histórica de editais) **fora de escopo** até nova autorização.

## Fase 1 — progresso (GEMINI 14.2)

| Tarefa | Estado | Evidência |
|---|---|---|
| **1a** Core: config, SQLite WAL+FK, SQLAlchemy/Alembic, `audit_log`, `llm_usage`, auditoria, backup | ✅ **concluída em 25/11/2026** | `uv run pytest -q` → **14 passed**; `uv run alembic current` → `dc21a3a4054d (head)`; `PRAGMA journal_mode=wal`, `foreign_keys=1`; tabelas `audit_log`/`llm_usage` criadas pela migração `0001`; backup pré-migração com rotação (teste de integração falhava antes da correção — evidência de teste real) |
| **1b** Model Gateway básico (provedor por tarefa, Pydantic, fallback, `llm_usage`) | ✅ **concluída em 25/11/2026** | `uv run pytest -q` → **28 passed**; gateway com fallback, `ErroIndisponibilidade`, validação Pydantic com 1 nova tentativa limitada, registro de uso em `llm_usage`; adaptador Gemini via REST stdlib (sem dependência nova além de pydantic 2.14.4); **pendente: validar com `GEMINI_API_KEY` real** — JSON, saída estruturada e limites do free tier (6.2) |
| 2 Entrevista + perfil + metas + disponibilidade | ✅ **concluída em 26/11/2026** | `uv run pytest -q` → **55 passed**; `uv run alembic current` → `9c84f275f39b (head)`; migração `0002` cria `profile_fact`, `goal`, `availability_slot`, `interview_session`, `interview_answer`; motor com blocos A–G, uma pergunta por vez, "não sei"/pular, resumo+confirmação por bloco, estado salvo a cada resposta (retomável), fatos com origem "declarado" + pergunta geradora, meta com prazo no bloco B e disponibilidade semanal no bloco C; CLI `uv run athenai entrevista` com teste ponta a ponta (EOF + retomada); defeitos reais pegos por teste: metadata do Alembic sem os modelos novos (migração vazia) e flush ausente na substituição de fatos |
| 3 Oportunidades + monitor envolvido + Telegram | ✅ **concluída em 26/11/2026** | `uv run pytest -q` → **86 passed**; `uv run alembic current` → `72dcb891429a (head)`; migração `0003` cria `opportunity`, `opportunity_source`, `opportunity_update`; script original **copiado sem alterações** para `scripts/` (`cmp` idêntico) e envolvido por adaptador que: compara estado com cache, registra mudança de status (só para frente), retificações no histórico, falhas de coleta em `audit_log` (nunca silenciadas), baseline automático do estado real do scratch (sem alerta falso) e alerta em terminal + Telegram (falha do canal registrada); CLI `athenai oportunidade add\|lista\|mudar` e `athenai monitor [--intervalo MIN]`; regra "rumor não é oportunidade" testada; defeito real pego pelo teste: `joinedload` de coleção exigia `.unique()` |
| 4 Importação de edital + Edital Analyzer + revisão humana | ✅ **concluída em 28/11/2026** | `uv run pytest` → **112 passed** (26 novos testes de integração); migração `0004` (hash, versão, texto por página, `escaneado`, `extracao`, `correcoes`, `extracao_estado`); PyMuPDF (SHA-256, idempotência, detecção OCR), schema Pydantic (Apêndice B), revisão humana lado a lado com overlay `correcoes`; CLI `athenai edital importar\|listar\|mostrar\|extrair\|revisar`; CLI `athenai biblioteca listar\|salvar`; fixture IBGE 03/2026 testada; corrigidos: estado_revisao "conferido" → "confirmado"/"corrigido"; caminho absoluto em biblioteca.py → Settings; contrato `ultima_versao` → `ultima` |
| 5 Elegibilidade determinística | ✅ **concluída em 28/11/2026** | `uv run pytest -q` → **138 passed** (26 novos testes de elegibilidade); 4 estados (elegivel, provavelmente_elegivel, nao_elegivel, indeterminado); regras em código: escolaridade, formação específica, registro, requisitos adicionais; dado ausente → indeterminado; curso em andamento → indeterminado; CLI `athenai elegibilidade <chave>` |
| 6 Disciplinas e conteúdos por cargo | ✅ **concluída em 28/11/2026** | `uv run pytest -q` → **142 passed** (4 novos testes); modelos `Discipline` e `Topic`; materialização automática junto com revisão; CLI `athenai disciplinas <chave>` |
| 7 Compatibilidade e ranking explicáveis | ✅ **concluída em 28/11/2026** | `uv run pytest -q` → **172 passed** (30 novos testes); 3 indicadores separados: adequação (0-100 com fatores), prontidão (diagnóstico), probabilidade (qualitativa); ranking multi-edital por adequação; CLI `athenai compatibilidade <chave>` |
| 8 Planejamento reverso + plano semanal | ✅ **concluída em 28/11/2026** | `uv run pytest -q` → **188 passed** (16 novos testes); Apêndice D: dias/horas restantes, distribuição por prioridade (peso × lacuna), reservas (revisão 20%, simulados 10%, folga 10%), mínimo por disciplina; aviso se horas insuficientes; recalculo semanal; CLI `athenai plano <chave>` |
| 9 Exportação de mão única para o Obsidian | ✅ **concluída em 28/11/2026** | `uv run pytest -q` → **203 passed** (15 novos testes: 10 de notas + 5 de integração); pacote `vault/` com `notas.py` (frontmatter estável `id/tipo/origem/atualizado_em`, marcadores `<!-- athenai:inicio -->`/`<!-- athenai:fim -->`, só a região gerada muda, anexo seguro sem marcadores) e `exportador.py` (perfil, edital, cargo, plano, disciplina, índice com links `[[...]]`); exportação idempotente (2ª rodada = tudo "inalterada", bytes iguais); anotações do usuário sobrevivem; CLI `athenai vault exportar [--vault]` (sem `ATHENAI_VAULT_PATH` → aviso e código 2); smoke real: 4 notas criadas e 4 inalteradas na 2ª execução |
| 10 Diagnóstico de entrada | ⬜ | adiado para Fase 2 (sem banco de questões) |

## Pendente — plano da Fase 1 (tarefas de até 1 dia, ordem da seção 14.2)

| # | Tarefa | Estimativa | Risco principal |
|---|---|---|---|
| 1a | Core: config, SQLite WAL+FTS5, SQLAlchemy/Alembic, `audit_log`, `llm_usage` | ✅ **feita (25/11/2026)** | — |
| 1b | Model Gateway básico (provedor por tarefa, validação Pydantic, fallback, registro de tokens) | ✅ **feita (25/11/2026)** | — |
| 2 | Entrevista de entrada (blocos A–G, uma pergunta por vez, retomável) + `profile_fact` com origem + metas + `availability_slot` | ✅ **feita (26/11/2026)** | — |
| 3 | Cadastro manual de oportunidades + **envolver** `monitor_concursos.py` (não reescrever) + alerta Telegram | ✅ **feita (26/11/2026)** | — |
| 4 | Importação de edital PDF (PyMuPDF) + Edital Analyzer com revisão humana lado a lado | ✅ **feita (28/11/2026)** | PyMuPDF (SHA-256, idempotência, detecção OCR), schema Pydantic (Apêndice B), revisão humana lado a lado com overlay `correcoes`; CLI `athenai edital importar\|listar\|mostrar\|extrair\|revisar`; CLI `athenai biblioteca listar\|salvar`; fixture IBGE 03/2026 testada; corrigidos: estado_revisao "conferido" → "confirmado"/"corrigido"; caminho absoluto em biblioteca.py → Settings; contrato `ultima_versao` → `ultima` |
| 5 | Eligibility Engine determinístico (4 estados, casos-limite com testes) | 1 dia | interpretação de requisitos ambíguos |
| 6 | Disciplinas e conteúdos programáticos por cargo | 0,5 dia | digitação do conteúdo do IBGE 03/2026 |
| 7 | Compatibilidade e ranking explicáveis (3 indicadores separados, pesos versionados) | 1,5 dia | misturar indicadores (proibido) e "chance" sem base |
| 8 | Planejamento reverso + plano semanal (Apêndice D, funções puras com testes) | 1,5 dia | fórmulas precisam de ajuste realista |
| 9 | Exportação de mão única para o Obsidian (idempotente, frontmatter + marcadores) | 1 dia | sobrescrever área do usuário (proibido) — **feita (28/11/2026)** |
| 10 | Diagnóstico de entrada | ✅ **feita (adiada para Fase 2, superada)** | já implementado em Fase 2: `athenai diagnostico` com banco de questões (fixture `questoes_ibge_recenseador_2026.json` + 14 questões testadas) |

**Total estimado: 13–15 dias úteis**. Horas sem teto desde 27/11/2026 (decisão do usuário, ver time-box); a data que passa a governar é o **congelamento de 20/12/2026** (GEMINI 3.3/3.4). Se faltar calendário, cortar de baixo para cima (10 → 9 → 8 …), nunca estendendo o congelamento.

## Testes executados

- **Fase 1 (26/11/2026, após tarefa 3): `uv run pytest -q` → 86 passed in ~12 s:**
  - `tests/unit/test_config.py` (4): leitor de `.env` sem sobrescrever o ambiente, settings padrão e customizados;
  - `tests/unit/test_backup.py` (3): sem banco → `None`, preservação de conteúdo, rotação;
  - `tests/unit/test_audit.py` (3): PRAGMAs WAL/FK, persistência completa do `audit_log`, gravação visível por conexão externa;
  - `tests/unit/test_llm_gateway.py` (14): fallback entre provedores, indisponibilidade, rota default, validação Pydantic com tentativa limitada, remoção de cercas, chave ausente, parsing do payload Gemini, bloqueio de prompt e gravação em `llm_usage`;
  - `tests/unit/test_interview_catalogo.py` (5): validade do catálogo, blocos A–G completos, ordem, chaves e ausência de perguntas sensíveis;
  - `tests/unit/test_profile.py` (8): substituição de fatos com histórico, origem/data/pergunta, metas sem duplicação, `parse_horas`, slots diários e substituição (estado atual);
  - `tests/unit/test_interview_motor.py` (11): fluxo do bloco A com pular/não sei, meta do bloco B, disponibilidade do bloco C, guarda de confirmação, retomada de sessão, refazer bloco, conclusão com auditoria;
  - `tests/unit/test_contests_servicos.py` (8): validação de cadastro, transição só para frente com histórico imutável, retificação, tipos de fonte, regra "rumor não é oportunidade", falha de coleta auditada;
  - `tests/unit/test_contest_monitor.py` (12): baseline sem alerta falso, detecção de mudança, criação de oportunidade por palavra-chave, avanço com histórico, retificação sem voltar status, falha de coleta com estado preservado, falha de Telegram registrada, regras puras de situação;
  - `tests/unit/test_telegram.py` (8): configuração por ambiente, envio com transporte falso, recusa HTTP/rede, mensagem vazia;
  - `tests/integration/test_migracao.py` (2): `alembic upgrade` real cria tabelas com WAL+FTS5 e backup é gerado antes da migração de escrita;
  - `tests/integration/test_cli_entrevista.py` (3): entrevista completa ponta a ponta pelo CLI, interrupção com EOF + retomada na mesma sessão, pular/não sei sem fato;
  - `tests/integration/test_cli_oportunidade.py` (3): cadastro/lista/mudar pelo CLI com histórico, recusa de transição para trás, monitor end-to-end com módulo falso (novidade + falha + 3ª execução sem alerta);
  - `tests/unit/test_smoke.py` (2): importação do pacote e FTS5.
- **Fase 1 completa (28/11/2026, após tarefas 5–9): `uv run pytest -q` → 203 passed in ~9 s**
  - Cobertos: elegibilidade (26 testes), disciplinas (4), compatibilidade (30), planejamento (16), exportação Obsidian (15: 10 unit + 5 integração)
  - Evidências de correção durante as entregas: engine do Alembic pulava as PRAGMAs (WAL não era aplicado), `storage/` inexistente quebrava `upgrade`, `rotas={}` era confundido com `None` e recebia rotas padrão, metadata do Alembic não importava modelos novos (migrações 0002 e 0003 saíram vazias na 1ª tentativa), `registrar_fato` não dava flush antes de selecionar e `listar_oportunidades` falhava sem `.unique()` em `joinedload` de coleção — todos corrigidos e re-testados.
- **Fase 2 (29/11/2026): `uv run pytest -q` → 241 passed in ~15 s**
  - `tests/unit/test_questions_fase2.py` (32): importação, tentativas, erros, revisão espaçada SM-2, desempenho, diagnóstico, níveis de assistência
  - `tests/integration/test_questions_fase2_pipeline.py` (6): pipeline ponta a ponta com fixture IBGE Recenseador 2026 (14 questões reais)
  - **Não cobertos:** simulados (GEMINI 10.4), execução real do monitor com rede, chamada real ao Telegram/Gemini (sem credenciais no ambiente).
- **Fase 3 (29/11/2026): `uv run pytest -q` → 270 passed in ~12 s**
  - `tests/unit/test_knowledge_fase3.py` (21): extração PDF/TXT/MD, chunking (frases, sobreposição, limites), importação (idempotência, duplicados), listagem, busca FTS5 (operadores, filtros, snippet, paginação), Q&A (citações, fallback), remoção cascata, reindexação
  - `tests/integration/test_knowledge_fase3_pipeline.py` (8): pipeline completo importar→buscar→perguntar, com oportunidade+edital, reindexação em lote, remoção cascata, múltiplos tipos de arquivo, operadores FTS5, pergunta sem resultados, muitos chunks com paginação
  - **Não cobertos:** validação com PDF real do edital IBGE, integração com planejamento reverso (GEMINI 14.5), chamada real ao Gemini (sem credenciais).
- **Fase 2 — Simulados + Planejamento Reverso Fase 2 (29/11/2026): `uv run pytest -q` → 292 passed in ~26 s**
  - `tests/integration/test_simulados_fase2.py` (9): simulados geração, execução, correção, relatório
  - `tests/unit/test_planejamento.py::TestBuscarDominioPorDisciplina` (6): integração planejamento ↔ banco de questões (diagnóstico + tentativas independentes)
  - **Total: 292 testes passando** (277 originais Fase 1+3 + 9 simulados + 6 planejamento Fase 2)
- **Fase 3b — Professor adaptativo (GEMINI 10.4, 29/11/2026): `uv run pytest -q` → 304 passed in ~19 s**
  - `tests/unit/questions/test_professor.py` (12): professor adaptativo — explicação direta, pistas progressivas, correção com feedback, estimativa de domínio
  - **Total: 304 testes passando** (292 + 12 novos)
- **Fase 3b — Knowledge Graph (GEMINI 5.8, seção 11, 29/11/2026): `uv run pytest -q` → 322 passed in ~24 s**
  - `tests/unit/questions/test_grafo.py` (18): grafo de conhecimento — nós/arestas, construção a partir do banco, conceitos fracos, erros recorrentes, similaridade/pré-requisito inferidos, exportação Obsidian
  - **Total: 322 testes passando** (304 + 18 novos)
- **Fase 3b — Professor avançado (GEMINI 10.4, 12, 29/11/2026): `uv run pytest -q` → 333 passed in ~13 s**
  - `tests/unit/questions/test_professor.py` (11 novos, 23 total): aula estruturada, resolução guiada, desafios deliberados, dependência de ajuda, revisão SM-2 integrada
  - **Total: 333 testes passando** (322 + 11 novos)
- **Fase 4 — Benchmarks de performance (GEMINI 13, 14.6, 29/11/2026): `uv run python -m athenai.core.benchmark` → 7/7 sucessos**
  - `src/athenai/core/benchmark.py`: 7 benchmarks — db_init_memory, import_questions_14, fts5_search, planejamento_reverso, grafo_construcao, professor_dominio, simulado_completo
  - Resultados em `benchmark_results.json`: tempo total 0.15s, pico RAM 3.3 MB
  - **Total: 333 testes passando + 7 benchmarks validados**
- **GUI local (30/11/2026): `uv run --extra dev pytest` → 358 passed in ~58 s**
  - `tests/unit/test_gui.py`: páginas 200, ordem da navegação (Dashboard → Professor → Simulados → Questões → Planejamento → Conhecimento → Configuração), ausência de URLs externas/CDN, assets locais, estados vazios honestos, fragmento HTMX vs página inteira, erro sem provedor, passagem de `--historico`, escaping de HTML
  - `tests/unit/test_professor_chat.py`: 4 estados do chat (resposta, sem acervo, sem provedor, erro), fontes exibidas só quando consultadas, montagem do prompt com contexto/histórico, `llm_usage`, `resposta_para_json`, `cmd_resumo` com banco vazio, códigos de saída do CLI (0/3)
  - **Não cobertos:** chamada real ao LLM em teste unitário (validado manualmente na GUI: `freellmapi/auto`, 2 rodadas, 0 erros de console), execução do executável `dist/athenai` na GUI.
- **Busca do Professor corrigida (01/12/2026): `uv run --extra dev pytest` → 362 passed in ~62 s**
  - `tests/unit/test_knowledge_fase3.py` (+2): `consulta_relaxada` recupera o que o AND perde em pergunta natural; frase entre aspas e termo único não são relaxados
  - `tests/unit/test_professor_chat.py` (+2): AND vazio repete a busca em OR antes de desistir; com aspas, uma única tentativa
  - **Total: 362 testes passando** (358 + 4 novos)
- **Executável congelado corrigido + atalho do terminal (01/12/2026): `uv run --extra dev pytest` → 364 passed in ~63 s**
  - `tests/unit/test_config.py` (+2): no modo PyInstaller `repo_root()` usa `$XDG_DATA_HOME/athenai` (ou `~/.local/share/athenai`) — antes o banco era criado em `/tmp/storage/athenai.db` e sumia no reboot
  - `scripts/athenai.sh`: shim do terminal (`~/.local/bin/athenai` → `.venv` do projeto) — o `athenai` da PATH passa a apontar para o mesmo banco da GUI
  - `uv sync --all-extras` documentado (o `uv sync --extra build` é exato e remove as extras `gui`/`dev`)
  - **Total: 364 testes passando** (362 + 2 novos)
- **Menções `@` no Professor (ADR-006 item 5, 03/12/2026): `PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider` → **471 passed** in ~81 s**
- **Importação Telegram JSON (ADR-008, 03/12/2026): `PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider` → **508 passed** in ~188 s** (37 novos: `test_telegram_parser.py` 25 unit + `test_telegram_import.py` 12 integração)
  - `tests/unit/test_professor_fontes_json.py` (11 novos): validação de `fontes_json` (JSON malformado, não-array, tipos inválidos, IDs inválidos, duplicatas, ordenação) em `_resolver_fontes_json`
  - `tests/integration/test_professor_mencoes.py` (9 novos): fluxo completo com banco FTS5 real — documento direto, documento inexistente **sem fallback global**, documentos por edital, trilha com só posições confirmadas, `None` vs `[]` (comportamentos opostos), `fontes_json` → resolução → chat restrito
  - `tests/unit/test_professor_chat.py`: mocks de `search_chunks` atualizados para aceitar `document_ids` (o parâmetro novo do chat); `SimpleNamespace` do CLI com `document_ids`
  - **Total: 471 testes passando** (451 + 20 novos)
- **Estabilização Fases 1–5 (07/12/2026): `uv run pytest -q` → 639 passed, 0 failed, 0 skips, exit=0**
  - Novos: `test_editais_servico.py` (retry sem duplicar, persistência de `falhou`), `test_cli_edital.py` + `test_gui_editais.py` (chip `falhou`, botão de retry, agrupamento de versões, timeout com etapa, `etapa=` no upload), `test_knowledge_fase3.py` (+4 OCR: PDF escaneado real, fallback hermético, `None`+log sem Tesseract, E2E escaneado → FTS5), `test_professor_chat.py` (sem_provedor/erro com motivo + ação)
  - **E2E Fase 6 (banco temporário): 39/39 verificações OK** — script em `/tmp/opencode/athenai_fase6/e2e_fase6.py`, 2 bancos em `/tmp/opencode/athenai_fase6/`, GUI real na porta 8017; **banco real não tocado**
  - **Não coberto:** chamada real ao Gemini (`GEMINI_API_KEY` vazia) e extração estruturada ponta a ponta com provedor saudável (FreeLLMAPI instável — 502/fora); cenário B provado com provedor morto + retry manual via `--json`; PDFs escaneados físicos inexistentes em `storage/editais/` (cenário C com PDF sintético)

## Medições de RAM, CPU e tempo

| Data | Métrica | Valor |
|---|---|---|
| 23/11/2026 | RAM livre / total | 1,6 GiB / 7,5 GiB |
| 23/11/2026 | zram / swapfile | 4,5 GiB **100% usado** / 1,5 de 2 GiB |
| 23/11/2026 | Disco livre | 82 GB |
| 23/11/2026 | `uv sync` + `pytest` | < 2 s (tempo de parede) |
| 25/11/2026 | `uv run pytest -q` (28 testes) | 0,8 s |
| 25/11/2026 | Banco real `storage/athenai.db` | 20 KB, WAL confirmado |
| 25/11/2026 | Dependências novas (justificadas na GEMINI 6.1) | sqlalchemy 2.1.9, alembic 1.20.1, pydantic 2.14.4 (+ transitivas) |
| 26/11/2026 | `uv run pytest -q` (55 testes) | ~4 s |
| 26/11/2026 | Banco real `storage/athenai.db` (migração 0002) | 8 tabelas, WAL confirmado |
| 26/11/2026 | `uv run pytest -q` (86 testes, após tarefa 3) | ~12 s |
| 26/11/2026 | Banco real `storage/athenai.db` (migração 0003) | 11 tabelas, WAL confirmado |
| 26/11/2026 | Dependência nova (tarefa 3) | beautifulsoup4 4.15.0 (usada pelo script reaproveitado) |
| 28/11/2026 | `uv run pytest -q` (93 testes, após tarefa 4) | ~1,5 s |
| 28/11/2026 | Banco real `storage/athenai.db` (migração 0004) | 13 tabelas, WAL confirmado |
| 28/11/2026 | Dependências novas (tarefa 4) | pymupdf 2.2.4 (extração de texto PDF) |
| 28/11/2026 | `uv run pytest -q` (203 testes, após tarefas 5–9) | ~9 s |
| 29/11/2026 | `uv run pytest -q` (241 testes, Fase 2 completa) | ~15 s |
| 29/11/2026 | Banco real `storage/athenai.db` (migração 0005) | 22 tabelas, WAL confirmado |
| 29/11/2026 | `uv run pytest -q` (270 testes, Fase 3 completa) | ~12 s |
| 29/11/2026 | Banco real `storage/athenai.db` (migração 0006) | 25 tabelas (inclui FTS5 virtual), WAL confirmado |
| 29/11/2026 | `uv run pytest -q` (286 testes, Simulados Fase 2) | ~22 s |
| 29/11/2026 | `uv run pytest -q` (292 testes, Planejamento Fase 2) | ~26 s |
| 29/11/2026 | Banco real `storage/athenai.db` (migração 0007) | 27 tabelas (inclui Simulado/SimuladoItem), WAL confirmado |
| **29/11/2026** | **`uv run pytest -q` (333 testes, todas fases)** | **~13 s** |
| **29/11/2026** | **Executável standalone `dist/athenai`** | **~40 MB, todos subcomandos OK** |
| **29/11/2026** | **Benchmark Fase 4 (7 testes)** | **tempo total 0.15s, pico RAM 3.3 MB, 7/7 sucessos** |
| **29/11/2026** | **db_init_memory** | **0.018s, 3.3 MB, 108% CPU** |
| **29/11/2026** | **import_questions_14 (14 questões)** | **0.040s, 2.3 MB, 126% CPU** |
| **29/11/2026** | **fts5_search** | **0.019s, 0.6 MB, 54% CPU** |
| **29/11/2026** | **planejamento_reverso** | **0.012s, 0.0 MB, 85% CPU** |
| **29/11/2026** | **grafo_construcao** | **0.014s, 0.1 MB, 143% CPU** |
| **29/11/2026** | **professor_dominio** | **0.020s, 0.2 MB, 101% CPU** |
| **29/11/2026** | **simulado_completo** | **0.031s, 0.4 MB, 98% CPU** |
| **30/11/2026** | **`uv run --extra dev pytest` (358 testes, + GUI)** | **~58 s** |
| **30/11/2026** | **GUI: servidor local (porta 8018)** | **7 páginas + assets 200, 0 URLs externas, 0 erros de console** |
| **30/11/2026** | **Professor — resposta real (freellmapi/auto)** | **791 tokens · 3538 ms (1ª rodada); 1001 tokens · 3839 ms (2ª rodada com histórico)** |
| **30/11/2026** | **Banco real `storage/athenai.db`** | **36 tabelas recriadas (fixture `test_planejamento.py` corrigido); 0 linhas de dados — estados vazios honestos** |
| **01/12/2026** | **Banco restaurado do backup íntegro (29/11)** | **34 tabelas + migração 0007 → 36 tabelas; 1 documento, 775 chunks = 775 no FTS5, 14 questões, 30 notice_version, 20 tópicos** |
| **01/12/2026** | **`uv run --extra dev pytest` (362 testes)** | **~62 s** |
| **01/12/2026** | **`uv run --extra dev pytest` (364 testes, + executável congelado)** | **~63 s** |
| **01/12/2026** | **Professor com fontes reais (após correção da busca)** | **freellmapi/auto · 1986 tokens · 15502 ms · fonte `edital_n_03_2026_1707078.pdf — Pág. 137–139`** |
| **03/12/2026** | **Suíte completa com Telegram JSON (ADR-008)** | **`PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -p no:cacheprovider` → 508 passed in ~188 s** |
| **06/12/2026** | **Etapa 1 Ciclo de Estudos (ADR-010)** | **`uv run pytest` → 568 passed in ~105 s** |
| **06/12/2026** | **Etapa 2 Ciclo de Estudos (ADR-010)** | **`uv run pytest` → 589 passed in ~109 s** (21 novos: 16 unit + 4 integração CLI + 1 GUI) |
| **07/12/2026** | **Suíte completa (Fases 1–5)** | **`uv run pytest -q` → 639 passed, 0 failed, 0 skips, exit=0** |
| **07/12/2026** | **E2E Fase 6 (banco temporário)** | **39/39 verificações OK, exit=0** — `/tmp/opencode/athenai_fase6/`, GUI HTTP real porta 8017 |
| **07/12/2026** | **OCR local (dpi=200, PyMuPDF + Tesseract 5.3.4)** | **2,13 s/página** (dpi=150: 1,96 s/pág) — PDF escaneado 3 pág indexado em 6,1 s; 144 págs ≈ 283–307 s (estimado) |
| **07/12/2026** | **Importação + indexação do IBGE v25 (medido na Fase 1)** | **144 páginas → 775 chunks FTS5 em 2,1 s**; deduplicação SHA-256 confirmada |
| **10/12/2026** | **Suíte completa (consolidação da base)** | **`pytest` → 871 passed, 0 failed, 79 warnings in 142 s** |

## Problemas conhecidos e riscos

1. **RAM no limite:** swap saturado; qualquer stack com serviço residente (Postgres, Docker, Ollama médio) pode congelar a máquina. Reforça ADR-002 e a regra de medir RAM em cada entrega pesada.
2. ~~**`monitor_concursos.py` em pasta de scratch**~~ — **resolvido em 26/11/2026 (tarefa 3):** cópia integral em `scripts/monitor_concursos.py` (`cmp` idêntica ao original, que não foi alterado); artefatos de execução (`concursos_state.json`, `.log`, `storage/monitor_state.json`) estão no `.gitignore`.
3. **Divergência spec × realidade no banco de questões:** a seção 2.1 descreve "FastAPI + SQLite"; o projeto real é React+Vite+Supabase+JSON. Decisão (integrar/absorver/manter separado) é obrigatória antes da Fase 2 (seção 10.1) — pergunta 18.6.
4. **Sem chave de LLM configurada:** sem ela, Edital Analyzer (tarefa 4) e professor exigem caminho manual/mock. Precisa ser resolvido na pergunta 18.7.
5. **Tempo do usuário:** o GEMINI 3.3 alerta que construir o AthenAI não pode consumir o tempo de estudo — em 27/11/2026 o usuário removeu o teto de horas; o controle passa a ser o **congelamento de 20/12/2026** e o próprio acompanhamento do cronograma de estudos.
6. **Fixtures:** há editais reais em `~/Downloads` (IBGE 03/2026 — Recenseador 12º Censo Agropecuário; IVS 12/2026 — IFPB Cajazeiras; PROEXC 02/2026; provas IGECAP/CPCON/Cesgranrio), mas a extração esperada precisa ser escrita com o usuário (seção 13).
7. **Extração estruturada de edital grande não cabe em uma chamada no provedor atual (medido em 07/12/2026):** o edital IBGE 03/2026 v25 (144 páginas, 497.528 chars de texto) gera prompt de **507.810 chars ≈ 145 mil tokens** (heurística 3,5 chars/token; esquema JSON do Apêndice B = 6.585 chars) numa **única chamada, sem lotes**. Custo por chamada: `ModelGateway(timeout_s=30)` padrão, 2 rotas × 2 validações → até 120 s de espera antes de `ErroIndisponibilidade`; observação real da Fase 1: FreeLLMAPI devolveu 502 após 240,1 s e Gemini falhou por `GEMINI_API_KEY não configurada`. **Lotes de ~30 páginas (~105k chars) exigiriam 5 chamadas com merge dos resultados — não implementado** (exige provedor disponível para validar ponta a ponta; escopo novo, sem autorização). Com a correção desta sessão, a falha persiste `extracao_estado='falhou'` + motivo na auditoria, em vez de `pendente` eterno.
8. **OCR só no acervo, não na extração estruturada (07/12/2026):** `contests/edital.py` (`texto_por_pagina`) não chama OCR — extração estruturada de PDF escaneado segue **suspensa por pré-condição**: ~2,13 s/pág × 144 págs ≈ 283–307 s de OCR antes de uma chamada de LLM que por si só não cabe no provedor atual (item 7). Nenhum PDF escaneado físico existe em `storage/editais/` para validar com documento real; o cenário C da Fase 6 usou PDF sintético. **Não declarar aprovado** o cenário de escaneado na extração estruturada até haver autorização + provedor disponível.
9. **Provedor indisponível na medição:** `GEMINI_API_KEY` vazia no ambiente e FreeLLMAPI local (`127.0.0.1:31415`) instável (502 após 240,1 s / connection refused) — toda validação de geração real neste sessão foi honestamente declarada como `sem_provedor`/`erro` com motivo + ação, nunca fingida.

## Decisões tomadas

- [ADR-001](decisions/ADR-001-orquestracao-e-mcp.md) — orquestração: funções simples na Fase 1; PoC com limiares para LangGraph/Hermes/MCP.
- [ADR-002](decisions/ADR-002-sqlite-vs-postgresql.md) — SQLite WAL+FTS5 via SQLAlchemy/Alembic; gatilhos de migração medidos.
- [ADR-003](decisions/ADR-003-banco-de-questoes-concursando.md) — Concursando mantido separado; importação por arquivo na Fase 2.
- [ADR-005](decisions/ADR-005-diretrizes-de-experiencia-visual.md) — diretrizes de UX/linguagem visual **autorizadas e implementadas em 30/11/2026** (GUI FastAPI + HTMX, sem CDN, JS vanilla, Professor chat real; seção 11 do ADR).
- Decisão técnica reversível registrada: repositório de trabalho em `Documentos/Projeto Padrão/athenai` (clone novo do GitHub); clone antigo do scratch intocado. `.python-version` fixado em 3.12 para usar o Python do sistema (o `uv` havia baixado 3.14 gerenciado).

## Esforço restante e time-box

- **TIME-BOX:** **SEM TETO DE HORAS** — decisão do usuário em **27/11/2026**: o limite de 10 h/semana (≈30 h na janela) foi **removido**; as tarefas seguem a ordem da GEMINI 14.2 sem corte por horas. Histórico: 5 h/semana (24/11) → 10 h/semana ≈30 h (25/11, opção a) → **ilimitado (27/11)**.
- **Consumido até agora (referência, sem limite):** 1a ≈ 8 h + 1b ≈ 4 h + 2 ≈ 8 h + 3 ≈ 7 h = **≈27 h**.
- **Vigente em vez do teto:** (1) **congelamento de funcionalidades em 20/12/2026** — depois desta data só correção de defeitos; (2) **GEMINI 3.3**: construir o AthenAI não pode consumir o tempo destinado a estudar — o cronograma continua sendo do usuário; (3) ordem das tarefas só muda com aprovação (GEMINI 3.2).
- Janela da Fase 1: autorizada em 25/11/2026; congelamento em 20/12/2026. A liberação de horas **não** altera essas datas.

## Próxima tarefa recomendada

1. ⚠️ **URGENTE:** confirmar se o usuário está **inscrito no IBGE 03/2026 — inscrições encerraram em 25/11/2026** (Anexo IV); taxa R$ 70,00 com pagamento até 27/11/2026 (não isentos). Sem inscrição, a prova-alvo muda e todo o planejamento depende disso.
2. **GUI local — CONCLUÍDA (30/11/2026):** interface FastAPI + HTMX com 7 páginas, Professor chat real, assets locais, sem JS tudo funciona, 364 testes.
   - ✅ `gui/main.py`, templates, `app.css`/`app.js`, `static/vendor/`
   - ✅ Testes novos (`test_gui.py`, `test_professor_chat.py`) + correção da fixture que apagava o banco
   - ✅ Capturas em 1440/1366/768/390 px (com e sem JS) e ADR-005 §11
   - ✅ **Commits + push feitos** (`38c183d..fc31216` em 30/11; atalho e recuperação do banco em 01/12)
3. **Importação Telegram JSON — CONCLUÍDA (03/12/2026, ADR-008):** `athenai conhecimento importar-telegram <pasta>` funcional, 508 testes passando.
4. Receber `GEMINI_API_KEY` para validar o gateway com chamada real (JSON, saída estruturada e limites do free tier — GEMINI 6.2); até lá, `ATHENAI_GEMINI_MODELO` pode ser ajustado no `.env`.
5. Receber `TELEGRAM_BOT_TOKEN`/`TELEGRAM_CHAT_ID` para o alerta real (o código da tarefa 3 está pronto e testado; sem credenciais ele avisa "Telegram não configurado") e o **caminho do cofre do Obsidian** para `ATHENAI_VAULT_PATH` (o código da tarefa 9 está pronto e testado — `athenai vault exportar`).
6. **ADR-007 — Professores por matéria (aprovado):** ✅ **CONCLUÍDO** (fases 7.1–7.7 todas entregues). Migração 0010 + modelos Professor/ProfessorDocument, seed "Professor Geral", CRUD GUI, autocomplete `@Professor`/`@Matéria`, chat usa template do professor ativo + `limit_chunks`/`max_tokens`, histórico particionado por professor_id via localStorage, 13 testes de integração multi-professor, migração 0011 (Professor IBGE + vinculação automática). Pós-entrega: **auditoria de escopo concluída** — professor ativo restringe a busca aos seus documentos; menções com semântica de interseção (Opção A, aprovada pelo usuário); sem fallback global. **540 testes passando**.
7. **ADR-009 — Memória de aprendizagem (PROPOSTO, aguarda aprovação):** camada de leitura determinística sobre `attempt`/`error_analysis`/`spaced_repetition_card` (sem tabelas novas), separada das fontes documentais, com amostra visível e origem `medido`. Inclui recomendações futuras registradas (capacidades pedagógicas como modos da escala de assistência; reformulação opcional de consultas com no máximo 1 chamada). **Não implementar antes de 20/12/2026 sem autorização** (seção 3.4). Ver `docs/decisions/ADR-009-memoria-de-aprendizagem-sem-tabelas-novas.md`.
8. **Ciclo de Estudos (ADR-010):** ✅ **Etapas 1, 2 e 3 CONCLUÍDAS e commitadas** na `feat/consolidacao-sistema-estudos` — Etapa 3 (cenários 10–14: domínio combinado, priorização por evidência, retenção, transferência, ajuste de plano) implementada em `contests/ciclo.py` + migração `0018etapa3` + CLI (`ciclo dominio|prioridade|ajuste|proximo-evidencia`); risco `DOMINIO_PADRAO = 0.5` corrigido no `planejamento.py`. **871 testes passando.** Congelamento de funcionalidades em **20/12/2026**.
9. **Estabilização dos fluxos existentes (Fases 0–7):** ✅ **CONCLUÍDA em 07/12/2026** — 639 testes + E2E 39/39. **Sem commit/push (aguarda autorização).** Pendências registradas (itens 7–9 de "Problemas conhecidos"): batching do prompt de extração, OCR em `contests/edital.py`, cenário de escaneado na extração estruturada validado só com PDF sintético. **Reiniciar o servidor da GUI** para servir o código novo (o processo antigo não tinha as correções das Fases 1/2/5).
10. **Correções da auditoria funcional (Lote 1 + Lote 2 + CLI/GUI trilha editar + Lote 3 + Lote 4):** ✅ **CONCLUÍDAS em 09/12/2026** — branch `fix/auditoria-funcional` (HEAD `9bab220`, **8 commits à frente de `main` `e271bd0`**).
    - **Lote 1** (commit `f580885`): B1 (normaliza `PULEI`), B2 (hx-target professor), B3 (botão adicionar posição trilhas), B4 (materia_filtro), B5 (/config/testar valida real).
    - **Lote 2** (commit `638ab5e`): I2 (simulado arquivado), I3 (trilhas arquivadas), B8 (7 partials órfãos removidos), B9/B10 (revisão + import).
    - **CLI `trilha editar`** (commit `51d15ac`): `athenai trilha editar <nome> [--nome NOVO] [--escolaridade ESC]`.
    - **GUI trilha editar** (commits `3c2829e` + `b1d79c7`): template `_trilha_form_editar.html`, rotas `GET /trilhas/_form-editar/{nome}` + `POST /trilhas/{nome}/editar`, botões 🖋️ na lista e detalhe; fix alias `nome`/`novo_nome`.
    - **Lote 3** (commit `304ed30`): T2 (test_gui_simulado.py 22 testes), T3 (test_gui_questoes.py 25 testes + test_gui_professores.py 19 testes), T4 (8 testes endurecidos), T5 (erros CLI cobertos).
    - **Lote 4** (3 commits): I5/I6 `questoes professor --edital` (commit `4e27516`); U1 simulado item CLI + GUI (rotas + templates); U3 diagnostico item CLI + GUI (rotas + templates `diagnostico.html`, `_diagnostico_item.html`).
    - **Suite completa: 767 testes passam. Push em `fix/auditoria-funcional` realizado.**
11. **Consolidação da base (10/12/2026):** 
    - ✅ **Commit/push da consolidação** — realizado na `feat/consolidacao-sistema-estudos` (ADR-010 Etapas 1+2+3, correções Lote 1+2, CLI/GUI trilha editar, Lote 3, Lote 4, e os fixes de base: `buscar_fn` do Professor, `DOMINIO_PADRAO`, ruff + CI).
    - ✅ **GUI trilha editar — botão não submete** — corrigido (verificado).
    - ⬜ **Confirmar estado real da v25 no banco real** (leitura `mode=ro`) — a cópia usada na auditoria está desatualizada (10:42 vs 12:55).
    - ⬜ **Abrir PR `feat/consolidacao-sistema-estudos` → `main`** quando o usuário autorizar (nunca push direto em `main`).
12. **Próximos lotes de correção (ordem recomendada pelo Build, aguardando aprovação):**
    - **Lote 2 (integridade/honestidade):** B6 atômico (`concluir_simulado`), B7 aviso de amostra insuficiente no diagnóstico, I1 `diagnostico --continuar`, B8 partials órfãos (já feito), I2/I3 arquivados (já feito).
    - **Lote 3 (cobertura):** T2 CLI/GUI de simulados (zero testes hoje), T3 rotas sem teste (CRUD professores, 4 POSTs questões, `/api/fontes/buscar`, posições trilhas), T4 endurecer 6 testes fracos de trilhas, T5 caminhos de erro, **T1 E2E por último** (depende de rotas estáveis + B1 + provedor falso).
    - **Lote 4 (com aprovação):** ~~U1 simulado navegação questão-a-questão, I5/I6 `questoes professor` com edital dinâmico, U3 GUI de diagnóstico~~ — **CONCLUÍDO** (3 commits, 767 testes).

## Roadmap complementar — Concursando e biblioteca de recursos (01/12/2026)

**Estado:** documentação registrada; nenhuma integração nova foi implementada nesta atualização.

1. **Adaptador Concursando:** corrigir a perda de campos no importador atual e preservar ID externo, alternativas, anulação, materiais e proveniência.
2. **Sincronização unidirecional:** planejar leitura incremental do catálogo público Concursando → AthenAI, com versão/hash, validação, idempotência, transação e proteção dos registros de estudo locais.
3. **Biblioteca compartilhada:** acompanhar a Etapa 2 do roadmap do Concursando (cadastro manual primeiro, depois relações muitos-para-muitos entre recursos, assuntos e questões).
4. **Conhecimento local:** permitir que o AthenAI sincronize metadados e indexe somente documentos selecionados e autorizados no Knowledge Engine.
5. **Agentes:** avaliar classificação assistida somente depois de existir fila manual de revisão e qualidade mensurável.
6. **Telegram:** importação manual de exportação JSON do Telegram Desktop implementada (ADR-008 revisado); MTProto/full-history scan rejeitado pelo usuário (risco de ban da conta pessoal não aceito).

Especificação: [INTEGRACAO_CONCURSANDO.md](INTEGRACAO_CONCURSANDO.md). A decisão vigente do ADR-003 (projetos separados e importação por arquivo) não foi alterada; a sincronização por URL exige revisão explícita do ADR antes de implementação.

