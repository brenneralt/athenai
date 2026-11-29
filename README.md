# AthenAI

Sistema pessoal, local-first e independente de fornecedores de IA que atua como **mentor de estudos para concursos públicos**: entrevista o candidato, diagnostica o conhecimento real por questões, monitora e analisa editais, avalia elegibilidade com evidências, compara oportunidades, monta o plano reverso até cada prova e ensina com assistência decrescente. Registra tudo em notas navegáveis no Obsidian.

**Objetivo prioritário:** maximizar a probabilidade de aprovação em concursos nos próximos seis meses — região focal: Ceará e Paraíba (GEMINI.md, seção 2).

## Status

| Fase | Estado |
|---|---|
| Fase 0 — Fundação e diagnóstico | ✅ concluída (23/11/2026) |
| Fase 1 — Contest Intelligence MVP (ordem: GEMINI 14.2) | ✅ concluída (28/11/2026) — tarefas 1a–9, 203 testes passando |
| Fase 2 — Banco de questões, tentativas, erros, revisão, desempenho, diagnóstico (GEMINI 10.1–10.3) | ✅ **concluída (29/11/2026)** — modelos, migração 0005, importador, regras de negócio, CLI, 241 testes totais |
| Fase 3 — Simulados, Knowledge Graph, Professor (GEMINI 10.4, 11, 12) | ⬜ não iniciada |
| Fase 4 — Polimento, embalagem, métricas finais (GEMINI 13) | ⬜ não iniciada |

Detalhes, pendências e medições: [`docs/PROJECT_STATUS.md`](docs/PROJECT_STATUS.md). Escopo e ordem das fases: `GEMINI.md`, seção 14.

## Regras do projeto

- **[`GEMINI.md`](GEMINI.md)** — Especificação Mestra v4.0 (versão congelada). Lido no início de toda sessão; seções 0–4, 12, 16 e 17 são permanentes; mudanças só por ADR (seção 3).
- [`AGENTS.md`](AGENTS.md) — ponteiro para o arquivo acima.
- ADRs: [`docs/decisions/`](docs/decisions/) — ADR-001 (orquestração), ADR-002 (SQLite vs PostgreSQL), ADR-003 (banco de questões) [ADR-004 — AthenAI Model Intelligence (AMI)](docs/decisions/ADR-004-athenai-model-intelligence.md), ADR-005 (diretrizes de experiência e linguagem visual) |

## Como rodar

Requisitos: Python 3.12 e [`uv`](https://docs.astral.sh/uv/) (ambientes já disponíveis nesta máquina).

```bash
uv sync                    # cria .venv e instala dependências
uv run pytest              # testes: 241 passed
uv run alembic upgrade head   # aplica as migrações (backup automático antes)
uv run alembic current     # mostra a revisão aplicada (b5285441d506 head)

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
uv run athenai diagnostico --edital ibge-2026-recenseador --disciplinas "Língua Portuguesa" "Raciocínio Lógico" --qtd 5
```

Banco: `storage/athenai.db` (SQLite WAL, fora do Git) — ver `docs/decisions/ADR-002-sqlite-vs-postgresql.md`.
Aplicações executáveis atuais (Fase 1): `athenai entrevista` (tarefa 2), `athenai oportunidade` e `athenai monitor` (tarefa 3 — alertas Telegram só com `TELEGRAM_BOT_TOKEN`/`TELEGRAM_CHAT_ID` no `.env`), `athenai edital` (tarefa 4 — importação, revisão humana), `athenai elegibilidade|disciplinas|compatibilidade|plano` (tarefas 5–8) e `athenai vault exportar` (tarefa 9 — notas idempotentes no cofre, requer `ATHENAI_VAULT_PATH` no `.env` ou `--vault`).
Aplicações executáveis Fase 2: `athenai questoes importar|responder|erro|revisao|desempenho` e `athenai diagnostico`. O Model Gateway básico já existe; o AMI é uma evolução futura documentada no ADR-004 e não integra o escopo de implementação atual.

## Estrutura

```text
src/athenai/     # pacote único (core ✅, llm ✅, interview ✅, profile ✅, contests ✅, vault ✅, questions ✅; planning, knowledge, teacher por fase)
cli.py           # CLI: `athenai entrevista|oportunidade|monitor|edital|biblioteca|elegibilidade|disciplinas|compatibilidade|plano|vault|questoes|diagnostico`
scripts/         # monitor_concursos.py — cópia íntegra do script original (não modificado)
migrations/      # Alembic — migrações 0001–0005 aplicadas (backup automático antes)
api/             # FastAPI — adiado até haver consumidor
tests/           # unit/ ✅ e integration/ ✅ (241 testes); fixtures/ (editais reais, questões IBGE 2026)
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
| `docs/PROJECT_STATUS.md` | Status da sessão, testes, medições, plano da Fase 1 |
| `docs/decisions/` | ADR-001 (orquestração), ADR-002 (SQLite), ADR-003 (questões), ADR-004 (AMI), ADR-005 (UX visual) |
