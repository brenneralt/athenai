# AthenAI — Arquitetura

> Estado: **Fase 2 concluída (29/11/2026)** — banco de questões, tentativas, análise de erros, revisão espaçada (SM-2), desempenho e diagnóstico de entrada. Fase 1 completa (tarefas 1a–9). Este documento descreve o que foi decidido e o que existe. O que não existe está marcado como "previsto". Fonte normativa: `GEMINI.md` (Especificação Mestra v4.0 congelada).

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
│   ├── planning/           # ✅ planejamento reverso (F1, tarefa 8)
│   ├── questions/          # ✅ banco de questões (F2 — GEMINI 10.1–10.3): Question, Attempt,
│   │                       #    ErrorAnalysis, SpacedRepetitionCard, DiagnosticSession, DiagnosticItem
│   ├── teaching/           # ⬜ professor (F4)
│   ├── knowledge/          # ⬜ ingestão documental (F3)
│   ├── vault/              # ✅ exportação Obsidian: notas idempotentes com
│   │                       #    frontmatter estável + marcadores (F1, tarefa 9)
│   └── llm/                # ✅ Model Gateway: erros, gateway (fallback + validação
│                           #    Pydantic), adaptador Gemini REST, registro em llm_usage (1b)
├── cli.py                  # ✅ `athenai entrevista|oportunidade|monitor|edital|biblioteca|elegibilidade|disciplinas|compatibilidade|plano|vault|questoes|diagnostico`
├── scripts/                # ✅ monitor_concursos.py (cópia íntegra do original, sem alterações)
├── api/                    # ⬜ FastAPI (adiado: sem consumidor — decisão registrada)
├── web/                    # ⬜ só com telas que justifiquem (ADR)
├── migrations/             # ✅ Alembic: env.py com Settings + backup pré-migração
│   └── versions/           # ✅ 0001 audit_log/llm_usage; 0002 perfil + entrevista;
│                           #    0003 opportunity + fontes + histórico; 0004 position/requirement;
│                           #    0005 question/attempt/error/sr_card/diagnostic/exam/prep
├── tests/{unit,integration,fixtures}/  # ✅ 241 testes (config, backup, auditoria, migração,
│                                       #    gateway, catálogo, perfil, motor, oportunidades,
│                                       #    monitor, Telegram, CLI ponta a ponta, revisão,
│                                       #    elegibilidade, disciplinas, compatibilidade,
│                                       #    planejamento, exportação Obsidian, questões F2)
├── docs/decisions/         # ✅ ADR-001, ADR-002, ADR-003, ADR-004, ADR-005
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

### **Existe (Fase 1 completa — tarefas 1a–9, 28/11/2026):**

- `core/` com `Settings` (ambiente + `.env`), engine SQLite com WAL/FK (ADR-002), `audit_log` e `llm_usage`, `registrar_auditoria` determinística, backup automático antes de migrações.
- `llm/` com **Model Gateway**: fallback, `ErroIndisponibilidade`, validação Pydantic, adaptador Gemini REST via `stdlib`.
- `interview/` + `profile/` com o **motor retomável** e fatos com origem "declarado".
- `contests/` com **oportunidades**, **monitor adaptado**, **Telegram alerts**, **edital** (PyMuPDF + Pydantic Apêndice B + revisão humana lado a lado com overlay `correcoes`), **biblioteca de editais históricos** (CLI `athenai biblioteca listar|salvar`), **Eligibility Engine** (9.4 — 4 estados determinísticos, regras em código), **Disciplinas/Tópicos** (tarefa 6 — materialização automática com peso, quantidade de questões e conteúdo programático), **Compatibility Engine** (9.5 — 3 indicadores separados: adequação, prontidão, probabilidade; ranking multi-edital) e **Planejamento reverso** (5.5, Apêndice D — dias/horas, prioridades, reservas, plano semanal, avisos se déficit).
- `vault/` com **exportação Obsidian idempotente** (tarefa 9 — frontmatter estável `id/tipo/origem/atualizado_em`, marcadores `<!-- athenai:inicio -->`/`<!-- athenai:fim -->`, anexo seguro sem marcadores).
- **`cli.py`** com `athenai entrevista|oportunidade|monitor|edital|biblioteca|elegibilidade|disciplinas|compatibilidade|plano|vault`.
- **203 testes** (unit + integration) Fase 1.

### **Existe (Fase 2 completa — GEMINI 10.1–10.3, 29/11/2026):**

- `questions/` com **banco de questões**: `Question` (origem: oficial/importado/gerado_ia, GEMINI 10.1), `Attempt` (nível de assistência 1–6, tipo de sessão), `ErrorAnalysis` (causa: desconhecimento/interpretacao/atencao/aplicacao/pegadinha; origem: inferida/confirmada), `SpacedRepetitionCard` (variante SM-2 simplificada: intervalo, facilidade/EF, repetições, próxima revisão).
- **Importador JSON**: `importar_questoes_json` — origem "importado", defaults de banca/ano/orgao/cargo, deduplicação por enunciado+gabarito+disciplina+assunto.
- **Regras de negócio** (`tentativas.py`): `registrar_tentativa` (auto-cria ErrorAnalysis no erro), `registrar_causa_erro` (cria ou atualiza), `_atualizar_cartao_revisao` (SM-2: 1ª repetição=1 dia, 2ª=6 dias, depois ×EF; erro reseta), `obter_revisoes_pendentes`, `registrar_revisao` (qualidade 0–5), `calcular_desempenho_por_assunto|disciplina|banca` (apenas independentes por padrão), diagnóstico de entrada (`iniciar_diagnostico`, `buscar_questoes_para_diagnostico`, `registrar_item_diagnostico`, `concluir_diagnostico`, `gerar_relatorio_diagnostico` com lacunas e nível de evidência).
- **CLI Fase 2**: `athenai questoes importar|responder|erro|revisao|desempenho` e `athenai diagnostico`.
- **Testes Fase 2**: 32 unitários (`tests/unit/test_questions_fase2.py`) + 6 integração (`tests/integration/test_questions_fase2_pipeline.py`) com fixture real IBGE Recenseador 2026 (14 questões).
- **Migração 0005**: cria todas as tabelas Fase 2 com FKs, índices e constraints (unique em `error_analysis.attempt_id`, `spaced_repetition_card.escopo_tipo+escopo_id`).
- **Total testes**: 241 passing.

### **Corrigidos recentemente (avaliação 4):**

- Overlay de correções agora funciona para `requisitos_adicionais` e `conteudo_programatico` (caminhos compatíveis).
- Estados de revisão: `confirmado`/`corrigido` (unificado com `ESTADOS_REVISAO`).
- Caminho absoluto em `biblioteca.py` → `Settings`.
- Contrato `ultima_versao` → `ultima` em `listar_concursos()`.
- Observação da biblioteca exibida corretamente no CLI.
- Categorias de requisito ampliadas para incluir `requisito` e `conteudo_programatico`.
- Ator `humano` adicionado ao tipo `Ator`.

### **Pendência de validação (GEMINI 6.2):**

- Chamada real ao Gemini com `GEMINI_API_KEY`; confirmar modelo e limites do free tier.

### **Próximos (tarefas 5–6):**

- **Elegibilidade** (código determinístico com base em profile + editais materializados).
- **Exportação para Obsidian** (vault idempotente, frontmatter estável).

### **Ainda não existe (Fase 3–4):**

- API (adiado até consumidor real).
- **Simulados** (GEMINI 10.4): geração, execução, correção, relatório.
- **Professor/Knowledge** (Fases 3–4): ingestão documental, grafo de conhecimento, ensino com assistência decrescente.
- **Planejamento reverso Fase 2**: integração com banco de questões e desempenho histórico.
- Integração com proyecto ConcursoQuestões (React+Vite+Supabase) via ADR-003 (importação por arquivo já implementada na Fase 2).

## 9. Experiência e interface futura

As diretrizes preliminares de experiência e linguagem visual estão registradas no [ADR-005](decisions/ADR-005-diretrizes-de-experiencia-visual.md). Elas orientam futuras decisões de UX, mas **não representam uma interface já existente nem autorizam implementar frontend**.

A proposta considera navegação por áreas, espaço central de trabalho, contexto opcional e acesso consistente ao assistente. A escolha entre um ambiente de trabalho pessoal, uma experiência conversacional ou uma composição híbrida permanece em aberto até prototipagem e validação. Tema, paleta e componentes também são hipóteses revisáveis.

A organização futura do AMI em Visão geral, Model Registry, Routing Intelligence, Performance & Evaluation e Policies & Governance é apenas referência de navegação; o subsistema continua no backlog conforme ADR-004. O Obsidian permanece camada complementar de exploração do grafo, sem substituir o banco estruturado.

**Restrições:** não adicionar React/Vite/Tailwind, páginas, componentes, módulos vazios ou serviços residentes por causa deste ADR. A CLI e a Fase 1 permanecem inalteradas. A interface só entra no roadmap quando uma tarefa real justificar seu custo.

