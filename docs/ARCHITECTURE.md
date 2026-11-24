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
│   ├── core/               # ⬜ config, banco, modelos base, auditoria, permissões (F1)
│   ├── interview/          # ⬜ entrevista e check-ins (F1)
│   ├── profile/            # ⬜ perfil e fatos com origem (F1)
│   ├── contests/           # ⬜ monitor, editais, elegibilidade, ranking (F1)
│   ├── planning/           # ⬜ planejamento reverso (F1)
│   ├── questions/          # ⬜ banco de questões (F2)
│   ├── teaching/           # ⬜ professor (F4)
│   ├── knowledge/          # ⬜ ingestão documental (F3)
│   ├── vault/              # ⬜ exportação Obsidian (F1)
│   └── llm/                # ⬜ Model Gateway (F1)
├── api/                    # ⬜ FastAPI + Alembic (F1)
├── web/                    # ⬜ só com telas que justifiquem (ADR)
├── tests/{unit,integration,fixtures}/  # ✅ unit com smoke test
├── docs/decisions/         # ✅ ADR-001, ADR-002
├── storage/                # ⬜ fora do Git: originais, processados, backups
├── GEMINI.md               # ✅ especificação mestra v4.0 congelada
├── AGENTS.md               # ✅ ponteiro para GEMINI.md
├── pyproject.toml          # ✅ projeto uv (deps de runtime vazias na Fase 0)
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

- **Existe:** documentação, decisões (ADR-001/002), pacote Python importável, 2 testes de fumaça passando.
- **Código externo a integrar (não modificado):** `monitor_concursos.py` (3 fontes, alertas locais, sem Telegram) em `~/.gemini/antigravity/scratch/`; projeto **Concursando/ConcursoQuestões** (React+Vite+Supabase, 17.698 questões em JSON) — destino a decidir por ADR antes da Fase 2 (GEMINI 10.1).
- **Nada mais existe.** Não há API, banco, entrevista, monitor embutido nem exportação para o Obsidian até aqui.
