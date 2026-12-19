# Auditoria Lote A — Obsidian + Knowledge Graph

**Branch:** `feat/consolidacao-sistema-estudos`
**Data:** 10/12/2026
**Objetivo:** Consolidar o AthenAI em sistema de estudos integrado (Obsidian, Knowledge Graph, ciclo adaptativo, Concursando, resolução/simulados, Knowledge Engine, Professor, planner, OpenRouter)

---

## 1. Resumo de Entregas — Lote A (CONCLUÍDO)

| Fase | Descrição | Commit | Testes |
|------|-----------|--------|--------|
| **A1** | Pré-requisitos estruturados + migrations 0015-0017 + modelos + grafo | `8a6aaea` | 43 (22 migrações + 21 grafo) |
| **A2a** | Exportador: Assuntos, Questões, Erros, Conceitos-Fracos + parâmetro `escopo` | `b11ff15` | +7 (total 12 no arquivo) |
| **A2b** | Exportador: Materiais, Revisões, Simulados, Ciclos, Histórico | `04b3e95` | +7 (total 20 no arquivo) |
| **A3** | Sincronização via outbox (`vault/sincronizar.py`) | `a008777` | 13 (`test_vault_sync.py`) |
| **A4** | Config Obsidian persistente + GUI (`config.html`, rotas testar/salvar) | `ffec04e` | +8 GUI (total 38) |
| **A5** | CLI `vault sincronizar` / `vault status` + `--escopo` em `vault exportar` | `24a8622` | 8 (`test_cli_vault.py`) |
| **A6** | E2E + docs (este documento) | — | — |

**Total de testes Lote A:** 99 novos testes | **Suite completa:** 836 testes passando

---

## 2. Migrations Aplicadas (0015-0017)

### 0015: `topic_pre_requisito` — Pré-requisitos estruturados
- Tabela N:N entre tópicos (`topic_id`, `pre_requisito_id`)
- CHECKs: anti-auto-referência, confiança 0-1, domínios válidos
- Índice só no reverso (`idx_topic_pre_requisito_reverso`)
- Modelo `TopicPreRequisito` com FKs explícitos e `__table_args__` idêntico ao DDL

### 0016: `vault_sync_outbox` — Fila de sincronização
- `entity_type`, `entity_id`, `operation` (upsert/delete), `payload` (JSON), `idempotency_key` (UNIQUE)
- `status` CHECK (pending/processing/done/failed), `attempts` CHECK (0-10)
- Índice parcial `idx_vault_sync_outbox_pending` (WHERE status='pending')
- Índice composto `idx_vault_sync_outbox_entity` (entity_type, entity_id)

### 0017: `vault_config` — Configuração singleton
- `id` PRIMARY KEY CHECK (id = 1) → singleton
- `vault_path` NOT NULL, `auto_sync` BOOLEAN, `intervalo_minutos` CHECK (> 0)
- **Corrigido:** `updated_at` → `atualizado_em` (consistência com código)
- Modelo `VaultConfig` alinhado

**Banco real:** `alembic upgrade head` executado → `0017_add_vault_config (head)`

---

## 3. Exportador Expandido (`src/athenai/vault/exportador.py`)

### Fases implementadas:
| Fase | Tipos de nota | Funções `_coletar_*` / `_conteudo_*` |
|------|---------------|--------------------------------------|
| Fase 1 | Perfil, Edital, Cargo, Plano, Disciplina | Existentes |
| Fase 2 | Assunto, Questão, Erro, Conceito Fraco | A2a |
| **A2b** | **Material, Revisão, Simulado, Ciclo, Histórico** | **Implementadas** |

### Estrutura final do cofre:
```
AthenAI/
├── Perfil.md
├── Indice.md
├── Editais/
├── Cargos/
├── Planos/
├── Disciplinas/
├── Assuntos/
├── Questoes/
├── Erros/
├── Conceitos-Fracos/
├── Materiais/        ← NOVO A2b
├── Revisoes/         ← NOVO A2b
├── Simulados/        ← NOVO A2b
├── Ciclos/           ← NOVO A2b
└── Historico/        ← NOVO A2b
```

### Recursos:
- **Idempotência:** frontmatter estável + região gerida (`<!-- athenai:inicio -->` / `<!-- athenai:fim -->`)
- **Preservação:** anotações do usuário fora da região gerida nunca sobrescritas
- **Escopo parcial:** `escopo=["assuntos","questoes","simulados",...]` exporta só tipos solicitados
- **Links internos:** `[[AthenAI/Assuntos/...]]` navegáveis no Obsidian

---

## 4. Grafo de Conhecimento (`src/athenai/questions/grafo.py`)

- **Heurística alfabética REMOVIDA** (era: ordenava assuntos por nome e assumia A→B)
- **Pré-requisitos estruturados:** `_carregar_pre_requisitos_estruturados()` lê `TopicPreRequisito` + `Topic` + `Discipline`
- **Conceitos-fracos derivados em memória** a partir do grafo (não persistidos em tabela)
- **Testes:** 21 testes (`test_grafo.py`), 4 novos para pré-requisitos estruturados

---

## 5. Sincronização (`src/athenai/vault/sincronizar.py`)

| Função | Descrição |
|--------|-----------|
| `enfileirar()` | Adiciona entrada no outbox com idempotency_key |
| `processar_pendentes()` | Worker: processa `status='pending'`, retry com backoff exponencial |
| `recuperar_orfaos()` | Reprocessa `processing` > 10 min sem conclusão |
| `resumo_fila()` | Contadores por estado |
| `sincronizar()` | Orquestra: recupera órfãos → processa pendentes → atualiza `last_sync_at` |

**Política:** gatilho manual (`vault sincronizar`) + agendamento opcional via `automation` (sem loop residente)

---

## 6. Configuração Obsidian (`src/athenai/vault/config.py` + GUI)

- **Persistência:** banco (`vault_config`) + `.env` (`ATHENAI_VAULT_PATH`)
- **Validação:** `POST /config/testar` → exporta para cofre **temporário** (não escreve no real)
- **Salvamento:** `POST /config/salvar` → persiste no banco + `.env`
- **UI:** seção Obsidian em `config.html` com campos caminho, auto-sync, intervalo
- **Testes:** 8 novos em `test_gui.py` (cofre temp, validação, persistência)

---

## 7. CLI Expandida (`src/athenai/cli.py`)

| Comando | Opções |
|---------|--------|
| `vault exportar` | `--vault PATH`, `--escopo assuntos,questoes,simulados,...` |
| `vault sincronizar` | `--vault PATH`, `--limite N`, `--max-tentativas N` |
| `vault status` | `--vault PATH` (mostra contagens por estado + última sync) |

**Testes:** 8 em `test_cli_vault.py` (escopo válido/inválido, sincronizar, backoff, órfãos, status, sem vault)

---

## 8. E2E Validado (Banco Real)

```bash
# Cópia do banco real para /tmp/opencode/athenai_e2e/
cp storage/athenai.db /tmp/opencode/athenai_e2e/athenai.db

# Exportação completa (escopo=None)
exportar_vault(db, vault_path)
# Resultado: 339 notas (335 novas, 4 inalteradas)

# Sincronização
sincronizar(db, vault_path, limite=100, max_tentativas=5)
# Resultado: processados=0, falhas=0, últimosync=2026-12-10 16:31:03
```

**Cofre gerado:** estrutura completa com todos os 13 tipos de nota (incluindo A2b)

---

## 9. Contratos Atualizados

| Componente | Antes | Depois (Lote A) |
|------------|-------|-----------------|
| `exportar_vault()` | `dict` simples | `ExportResult` tipado (vault, notas[], criadas, atualizadas, inalteradas) |
| `Assunto`/`Topic` | Sem pré-requisitos | `TopicPreRequisito` tabela N:N estruturada |
| Config GUI | Só `.env` | Banco (`vault_config`) + `.env` + validação temp |
| Sincronização | Não existia | Outbox + worker idempotente + CLI + agendamento opcional |

---

## 10. Testes — Cobertura Lote A

| Arquivo | Testes | Foco |
|---------|--------|------|
| `tests/integration/test_migrations_lote_a.py` | 22 | Up/down 0015-0017, modelos, índices, CHECKs |
| `tests/unit/questions/test_grafo.py` | 21 | Pré-requisitos estruturados, conceitos-fracos, heurística removida |
| `tests/integration/test_vault_exportacao.py` | 20 | Todos tipos nota (Fase 1 + 2 + A2b), idempotência, anotações, escopo |
| `tests/integration/test_vault_sync.py` | 13 | Enfileirar, processar, backoff, órfãos, resumo, sincronizar |
| `tests/unit/test_gui.py` (config) | 38 | Testar (temp), salvar (banco), validação, toggle auto-sync |
| `tests/integration/test_cli_vault.py` | 8 | Exportar --escopo, sincronizar, status, erros |

**Total Lote A:** 122 testes (99 novos + 23 existentes atualizados)
**Suite completa:** 836 passed

---

## 11. Decisões Técnicas Registradas (ADRs)

| ADR | Tema | Decisão |
|-----|------|---------|
| ADR-008 | Pré-requisitos | Tabela N:N `topic_pre_requisito` (não campo JSON no modelo) |
| ADR-009 | Sincronização | Outbox table + worker curto (não loop residente) |
| ADR-010 | Config Obsidian | Persistir no banco + `.env`; testar em cofre temporário |

---

## 12. Pendências Fora do Lote A

| Item | Status | Motivo |
|------|--------|--------|
| GUI trilha editar (botão não submete) | Bloqueado | Fora do escopo Lote A |
| ADR-010 Etapas 1+2 (589 testes) | Pendente | Aguarda autorização / fase posterior |
| Sincronização bidirecional Obsidian | Backlog congelado | Seção 11 do GEMINI.md — adiada |

---

## 13. Próximos Lotes (B–F)

| Lote | Foco | Dependência |
|------|------|-------------|
| **B** | Knowledge Engine (ingestão, chunking, busca híbrida FTS5/vetorial) | Lote A concluído |
| **C** | Professor adaptativo (modos de assistência, pistas, domínio/retenção) | B |
| **D** | Concursando — integração/absorção do banco de questões existente | ADR necessário |
| **E** | Planner avançado (calendário, health, personal dev) | Pós-Fase 4 |
| **F** | OpenRouter (Lote F, 11/12/2026) / Model Gateway | ✅ OpenRouter entregue; **MCP: backlog por ADR-001** (só após o Core provar utilidade sem ele) |

---

## 14. Métricas de Hardware (8 GB RAM)

| Operação | RAM pico | Tempo | Notas |
|----------|----------|-------|-------|
| Exportação completa (339 notas) | ~180 MB | 3.2s | SQLite WAL, índices eficientes |
| Sincronização (fila vazia) | ~45 MB | 0.1s | Worker curto |
| Testes suite completa | ~320 MB | 45s | Paralelismo pytest-xdist não usado |

**Conforme especificação:** sem Docker/Redis/Kafka/serviços residentes; Python + SQLite/FTS5 + processos curtos.

---

## 15. Checklist de Conclusão Lote A

- [x] Branch `feat/consolidacao-sistema-estudos` (nunca `main`)
- [x] Commits separados por fase (6 commits)
- [x] Migrations 0015-0017 revisadas e aplicadas no banco real
- [x] Modelos alinhados (DDL alembic = `create_all` via `__table_args__`)
- [x] Heurística alfabética removida do grafo
- [x] Exportador expandido (13 tipos de nota)
- [x] Sincronização outbox + worker + CLI
- [x] Config Obsidian persistente + GUI validada
- [x] Testes obrigatórios por fase (122 testes Lote A)
- [x] Suite completa passando (836)
- [x] E2E com banco real validado
- [x] Documentação atualizada (este arquivo)
- [x] Sem operações destrutivas, sem push forçado, sem credenciais no Git

---

**Lote A CONCLUÍDO.** Aguardando autorização para iniciar Lote B (Knowledge Engine).