# PROJECT_STATUS — AthenAI

> Formato: Apêndice E do `GEMINI.md`.

## Sessão e fase

- **Data da sessão:** 23–29/11/2026 — Fase 0 concluída (23/11); **Fase 1 concluída** (tarefas 1a–9 entregues, 203 testes passando); **Fase 2 em andamento** (modelos, migração 0005, importador, regras de negócio, CLI e testes de integração — 241 testes totais passando).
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

## Em andamento

- **Fase 2 — Banco de questões, tentativas, análise de erros, revisão espaçada, desempenho e diagnóstico (GEMINI 10.1–10.3):**
  - ✅ **Modelos e Migração 0005:** `Question`, `Attempt`, `ErrorAnalysis`, `SpacedRepetitionCard`, `DiagnosticSession`, `DiagnosticItem`, `ExamStage`, `PreparationPlan`, `PlanBlock` — `uv run alembic current` → `b5285441d506 (head)`
  - ✅ **Importador JSON:** `importar_questoes_json` (origem "importado", defaults, deduplicação por enunciado+gabarito+disciplina+assunto)
  - ✅ **Regras de negócio:** `registrar_tentativa`, `registrar_causa_erro`, SM-2 simplificado, desempenho por assunto/disciplina/banca, diagnóstico de entrada
  - ✅ **CLI Fase 2:** `athenai questoes importar|responder|erro|revisao|desempenho` e `athenai diagnostico`
  - ✅ **Testes Fase 2:** 32 testes unitários + 6 testes de integração passando (total 241)
  - ✅ **Fixtures reais:** `tests/fixtures/questoes_ibge_recenseador_2026.json` (14 questões do IBGE Recenseador 2026)
  - ⬜ **Próximos:** simulados (GEMINI 10.4), planejamento reverso Fase 2, integração com edital/cargos
- Pendências do usuário (não bloqueiam desenvolvimento, mas necessárias para uso real):
  1. Confirmação de **inscrição no IBGE 03/2026** (encerraram 25/11/2026; pagamento até 27/11)
  2. `GEMINI_API_KEY` para validar Model Gateway com chamada real
  3. `TELEGRAM_BOT_TOKEN`/`TELEGRAM_CHAT_ID` para alertas reais
  4. ✅ **`ATHENAI_VAULT_PATH` configurado** — `/home/brenneralt/Documentos/ATHENAI_VAULT_PATH` testado e funcional (29/11/2026: 4 notas criadas na 1ª exportação)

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
| 4 | Importação de edital PDF (PyMuPDF) + Edital Analyzer com revisão humana lado a lado | 2 dias | sem chave de LLM, extração fica manual — definir caminho mínimo |
| 5 | Eligibility Engine determinístico (4 estados, casos-limite com testes) | 1 dia | interpretação de requisitos ambíguos |
| 6 | Disciplinas e conteúdos programáticos por cargo | 0,5 dia | digitação do conteúdo do IBGE 03/2026 |
| 7 | Compatibilidade e ranking explicáveis (3 indicadores separados, pesos versionados) | 1,5 dia | misturar indicadores (proibido) e "chance" sem base |
| 8 | Planejamento reverso + plano semanal (Apêndice D, funções puras com testes) | 1,5 dia | fórmulas precisam de ajuste realista |
| 9 | Exportação de mão única para o Obsidian (idempotente, frontmatter + marcadores) | 1 dia | sobrescrever área do usuário (proibido) — **feita (28/11/2026)** |
| 10 | Diagnóstico de entrada | 0,5 dia | **depende de questões** — sem banco, adia para Fase 2 |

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
- Decisão técnica reversível registrada: repositório de trabalho em `Documentos/Projeto Padrão/athenai` (clone novo do GitHub); clone antigo do scratch intocado. `.python-version` fixado em 3.12 para usar o Python do sistema (o `uv` havia baixado 3.14 gerenciado).

## Esforço restante e time-box

- **TIME-BOX:** **SEM TETO DE HORAS** — decisão do usuário em **27/11/2026**: o limite de 10 h/semana (≈30 h na janela) foi **removido**; as tarefas seguem a ordem da GEMINI 14.2 sem corte por horas. Histórico: 5 h/semana (24/11) → 10 h/semana ≈30 h (25/11, opção a) → **ilimitado (27/11)**.
- **Consumido até agora (referência, sem limite):** 1a ≈ 8 h + 1b ≈ 4 h + 2 ≈ 8 h + 3 ≈ 7 h = **≈27 h**.
- **Vigente em vez do teto:** (1) **congelamento de funcionalidades em 20/12/2026** — depois desta data só correção de defeitos; (2) **GEMINI 3.3**: construir o AthenAI não pode consumir o tempo destinado a estudar — o cronograma continua sendo do usuário; (3) ordem das tarefas só muda com aprovação (GEMINI 3.2).
- Janela da Fase 1: autorizada em 25/11/2026; congelamento em 20/12/2026. A liberação de horas **não** altera essas datas.

## Próxima tarefa recomendada

1. ⚠️ **URGENTE:** confirmar se o usuário está **inscrito no IBGE 03/2026 — inscrições encerraram em 25/11/2026** (Anexo IV); taxa R$ 70,00 com pagamento até 27/11/2026 (não isentos). Sem inscrição, a prova-alvo muda e todo o planejamento depende disso.
2. **Fase 2 — próximos passos (ordem GEMINI 10.4):**
   - Simulados (GEMINI 10.4): geração, execução, correção, relatório
   - Planejamento reverso Fase 2: integração com banco de questões e desempenho
   - Integração edital/cargos/disciplinas com questões importadas
3. Receber `GEMINI_API_KEY` para validar o gateway com chamada real (JSON, saída estruturada e limites do free tier — GEMINI 6.2); até lá, `ATHENAI_GEMINI_MODELO` pode ser ajustado no `.env`.
4. Receber `TELEGRAM_BOT_TOKEN`/`TELEGRAM_CHAT_ID` para o alerta real (o código da tarefa 3 está pronto e testado; sem credenciais ele avisa "Telegram não configurado") e o **caminho do cofre do Obsidian** para `ATHENAI_VAULT_PATH` (o código da tarefa 9 está pronto e testado — `athenai vault exportar`).
