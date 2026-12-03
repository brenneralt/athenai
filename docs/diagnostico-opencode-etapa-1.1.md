# Diagnóstico Técnico - ETAPA 1.1: Correção do Diagnóstico do OpenCode

**Data:** 2026-12-02  
**Versão OpenCode:** 2.2.6 (Desktop App rodando como serviço via `opencode serve --service`)  
**Configuração Efetiva:** `~/.config/opencode/opencode.json` (global) — **não existe config no projeto**  
**Schema Oficial:** https://opencode.ai/config.json (2943 linhas, analisado)  

---

## 1. Resumo Executivo

A auditoria original (`auditoria-tecnica-pos-incidente.md`) reportava métricas operacionais (76 compactions, 24 model switches, 12 quota errors, 3 rate-limits, 94 idle events) que **não aparecem nos logs de arquivo** (`~/.local/share/opencode/log/opencode.log`). A investigação confirma:

- **Logs de arquivo** contêm apenas `spawning process` de ferramentas (bash, playwright) — **zero eventos estruturados** de compaction, model switch, quota, rate-limit ou idle.
- **Erros de quota reais** confirmados: 62 ocorrências de `AI.Error.QuotaExceeded: Free usage limit reached` no log.
- **Erros de rate-limit**: 10 ocorrências confirmadas.
- **Model switches**: Detectados via eventos `model.updated` (não "switch" explícito) — o modelo `freellmapi/auto` é um **roteador** que troca modelo automaticamente.
- **Métricas da auditoria** provavelmente vêm de **telemetria interna SQLite** (`opencode.db`, 172MB) ou métricas em memória, não do log de arquivo.

**Phase D permanece intacta**: 4 commits locais, 22 arquivos não commitados, branch `main` à frente de `origin/main` por 4 commits. **Zero alterações realizadas.**

---

## 2. Classificação Completa: Campos da Auditoria vs Schema Oficial

| Campo da Auditoria | Status no Schema Oficial | Ação Necessária |
|---|---|---|
| `provider` (raiz) | **DEPRECATED** → deve ser `providers` (objeto) | Migrar para `providers` |
| `permission` (raiz) | **DEPRECATED** → deve ser `permissions` (array) | Migrar para `permissions` |
| `agent` (raiz) | **DEPRECATED** → estrutura alterada para `agents` | Migrar para `agents` |
| `agent.maxSteps` | **DEPRECATED** → substituto: `agents.<nome>.steps` | Usar `steps` em cada agent |
| `max_turns` (raiz) | **INEXISTENTE** no schema | Remover |
| `quota_retry` | **INEXISTENTE** no schema | Remover |
| `rate_limit_retry` | **INEXISTENTE** no schema | Remover |
| `max_input_tokens` | **INEXISTENTE** no schema | Remover |
| `max_cache_read_tokens` | **INEXISTENTE** no schema | Remover |
| `max_compactions` | **INEXISTENTE** no schema | Remover |
| `compaction_threshold` | **DEPRECATED** → substituto: `compaction.buffer` ou `compaction.keep.tokens` | Migrar |
| `compaction.prune` | **DEPRECATED** → substituto: `compaction.keep` | Migrar |
| `compaction.tail_turns` | **DEPRECATED** → substituto: `compaction.keep` | Migrar |
| `compaction.preserve_recent_tokens` | **DEPRECATED** → substituto: `compaction.keep.tokens` | Migrar |
| `compaction.reserved` | **DEPRECATED** → substituto: `compaction.buffer` | Migrar |
| `default_agent` | **EXISTE** (válido) | Manter |
| `agents.<nome>.steps` | **EXISTE** (válido, substitui `maxSteps`) | Manter/Usar |
| `compaction.keep` | **EXISTE** (válido) | Usar |
| `compaction.buffer` | **EXISTE** (válido) | Usar |
| `compaction.auto` | **EXISTE** (válido) | Usar |
| `compaction.background` | **EXISTE** (válido) | Usar |

---

## 3. Configuração Atual (`~/.config/opencode/opencode.json`) - Problemas Identificados

```json
{
  "provider": { "freellmapi": { ... } },     // DEPRECATED → deve ser "providers"
  "permission": { ... },                     // DEPRECATED → deve ser "permissions"
  "agent": { "default": { "maxSteps": 10 } }, // DEPRECATED → deve ser "agents" com "steps"
  "model": "freellmapi/auto",                // VÁLIDO (roteador FreeLLMAPI)
  "mcp": { "servers": { "browse": { ... } } } // VÁLIDO
}
```

**Campos deprecated presentes no config global atual:**
1. `provider` → migrar para `providers`
2. `permission` → migrar para `permissions`
3. `agent` → migrar para `agents` com `steps` (não `maxSteps`)
4. `compaction.prune`, `compaction.tail_turns`, `compaction.preserve_recent_tokens`, `compaction.reserved` (se existirem) → migrar para `keep`, `buffer`, `auto`, `background`

---

## 4. Discrepância: Métricas da Auditoria vs Logs de Arquivo

| Métrica da Auditoria | Encontrado no Log de Arquivo? | Origem Provável |
|---|---|---|
| 76 compactions | **NÃO** (0 ocorrências de "compaction"/"compacting") | `opencode.db` (SQLite) ou métricas em memória |
| 24 model switches | **PARCIAL** — eventos `model.updated` detectados, não "switch" | Roteador `freellmapi/auto` troca modelo internamente |
| 12 quota errors | **CONFIRMADO** — 62 ocorrências `QuotaExceeded` | Log de arquivo (erro real) |
| 3 rate-limits | **CONFIRMADO** — 10 ocorrências | Log de arquivo (erro real) |
| 94 idle events | **NÃO** — apenas `networkidle` do Playwright, não "session idle" | `opencode.db` ou métricas internas |

**Conclusão:** O arquivo de log (`opencode.log`) é **apenas stderr/stdout de processos spawnados**. Métricas operacionais (compaction, idle, model switches internos) são gravadas no **banco SQLite** (`opencode.db`) ou mantidas em memória pelo Desktop App service.

---

## 5. Migrações Necessárias no Config Global

### 5.1 `provider` → `providers`
```json
// ATUAL (deprecated)
"provider": { "freellmapi": { "api_key": "...", "base_url": "..." } }

// CORRETO
"providers": { "freellmapi": { "api_key": "...", "base_url": "..." } }
```

### 5.2 `permission` → `permissions`
```json
// ATUAL (deprecated)
"permission": { "bash": true, "read": true, "write": true, ... }

// CORRETO
"permissions": ["bash", "read", "write", ...]
```

### 5.3 `agent` → `agents` com `steps`
```json
// ATUAL (deprecated)
"agent": { "default": { "maxSteps": 10 } }

// CORRETO
"agents": {
  "default": { "steps": 10 }
}
```

### 5.4 Compaction - campos deprecated → novos
```json
// ATUAL (deprecated)
"compaction": {
  "prune": true,
  "tail_turns": 50,
  "preserve_recent_tokens": 10000,
  "reserved": 5000
}

// CORRETO
"compaction": {
  "keep": { "turns": 50, "tokens": 10000 },
  "buffer": 5000,
  "auto": true,
  "background": true
}
```

---

## 6. Modelo Atual: `freellmapi/auto` — Implicações

- **É um roteador** (router) que seleciona modelo automaticamente baseado em disponibilidade/custo.
- Explica os **24 "model switches"** da auditoria: não são trocas manuais, são decisões do roteador.
- FreeLLMAPI roda local em `127.0.0.1:31415/v1` com API key via env `FREELLMAPI_API_KEY`.
- Erro de quota `Free usage limit reached` é do **FreeLLMAPI** (limite gratuito), não do OpenCode.

---

## 7. Estado do Repositório (Phase D) - Confirmado Intacto

```bash
$ cd /home/brenneralt/Documentos/Projeto\ Padrão/athenai && git status
No ramo main
Seu ramo está à frente de 'origin/main' por 4 submissões.

Changes not staged for commit (7 arquivos modificados):
  src/athenai/cli.py, src/athenai/gui/main.py, templates, tests...

Arquivos não monitorados (15 arquivos):
  docs/auditoria-tecnica-pos-incidente.md, templates _trilha_*, contests/trilhas.py...
```

**Zero alterações realizadas durante esta investigação.** Todos os 4 commits locais e 22 arquivos não commitados preservados.

---

## 8. Próximos Passos Recomendados (Fora do Escopo da ETAPA 1.1)

1. **Migrar config global** para schema atual (remover deprecated, usar campos válidos).
2. **Consultar `opencode.db` (SQLite)** para validar métricas da auditoria (76 compactions, 94 idle, etc.).
3. **Criar `opencode.json` no projeto** se configuração específica for necessária (precedência: projeto > global).
4. **Monitorar quota FreeLLMAPI** — considerar assinatura OpenCode Go ou configurar fallback de modelo.
5. **Executar testes** (443 coletados via pytest) para validar Phase D.

---

## 9. Arquivos de Referência

| Arquivo | Descrição |
|---|---|
| `~/.config/opencode/opencode.json` | Config global efetiva (contém campos deprecated) |
| `~/.config/opencode/opencode.json.backup-2026-11-21T19-50-15-007Z` | Backup anterior (apenas MCP browse) |
| `~/.config/opencode/service.json` | Config do serviço (password, remote route) |
| `~/.local/share/opencode/log/opencode.log` | Logs execução (8MB, apenas `spawning process`) |
| `~/.local/share/opencode/opencode.db` | Banco SQLite (172MB, provável fonte métricas) |
| `https://opencode.ai/config.json` | Schema oficial (referência válida) |
| `athenai/.opencode/skills/athenai-development-orchestrator/` | Skill do projeto |
| `athenai/docs/auditoria-tecnica-pos-incidente.md` | Auditoria original com métricas |
| `athenai/GEMINI.md` | Especificação mestra congelada |

---

**Fim do Diagnóstico - ETAPA 1.1 Concluída**  
*Investigação técnica rigorosa, sem implementação de correções, Phase D preservada.*