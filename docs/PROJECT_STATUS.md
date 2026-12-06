# PROJECT_STATUS — AthenAI

> Formato: Apêndice E do `GEMINI.md`.

## Sessão e fase

- **Data da sessão:** 23/11 a 03/12/2026 — Fase 0 concluída (23/11); **Fase 1 concluída** (tarefas 1a–9 entregues, 203 testes passando); **Fase 2 concluída** (modelos, migração 0005, importador, regras de negócio, CLI e testes de integração — 241 testes totais passando); **Fase 3 concluída** (Knowledge Engine: modelos, migração 0006, ingestão, chunking, busca FTS5, Q&A com citações, CLI integrada — 270 testes totais passando); **Fase 2 — Simulados + Planejamento Reverso Fase 2 concluídos** (29/11/2026); **GUI local concluída** (30/11/2026 — FastAPI + HTMX, 7 páginas, chat do Professor real); **restauração do banco e busca do Professor corrigida** (01/12/2026); **menções `@` no Professor (ADR-006 item 5) implementadas** (03/12/2026 — **471 testes totais passando**); **Importação de exportação JSON do Telegram Desktop (ADR-008 revisado)** implementada e testada (03/12/2026 — **508 testes totais passando**); **ADR-007 Fase 7.4 concluída** (03/12/2026 — `chat.conversar` aceita `professor_id`, usa template pedagógico, `limit_chunks`, `max_tokens` do professor ativo; CLI `--professor` e GUI `/professor/conversar` passam o professor ativo; **508 testes passando**); **ADR-007 Fase 7.5 concluída** (03/12/2026 — histórico particionado por `professor_id` via localStorage, seletor de professor ativo na GUI, endpoint `/professores/lista-ativos`; **508 testes passando**); **ADR-007 Fase 7.6 concluída** (03/12/2026 — 13 testes de integração multi-professor criados (`test_professor_multi.py`); **521 testes totais passando**); **ADR-007 Fase 7.7 concluída** (03/12/2026 — migração 0011 criou "Professor IBGE - Geral" e vinculou documento existente; **521 testes passando**); **Auditoria de escopo do Professor concluída** (03/12/2026 — Opção A aprovada pelo usuário: professor ativo agora é o escopo padrão da busca, menções cumulativas e restritivas com interseção (`D_final = D_professor ∩ D_@menções`), `@Professor` mencionado tem prioridade e é validado, semântica do resolvedor: filtros ∩ / documentos individuais ∪, 19 testes novos; **540 testes totais passando**); **ADR-009 proposto** (03/12/2026 — memória de aprendizagem derivada de `attempt`/`error_analysis` sem tabelas novas, aguardando aprovação do usuário); **Correção da página /professores** (04/12/2026 — dois bugs: include de balão de chat sem variável `m` no template dava 500 em toda chamada; subcomando `conhecimento professor` ausente do parser principal fazia a página listar "Nenhum professor configurado" com 2 professores no banco; commits `d2fe4f2` e `7212369`; **540 testes passando**); **Etapa 1 do Ciclo de Estudos Adaptativo (ADR-010)** (06/12/2026 — auditoria completa do planejamento existente; `study_block`/`study_session` + `preparation_plan.bloco_atual_id` (migração `0012ciclo`, só aditiva), serviço `contests/ciclo.py`, CLI `athenai ciclo …`, GUI `/ciclo`; cenários 1–6, 15 e 17 cobertos por 28 testes novos; **568 testes passando**; **sem commit — aguardando autorização**).
- **Data de congelamento de funcionalidades:** **20/12/2026** (6 semanas antes da prova de 31/01/2027 — GEMINI 3.4; data provável da prova conforme item 10.1 e Anexo IV do Edital IBGE nº 03/2026, a confirmar pelo usuário).
- **Teto semanal de horas de desenvolvimento:** **SEM TETO desde 27/11/2026** (decisão do usuário; histórico: 5 h → 10 h ≈30 h → ilimitado) — ver time-box abaixo.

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

## Em andamento

- **Fase 4 — Empacotamento, executável standalone, métricas finais de performance, documentação (GEMINI 13, 14.5, 14.6):** ✅ **CONCLUÍDA (29/11/2026)**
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

## Problemas conhecidos e riscos

1. **RAM no limite:** swap saturado; qualquer stack com serviço residente (Postgres, Docker, Ollama médio) pode congelar a máquina. Reforça ADR-002 e a regra de medir RAM em cada entrega pesada.
2. ~~**`monitor_concursos.py` em pasta de scratch**~~ — **resolvido em 26/11/2026 (tarefa 3):** cópia integral em `scripts/monitor_concursos.py` (`cmp` idêntica ao original, que não foi alterado); artefatos de execução (`concursos_state.json`, `.log`, `storage/monitor_state.json`) estão no `.gitignore`.
3. **Divergência spec × realidade no banco de questões:** a seção 2.1 descreve "FastAPI + SQLite"; o projeto real é React+Vite+Supabase+JSON. Decisão (integrar/absorver/manter separado) é obrigatória antes da Fase 2 (seção 10.1) — pergunta 18.6.
4. **Sem chave de LLM configurada:** sem ela, Edital Analyzer (tarefa 4) e professor exigem caminho manual/mock. Precisa ser resolvido na pergunta 18.7.
5. **Tempo do usuário:** o GEMINI 3.3 alerta que construir o AthenAI não pode consumir o tempo de estudo — em 27/11/2026 o usuário removeu o teto de horas; o controle passa a ser o **congelamento de 20/12/2026** e o próprio acompanhamento do cronograma de estudos.
6. **Fixtures:** há editais reais em `~/Downloads` (IBGE 03/2026 — Recenseador 12º Censo Agropecuário; IVS 12/2026 — IFPB Cajazeiras; PROEXC 02/2026; provas IGECAP/CPCON/Cesgranrio), mas a extração esperada precisa ser escrita com o usuário (seção 13).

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
8. **Ciclo de Estudos (ADR-010):** ✅ **Etapa 1 CONCLUÍDA (06/12/2026)** — 568 testes passando, **sem commit (aguarda autorização do usuário)**. Próximo: **Etapa 2** — estados pedagógicos por tópico + revisões integradas (cenários 7–9); depois **Etapa 3** — prioridade por pontuação explicável (cenários 10–14) e correção do `DOMINIO_PADRAO = 0.5` (ausência de dados ≠ domínio 50%). Congelamento de funcionalidades em **20/12/2026**.

## Roadmap complementar — Concursando e biblioteca de recursos (01/12/2026)

**Estado:** documentação registrada; nenhuma integração nova foi implementada nesta atualização.

1. **Adaptador Concursando:** corrigir a perda de campos no importador atual e preservar ID externo, alternativas, anulação, materiais e proveniência.
2. **Sincronização unidirecional:** planejar leitura incremental do catálogo público Concursando → AthenAI, com versão/hash, validação, idempotência, transação e proteção dos registros de estudo locais.
3. **Biblioteca compartilhada:** acompanhar a Etapa 2 do roadmap do Concursando (cadastro manual primeiro, depois relações muitos-para-muitos entre recursos, assuntos e questões).
4. **Conhecimento local:** permitir que o AthenAI sincronize metadados e indexe somente documentos selecionados e autorizados no Knowledge Engine.
5. **Agentes:** avaliar classificação assistida somente depois de existir fila manual de revisão e qualidade mensurável.
6. **Telegram:** importação manual de exportação JSON do Telegram Desktop implementada (ADR-008 revisado); MTProto/full-history scan rejeitado pelo usuário (risco de ban da conta pessoal não aceito).

Especificação: [INTEGRACAO_CONCURSANDO.md](INTEGRACAO_CONCURSANDO.md). A decisão vigente do ADR-003 (projetos separados e importação por arquivo) não foi alterada; a sincronização por URL exige revisão explícita do ADR antes de implementação.

