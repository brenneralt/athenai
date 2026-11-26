# PROJECT_STATUS — AthenAI

> Formato: Apêndice E do `GEMINI.md`.

## Sessão e fase

- **Data da sessão:** 23–24/11/2026 — **Fase 0 (Fundação e diagnóstico) — concluída**, aguardando autorização do usuário para iniciar a Fase 1 (GEMINI 17).
- **Data de congelamento de funcionalidades:** **20/12/2026** (6 semanas antes da prova de 31/01/2027 — GEMINI 3.4; data provável da prova conforme item 10.1 e Anexo IV do Edital IBGE nº 03/2026, a confirmar pelo usuário).
- **Teto semanal de horas de desenvolvimento:** **5 h/semana** (definido pelo usuário em 24/11/2026) → ver alerta de time-box abaixo.

## Decisões do usuário (seção 18) — respondidas em 24/11/2026

| # | Pergunta | Decisão |
|---|---|---|
| 1 | Data da prova-alvo | **IBGE 03/2026 (Recenseador)** — prova em **31/01/2027** (oficial, item 10.1/Anexo IV); inscrições 06–25/11/2026 |
| 2 | Teto semanal de horas | **5 h/semana** |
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

- Nada parado: tarefas 1a e 1b concluídas; próxima é a 2 (entrevista), sujeita ao time-box — ver plano abaixo.

## Fase 1 — progresso (GEMINI 14.2)

| Tarefa | Estado | Evidência |
|---|---|---|
| **1a** Core: config, SQLite WAL+FK, SQLAlchemy/Alembic, `audit_log`, `llm_usage`, auditoria, backup | ✅ **concluída em 25/11/2026** | `uv run pytest -q` → **14 passed**; `uv run alembic current` → `dc21a3a4054d (head)`; `PRAGMA journal_mode=wal`, `foreign_keys=1`; tabelas `audit_log`/`llm_usage` criadas pela migração `0001`; backup pré-migração com rotação (teste de integração falhava antes da correção — evidência de teste real) |
| **1b** Model Gateway básico (provedor por tarefa, Pydantic, fallback, `llm_usage`) | ✅ **concluída em 25/11/2026** | `uv run pytest -q` → **28 passed**; gateway com fallback, `ErroIndisponibilidade`, validação Pydantic com 1 nova tentativa limitada, registro de uso em `llm_usage`; adaptador Gemini via REST stdlib (sem dependência nova além de pydantic 2.14.4); **pendente: validar com `GEMINI_API_KEY` real** — JSON, saída estruturada e limites do free tier (6.2) |
| 2 Entrevista + perfil + metas + disponibilidade | ⬜ | |
| 3 Oportunidades + monitor envolvido + Telegram | ⬜ | |
| 4 Importação de edital + Edital Analyzer + revisão humana | ⬜ | fixture: IBGE 03/2026 |
| 5 Elegibilidade determinística | ⬜ | |
| 6 Disciplinas e conteúdos por cargo | ⬜ | |
| 7 Compatibilidade e ranking explicáveis | ⬜ | |
| 8 Planejamento reverso + plano semanal | ⬜ | |
| 9 Exportação de mão única para o Obsidian | ⬜ | requer `ATHENAI_VAULT_PATH` |
| 10 Diagnóstico de entrada | ⬜ | adiado para Fase 2 (sem banco de questões) |

## Pendente — plano da Fase 1 (tarefas de até 1 dia, ordem da seção 14.2)

| # | Tarefa | Estimativa | Risco principal |
|---|---|---|---|
| 1a | Core: config, SQLite WAL+FTS5, SQLAlchemy/Alembic, `audit_log`, `llm_usage` | ✅ **feita (25/11/2026)** | — |
| 1b | Model Gateway básico (provedor por tarefa, validação Pydantic, fallback, registro de tokens) | ✅ **feita (25/11/2026)** | — |
| 2 | Entrevista de entrada (blocos A–G, uma pergunta por vez, retomável) + `profile_fact` com origem + metas + `availability_slot` | 2 dias | estado da conversa e retomada |
| 3 | Cadastro manual de oportunidades + **envolver** `monitor_concursos.py` (não reescrever) + alerta Telegram | 1,5 dia | script mora em pasta de scratch do Antigravity (risco de limpeza) |
| 4 | Importação de edital PDF (PyMuPDF) + Edital Analyzer com revisão humana lado a lado | 2 dias | sem chave de LLM, extração fica manual — definir caminho mínimo |
| 5 | Eligibility Engine determinístico (4 estados, casos-limite com testes) | 1 dia | interpretação de requisitos ambíguos |
| 6 | Disciplinas e conteúdos programáticos por cargo | 0,5 dia | digitação do conteúdo do IBGE 03/2026 |
| 7 | Compatibilidade e ranking explicáveis (3 indicadores separados, pesos versionados) | 1,5 dia | misturar indicadores (proibido) e "chance" sem base |
| 8 | Planejamento reverso + plano semanal (Apêndice D, funções puras com testes) | 1,5 dia | fórmulas precisam de ajuste realista |
| 9 | Exportação de mão única para o Obsidian (idempotente, frontmatter + marcadores) | 1 dia | sobrescrever área do usuário (proibido) |
| 10 | Diagnóstico de entrada | 0,5 dia | **depende de questões** — sem banco, adia para Fase 2 |

**Total estimado: 13–15 dias úteis** dentro de um teto de 3 semanas corridas (GEMINI 3.3). Folga apertada: se faltar tempo, cortar de baixo para cima (10 → 9 → 8 …), nunca estendendo o prazo.

## Testes executados

- **Fase 1 (25/11/2026): `uv run pytest -q` → 28 passed in ~0,8 s:**
  - `tests/unit/test_config.py` (4): leitor de `.env` sem sobrescrever o ambiente, settings padrão e customizados;
  - `tests/unit/test_backup.py` (3): sem banco → `None`, preservação de conteúdo, rotação;
  - `tests/unit/test_audit.py` (3): PRAGMAs WAL/FK, persistência completa do `audit_log`, gravação visível por conexão externa;
  - `tests/integration/test_migracao.py` (2): `alembic upgrade` real cria tabelas com WAL+FTS5 e backup é gerado antes da migração de escrita;
  - `tests/unit/test_llm_gateway.py` (14): fallback entre provedores, indisponibilidade, rota default, validação Pydantic com tentativa limitada, remoção de cercas, chave ausente, parsing do payload Gemini, bloqueio de prompt e gravação em `llm_usage`;
  - `tests/unit/test_smoke.py` (2): importação do pacote e FTS5.
- Evidências de correção durante a entrega (testes pegaram defeitos reais): engine do Alembic pulava as PRAGMAs (WAL não era aplicado), `storage/` inexistente quebrava `upgrade`, `rotas={}` era confundido com `None` e recebia rotas padrão — todos corrigidos e re-testados.
- **Não cobertos:** entrevista, extração de edital, elegibilidade, ranking, plano, exportação, monitor (ainda não existem) e **chamada real ao Gemini** (sem chave no ambiente).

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

## Problemas conhecidos e riscos

1. **RAM no limite:** swap saturado; qualquer stack com serviço residente (Postgres, Docker, Ollama médio) pode congelar a máquina. Reforça ADR-002 e a regra de medir RAM em cada entrega pesada.
2. **`monitor_concursos.py` em pasta de scratch** (`~/.gemini/antigravity/scratch/`): pode ser limpa por ferramenta de terceiros. Risco de perda do script. *Ação proposta: copiá-lo para o repositório na tarefa 3 da Fase 1 (não alterar o original).*
3. **Divergência spec × realidade no banco de questões:** a seção 2.1 descreve "FastAPI + SQLite"; o projeto real é React+Vite+Supabase+JSON. Decisão (integrar/absorver/manter separado) é obrigatória antes da Fase 2 (seção 10.1) — pergunta 18.6.
4. **Sem chave de LLM configurada:** sem ela, Edital Analyzer (tarefa 4) e professor exigem caminho manual/mock. Precisa ser resolvido na pergunta 18.7.
5. **Tempo do usuário:** o próprio GEMINI 3.3 alerta que construir o AthenAI não pode consumir o tempo de estudo — o teto semanal (18.2) é o controle disso.
6. **Fixtures:** há editais reais em `~/Downloads` (IBGE 03/2026 — Recenseador 12º Censo Agropecuário; IVS 12/2026 — IFPB Cajazeiras; PROEXC 02/2026; provas IGECAP/CPCON/Cesgranrio), mas a extração esperada precisa ser escrita com o usuário (seção 13).

## Decisões tomadas

- [ADR-001](decisions/ADR-001-orquestracao-e-mcp.md) — orquestração: funções simples na Fase 1; PoC com limiares para LangGraph/Hermes/MCP.
- [ADR-002](decisions/ADR-002-sqlite-vs-postgresql.md) — SQLite WAL+FTS5 via SQLAlchemy/Alembic; gatilhos de migração medidos.
- [ADR-003](decisions/ADR-003-banco-de-questoes-concursando.md) — Concursando mantido separado; importação por arquivo na Fase 2.
- Decisão técnica reversível registrada: repositório de trabalho em `Documentos/Projeto Padrão/athenai` (clone novo do GitHub); clone antigo do scratch intocado. `.python-version` fixado em 3.12 para usar o Python do sistema (o `uv` havia baixado 3.14 gerenciado).

## Esforço restante e time-box

- **ALERTA DE TIME-BOX (GEMINI 3.3):** com **5 h/semana** e teto de 3 semanas corridas, a Fase 1 dispõe de **≈15 h**.
- **Consumido até aqui (estimativas das tarefas):** 1a ≈ 8 h + 1b ≈ 4 h = **≈12 h de 15 h** → **restam ≈3 h**.
- **Consequência:** a tarefa 2 (entrevista + perfil, estimada em ≈8 h) **não cabe** no restante do teto. Pela regra de corte (ordem inversa da 14.2), as tarefas 3–10 já ficam de fora; agora a decisão é do usuário (GEMINI 3.2 — mudança de escopo ex aprovação):
  - **(a)** aumentar o teto semanal (ex.: 10 h/semana → 30 h na janela, cabe a Fase 1 quase completa);
  - **(b)** aceitar a Fase 1 parcial (1a+1b+parte da 2) e revisar ordem/escopo depois do teto;
  - **(c)** manter 5 h e entregar só o essencial da tarefa 2 na janela.
- Janela da Fase 1: autorizada em 25/11/2026 → teto em ~16/12/2026; **congelamento de funcionalidades em 20/12/2026**.
- Construir o AthenAI não pode consumir o tempo destinado a estudar (GEMINI 3.3).

## Próxima tarefa recomendada

1. ⚠️ **URGENTE (hoje, 25/11):** confirmar se o usuário está **inscrito no IBGE 03/2026 — inscrições encerram hoje** (Anexo IV); taxa R$ 70,00 com pagamento até 27/11/2026 (não isentos).
2. **Decidir o time-box** (opções a/b/c acima): restam ≈3 h do teto de 15 h e a tarefa 2 leva ≈8 h.
3. Receber `GEMINI_API_KEY` para validar o gateway com chamada real (JSON, saída estruturada e limites do free tier — GEMINI 6.2); até lá, `ATHENAI_GEMINI_MODELO` pode ser ajustado no `.env`.
4. Receber os valores pendentes: caminho do cofre do Obsidian, `TELEGRAM_BOT_TOKEN`/`TELEGRAM_CHAT_ID`.
5. **Tarefa 2** (quando autorizada): entrevista de entrada bloco A–G com estado salvo por resposta, `profile_fact` com origem "declarado", metas e `availability_slot`.
