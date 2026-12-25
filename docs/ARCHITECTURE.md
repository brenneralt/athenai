# AthenAI — Arquitetura

> Estado: **GUI local concluída (30/11/2026)** — FastAPI + HTMX com 7 páginas, assets 100% locais, chat do Professor integrado ao Knowledge Engine + Model Gateway (ADR-005, seção 11). Fases 1–4 completas. Este documento descreve o que foi decidido e o que existe. O que não existe está marcado como "previsto". Fonte normativa: `GEMINI.md` (Especificação Mestra v4.0 congelada).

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
│   │                       #    ciclo.py (ADR-010 — sequência contínua de blocos)
│   ├── planning/           # ✅ planejamento reverso (F1, tarefa 8)
│   ├── questions/          # ✅ banco de questões (F2 — GEMINI 10.1–10.3): Question, Attempt,
│   │                       #    ErrorAnalysis, SpacedRepetitionCard, DiagnosticSession, DiagnosticItem
│   │   ├── teaching/       # ✅ professor adaptativo (F3b/4) + chat.py (Professor da GUI)
│   │   └── grafo.py        # ✅ Knowledge Graph (F3b — GEMINI 5.8)
│   ├── knowledge/          # ✅ Knowledge Engine (F3 — GEMINI 14.4): ingestão (PDF/TXT/MD),
│   │                       #    chunking por frases, indexação FTS5, busca híbrida, Q&A com citações
│   ├── vault/              # ✅ exportação Obsidian: notas idempotentes com
│   │                       #    frontmatter estável + marcadores (F1, tarefa 9)
│   ├── gui/                # ✅ interface web local (FastAPI + Jinja2 + HTMX local):
│   │   │                       #    main.py (rotas + run_cli), templates/ (base + 7 páginas),
│   │   │                       #    static/ (app.css, app.js vanilla, vendor/ sem CDN)
│   │   └── static/vendor/  # ✅ htmx, bootstrap-icons, fontes — locais, zero CDN
│   └── llm/                # ✅ Model Gateway: erros, gateway (fallback + validação
│                           #    Pydantic), adaptador Gemini REST, registro em llm_usage (1b)
├── cli.py                  # ✅ `athenai entrevista|oportunidade|monitor|edital|biblioteca|elegibilidade|disciplinas|compatibilidade|plano|ciclo|vault|questoes|diagnostico|conhecimento|professor|simulado|gui`
├── scripts/                # ✅ monitor_concursos.py (cópia íntegra do original, sem alterações)
├── api/                    # ⬜ FastAPI (adiado: sem consumidor — decisão registrada)
├── migrations/             # ✅ Alembic: env.py com Settings + backup pré-migração
│   └── versions/           # ✅ 0001 audit_log/llm_usage; 0002 perfil + entrevista;
│                           #    0003 opportunity + fontes + histórico; 0004 position/requirement;
│                           #    0005 question/attempt/error/sr_card/diagnostic/exam/prep;
│                           #    0006 document/document_chunk/knowledge_source + FTS5 virtual table
│                           #    0007–0011 backup, simulados, revisões de edital, professores;
│                           #    0012 study_block/study_session + preparation_plan.bloco_atual_id (ADR-010)
├── tests/{unit,integration,fixtures}/  # ✅ 568 testes (config, backup, auditoria, migração,
│                                       #    gateway, catálogo, perfil, motor, oportunidades,
│                                       #    monitor, Telegram, CLI ponta a ponta, revisão,
│                                       #    elegibilidade, disciplinas, compatibilidade,
│                                       #    planejamento, exportação Obsidian, questões F2,
│                                       #    knowledge F3: ingestion, chunking, search, Q&A,
│                                       #    simulados, grafo, professor, gui, chat do Professor,
│                                       #    ciclo de estudos — Etapa 1 (ADR-010))
├── docs/decisions/         # ✅ ADR-001 a ADR-010 (010 = ciclo de estudos adaptativo)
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

### **Existe (Fase 3 completa — GEMINI 14.4, 29/11/2026):**

- `knowledge/` com **Knowledge Engine**: modelos `Document` (PDF/TXT/MD, hash SHA-256, status: pending/processing/ready/error, metadados: páginas, chunks, chars), `DocumentChunk` (chunk_index, page_start/page_end, text_clean, token_count), `KnowledgeSource` (pergunta + chunk fonte para citações rastreáveis).
- **Ingestão e Chunking** (`ingestion.py`): `ingest_file` / `ingest_directory` — extração via PyMuPDF (PDF) / leitura nativa (TXT/MD), chunking por frases com sobreposição configurável (padrão 200 chars, overlap 50), idempotência por `file_hash` (re-importa só se mudou), associação opcional a `opportunity_id` e `notice_version_id`.
- **Busca FTS5** (`search.py`): tabela virtual `document_chunk_fts` com triggers de sincronização automática; operadores AND/OR/NOT/phrase/prefix; filtros por documento, opportunity, notice_version, páginas; ranking BM25 nativo do SQLite; snippet com destaque (`<mark>`); paginação (limit/offset).
- **Q&A com Citações** (`qa.py`): `ask_question` via Model Gateway (fallback sem LLM real retorna trechos mais relevantes); citações com document_id, chunk_id, snippet, página, confidence; parâmetros `opportunity_id`, `notice_version_id`, `top_k`.
- **CLI Fase 3**: `athenai conhecimento importar|listar|mostrar|remover|buscar|perguntar|reindexar` — subcomando `conhecimento` integrado ao CLI principal.
- **Testes Fase 3**: 21 unitários (`tests/unit/test_knowledge_fase3.py`) + 8 integração (`tests/integration/test_knowledge_fase3_pipeline.py`) cobrindo pipeline completo, filtros, operadores FTS5, remoção cascata, reindexação.
- **Migração 0006**: cria tabelas `document`, `document_chunk`, `knowledge_source` + tabela virtual `document_chunk_fts` (FTS5) com 6 colunas (chunk_id, document_id, chunk_index, page_start, page_end, text_clean) e 4 triggers (insert/update/delete sincronizam FTS5 ↔ chunks).
- **Total testes**: 270 passing.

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

### **Ainda não existe:**

- API REST separada (adiado até consumidor real — a GUI não é uma API pública).
- Integração com o Concursando (React+Vite+Supabase): importação por arquivo existe; sincronização unidirecional do catálogo e consumo da futura biblioteca são roadmap, ainda não implementados ([especificação](INTEGRACAO_CONCURSANDO.md)). O ADR-003 continua vigente até revisão explícita.
- AMI e demais módulos de longo prazo (ADR-004/ADR-005).

### **Existe (GUI local — 30/11/2026, ADR-005 §11):**

- `gui/main.py`: aplicação FastAPI com rotas GET `/` (dashboard), `/professor`, `/simulado`, `/questoes`, `/plano`, `/conhecimento`, `/config` e as rotas de ação (importar, responder, gerar, buscar, perguntar, exportar etc.).
- **`run_cli` — regra do mesmo código:** toda ação da GUI executa o subcomando correspondente da CLI (`athenai ...`) em subprocess, com o binário resolvido pelo próprio interpretador (`Path(sys.executable).with_name("athenai")`) e `ATHENAI_DB_PATH` fixado no ambiente — sem lógica de negócio duplicada.
- **Professor (chat real):** `POST /professor/conversar` → `athenai professor conversar` → `questions/teaching/chat.py:conversar` (busca FTS5 no acervo + `ModelGateway`) → `_mensagem.html` (resposta, fontes só quando consultadas, metadados `provedor/modelo · tokens · ms`); sem provedor → erro explícito com `base_url`. Histórico das últimas 12 rodadas via campo JSON oculto (servidor sem estado); sem JS, POST de página inteira.
- **Dashboard:** `athenai resumo` (saída JSON por padrão) — números reais com estados vazios honestos.
- **Front-end:** `static/app.css` (design system em tokens), `static/app.js` (vanilla, delegado, `prefers-reduced-motion`), assets locais em `static/vendor/` — **zero CDN**; navegação utilizável com JS desligado.
- **Testes:** `tests/unit/test_gui.py` (páginas, ordem da navegação, ausência de URLs externas, fragmento HX vs página inteira, estados de erro, escaping) e `tests/unit/test_professor_chat.py` (4 estados do chat, fontes condicionais, prompt com contexto/histórico, códigos de saída do CLI) — **358 testes no total**.

### **Existe (Ciclo de estudos adaptativo — Etapa 1, ADR-010, 06/12/2026):**

- `contests/ciclo.py`: serviço do **ciclo contínuo** — `criar_ciclo` (sequência
  por rodízio entre disciplinas do cargo, reaproveitando `gerar_plano_semanal`
  para horas/dias/reservas), `iniciar_bloco`, `encerrar_bloco`
  (`concluido` avança / `interrompido` **nunca avança**), `adiar_bloco`,
  `pular_bloco` (justificativa obrigatória), `concluir_ciclo`,
  `proximo_bloco` determinístico e explicável, `estado_ciclo` para a
  interface (rótulos legíveis — sem ID técnico).
- **Persistência (migração `0012ciclo`, somente aditiva):** `study_block`
  (sequência ordenada com disciplina/tópico desnormalizados, duração
  planejada × realizada, estado, justificativa), `study_session` (início,
  fim, resultado, minutos) e `preparation_plan.bloco_atual_id` (ponteiro de
  posição que sobrevive a reinício). `plan_block` (grade semanal) permanece
  como agregado de horas do planejamento reverso.
- **CLI:** `athenai ciclo iniciar|status|bloco-iniciar|bloco-encerrar|bloco-adiar|bloco-pular|concluir`
  (entrada pela chave do edital + nome do cargo; `--json` para a interface).
- **GUI:** `GET /ciclo` + `POST /ciclo/*` como camada fina sobre `run_cli`,
  partial `_ciclo_painel.html`, item "Ciclo" na navegação lateral.
- **Regras centrais:** uma sessão aberta por ciclo; interromper preserva o
  tempo estudado e mantém o mesmo bloco como próximo; pular exige
  justificativa e preserva o histórico; a ordem é do bloco, não do dia
  (nenhuma grade semanal fixa).
- **Testes (Etapa 1):** cenários 1–6, 15 e 17 — 13 unitários
  (`tests/unit/test_ciclo.py`), 11 integração CLI/migração
  (`tests/integration/test_ciclo_cli.py`, inclui migração sobre dados
  legados em banco temporário + downgrade) e 4 GUI (`test_gui.py`).
- **Etapa 2 (06/12/2026 — migração `0013etapa2`, somente aditiva):**
  - `topic.estado_pedagogico` (`novo` → `em_desenvolvimento`; `consolidado`
    **nunca** vem de estudar — só de evidência de domínio, Etapa 3);
  - `study_difficulty`: dificuldade ligada a bloco/sessão/tópico, é
    histórico preservado (retomada acumula, nunca apaga);
  - `study_block.card_id`: bloco de revisão ligado ao cartão SM-2
    (FK `SET NULL` via `batch_alter_table` — SQLite não aceita FK em ALTER);
  - `sincronizar_revisoes`: reaproveita `obter_revisoes_pendentes` (SM-2
    existente) e inclui revisões vencidas como `tipo="revisao"`,
    idempotente por vigência — o cartão não é alterado;
  - reforço recomendado ao fim da sequência quando há dificuldade
    (`tipo="reforco"`): o ciclo **avança** e só encerra com o reforço
    resolvido;
  - CLI: `athenai ciclo dificuldade|revisoes`; GUI: `POST /ciclo/dificuldade`
    e `POST /ciclo/revisoes`.
  - **Testes (Etapa 2):** cenários 7, 8 e 9 — 16 unitários, 4 integração
    CLI e 1 GUI; **suíte completa: 589 testes**.
- **Etapa 3 (ADR-010) implementada e integrada (13/12/2026, prompt 01 lote 4):**
  prioridade por evidência explicável (cenários 10–14) ligada ao fluxo
  principal — `proximo_bloco` é a fonte única (sessão aberta → interrompido
  mais antigo → pendente/adiado por `prioridade_evidencia` → ordem);
  domínio sem medição é `None` ("não medido", nunca valor presumido) e o
  recálculo no encerramento persiste domínio/retenção/transferência.
  Pendente apenas o limiar de `consolidado`, não definido nos cenários.

## Estado consolidado da arquitetura de aprendizagem (21/12/2026)

- **Arquitetura conceitual congelada.** Novas abstrações só com evidência de falha real no uso — ver seção de estabilização no `PROJECT_STATUS.md`. A direção registrada (“otimizar aprendizagem em função do objetivo e do prazo, não maximizar conteúdo dominado”; pré-requisitos recuperados sob demanda) é evolução pedagógica dentro da arquitetura atual, não nova arquitetura.
- **Modelo-alvo:** a migration `0030_competencias` (não rastreada, **não aplicada ao banco real**) representa a fundação de aprendizagem — conceitos, competências, classificações bitemporais, versões de gabarito e snapshots com entradas/exclusões. Está **sujeita a validação e integração controlada**; nada a partir dela é fonte de verdade do Professor/ciclo/planejador hoje. `PreparationPlan.journey_id` é `deferred` até a migration 0029 ser aplicada.
- **Mecanismos de transição (legados, não verdade pedagógica):** as fórmulas de `contests/ciclo.py` (`_PESO_INDEPENDENTES/_PESO_RETENCAO/_PESO_TRANSFERENCIA`, `calcular_dominio_topico`) e `contests/planejamento.py` (`_buscar_dominio_por_disciplina`) permanecem enquanto a fundação não for integrada. Nenhuma estimativa antiga deve ser lida como domínio comprovado.
- **`questions/grafo.py`** (`construir_grafo`) é **projeção de leitura** sobre o banco (nós/arestas derivados de `Attempt`/`ErrorAnalysis`/`TopicPreRequisito`, exportáveis ao Obsidian) — **não** uma segunda fonte de verdade; a evidência continua nas tabelas de origem.
- **ADR-009** está encerrado/substituído por essa fundação (ver o status no próprio ADR).

## 9. Experiência e interface

As diretrizes de experiência e linguagem visual estão registradas no [ADR-005](decisions/ADR-005-diretrizes-de-experiencia-visual.md) e **foram implementadas em 30/11/2026** (ver seção 11 do ADR).

A GUI escolheu a composição híbrida em aberto no ADR: navegação lateral fixa por áreas (Dashboard, Professor, Simulados, Questões, Planejamento, Conhecimento, Configuração) + área central de trabalho; em telas ≤992 px a navegação vira gaveta acessível por botão "Abrir menu". O tema é claro (superfícies neutras, acento índigo/azul), com estados sempre acompanhados de ícone/texto.

**Restrições mantidas:** sem React/Vite/Tailwind, sem CDN ou fonte remota, sem serviços residentes novos, sem módulos vazios na navegação. A CLI permanece a fonte de verdade — a interface é uma camada fina sobre ela.

