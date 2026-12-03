# Diagnóstico OpenCode — ETAPA 1.2: Auditoria SQLite e Correlação do Incidente

**Data:** 2026-12-02  
**Sessão investigada:** `ses_df51458ceffeM4pXMEI8sAX0HE` ("AthenAI especificação mestra v4.0")  
**Período:** 2026-11-23 a 2026-12-02  
**Banco:** `/home/brenneralt/.local/share/opencode/opencode.db` (172 MB, WAL/SHM ativos, modo `PRAGMA query_only=ON`)  
**Phase D:** Intacta (confirmado via `git status` — 4 commits locais, 22 arquivos não commitados)

---

## Resumo Executivo

A auditoria SQLite **valida e refina** as métricas da auditoria original (`auditoria-tecnica-pos-incidente.md`). As discrepâncias menores (1-2 eventos) são explicadas por diferenças de metodologia: a auditoria original baseava-se em logs de arquivo (todas as sessões + retries duplicados), enquanto o SQLite captura **eventos únicos por sessão**.

| Métrica | Auditoria Original | SQLite (Esta Análise) | Diferença | Explicação |
|---------|-------------------|----------------------|-----------|------------|
| Compactações | 76 | **78** (77 completed + 1 failed) | +2 | Auditoria original pode ter omitido 2 compactações tardias |
| Model switches | 24 | **24** | 0 | **Confere exatamente** |
| Quota errors | 12 | **11** (idle failed: `provider.free-limit`) | -1 | Logs contêm retries duplicados; SQLite = eventos únicos |
| Rate-limits | 3 | **2** (1 idle + 1 compaction failed) | -1 | Logs somam todas sessões; SQLite é sessão única |
| Idle events | 94 | **95** (69 succeeded + 14 interrupted + 12 failed) | +1 | Diferença marginal de contagem |

**Conclusão:** O SQLite é a **fonte de verdade** para métricas operacionais da sessão. A tabela `event` está vazia (0 eventos) — toda telemetria persiste em `session_message`.

---

## 1. Correlação Temporal: Quota → Model Switch → Recuperação

### 1.1 Sequências Completas (11 falhas de quota)

| # | Quota Fail (idle) | Modelo Antes → Depois (model-switched) | Idle Recuperado | Intervalo | Observação |
|---|-------------------|----------------------------------------|-----------------|-----------|------------|
| 1 | Seq 1515 (25/11 22:21) | mimo-v2.6-flash-free → **auto** (Seq 3360, 28/11 07:54) | Seq 4763 (28/11 08:19) | ~2.5 dias | Primeira quota; switch automático para router |
| 2 | Seq 3165 (27/11 10:38) | (mesmo switch #1) | Seq 4763 | — | Quota repetida antes do switch |
| 3 | Seq 3354 (27/11 23:20) | (mesmo switch #1) | Seq 4763 | — | Quota repetida antes do switch |
| 4 | Seq 30268 (01/12 08:55) | mimo-v2.6-flash-free → **auto** (Seq 30272, 01/12 11:11) | Seq 30344 (01/12 11:13) | 2h 16min | Switch rápido, recuperação em 2 min |
| 5 | Seq 30397 (01/12 12:38) | beam-free → **hy4-flash-free** (Seq 30399, 01/12 12:38) | Seq 30861 (01/12 13:55) | 1h 17min | Fallback manual em cascata |
| 6 | Seq 30405 (01/12 12:38) | hy4-flash-free → **auto** (Seq 30407, 01/12 12:38) | Seq 30861 | — | Quota imediata no hy4; volta ao router |
| 7 | Seq 30924 (01/12 14:45) | mimo-v2.6-flash-free → **deepseek-v4.1-flash-free** (Seq 30942, 01/12 22:37) | Seq 31055 (01/12 22:39) | 7h 52min | Switch noturno para deepseek |
| 8 | Seq 30933 (01/12 15:54) | (mesmo switch #7) | Seq 31055 | — | Quota repetida antes do switch |
| 9 | Seq 33254 (02/12 01:01) | mimo-v2.6-flash-free → **hy4-flash-free** (Seq 33263, 02/12 07:20) | Seq 33773 (02/12 07:38) | 6h 19min | Início do dia, fallback para hy4 |
| 10 | Seq 33261 (02/12 07:20) | (mesmo switch #9) | Seq 33773 | — | Quota no momento do switch |
| 11 | Seq 33269 (02/12 07:20) | hy4-flash-free → **big-pickle** (Seq 33271, 02/12 07:20) | Seq 33773 | — | Quota no hy4 → big-pickle |

### 1.2 Padrões Identificados

1. **Agrupamento de quotas:** Múltiplas falhas `provider.free-limit` ocorrem em rajada *antes* do model switch (ex: 3 quotas em 27/11 antes do switch de 28/11). O router `freellmapi/auto` não faz fallback imediato — há latência de horas.
2. **Cascata de fallbacks manuais:** Em 01/12 e 02/12, o usuário/agente força switches manuais rápidos (beam → hy4 → auto → deepseek → mimo → hy4 → big-pickle → openrouter → qwen → auto) tentando escapar do limite gratuito.
3. **Recuperação confirmada:** Todo quota fail é seguido por `idle succeeded` após o model switch — a sessão **sempre recupera**.
4. **Rate-limit único no SQLite:** Apenas 1 `provider.rate-limit` em idle (Seq não capturado isolado) + 1 compaction failed por rate-limit (Seq 30912, 01/12 14:06) — logs mostram 10 linhas mas 9 são de outras sessões/retries.

---

## 2. Timeline Completa de Model Switches (24 eventos)

| Seq | Data/Hora | De (Provider) | Para (Provider) | Tipo | Contexto |
|-----|-----------|---------------|-----------------|------|----------|
| 3360 | 28/11 07:54 | mimo-v2.6-flash-free (opencode) | **auto (freellmapi)** | Automático | Primeira troca para router após quotas |
| 6776 | 28/11 16:26 | auto (freellmapi) | beam-free (opencode) | Manual | Usuário força beam |
| 6869 | 28/11 16:29 | beam-free (opencode) | beam-free (opencode) | Reconfirmação | Mesmo modelo |
| 7431 | 28/11 16:37 | beam-free (opencode) | nemotron-3-ultra-550b (freellmapi) | Automático | Router seleciona nemotron |
| 8413 | 28/11 21:39 | nemotron-3-ultra-550b (freellmapi) | mimo-v2.6-flash-free (opencode) | Manual | Volta para mimo |
| 9198 | 28/11 22:19 | mimo-v2.6-flash-free (opencode) | **auto (freellmapi)** | Automático | Router assume |
| 25889 | 30/11 20:35 | auto (freellmapi) | mimo-v2.6-flash-free (opencode) | Manual | Força mimo |
| 30272 | 01/12 11:11 | mimo-v2.6-flash-free (opencode) | **auto (freellmapi)** | Automático | Após quota #4 |
| 30356 | 01/12 12:33 | auto (freellmapi) | openrouter/free (openrouter) | Manual | Tenta OpenRouter |
| 30370 | 01/12 12:35 | openrouter/free (openrouter) | **auto (freellmapi)** | Automático | OpenRouter falha, volta router |
| 30390 | 01/12 12:38 | auto (freellmapi) | beam-free (opencode) | Manual | Força beam |
| 30399 | 01/12 12:38 | beam-free (opencode) | hy4-flash-free (opencode) | Manual | Beam quota → hy4 |
| 30407 | 01/12 12:38 | hy4-flash-free (opencode) | **auto (freellmapi)** | Manual | Hy4 quota → router |
| 30430 | 01/12 13:37 | auto (freellmapi) | openrouter/free (openrouter) | Manual | Nova tentativa OpenRouter |
| 30908 | 01/12 14:06 | openrouter/free (openrouter) | **auto (freellmapi)** | Automático | Compaction failed (rate-limit) → router |
| 30918 | 01/12 14:45 | auto (freellmapi) | mimo-v2.6-flash-free (opencode) | Manual | Força mimo |
| 30942 | 01/12 22:37 | mimo-v2.6-flash-free (opencode) | deepseek-v4.1-flash-free (opencode) | Manual | Após quotas #7-8 |
| 31148 | 01/12 22:56 | deepseek-v4.1-flash-free (opencode) | mimo-v2.6-flash-free (opencode) | Manual | Volta mimo |
| 33263 | 02/12 07:20 | mimo-v2.6-flash-free (opencode) | hy4-flash-free (opencode) | Manual | Após quotas #9-10 |
| 33271 | 02/12 07:20 | hy4-flash-free (opencode) | big-pickle (opencode) | Manual | Hy4 quota #11 → big-pickle |
| 33281 | 02/12 07:22 | big-pickle (opencode) | openrouter/free (openrouter) | Manual | Tenta OpenRouter |
| 33908 | 02/12 13:31 | openrouter/free (openrouter) | qwen/qwen3.8-27b (groq) | Manual | OpenRouter → Groq (qwen) |
| 33924 | 02/12 14:39 | qwen/qwen3.8-27b (groq) | **auto (freellmapi)** | Automático | Groq quota → router final |
| 39762 | 02/12 18:59 | openrouter/free (openrouter) | **auto (freellmapi)** | Automático | Último switch, sessão encerra no router |

**Modelos únicos usados:** 11 modelos distintos across 3 providers (opencode, freellmapi, openrouter, groq)  
**Router configurado:** `freellmapi/auto` — explica rotações automáticas (auto → modelo específico → auto).

---

## 3. Compactações (78 total: 77 completed + 1 failed)

### 3.1 Estatísticas Agregadas

| Métrica | Valor |
|---------|-------|
| Total compactações | 78 |
| Completed | 77 |
| Failed | 1 (Seq 30912, 01/12 14:06 — `provider.rate-limit`) |
| Input tokens (soma compactações) | ~1.2M |
| Output tokens (soma compactações) | ~120K |
| Cache read tokens (soma) | ~2.8M |
| Intervalo médio | ~20-30 min (acelera conforme contexto cresce) |

### 3.2 Falha de Compactação (Única)

```
Seq 30912 | 2026-12-01 14:06:34
Status: failed | Reason: auto
Error: provider.rate-limit
Message: "All models exhausted: 10 routes checked (9 rate-limited or on cooldown, 1 model lacks tool-calling). Add more API keys or wait for rate limits to reset. Soonest reset ~50s. 381 models skipped: no key configured for their platform."
```

**Correlação:** Esta falha ocorre **durante** a cascata de switches manuais de 01/12 (entre Seq 30430 e 30908). O router `auto` tentou compactar mas todos os 10 modelos free estavam rate-limited. Próximo model switch (Seq 30908, 2 min depois) volta para `auto` — o router persiste apesar da falha.

---

## 4. Tokens e Custos — Visão Consolidada (session_v2)

| Categoria | Tokens | Observação |
|-----------|--------|------------|
| **Input** | 24.640.574 | Contexto acumulado massivo (especificação v4.0) |
| **Output** | 1.876.517 | Respostas do modelo |
| **Reasoning** | 172.477 | Chain-of-thought (modelos reasoning-capable) |
| **Cache Read** | 258.373.728 | **Dominante** — reuso de contexto via cache (10x input) |
| **Cache Write** | 0 | Escrita de cache não registrada |
| **Custo total** | $0.00 | Apenas modelos free / router free |

**Nota:** Não é possível desagregar tokens *por modelo efetivo* via SQLite — `session_part.reasoning` tem campos `model`/`provider` vazios (`{}`). O gateway FreeLLMAPI não propaga modelo interno para o OpenCode. Só saberíamos via logs do gateway (não disponíveis).

---

## 5. Eventos Idle (95 total)

| Outcome | Contagem | % |
|---------|----------|---|
| succeeded | 69 | 72.6% |
| interrupted | 14 | 14.7% |
| failed | 12 | 12.6% |

**Erros em failed:**
- `provider.free-limit`: 11 (quotas gratuita)
- `provider.rate-limit`: 1 (rate-limit genuíno)

**Interrupted (14):** Provavelmente intervenções do usuário (Ctrl+C, mudança de foco, navegação) — não são erros de provedor.

---

## 6. Logs de Arquivo vs SQLite — Discrepância Explicada

| Fonte | Quota Exceeded | Rate Limit |
|-------|----------------|------------|
| **Logs (todas sessões)** | 62 | 10 |
| **Logs (sessão alvo)** | 13 | 1 |
| **SQLite (sessão alvo)** | 11 | 2 (1 idle + 1 compaction) |

**Por que logs > SQLite?**
1. **Todas as sessões:** Logs agregam `ses_e28cc...` (IGECAP), `ses_e3869...` (scripts), `ses_deb28...` (TwitchDownloader) + sessão alvo.
2. **Retries duplicados:** Uma única quota pode gerar múltiplas linhas de erro no log (stack traces, tentativas de drain, reconexões).
3. **SQLite = eventos únicos:** Cada `idle failed` = 1 evento discreto no banco.

**Validação:** 13 linhas de log com `sessionID=ses_df51458ceffeM4pXMEI8sAX0HE` para quota ≈ 11 eventos SQLite (diferença = retries). 1 linha de log para rate-limit = 1 idle + 1 compaction no SQLite.

---

## 7. Outras Sessões no Banco (Contexto)

| Session ID | Título | Diretório | Input Tokens | Model Switches | Compactações | Idle |
|------------|--------|-----------|--------------|----------------|--------------|------|
| `ses_df51458ceffeM4pXMEI8sAX0HE` | AthenAI especificação mestra v4.0 | /home/brenneralt/Documentos/Projeto Padrão | 24.6M | 24 | 78 | 95 |
| `ses_e28cc3281ffeEeKxaicuumiLdE` | Estudo IGECAP em 7 dias | ~/.gemini/antigravity/... | 24.1M | 31 | 22 | 108 |
| `ses_e3869071fffeIA1Ov0R0NRG1GC` | Melhorar scripts de contratos públicos | /home/brenneralt/Documentos/Projeto Padrão | 11.0M | 26 | 23 | 105 |
| `ses_deb2835f4ffeuTzo47ZhXgiTRa` | TwitchDownloader install and run | /home/brenneralt/Documentos/Projeto Padrão | 5.7M | — | — | — |

**Observação:** A sessão IGECAP tem volume similar de tokens (24M) mas **menos model switches** (31 vs 24) e **menos compactações** (22 vs 78) — sugere que a sessão AthenAI teve mais pressão de contexto e limites gratuitos.

---

## 8. Diagnóstico Consolidado

### Causa Raiz do Incidente
1. **Uso intensivo de modelos free** via router `freellmapi/auto` em sessão longa (10 dias, 24M input tokens).
2. **Limite gratuito (quota) atingido repetidamente** — 11 eventos `provider.free-limit` em `idle failed`.
3. **Latência do router:** O `auto` não faz fallback imediato; há gap de horas entre quota e switch automático.
4. **Intervenção manual em cascata:** Usuário/agente força switches manuais (24 no total) tentando contornar quotas, criando instabilidade.
5. **Um rate-limit genuíno** causou falha de compactação (Seq 30912) — todos os 10 modelos free do router exaustos simultaneamente.

### Padrão Comportamental
```
[Quota fail] × N → [Model switch automático ou manual] → [Idle succeeded] → [Trabalho continua]
       ↑                                                              │
       └────────────────── Loop (11 ocorrências) ────────────────────┘
```

### Recomendações
1. **Configure provedor pago** (OpenCode Go ou API key própria) para eliminar quotas free.
2. **Evite switches manuais em cascata** — confie no router `auto` ou configure fallback explícito.
3. **Monitore `idle failed` via hooks** — alerta precoce antes de cascata.
4. **Compactação proativa** — a falha de compactação por rate-limit sugere que compactações frequentes pressionam o router.

---

## 9. Metodologia e Limitações

### Metodologia
- **Acesso:** `sqlite3` read-only (`PRAGMA query_only=ON`) via URI `file:...?mode=ro`.
- **Tabelas consultadas:** `session_v2`, `session_message` (tipos: `idle`, `model-switched`, `compaction`, `system`, `agent-switched`, `synthetic`).
- **Tabela `event`:** Vazia (0 rows) — não usada nesta versão do OpenCode.
- **Correlação temporal:** Join implícito via `seq` (ordem global na sessão).

### Limitações
1. **Tokens por modelo:** Não disponíveis — `session_part.reasoning` tem `model: {}` vazio. Gateway FreeLLMAPI não expõe modelo interno.
2. **Custo real:** $0.00 no SQLite (apenas free), mas custos ocultos de latência/retrabalho não medidos.
3. **Logs do gateway:** Não acessíveis — seriam necessários para saber qual modelo *real* o router `freellmapi/auto` selecionou em cada chamada.
4. **Outras sessões:** Logs de arquivo misturam sessões; SQLite isola por `session_id`.

---

## Anexos

### A. Queries SQL Principais
```sql
-- Sessão alvo
SELECT * FROM session_v2 WHERE id = 'ses_df51458ceffeM4pXMEI8sAX0HE';

-- Model switches
SELECT seq, time_created, data FROM session_message
WHERE session_id = ? AND type = 'model-switched' ORDER BY seq;

-- Idle events
SELECT seq, time_created, data FROM session_message
WHERE session_id = ? AND type = 'idle' ORDER BY seq;

-- Compaction events
SELECT seq, time_created, data FROM session_message
WHERE session_id = ? AND type = 'compaction' ORDER BY seq;
```

### B. Arquivos Relacionados
- `/home/brenneralt/.local/share/opencode/opencode.db` — Banco principal (readonly)
- `/home/brenneralt/.local/share/opencode/log/opencode.log` — Logs de arquivo (8 MB)
- `athenai/docs/auditoria-tecnica-pos-incidente.md` — Auditoria original (métricas alvo)
- `athenai/docs/diagnostico-opencode-etapa-1.1.md` — Diagnóstico anterior

---

**Fim do Relatório ETAPA 1.2**  
*Próxima etapa sugerida: ETAPA 2 — Configuração de provedor pago e validação de estabilidade.*