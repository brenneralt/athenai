# Auditoria Lote A — Obsidian + Knowledge Graph

**Branch:** `feat/consolidacao-sistema-estudos`
**Data:** 10/12/2026
**Objetivo:** Auditoria read-only dos módulos do Lote A antes de implementar

---

## 1. Módulos a auditar

| Módulo | Caminho | Função principal |
|--------|---------|------------------|
| Exportador | `src/athenai/vault/exportador.py` | Exportação idempotente para Obsidian |
| Notas | `src/athenai/vault/notas.py` | Frontmatter estável, região gerida, preservação anotações |
| Grafo | `src/athenai/questions/grafo.py` | Grafo de conhecimento (pré-requisitos) |
| GUI Config | `src/athenai/gui/templates/config.html` | Tela de configurações (seção Obsidian) |
| GUI Rotas | `src/athenai/gui/main.py` | Rotas `/config/salvar`, `/config/testar` |
| CLI | `src/athenai/cli.py` | Comando `vault exportar` |
| Testes | `tests/integration/test_vault_exportacao.py` | Testes de exportação |

---

## 2. Estado Atual vs. Requisitos Lote A

### 2.1 Exportador (`exportador.py`)

**Exporta atualmente:**
- Perfil
- Editais
- Cargos
- Planos
- Disciplinas
- Índice

**NÃO exporta (gaps):**
- ❌ Questões
- ❌ Erros
- ❌ Conceitos fracos
- ❌ Materiais
- ❌ Revisões
- ❌ Simulados
- ❌ Ciclos
- ❌ Histórico

**Estrutura atual do cofre:**
```
AthenAI/
  ├── Perfil.md
  ├── Indice.md
  ├── Editais/
  │   └── edital-*.md
  ├── Cargos/
  │   └── {edital}/
  │       └── {cargo}.md
  ├── Planos/
  │   └── {plano}.md
  └── Disciplinas/
      └── {disciplina}.md
```

**Estrutura necessária (Lote A):**
```
AthenAI/
  ├── Perfil.md
  ├── Indice.md
  ├── Editais/
  ├── Cargos/
  ├── Planos/
  ├── Disciplinas/
  ├── Assuntos/           ← NOVO
  ├── Questoes/           ← NOVO
  ├── Erros/              ← NOVO
  ├── Conceitos-Fracos/   ← NOVO
  ├── Materiais/          ← NOVO
  ├── Revisoes/           ← NOVO
  ├── Simulados/          ← NOVO
  ├── Ciclos/             ← NOVO
  └── Historico/          ← NOVO
```

### 2.2 Notas (`notas.py`)

**Implementado:**
- ✅ Frontmatter estável (ordem determinística de chaves)
- ✅ Região gerida idempotente (`MARCADOR_INICIO` / `MARCADOR_FIM`)
- ✅ Preservação de anotações do usuário (área fora da região gerida)

**Verificar:**
- Compatibilidade com novos tipos de nota (questões, erros, etc.)
- Campos de frontmatter necessários para cada tipo

### 2.3 Grafo (`grafo.py`)

**Problema crítico identificado:**
```python
# Em _inferir_pre_requisitos() - usa ordenação ALFABÉTICA
def _inferir_pre_requisitos(self, assuntos: list[Assunto]) -> dict[int, list[int]]:
    # Ordena por nome e assume que A vem antes de B
    assuntos_ordenados = sorted(assuntos, key=lambda a: a.nome)
    # ...
```

**Requisito:** Remover/substituir por evidência estruturada (ex: campo `pre_requisitos` no modelo `Assunto` ou tabela de relacionamento)

### 2.4 GUI Config (`config.html` + rotas)

**Estado atual:**
- Campo `vault_path` existe no formulário (linha 55)
- Rota `/config/testar` exporta **real** para o caminho informado (linha 1702-1704)
- Rota `/config/salvar` persiste no `.env` como `ATHENAI_VAULT_PATH`

**Problemas:**
- ❌ Configuração não persiste no banco (apenas `.env`)
- ❌ Botão "Testar" faz exportação real → deve usar cofre temporário
- ❌ Não há validação de caminho (existência, permissões)
- ❌ Não há sincronização automática (outbox/fila)

### 2.5 CLI (`cli.py`)

**Comando atual:** `vault exportar --vault PATH`

**Verificar:**
- Opções de escopo (--perfil, --editais, --questoes, --erros, etc.)
- Idempotência garantida
- Relatórios de progresso/erros

### 2.6 Testes (`test_vault_exportacao.py`)

**Cenários cobertos:**
- ✅ Exportação cria notas navegáveis
- ✅ Reexportação é idempotente
- ✅ Frontmatter estável
- ✅ Preservação de anotações do usuário
- ✅ CLI `vault exportar`

**Cenários FALTANDO:**
- ❌ Exportação de questões
- ❌ Exportação de erros/conceitos fracos
- ❌ Exportação de materiais/revisões/simulados/ciclos
- ❌ Sincronização automática (outbox)
- ❌ Recuperação de pendentes
- ❌ Cofre temporário para testes (não escrever no real)

---

## 3. Contratos Incompatíveis Identificados

| Componente | Contrato Atual | Contrato Necessário | Ação |
|------------|----------------|---------------------|------|
| `exportar_vault()` | Retorna `dict` com contadores básicos | Retornar `ExportResult` tipado com detalhes por tipo | Refatorar assinatura |
| `Assunto` model | Sem campo `pre_requisitos` | Adicionar `pre_requisitos: list[int]` ou tabela N:N | Migration |
| `Questao` model | Não exportada | Exportar com links para Assunto, Edital, Cargo | Implementar |
| Config GUI | Só `.env` | Persistir no banco + `.env` + validar | Refatorar rotas |
| Sincronização | Não existe | Outbox table + worker + idempotency keys | Novo módulo |

---

## 4. Migrations Necessárias (Proposta)

### Migration 0013: Assunto - pré-requisitos estruturados
```sql
-- Opção A: Campo JSON no modelo Assunto
ALTER TABLE assuntos ADD COLUMN pre_requisitos JSON DEFAULT '[]';

-- Opção B: Tabela de relacionamento (mais flexível)
CREATE TABLE assunto_pre_requisitos (
    assunto_id INTEGER REFERENCES assuntos(id),
    pre_requisito_id INTEGER REFERENCES assuntos(id),
    PRIMARY KEY (assunto_id, pre_requisito_id)
);
```

### Migration 0014: Vault Sync - Outbox table
```sql
CREATE TABLE vault_sync_outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_type TEXT NOT NULL,      -- 'questao', 'erro', 'revisao', etc.
    entity_id INTEGER NOT NULL,
    operation TEXT NOT NULL,        -- 'upsert', 'delete'
    payload JSON NOT NULL,          -- Dados para exportar
    idempotency_key TEXT UNIQUE NOT NULL,
    status TEXT DEFAULT 'pending',  -- 'pending', 'processing', 'done', 'failed'
    attempts INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    processed_at TIMESTAMP
);

CREATE INDEX idx_vault_sync_pending ON vault_sync_outbox(status) WHERE status='pending';
```

### Migration 0015: Configuração Vault persistente
```sql
CREATE TABLE vault_config (
    id INTEGER PRIMARY KEY CHECK (id = 1),  -- Singleton
    vault_path TEXT NOT NULL,
    auto_sync BOOLEAN DEFAULT FALSE,
    sync_interval_minutes INTEGER DEFAULT 60,
    last_sync_at TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

---

## 5. Plano de Implementação Lote A

### Fase A1: Modelos + Migrations (0013, 0014, 0015)
- [ ] Adicionar pré-requisitos em `Assunto`
- [ ] Criar tabela `vault_sync_outbox`
- [ ] Criar tabela `vault_config`
- [ ] Testes de migração (up/down)

### Fase A2: Exportador expandido
- [ ] Exportar `Assuntos` (com links de pré-requisitos reais)
- [ ] Exportar `Questões` (com links bidirecionais Assunto ↔ Questão)
- [ ] Exportar `Erros` e `Conceitos-Fracos`
- [ ] Exportar `Materiais`, `Revisões`, `Simulados`, `Ciclos`
- [ ] Exportar `Historico`
- [ ] Atualizar `Indice.md` com navegação completa

### Fase A3: Sincronização automática
- [ ] Worker de outbox (processa `vault_sync_outbox`)
- [ ] Idempotência por `idempotency_key`
- [ ] Retry com backoff
- [ ] CLI `vault sincronizar` (manual/agendado)

### Fase A4: GUI Config + Validação
- [ ] Persistir config no banco (`vault_config`)
- [ ] Validar caminho no "Testar" (cofre temporário)
- [ ] Toggle sincronização automática
- [ ] Status da última sincronização

### Fase A5: CLI expandido
- [ ] `vault exportar --escopo questoes,erros,simulados`
- [ ] `vault sincronizar --pendentes`
- [ ] `vault status`

### Fase A6: Testes obrigatórios
- [ ] Testes unitários novos módulos
- [ ] Testes integração exportação completa
- [ ] Testes sincronização (idempotência, retry, falha)
- [ ] Testes GUI config (validação, toggle auto-sync)
- [ ] E2E com cofre temporário

---

## 6. Próximos Passos Imediatos

1. **Confirmar branch:** ✅ `feat/consolidacao-sistema-estudos` criada
2. **Iniciar Fase A1:** Criar migrations 0013, 0014, 0015
3. **Rodar testes baseline:** 767 testes passando
4. **Implementar por fases** com commit por fase

---

## 6. Testes Atuais (Passando - 26 testes)

| Arquivo | Testes | Status |
|---------|--------|--------|
| `tests/unit/questions/test_grafo.py` | 18 | ✅ Passando |
| `tests/integration/test_vault_exportacao.py` | 5 | ✅ Passando |
| `tests/unit/test_gui.py` (config) | 3 | ✅ Passando |

**Total: 26 testes Lote A passando**

---

## 7. Observações Importantes

- **Não escrever no cofre real durante testes** → usar `tmp_path` fixture
- **Banco real intocado** → testes usam `sqlite:///:memory:` ou arquivo temporário
- **Preservar anotações do usuário** → `notas.py` já faz isso, manter
- **8 GB RAM** → priorizar SQLite/FTS5, processos curtos, índices eficientes
- **Commits separados por fase** → histórico limpo