# AthenAI

Sistema pessoal, local-first e independente de fornecedores de IA que atua como **mentor de estudos para concursos públicos**: entrevista o candidato, diagnostica o conhecimento real por questões, monitora e analisa editais, avalia elegibilidade com evidências, compara oportunidades, monta o plano reverso até cada prova e ensina com assistência decrescente. Registra tudo em notas navegáveis no Obsidian.

**Objetivo prioritário:** maximizar a probabilidade de aprovação em concursos nos próximos seis meses — região focal: Ceará e Paraíba (GEMINI.md, seção 2).

## Status

| Fase | Estado |
|---|---|
| Fase 0 — Fundação e diagnóstico | ✅ concluída (23/11/2026) |
| Fase 1 — Contest Intelligence MVP (teto: 3 semanas) | 🚧 em andamento — tarefas 1a ✅, 1b ✅ e 2 ✅; próxima: 3 (oportunidades + monitor) |
| Fases 2–4 (questões, knowledge, professor) | ⬜ não iniciadas |

Detalhes, pendências e medições: [`docs/PROJECT_STATUS.md`](docs/PROJECT_STATUS.md). Escopo e ordem das fases: `GEMINI.md`, seção 14.

## Regras do projeto

- **[`GEMINI.md`](GEMINI.md)** — Especificação Mestra v4.0 (versão congelada). Lido no início de toda sessão; seções 0–4, 12, 16 e 17 são permanentes; mudanças só por ADR (seção 3).
- [`AGENTS.md`](AGENTS.md) — ponteiro para o arquivo acima.
- ADRs: [`docs/decisions/`](docs/decisions/) — ADR-001 (orquestração/MCP), ADR-002 (SQLite vs PostgreSQL), ADR-003 (banco de questões) [ADR-004 — AthenAI Model Intelligence (AMI)](docs/decisions/ADR-004-athenai-model-intelligence.md), proposta futura ainda não implementada, e [ADR-005 — Diretrizes de experiência e linguagem visual](docs/decisions/ADR-005-diretrizes-de-experiencia-visual.md), diretrizes preliminares sem autorização para implementar frontend.

## Como rodar

Requisitos: Python 3.12 e [`uv`](https://docs.astral.sh/uv/) (ambientes já disponíveis nesta máquina).

```bash
uv sync                    # cria .venv e instala dependências
uv run pytest              # testes: 55 passed
uv run alembic upgrade head   # aplica as migrações (backup automático antes)
uv run alembic current     # mostra a revisão aplicada
uv run athenai entrevista  # entrevista de entrada (blocos A–G, retomável)
```

Banco: `storage/athenai.db` (SQLite WAL, fora do Git) — ver `docs/decisions/ADR-002-sqlite-vs-postgresql.md`.
Aplicação executável atual: `uv run athenai entrevista` (Fase 1, tarefa 2 concluída). O Model Gateway básico já existe; o AMI é uma evolução futura documentada no ADR-004 e não integra o escopo de implementação atual.

## Estrutura

```text
src/athenai/     # pacote único (core ✅, llm ✅, interview ✅, profile ✅; contests, planning, ... por fase)
cli.py           # CLI: `athenai entrevista` (terminal conversacional, Fase 1)
migrations/      # Alembic — migrações 0001 e 0002 aplicadas (backup automático antes)
api/             # FastAPI — adiado até haver consumidor
tests/           # unit/ ✅ e integration/ ✅ (55 testes); fixtures/ (editais reais, F1 tarefa 4)
docs/decisions/  # ADRs (001 orquestração, 002 SQLite, 003 questões)
storage/         # fora do Git: athenai.db + backups/ (rotação)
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
| `docs/decisions/` | ADR-001, ADR-002 |
