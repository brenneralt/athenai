# ADR-007 — Professores configuráveis por matéria + menções `@` expandidas

**Data:** 03/12/2026
**Status:** Aceito
**Autor:** Usuário + Agente

## Contexto

O Item 5 do ADR-006 implementou menções `@document`/`@notice_version`/`@cargo_track` no chat do Professor, com resolução no servidor e busca restrita às fontes selecionadas (sem fallback global).

O usuário propõe expandir essa arquitetura para:
- Professores configuráveis por matéria (cada um com instruções pedagógicas, estilo, profundidade, materiais vinculados)
- Menções `@Professor` / `@Matéria` / `@Documento` complementares
- Recuperação seletiva de trechos (uma única ingestão, consulta apenas o necessário)
- Histórico separado por professor
- Professor geral que organiza o estudo (não pesquisa silenciosamente toda a biblioteca)

## Decisão

### 1. Modelo de dados

```sql
-- Nova tabela: professor
CREATE TABLE professor (
    id INTEGER PRIMARY KEY,
    nome TEXT NOT NULL,              -- ex: "Cálculo I", "Física I", "Programação"
    materia TEXT NOT NULL,           -- ex: "Matemática", "Física", "Informática"
    instrucoes_pedagogicas TEXT,     -- prompt template configurável
    profundidade TEXT DEFAULT 'medio', -- 'basico' | 'medio' | 'avancado'
    estilo_explicacao TEXT DEFAULT 'direto', -- 'direto' | 'pistas' | 'socratico'
    ativo BOOLEAN DEFAULT 1,
    criado_em TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    atualizado_em TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Vinculação muitos-para-muitos: professor ↔ document
CREATE TABLE professor_document (
    professor_id INTEGER NOT NULL REFERENCES professor(id) ON DELETE CASCADE,
    document_id INTEGER NOT NULL REFERENCES document(id) ON DELETE CASCADE,
    PRIMARY KEY (professor_id, document_id)
);

-- Coluna opcional em document para agrupamento por matéria (já existe subject/topic em contests)
-- ALTER TABLE document ADD COLUMN subject_id INTEGER REFERENCES subject(id);
```

### 2. Tipos de menção `@` expandidos

| Menção | Resolução | Uso |
|--------|-----------|-----|
| `@Professor` | Seleciona outro perfil pedagógico (troca contexto ativo) | "Use @Professor de Física para explicar isso" |
| `@Matéria` | Filtra `document_ids` pelos documentos daquela subject vinculados ao professor ativo | "Explique usando @Matemática" |
| `@Documento` | Seleciona arquivo específico (já existe no Item 5) | "Baseado no @Cálculo I - Apostila" |
| `@CargoTrack` / `@Edital` / `@Documento` | Mantidos do Item 5 | Fontes estruturadas existentes |

**Regra**: Menções são **cumulativas e restritivas**. Cada menção adiciona uma condição ao escopo de recuperação, e o conjunto final corresponde à interseção dos documentos autorizados pelo professor com os documentos correspondentes às menções. Escopos incompatíveis resultam em conjunto vazio. É proibida a ampliação silenciosa por união ou fallback para a biblioteca global.

Formalmente:

$$D_{\text{final}} = D_{\text{professor}} \cap D_{\text{@Matemática}} \cap D_{\text{@Lista-03}}$$

Exemplo: se o professor está vinculado a 20 documentos de Matemática e `@Lista-03` corresponde a uma lista dentro desse conjunto, somente os documentos presentes em ambos os escopos poderão ser recuperados.

**Três regras obrigatórias:**
1. **Interseção vazia:** informar que as fontes selecionadas são incompatíveis. Não ampliar a busca automaticamente.
2. **Menção inválida ou ambígua:** informar o problema; nunca ignorar silenciosamente.
3. **Sem fallback global:** se não houver documentos autorizados no escopo, não pesquisar a biblioteca inteira.

**Regra de seleção múltipla (distinta da combinação de filtros):** os itens de
`fonte` com `tipo: "document"` marcam arquivos individuais escolhidos pelo
usuário e são combinados por **união** entre si (seleção múltipla). Eles **não**
confundem com os filtros: no resolvedor, o conjunto final é

$$D_{\text{final}} = \Big(\bigcap_{\text{filtros}} D_i\Big) \cap \Big(\bigcup_{\text{documentos marcados}} D_j\Big)$$

onde filtros = `professor`, `materia`, `notice_version`, `cargo_track`.
O escopo do professor ativo entra como filtro adicional, aplicado em
`chat.conversar` (interseção com `document_ids` vindos do resolvedor).

### 3. Fluxo de recuperação seletiva (economia de tokens)

```
Ingestão única (já existe):
  PDF → extração → chunking → FTS5 (document_chunk_fts)
  Metadados: document_id, subject_id, professor_id (via professor_document)

Pergunta:
  1. Identifica professor ativo (padrão: "Geral" ou último usado)
  2. Resolve menções → conjunto de document_ids permitidos
  3. search_chunks(query, document_ids=permitidos, limit_chunks=8, max_tokens=3000)
  4. Monta prompt com template do professor ativo + trechos recuperados
  5. Resposta + citações (document_id, page_range)
```

**Proteções obrigatórias** (código, não prompt):
- `document_ids=[]` (seleção vazia) → retorna `[]` imediatamente, **nunca** fallback global
- `limit_chunks` e `max_tokens` configuráveis por professor (default 8 / 3000)
- Resposta sempre lista `fontes_consultadas` (ids + páginas) para auditoria

### 4. Professor Geral

- Existe por padrão (seed na migração), nome "Professor Geral", `materia = "Geral"`
- **Não tem materiais vinculados por padrão** — exige menção explícita `@Matéria` ou `@Documento`
- Serve para: planejamento, orientação de estudo, criar/gerenciar outros professores
- Histórico próprio (separado dos professores de matéria)

### 5. Prompt templates (instruções pedagógicas)

Armazenados no campo `professor.instrucoes_pedagogicas` (TEXT, JSON opcional).

Estrutura sugerida:
```json
{
  "system_prompt": "Você é um professor de {materia}...",
  "regras": [
    "Sempre cite página e documento",
    "Use estilo {estilo_explicacao}",
    "Profundidade: {profundidade}"
  ],
  "exemplos": []
}
```

O `chat.conversar` renderiza o template com variáveis do professor + trechos recuperados.

### 6. Histórico

- `localStorage` chave: `athenai_professor_chat_{professor_id}`
- Troca de professor (via `@Professor` ou seletor na UI) carrega histórico correspondente
- Professor Geral usa chave base `athenai_professor_chat` (compatibilidade)

### 7. Migração de dados existentes

- 775 chunks do IBGE (Recenseador) → criam "Professor IBGE - Geral" + vinculam todos os docs
- Usuário depois edita: cria "Professor IBGE - Português", "Professor IBGE - Matemática", etc., e move docs
- Script de migração opcional (`alembic` + seed) cria professor por subject detectada nos tópicos do edital

## Consequências

### Positivas
- Isolamento de contexto por disciplina → menos ruído, respostas mais precisas
- Economia real de tokens (só trechos relevantes via FTS5 filtrado)
- Professor vira ambiente de ensino organizado, não caixa de chat genérica
- Histórico por professor = continuidade pedagógica por matéria
- Base para futuros: revisão espaçada por professor, simulados por matéria

### Negativas / Riscos
- Nova migração + modelos + rotas GUI + templates = ~2-3 dias de dev
- Decisão de UX: como o usuário "troca" de professor na GUI? (seletor + `@Professor`)
- Prompt templates no banco exigem validação (injeção de prompt) → sanitização obrigatória
- Testes de integração: criar professor + vincular docs + conversar + trocar professor + histórico

## Implementação (fases)

| Fase | Entregável | Estimativa |
|------|------------|------------|
| **7.1** | Migração + modelos `Professor`, `ProfessorDocument` + seed "Professor Geral" | 0.5 dia |
| **7.2** | CRUD Professor na GUI (listar, criar, editar, excluir, vincular docs) | 1 dia |
| **7.3** | Resolução `@Professor` / `@Matéria` em `_resolver_fontes_json` + seletor ativo na UI | 0.5 dia |
| **7.4** | `chat.conversar` usa template do professor ativo + `limit_chunks`/`max_tokens` | 0.5 dia |
| **7.5** | Histórico particionado por `professor_id` (localStorage + pageshow) | 0.25 dia |
| **7.6** | Testes: unitários (resolução, template) + integração (fluxo completo multi-professor) | 0.5 dia |
| **7.7** | Migração opcional: "Professor IBGE" + vinculação automática por subject | 0.25 dia |

**Total estimado:** ~3.5 dias

## Validação (teste de utilidade - GEMINI 3.5)

1. **Melhora preparação?** Sim — professor por matéria usa fontes certas, estilo certo, histórico contínuo.
2. **Forma mais simples?** Não — o Item 5 sozinho força `@Documento` manual a cada pergunta; professor por matéria automatiza o escopo.
3. **Custo de manutenção?** Baixo — modelos simples, FTS5 já existe, templates no banco editáveis pela GUI.

## Alternativas consideradas

| Alternativa | Por que não |
|-------------|-------------|
| Manter só Item 5 (`@Documento` manual) | Usuário teria que mencionar fontes a cada pergunta; não escala |
| Professor único com "modos" por matéria | Mistura histórico, fontes, estilo; menos transparente |
| RAG global com rerank por matéria | Viola honestidade epistêmica (ADR-006 item 5: sem fallback global) |
| Prompt templates em arquivos (não banco) | Não editável pela GUI, sem versionamento, deploy necessário |

## Próximos passos

1. Aprovar este ADR (usuário confirmou "Agora")
2. Criar migração `0010_professores.py` + modelos
3. Implementar fases 7.1–7.7 na ordem
4. Atualizar `PROJECT_STATUS.md` e `ADR-006` (referenciar expansão)