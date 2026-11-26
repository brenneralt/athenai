# AthenAI — Arquitetura

> Estado: **Fase 0** (fundação e diagnóstico). Este documento descreve o que foi decidido e o que existe. O que não existe está marcado como "previsto". Fonte normativa: `GEMINI.md` (Especificação Mestra v4.0).

## 1. Visão

Mentor de estudos local-first para concursos públicos: entrevista o candidato, diagnostica por questões, analisa editais, avalia elegibilidade por código determinístico, compara oportunidades, monta o plano reverso até cada prova e ensina com assistência decrescente — exportando notas para o Obsidian.

## 2. Princípios que moldam a arquitetura

| Princípio (GEMINI.md) | Consequência técnica |
|---|---|
| Local-first e privacidade (4.1) | Banco e arquivos na máquina do usuário; APIs externas opcionais e restritas |
| Independência de modelos (4.2) | Nenhum módulo de negócio conhece um provedor — tudo passa pelo **Model Gateway** |
| Regras em código, não em prompts (4.3) | Elegibilidade, ranking, planejamento, revisão e permissões são funções tipadas e testadas; saídas de LLM passam por validação Pydantic |
| Origem de cada informação (4.4) | Todo fato gravado tem `origem` (declarado/medido/oficial/secundário/inferido/importado) e `data` |
| Monólito modular (4.6) | Um único processo; módulos de baixo acoplamento; sem microsserviços/filas/caches |
| Conteúdo externo é dado não confiável (12.1) | Modelo que lê edital não tem ferramentas de escrita na mesma chamada; URLs limitadas a domínios configurados |

## 3. Stack decidida (Fase 0)

| Camada | Escolha | Onde foi decidido |
|---|---|---|
| Linguagem/backend | Python 3.12 (sistema), `uv` como gerenciador | GEMINI 6.1 |
| Banco | SQLite 3.45 (WAL + FTS5) via SQLAlchemy 2 + Alembic | **ADR-002** |
| Interface Fase 1 | CLI/TUI conversacional + páginas web locais somente leitura se úteis; React só com ADR | GEMINI 6.1 |
| Orquestração | Funções e máquinas de estado simples; nenhum framework na Fase 1 | **ADR-001** |
| Documentos | PyMuPDF primeiro; Docling/OCR só quando exigido | GEMINI 6.1 |
| Alertas | Telegram via script simples (bot API) | GEMINI 6.1 |
| Modelos | Model Gateway único; Gemini (free tier), Groq, DeepSeek, OpenAI, Anthropic, Ollama 1B–3B | GEMINI 6.2 |
| Testes | `pytest` (unit/integration/fixtures) | GEMINI 13 |

## 4. Estrutura do repositório

Estrutura alvo (GEMINI 7) com o que **existe hoje**:

```text
athenai/
├── src/athenai/            # ✅ esqueleto (Fase 0) — módulos entram por fase:
│   ├── core/               # ✅ config, SQLite WAL+FK (ADR-002), models (audit_log,
│   │                       #    llm_usage), auditoria, backup com rotação (F1, tarefa 1a)
│   ├── interview/          # ⬜ entrevista e check-ins (F1)
│   ├── profile/            # ⬜ perfil e fatos com origem (F1)
│   ├── contests/           # ⬜ monitor, editais, elegibilidade, ranking (F1)
│   ├── planning/           # ⬜ planejamento reverso (F1)
│   ├── questions/          # ⬜ banco de questões (F2)
│   ├── teaching/           # ⬜ professor (F4)
│   ├── knowledge/          # ⬜ ingestão documental (F3)
│   ├── vault/              # ⬜ exportação Obsidian (F1)
│   └── llm/                # ✅ Model Gateway: erros, gateway (fallback + validação
│                           #    Pydantic), adaptador Gemini REST, registro em llm_usage (1b)
├── api/                    # ⬜ FastAPI (adiado: sem consumidor — decisão registrada)
├── web/                    # ⬜ só com telas que justifiquem (ADR)
├── migrations/             # ✅ Alembic: env.py com Settings + backup pré-migração
│   └── versions/           # ✅ 0001: cria audit_log e llm_usage
├── tests/{unit,integration,fixtures}/  # ✅ 28 testes (config, backup, auditoria, migração, gateway)
├── docs/decisions/         # ✅ ADR-001, ADR-002, ADR-003
├── storage/                # ✅ fora do Git: athenai.db (WAL) + backups/ com rotação
├── GEMINI.md               # ✅ especificação mestra v4.0 congelada
├── AGENTS.md               # ✅ ponteiro para GEMINI.md
├── pyproject.toml          # ✅ projeto uv (SQLAlchemy 2.1.9 + Alembic 1.20.1)
├── .python-version         # ✅ 3.12 (Python do sistema)
├── .env.example            # ✅ chaves provisionais
└── README.md               # ✅
```

Regras: sem pastas vazias; `storage/`, `.env` e bancos fora do Git; dados de demonstração separados de dados reais.

## 5. Fluxo de dados principal (Fase 1, previsto)

```text
monitor (fontes oficiais) ──► opportunity / opportunity_source / opportunity_update
                                      │
edital PDF ──► PyMuPDF ──► LLM (sem ferramentas) ──► schema Pydantic ──► revisão humana
                                      │
                                      ▼
              notice_version · requirement (com página/trecho) · subject/topic
                                      │
perfil (entrevista, origem=declarado) ─┴─► Eligibility Engine (código) ──► estados:
                                            elegível / provavelmente elegível /
                                            não elegível / indeterminado
                                      │
                                      ▼
Compatibility (3 indicadores separados) ──► Strategic Ranking ──► Preparation Plan
                                      │
                                      ▼
                        vault Obsidian (mão única, exportação idempotente)
```

## 6. Camadas (GEMINI 11)

1. **AthenAI** — processamento e regras (fonte de verdade dos cálculos).
2. **Banco** — fonte estruturada de verdade (SQLite, seção 8 do GEMINI).
3. **Obsidian** — visualização e leitura humana em Markdown, com frontmatter estável e regiões `<!-- athenai:inicio -->…<!-- athenai:fim -->` preservando o que o usuário escreveu.

## 7. Restrições de hardware (medido)

Máquina alvo: i5-1235U, 8 GB RAM, SSD ~256 GB. Em 23/11/2026: 1,6 GiB livres, zram saturado — logo: processamento documental em lotes/streaming, sem processos residentes, sem modelos locais grandes, medição de RAM/CPU em cada entrega pesada (registrada em `PROJECT_STATUS.md`).

## 8. Estado atual vs. previsto

- **Existe (Fase 1, tarefas 1a + 1b — 25/11/2026):** `core/` com `Settings` (ambiente + `.env` sem dependência externa), engine SQLite com WAL/FK (ADR-002), `audit_log` e `llm_usage` (GEMINI 8), `registrar_auditoria` determinística, backup do banco com a API do SQLite e rotação de 10 arquivos; Alembic com migração `0001` e **backup automático antes de qualquer migração de escrita** (comandos de leitura não geram backup). `llm/` com **Model Gateway**: seleção de provedor por tarefa, fallback, `ErroIndisponibilidade`, validação Pydantic com 1 nova tentativa limitada, registro de uso em `llm_usage` e adaptador Gemini via REST (stdlib). **28 testes passando**.
- **Decisão registrada:** FastAPI (`api/`) adiado até haver consumidor real — a Fase 1 começa por CLI; regra reversível, sem ADR (biblioteca/estrutura, GEMINI 3.2).
- **Pendência de validação (GEMINI 6.2):** chamada real ao Gemini com `GEMINI_API_KEY`; confirmar modelo (`ATHENAI_GEMINI_MODELO`, ajustável no `.env`) e limites do free tier antes de depender deles.
- **Próximo (tarefa 2, sujeito ao time-box):** entrevista de entrada com blocos A–G, estado salvo por resposta, `profile_fact` com origem declarada, metas e `availability_slot`.
- **Código externo a integrar (não modificado):** `monitor_concursos.py` (3 fontes, alertas locais, sem Telegram) em `~/.gemini/antigravity/scratch/`; projeto **Concursando/ConcursoQuestões** (React+Vite+Supabase, 17.698 questões em JSON) — mantido separado, importação por arquivo (ADR-003).
- **Ainda não existe:** API, entrevista, monitor embutido, extração de edital, elegibilidade, ranking, plano e exportação para o Obsidian.
