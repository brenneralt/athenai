# AthenAI — Arquitetura

> Estado: **Fase 1** (edital importação concluída). Este documento descreve o que foi decidido e o que existe. O que não existe está marcado como "previsto". Fonte normativa: `GEMINI.md` (Especificação Mestra v4.0 congelada).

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
├── src/athenai/            # ✅ pacote em evolução — módulos entram por fase:
│   ├── core/               # ✅ config, SQLite WAL+FK (ADR-002), models (audit_log,
│   │                       #    llm_usage), auditoria, backup com rotação (F1, tarefa 1a)
│   ├── interview/          # ✅ catálogo A–G, motor retomável, modelos (F1, tarefa 2)
│   ├── profile/            # ✅ profile_fact (origem/estado), goal, availability_slot (2)
│   ├── contests/           # ✅ oportunidades (9.1), adaptador do monitor, Telegram (3), \\
│   │                       #    edital/pydantic (tarefa 4), revisão humana |
│   ├── planning/           # ⬜ planejamento reverso (F1)
│   ├── questions/          # ⬜ banco de questões (F2)
│   ├── teaching/           # ⬜ professor (F4)
│   ├── knowledge/          # ⬜ ingestão documental (F3)
│   ├── vault/              # ⬜ exportação Obsidian (F1)
│   └── llm/                # ✅ Model Gateway: erros, gateway (fallback + validação
│                           #    Pydantic), adaptador Gemini REST, registro em llm_usage (1b)
├── cli.py                  # ✅ `athenai entrevista|oportunidade|monitor|edital|biblioteca` (6.1)
├── scripts/                # ✅ monitor_concursos.py (cópia íntegra do original, sem alterações)
├── api/                    # ⬜ FastAPI (adiado: sem consumidor — decisão registrada)
├── web/                    # ⬜ só com telas que justifiquem (ADR)
├── migrations/             # ✅ Alembic: env.py com Settings + backup pré-migração
│   └── versions/           # ✅ 0001 audit_log/llm_usage; 0002 perfil + entrevista;
│                           #    0003 opportunity + fontes + histórico; 0004 position/requirement
├── tests/{unit,integration,fixtures}/  # ✅ 112 testes (config, backup, auditoria, migração,
│                                       #    gateway, catálogo, perfil, motor, oportunidades,
│                                       #    monitor, Telegram, CLI ponta a ponta, revisão)
├── docs/decisions/         # ✅ ADR-001, ADR-002, ADR-003
├── storage/                # ✅ fora do Git: athenai.db (WAL) + backups/ com rotação + biblioteca_editais/
├── GEMINI.md               # ✅ especificação mestra v4.0 congelada
├── AGENTS.md               # ✅ ponteiro para GEMINI.md
├── pyproject.toml          # ✅ projeto uv (SQLAlchemy, Alembic, Pydantic) + script `athenai`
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
              notice_version (PDF + texto por página) · Position/Requirement (com página/trecho/origem) (com página/trecho) · subject/topic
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

- **Existe (Fase 1, tarefas 1a + 1b + 2 + 3 + 4 — 28/11/2026):** `core/` com `Settings` (ambiente + `.env` sem dependência externa), engine SQLite com WAL/FK (ADR-002), `audit_log` e `llm_usage` (GEMINI 8), `registrar_auditoria` determinística, backup do banco com a API do SQLite e rotação de 10 arquivos; Alembic com migrações `0001`–`0004` e **backup automático antes de qualquer migração de escrita** (comandos de leitura não geram backup). `llm/` com **Model Gateway**: seleção de provedor por tarefa, fallback, `ErroIndisponibilidade`, validação Pydantic com 1 nova tentativa limitada, registro de uso em `llm_usage` e adaptador Gemini via REST (stdlib). `interview/` + `profile/` com a **entrevista de entrada** (catálogo A–G, motor retomável, fatos com origem "declarado", metas e disponibilidade). `contests/` com **oportunidades** (`opportunity` + fontes + histórico, transição só para frente, regra "rumor não é oportunidade"), **adaptador do `monitor_concursos.py`** (script copiado íntegro para `scripts/`, envolvido sem reescrita: baseline, detecção de mudança, falhas auditadas), **edital** (PyMuPDF + Pydantic Apêndice B + revisão humana lado a lado com overlay `correcoes`), **biblioteca de editais históricos** (storage/biblioteca_editais/ via Settings, CLI `athenai biblioteca listar|salvar`) e **alertas Telegram** (bot API simples). **`cli.py`** com `athenai entrevista|oportunidade|monitor|edital|biblioteca`. **112 testes passando** (86 originais + 26 novos, incluindo testes de revisão de campos de lista como requisitos_adicionais). Corrigidos: estado_revisao "conferido" → "confirmado"/"corrigido"; caminho absoluto em biblioteca.py → Settings; contrato `ultima_versao` → `ultima`.
- **Decisão registrada:** FastAPI (`api/`) adiado até haver consumidor real — a Fase 1 começa por CLI; regra reversível, sem ADR (biblioteca/estrutura, GEMINI 3.2).
- **Pendência de validação (GEMINI 6.2):** chamada real ao Gemini com `GEMINI_API_KEY`; confirmar modelo (`ATHENAI_GEMINI_MODELO`, ajustável no `.env`) e limites do free tier antes de depender deles. Idem `TELEGRAM_BOT_TOKEN`/`TELEGRAM_CHAT_ID` (sem credenciais, o monitor avisa "Telegram não configurado").
- **Próximo (tarefa 4):** importação de edital PDF (PyMuPDF) + Edital Analyzer com revisão humana — fixture: IBGE 03/2026. Horas sem teto desde 27/11/2026 (decisão do usuário); ordem da GEMINI 14.2, congelamento em 20/12/2026.
- **Código externo a integrar (não modificado):** cópia íntegra do `monitor_concursos.py` em `scripts/` (original no scratch permanece intocado); projeto **Concursando/ConcursoQuestões** (React+Vite+Supabase, 17.698 questões em JSON) — mantido separado, importação por arquivo (ADR-003).
- **Ainda não existe:** API, extração de edital, elegibilidade, ranking, plano e exportação para o Obsidian.

## 9. Experiência e interface futura

As diretrizes preliminares de experiência e linguagem visual estão registradas no [ADR-005](decisions/ADR-005-diretrizes-de-experiencia-visual.md). Elas orientam futuras decisões de UX, mas **não representam uma interface já existente nem autorizam implementar frontend**.

A proposta considera navegação por áreas, espaço central de trabalho, contexto opcional e acesso consistente ao assistente. A escolha entre um ambiente de trabalho pessoal, uma experiência conversacional ou uma composição híbrida permanece em aberto até prototipagem e validação. Tema, paleta e componentes também são hipóteses revisáveis.

A organização futura do AMI em Visão geral, Model Registry, Routing Intelligence, Performance & Evaluation e Policies & Governance é apenas referência de navegação; o subsistema continua no backlog conforme ADR-004. O Obsidian permanece camada complementar de exploração do grafo, sem substituir o banco estruturado.

**Restrições:** não adicionar React/Vite/Tailwind, páginas, componentes, módulos vazios ou serviços residentes por causa deste ADR. A CLI e a Fase 1 permanecem inalteradas. A interface só entra no roadmap quando uma tarefa real justificar seu custo.

