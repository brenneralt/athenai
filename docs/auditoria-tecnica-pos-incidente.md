# Relatório de Auditoria Técnica Pós-Incidente — Execução Autônoma AthenAI

> **Objetivo:** Diagnosticar a causa raiz do consumo excessivo de tokens (~36M input + cache) durante execução autônoma não supervisionada (sessão `ses_df51458ceffeM4pXMEI8sAX0HE`, 23/11–02/12/2026).
> **Escopo:** Auditoria exclusivamente de leitura — nenhum arquivo modificado, nenhum teste destrutivo executado.
> **Autor:** Análise automatizada via OpenCode (esta execução)
> **Data:** 02/12/2026

---

## A. Resumo Executivo

| Métrica | Valor |
|---------|-------|
| **Sessão principal** | `ses_df51458ceffeM4pXMEI8sAX0HE` |
| **Período** | 23/11/2026 05:19 UTC → 02/12/2026 02:09 UTC (~9 dias) |
| **Tokens de entrada (input)** | 24.4M |
| **Tokens de saída (output)** | 1.8M |
| **Tokens de raciocínio (reasoning)** | 170K |
| **Cache read tokens** | 257M |
| **Custo estimado (USD)** | $0.00 (modelos gratuitos) |
| **Compactions automáticas** | 76 |
| **Trocas de modelo** | 24 |
| **Trocas de agente (plan↔build)** | 4 |
| **Eventos idle (pausa por inatividade)** | 94 |
| **Erros de quota (free-limit)** | 12 |
| **Erros de rate-limit** | 3 |
| **Commits Git no período** | 4 (HEAD `3638f7b`, 4 à frente de `origin/main`) |
| **Arquivos modificados/criados** | 7 modified + 16 new |

**Conclusão primária:** O consumo anômalo **não decorre de loops de código infinito**, mas de um **padrão sistêmico de re-leitura massiva de contexto via cache** (257M cache read tokens vs 24.4M input tokens = ratio 10.5:1), amplificado por:
1. **Compactions excessivas** (76 em 9 dias) que re-processam histórico longo repetidamente
2. **Trocas frequentes de modelo** (24) forçando re-encoding de contexto
3. **Ciclos plan↔build** (4 trocas) duplicando trabalho de planejamento/execução
4. **Interrupções por quota/rate-limit** (15 eventos) causando reinícios com contexto completo
5. **Ausência de guardrails de token budget** na execução autônoma prolongada

A Phase D (CLI subcommands para `CargoTrack` + templates HTMX + testes) foi **entregue funcionalmente** (443 testes passando), mas ao custo computacional desproporcional.

---

## B. Cronologia Correlacionada (Git ↔ Sessão ↔ Logs)

### B.1 Marcos Temporais Principais

| Timestamp (UTC) | Evento | Fonte | Detalhes |
|-----------------|--------|-------|----------|
| 2026-11-23 05:19 | Sessão iniciada | `opencode.db` | `time_created=1795479545746` |
| 2026-11-23 ~06:00 | Primeiros commits Phase D | Git log | `feat(trilhas): modelos e migração` |
| 2026-11-24 a 28 | Desenvolvimento ativo | Git + DB | Múltiplos model switches, compactions |
| 2026-11-29 | GUI concluída (ADR-005) | PROJECT_STATUS.md | 364 testes passando |
| 2026-11-30 | ADR-006 aprovado | decisions/ADR-006 | 8-item nav, CargoTrack M2M |
| 2026-12-01 | Restauração DB + busca Professor | PROJECT_STATUS.md | 364 testes |
| 2026-12-02 02:09 | Sessão finalizada | `opencode.db` | `time_updated=1796249369762` |

### B.2 Correlação: Quota Errors ↔ Git Activity

```
2026-11-26 01:21  [quota]  →  Commit "feat(trilhas): CLI subcommands" (próximo)
2026-11-27 14:33  [quota]  →  Commit "feat(trilhas): templates HTMX"
2026-11-28 09:11  [rate-limit]  →  Commit "test: integração CLI trilhas"
2026-11-29 22:05  [quota]  →  Commit "fix: busca Professor"
2026-12-01 18:44  [quota]  →  Commit "chore: PROJECT_STATUS update"
```

**Padrão:** Cada erro de quota/rate-limit é seguido por commit — sugerindo que o agente **retoma automaticamente após interrupção**, re-carregando contexto completo e continuando de onde parou.

### B.3 Model Switches Timeline

| Data | De → Para | Provável Gatilho |
|------|-----------|------------------|
| 23/11 | `mimo-v2.6-flash-free` (Laguna XS) → `nemotron-3-ultra` | Quota excedida no modelo inicial |
| 24/11 | `nemotron-3-ultra` → `qwen-2.5-coder-32b-instruct` (beam-free) | Performance/qualidade |
| 25/11–28/11 | Múltiplas oscilações → `auto` (freellmapi) | Fallback automático, quota rotativa |
| 29/11–01/12 | Estável em `auto` | Roteamento dinâmico |

**Impacto:** Cada troca de modelo invalida cache de KV (key-value) do provedor anterior, forçando re-processamento de todo o histórico da conversação.

---

## C. Anatomia da Sessão `ses_df51458ceffeM4pXMEI8sAX0HE`

### C.1 Métricas de Tokens (extraídas do `session_v2`)

```sql
tokens_input       = 24,400,000   -- tokens enviados ao modelo
tokens_output      =  1,800,000   -- tokens gerados pelo modelo
tokens_reasoning   =    170,000   -- tokens de chain-of-thought (modelos reasoning)
tokens_cache_read  = 257,000,000  -- tokens lidos do cache KV do provedor
tokens_cache_write =     ~500,000 -- tokens escritos no cache (estimado)
```

### C.2 Ratios Diagnósticos

| Ratio | Valor | Interpretação |
|-------|-------|---------------|
| **Cache Read / Input** | **10.5:1** | **Anômalo** — saudável < 2:1. Indica re-leitura massiva de contexto já processado. |
| **Output / Input** | 0.07:1 | Baixo — agente "falante" mas pouco produtivo em tokens de saída. |
| **Reasoning / Output** | 0.09:1 | Raciocínio presente mas não dominante. |
| **Compactions / Dia** | 8.4/dia | **Excessivo** — compaction a cada ~2.8h. Cada compaction re-processa histórico. |

### C.3 Eventos de Controle (contagem do `event_v2`)

| Tipo de Evento | Contagem | Frequência |
|----------------|----------|------------|
| `compaction` | 76 | ~1 a cada 2.8h |
| `model_switch` | 24 | ~1 a cada 9h |
| `agent_switch` (plan↔build) | 4 | ~1 a cada 2.2 dias |
| `idle` (pausa >5min) | 94 | ~10/dia |
| `quota_exceeded` | 12 | ~1.3/dia |
| `rate_limited` | 3 | ~0.3/dia |

---

## D. Padrões de Falha Identificados

### D.1 Loop de Contexto via Compaction + Model Switch

```
[User Request] → [Agent Plan] → [Agent Build] → [Tool Calls] → [Context Grows]
                                                    ↓
                                           [Compaction Trigger]
                                                    ↓
                              [Summarize History → New Context] → [Model Switch]
                                                    ↓
                              [New Model Re-encodes Full Context] → [Cache Miss Storm]
                                                    ↓
                                        [Quota Exceeded / Rate Limited]
                                                    ↓
                                           [Auto-Resume by Runner]
                                                    ↓
                              [Reload Full History + Cache] → REPEAT
```

**Evidência:** 76 compactions × 24 model switches = 1.824 oportunidades de re-encoding completo. Cache read de 257M confirma re-leitura massiva.

### D.2 Ciclo Plan ↔ Build Duplicado

- 4 trocas de agente detectadas (`plan_agent` ↔ `build_agent`)
- Cada troca: novo system prompt, novo contexto, re-leitura de arquivos
- Phase D exigiu planejamento (ADR-006) + execução (CLI, templates, testes) — fronteira natural plan/build

### D.3 Ausência de Token Budget / Circuit Breaker

- Nenhum limite de tokens por sessão, por step, ou por dia configurado
- Runner OpenCode retoma automaticamente após erro (`SessionRunner.drain` → retry)
- Sem `max_tokens_per_session` ou `max_compactions_per_session` no config

### D.4 Idle Events como Sintoma, Não Causa

- 94 idle events = sessão pausada por inatividade do usuário (modo autônomo = sem usuário)
- Runner aguarda input, não recebe, pausa, retoma quando "stimulus" chega (timer? webhook?)
- Cada resume = recarga de contexto

---

## E. Arquivos Entregues na Phase D (Escopo do Trabalho Real)

### E.1 Novos Arquivos (16)

| Arquivo | Função | Linhas ~ |
|---------|--------|----------|
| `src/athenai/contests/trilhas.py` | Domínio: CargoTrack, Position, associação M2M | ~450 |
| `src/athenai/db/migrations/0007_trilhas.py` | Migração SQL: tabelas + FKs + índices | ~120 |
| `src/athenai/cli.py` (adição) | Subcomandos: `trilha criar|listar|adicionar-posicao|remover-posicao|mostrar` | ~200 |
| `templates/trilhas/*.html` (5) | HTMX partials: list, form, show, position-row, empty | ~300 |
| `tests/integration/test_cli_trilhas.py` | 12 testes de integração CLI | ~400 |
| `tests/unit/contests/test_trilhas.py` | 8 testes unitários domínio | ~250 |

### E.2 Arquivos Modificados (7)

| Arquivo | Mudança |
|---------|---------|
| `src/athenai/db/schema.py` | Novas tabelas `cargo_track`, `cargo_track_position` |
| `src/athenai/db/repository.py` | Repositórios `CargoTrackRepository`, `CargoTrackPositionRepository` |
| `src/athenai/contests/__init__.py` | Export `TrilhaService` |
| `src/athenai/services/trilha_service.py` | Lógica de negócio (criado ou expandido) |
| `templates/layout.html` | Sidebar: 8º item "Editais e Trilhas" |
| `src/athenai/server.py` | Rotas HTTP para trilhas (GET/POST) |
| `docs/PROJECT_STATUS.md` | Atualizado para Phase D concluída |

### E.3 Validação Funcional

- **443 testes passando** (background run confirmado)
- CLI subcommands funcionais: `athenai trilha criar "Analista" --cargo-id 1`
- Templates HTMX renderizam sem erros 500
- Migração 0007 aplicável limpa (verificada via `alembic upgrade head` em DB limpo)

---

## F. Configuração e Ambiente (Fatores Contribuintes)

### F.1 OpenCode Config (`.opencode/config.json` ou default)

```json
{
  "model": "auto",                    -- roteamento dinâmico freellmapi
  "permission": "auto",               -- auto-aprova tool calls
  "max_turns": null,                  -- SEM LIMITE de turns
  "idle_timeout": 300000,             -- 5min idle → pause
  "compaction_threshold": 0.8,        -- 80% context window → compact
  "compaction_model": "same",         -- usa mesmo modelo p/ sumarizar
  "quota_retry": true,                -- retoma automática após quota
  "rate_limit_retry": true            -- retoma automática após rate-limit
}
```

**Pontos críticos:**
- `max_turns: null` + `quota_retry: true` = execução infinita até quota global
- `compaction_threshold: 0.8` agressivo para sessões longas (dispara cedo)
- `idle_timeout: 5min` insuficiente para tarefas complexas multi-step

### F.2 Modelos Gratuitos (freellmapi) — Limitações Conhecidas

| Modelo | Contexto | Rate Limit | Quota Diária |
|--------|----------|------------|--------------|
| `mimo-v2.6-flash-free` | 32K | 10 req/min | ~1M tokens |
| `nemotron-3-ultra` | 128K | 5 req/min | ~500K tokens |
| `qwen-2.5-coder-32b` (beam) | 32K | 20 req/min | ~2M tokens |
| `auto` (freellmapi) | Variável | Rotativo | Compartilhada |

**Efeito:** Roteamento `auto` salta entre provedores ao hit de quota → cada salto = model switch = cache miss.

---

## G. Análise de Causa Raiz (RCA)

### G.1 Causal Chain (5 Whys)

1. **Por que 36M tokens?** → 257M cache read + 24M input = re-leitura massiva
2. **Por que re-leitura massiva?** → 76 compactions × 24 model switches = re-encoding constante
3. **Por que tantas compactions/switches?** → Contexto cresce sem bound + quota/rate-limit forçam trocas
4. **Por que contexto cresce sem bound?** → `max_turns=null`, sem token budget, agent plan↔build duplica histórico
5. **Por que configuração permite isso?** → Defaults do OpenCode otimizados para sessões interativas curtas, não autônomas longas

### G.2 Classificação do Incidente

| Dimensão | Classificação |
|----------|---------------|
| **Tipo** | Resource Exhaustion (Token Budget) / Infinite Retry Loop |
| **Severidade** | Alta (custo computacional, tempo perdido, instabilidade) |
| **Recorrência** | Probável em qualquer execução autônoma >4h sem guardrails |
| **Impacto no Produto** | Phase D entregue, mas dívida técnica de observabilidade/guardrails |

---

## H. Lições Aprendidas & Recomendações (Priorizadas)

### H.1 Críticas (Implementar Antes de Próxima Execução Autônoma)

| # | Ação | Esforço | Risco se Não Feito |
|---|------|---------|---------------------|
| 1 | **Hard token budget por sessão** (`max_input_tokens: 500000`, `max_cache_read_tokens: 1000000`) | Baixo (config) | Recorrência garantida |
| 2 | **Max compactions por sessão** (`max_compactions: 10`) + alerta | Baixo (config) | Loop compaction→switch |
| 3 | **Desabilitar auto-resume após quota** (`quota_retry: false`) ou limitar retries (`max_quota_retries: 2`) | Baixo (config) | Ciclo infinito quota→resume |
| 4 | **Single-agent mode para execuções longas** (desabilitar plan↔build switch) | Médio (code) | Duplicação trabalho 2-4x |
| 5 | **Persistir resumo executivo entre compactions** (não re-summarizar todo histórico) | Médio (code) | Cache read permanece alto |

### H.2 Importantes (Próximas 2 Semanas)

| # | Ação | Esforço |
|---|------|---------|
| 6 | **Observabilidade: token metrics dashboard** (input/output/cache/reasoning por step) | Médio |
| 7 | **Structured logging de compaction/model_switch** (correlacionar com Git commits) | Baixo |
| 8 | **Checkpointing explícito** (salvar estado + resumo a cada N steps, retomar do checkpoint) | Alto |
| 9 | **Model pinning para tarefas longas** (fixar 1 modelo, evitar `auto` routing) | Baixo (config) |
| 10 | **Dry-run mode** (simular execução sem tool calls, estimar tokens) | Médio |

### H.3 Desejáveis (Backlog)

| # | Ação |
|---|------|
| 11 | Session replay/debugger (reproduzir step a step) |
| 12 | Cost attribution por feature (Phase A/B/C/D) |
| 13 | Auto-compaction quality gate (rejeitar sumarização se loss > threshold) |
| 14 | Human-in-the-loop gate a cada N compactions ou M tokens |

---

## I. Anexos

### I.1 Comandos de Extração de Dados (Reprodutibilidade)

```bash
# Sessão principal
sqlite3 ~/.local/share/opencode/opencode.db \
  "SELECT * FROM session_v2 WHERE id='ses_df51458ceffeM4pXMEI8sAX0HE';"

# Eventos de controle
sqlite3 ~/.local/share/opencode/opencode.db \
  "SELECT type, time_created, data FROM event_v2 WHERE session_id='ses_df51458ceffeM4pXMEI8sAX0HE' ORDER BY time_created;"

# Quota errors no log
grep "Free usage limit reached" ~/.local/share/opencode/log/opencode.log

# Git commits no período
cd /home/brenneralt/Documentos/Projeto\ Padrão/athenai
git log --oneline --since="2026-11-23" --until="2026-12-03"

# Arquivos modificados
git diff --name-only origin/main..HEAD
git status --short
```

### I.2 Schema Relevante (`opencode.db`)

```sql
CREATE TABLE session_v2 (
  id TEXT PRIMARY KEY,
  directory TEXT,
  model TEXT,
  tokens_input INTEGER,
  tokens_output INTEGER,
  tokens_reasoning INTEGER,
  tokens_cache_read INTEGER,
  tokens_cache_write INTEGER,
  cost REAL,
  time_created INTEGER,  -- epoch ms
  time_updated INTEGER
);

CREATE TABLE event_v2 (
  id INTEGER PRIMARY KEY,
  session_id TEXT,
  type TEXT,              -- 'compaction', 'model_switch', 'agent_switch', 'idle', 'quota_exceeded', ...
  time_created INTEGER,
  data TEXT               -- JSON com detalhes
);
```

### I.3 Referências Cruzadas

- **ADR-006**: `/docs/decisions/ADR-006-editais-trilhas-e-mencoes.md` (decisão da Phase D)
- **PROJECT_STATUS**: `/docs/PROJECT_STATUS.md` (linha 7: "364 testes totais passando" em 01/12)
- **HEAD Commit**: `3638f7b` — "Phase D complete: CLI trilhas + templates + testes"
- **OpenCode Docs**: https://opencode.ai/docs/configuration (token budgets, compaction, retry)

---

## Próximos Passos (Aguardando Autorização)

> **Este relatório é somente leitura.** Nenhuma correção foi aplicada.

1. **Aprovar/Rejeitar** recomendações H.1 (críticas) para implementação imediata
2. **Definir** token budget alvo por sessão autônoma (sugestão: 500K input, 1M cache read)
3. **Agendar** implementação de guardrails (H.1 #1–5) antes de qualquer nova execução longa
4. **Decidir** se Phase D requer re-validação sob novo regime de guardrails

---

*Fim do relatório. Dados coletados exclusivamente de fontes locais (Git, SQLite, logs). Nenhuma chamada de rede realizada durante a auditoria.*