# AthenAI

Sistema pessoal, local-first e independente de fornecedores de IA que atua como **mentor de estudos para concursos públicos**: entrevista o candidato, diagnostica o conhecimento real por questões, monitora e analisa editais, avalia elegibilidade com evidências, compara oportunidades, monta o plano reverso até cada prova e ensina com assistência decrescente. Registra tudo em notas navegáveis no Obsidian.

**Objetivo prioritário:** maximizar a probabilidade de aprovação em concursos nos próximos seis meses — região focal: Ceará e Paraíba (GEMINI.md, seção 2).

## Status

| Fase | Estado |
|---|---|
| Fase 0 — Fundação e diagnóstico | ✅ concluída (23/11/2026) |
| Fase 1 — Contest Intelligence MVP (ordem: GEMINI 14.2) | ✅ concluída (28/11/2026) — tarefas 1a–9, 203 testes passando |
| Fase 2 — Banco de questões, tentativas, erros, revisão, desempenho, diagnóstico (GEMINI 10.1–10.3) | ✅ **concluída (29/11/2026)** — modelos, migração 0005, importador, regras de negócio, CLI, 241 testes totais |
| Fase 3 — Knowledge Engine: ingestão, chunking, busca FTS5, Q&A com citações (GEMINI 14.4) | ✅ **concluída (29/11/2026)** — modelos, migração 0006, ingestão, busca, Q&A, CLI, 270 testes totais (parte dos 304) |
| Fase 3b — Simulados, Knowledge Graph, Professor (GEMINI 10.4, 11, 12) | ✅ **concluída (29/11/2026)** — ✅ Simulados concluídos (migração 0007, 9 testes); ✅ Planejamento reverso Fase 2 (6 testes); ✅ Professor adaptativo (12 testes); ✅ Knowledge Graph (18 testes, CLI `athenai questoes grafo`); ✅ Professor avançado (11 testes, aula/guiada/desafio/dependência/SM-2, CLI `athenai questoes professor`); **333 testes totais** |
| Fase 4 — Empacotamento, executável standalone, métricas finais, documentação (GEMINI 13, 14.5, 14.6) | ✅ **concluída (29/11/2026)** — executável `dist/athenai` (~40 MB), 7 benchmarks (0.15s total, 3.3 MB RAM), 333 testes + 7 benchmarks |
| GUI local (FastAPI + HTMX, ADR-005) | ✅ **concluída (30/11/2026)** — 7 páginas, assets 100% locais (sem CDN), JS vanilla acessível, chat do Professor integrado ao Knowledge Engine + Model Gateway, **358 testes totais** |

Detalhes, pendências e medições: [`docs/PROJECT_STATUS.md`](docs/PROJECT_STATUS.md). Escopo e ordem das fases: `GEMINI.md`, seção 14.

## Regras do projeto

- **[`GEMINI.md`](GEMINI.md)** — Especificação Mestra v4.0 (versão congelada). Lido no início de toda sessão; seções 0–4, 12, 16 e 17 são permanentes; mudanças só por ADR (seção 3).
- [`AGENTS.md`](AGENTS.md) — ponteiro para o arquivo acima.
- ADRs: [`docs/decisions/`](docs/decisions/) — ADR-001 (orquestração), ADR-002 (SQLite vs PostgreSQL), ADR-003 (banco de questões) [ADR-004 — AthenAI Model Intelligence (AMI)](docs/decisions/ADR-004-athenai-model-intelligence.md), ADR-005 (diretrizes de experiência e linguagem visual) |

## Como rodar

Requisitos: Python 3.12 e [`uv`](https://docs.astral.sh/uv/) (ambientes já disponíveis nesta máquina).

```bash
uv sync                    # cria .venv e instala dependências
uv run pytest              # testes: 364 passed
uv run alembic upgrade head   # aplica as migrações (backup automático antes)
uv run alembic current     # mostra a revisão aplicada (9fdf554d5554 head)

# Fase 1
uv run athenai entrevista  # entrevista de entrada (blocos A–G, retomável)
uv run athenai oportunidade listar   # oportunidades cadastradas
uv run athenai monitor     # verificação única do monitor (alerta terminal/Telegram)
uv run athenai edital importar edital.pdf  # importa edital PDF
uv run athenai edital revisar <chave>  # revisão humana lado a lado
uv run athenai elegibilidade <chave>  # avaliar elegibilidade para um edital
uv run athenai disciplinas <chave>    # listar disciplinas e tópicos do edital
uv run athenai compatibilidade <chave>  # avaliar compatibilidade (adequação, prontidão, probabilidade)
uv run athenai plano <chave>           # gerar plano semanal reverso até a prova
uv run athenai vault exportar          # exportar notas para o Obsidian (idempotente)
uv run athenai biblioteca salvar <chave>  # salva edital na biblioteca

# Fase 2 — Banco de questões
uv run athenai questoes importar path/to/questoes.json --banca Cebraspe --ano 2026 --orgao IBGE --cargo Recenseador
uv run athenai questoes responder <id> --resposta A --assistencia independente
uv run athenai questoes erro <attempt_id> --causa desconhecimento --origem confirmada
uv run athenai questoes revisao        # listar revisões pendentes hoje
uv run athenai questoes desempenho     # relatórios por assunto/disciplina/banca
uv run athenai questoes grafo          # grafo de conhecimento (nós, arestas, conceitos fracos; --exportar)
uv run athenai questoes professor aula --disciplina "Língua Portuguesa" --assunto "Acentuação"
uv run athenai questoes professor guiada --disciplina "Português" --questao 101
uv run athenai questoes professor desafio --disciplina "Português" --questao 101 --tipo-desafio tentar_antes
uv run athenai questoes professor dependencia --disciplina "Português" --assunto "Concordância"
uv run athenai diagnostico --edital ibge-2026-recenseador --disciplinas "Língua Portuguesa" "Raciocínio Lógico" --qtd 5

# Fase 3 — Knowledge Engine
uv run athenai conhecimento importar path/to/documento.pdf --oportunidade 1 --edital 1
uv run athenai conhecimento listar --limite 20
uv run athenai conhecimento buscar "direito constitucional" --oportunidade 1
uv run athenai conhecimento perguntar "O que são direitos fundamentais?" --top-k 5
uv run athenai conhecimento reindexar
```

# Fase 4 — Executável standalone (GEMINI 13)

```bash
# Build do executável (requer extra 'build' com pyinstaller)
uv sync --extra build
uv run python scripts/build_executable.py

# Ou diretamente com PyInstaller
uv run pyinstaller athenai.spec

# Executável gerado em dist/athenai (~90 MB)
./dist/athenai --help
./dist/athenai entrevista
./dist/athenai simulado listar
./dist/athenai questoes grafo --exportar
./dist/athenai plano ibge-03-2026 --versao 11 --com-conhecimento
```

# Interface web local (GUI, FastAPI + HTMX — ADR-005)

```bash
# Instalar dependências da GUI
uv sync --extra gui

# Abrir a interface (http://127.0.0.1:8000)
uv run athenai gui --abrir

# Porta/host customizados
uv run athenai gui --host 0.0.0.0 --porta 9000

# Atalho gráfico (menu e área de trabalho do Linux Mint)
scripts/athenai-gui.sh          # sobe o servidor e abre o navegador
# já instalado em ~/.local/share/applications/athenai-gui.desktop e ~/Desktop

# Atalho do terminal (mesmo código e mesmo banco da GUI)
ln -sf "$(pwd)/scripts/athenai.sh" ~/.local/bin/athenai   # athenai → .venv do projeto

# Executável standalone (sem Python instalado) — dados em
# ~/.local/share/athenai/storage/athenai.db, ou ATHENAI_DB_PATH=/caminho/existente
./dist/athenai --help
```

Páginas: **Dashboard** (resumo real via `athenai resumo`), **Professor** (chat real: pergunta → busca FTS5 no Knowledge Engine → resposta do Model Gateway, com fontes só quando o acervo foi consultado), **Simulados**, **Questões** (importar/responder/erro/revisão/desempenho/grafo/professor), **Planejamento**, **Conhecimento** (importar/buscar/perguntar) e **Configuração**.

Características:

- **Sem CDN:** todos os assets (HTMX, ícones, fontes) ficam em `src/athenai/gui/static/vendor/` — nenhuma requisição externa.
- **JS vanilla** com microinterações que respeitam `prefers-reduced-motion` e **navegação plenamente utilizável com JavaScript desligado** (sidebar vira barra horizontal; formulários fazem POST de página inteira).
- **Sem lógica duplicada:** a GUI executa o mesmo código da CLI (`run_cli` → binário `athenai` do ambiente, com `ATHENAI_DB_PATH` fixado).
- Responsiva validada em 1440/1366/768/390 px.

**Métricas de performance (Fase 4 — `uv run python -m athenai.core.benchmark`):**

| Benchmark | Tempo | Memória | CPU |
|---|---|---|---|
| `db_init_memory` | 0.018s | 3.3 MB | 108% |
| `import_questions_14` (14 questões) | 0.040s | 2.3 MB | 126% |
| `fts5_search` | 0.019s | 0.6 MB | 54% |
| `planejamento_reverso` | 0.012s | 0.0 MB | 85% |
| `grafo_construcao` | 0.014s | 0.1 MB | 143% |
| `professor_dominio` | 0.020s | 0.2 MB | 101% |
| `simulado_completo` | 0.031s | 0.4 MB | 98% |
| **Total (7 testes)** | **0.15s** | **3.3 MB (pico)** | — |

Resultados completos em `benchmark_results.json`.

Banco: `storage/athenai.db` (SQLite WAL, fora do Git) — ver `docs/decisions/ADR-002-sqlite-vs-postgresql.md`.
Aplicações executáveis atuais (Fase 1): `athenai entrevista` (tarefa 2), `athenai oportunidade` e `athenai monitor` (tarefa 3 — alertas Telegram só com `TELEGRAM_BOT_TOKEN`/`TELEGRAM_CHAT_ID` no `.env`), `athenai edital` (tarefa 4 — importação, revisão humana), `athenai elegibilidade|disciplinas|compatibilidade|plano` (tarefas 5–8) e `athenai vault exportar` (tarefa 9 — notas idempotentes no cofre, requer `ATHENAI_VAULT_PATH` no `.env` ou `--vault`).
Aplicações executáveis Fase 2: `athenai questoes importar|responder|erro|revisao|desempenho|grafo|professor`, `athenai diagnostico` e `athenai simulado gerar|iniciar|responder|concluir|relatorio|listar`.
Aplicações executáveis Fase 3: `athenai conhecimento importar|listar|mostrar|remover|buscar|perguntar|reindexar`. O Model Gateway básico já existe; o AMI é uma evolução futura documentada no ADR-004 e não integra o escopo de implementação atual.
Aplicação executável Fase 4: `dist/athenai` — binário standalone (~40 MB), todos subcomandos funcionam sem `.venv` ou Python instalado.
Aplicação executável — GUI: `athenai gui` — interface web local (Dashboard, Professor, Simulados, Questões, Planejamento, Conhecimento, Configuração); ações executam os subcomandos `athenai` correspondentes via subprocess.

## Estrutura

```text
src/athenai/     # pacote único (core ✅, llm ✅, interview ✅, profile ✅, contests ✅, vault ✅, questions ✅, knowledge ✅, gui ✅)
cli.py           # CLI: `athenai entrevista|oportunidade|monitor|edital|biblioteca|elegibilidade|disciplinas|compatibilidade|plano|vault|questoes|diagnostico|conhecimento|professor|simulado|gui`
gui/             # FastAPI + Jinja2 + HTMX local (main.py, templates/, static/ com vendor/ sem CDN)
scripts/         # monitor_concursos.py — cópia íntegra do script original (não modificado)
migrations/      # Alembic — migrações 0001–0007 aplicadas (backup automático antes)
api/             # FastAPI — adiado até haver consumidor
tests/           # unit/ ✅ e integration/ ✅ (364 testes); fixtures/ (editais reais, questões IBGE 2026)
storage/         # fora do Git: athenai.db + backups/ (rotação) + biblioteca_editais/
docs/decisions/  # ADRs (001 orquestração, 002 SQLite, 003 questões, 004 AMI, 005 UX visual)
GEMINI.md        # especificação mestra congelada
```

## Restrições de hardware

Alvo: Intel i5-1235U, 8 GB RAM, SSD ~256 GB. Banco em SQLite (WAL + FTS5, ADR-002), sem serviços residentes, sem modelos locais grandes como requisito — APIs externas opcionais via Model Gateway (GEMINI.md, seções 6.1–6.3).

## Documentos

| Arquivo | Conteúdo |
|---|---|
| `GEMINI.md` | Especificação Mestra v4.0 (fonte normativa) |
| `docs/ARCHITECTURE.md` | Arquitetura, stack e fluxo de dados |
| `docs/INTEGRACAO_CONCURSANDO.md` | Roadmap de sincronização unidirecional, biblioteca de recursos e limites para ingestão externa |
| `docs/PROJECT_STATUS.md` | Status da sessão, testes, medições e pendências |
| `docs/ROADMAP_ORGANIZADOR_ADAPTATIVO.md` | Proposta futura do Organizador Central: priorização adaptativa para concursos e faculdade |
| `docs/decisions/ADR-011-coordenador-de-estudos.md` | Proposta futura do Coordenador: tick determinístico, caixa de entrada, perguntas e autonomia governada |
| `docs/decisions/` | ADR-001 (orquestração), ADR-002 (SQLite), ADR-003 (questões), ADR-004 (AMI), ADR-005 (UX visual), ADR-011 (Coordenador — proposta) |
