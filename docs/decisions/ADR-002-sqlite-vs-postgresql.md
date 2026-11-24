# ADR-002: SQLite (WAL + FTS5) como banco inicial, via SQLAlchemy/Alembic

- **Data:** 23 de novembro de 2026
- **Status:** Aceito
- **Contexto:** Especificação Mestra v4.0, seção 6.1 e seção 17, item 6.

## 1. Contexto e problema

A seção 6.1 determina começar com SQLite (modo WAL, FTS5) acessado exclusivamente via SQLAlchemy, migrando para PostgreSQL + pgvector somente em casos específicos. Em Linux, pode-se *começar* com Postgres desde que o consumo medido de RAM com todo o stack fique abaixo de 60% dos 8 GB. O hardware alvo é Intel i5-1235U, 8 GB de RAM.

**Medição em 23/11/2026 (Linux Mint 22.3, Python 3.12.3):**

| Item | Valor |
|---|---|
| RAM total | 7,5 GiB |
| RAM disponível | 1,6 GiB |
| zram | 4,5 GiB — **100% usado** |
| swapfile | 2 GiB — 1,5 GiB usado |
| Postgres / Docker | não instalados |
| SQLite | 3.45.1, módulo nativo do Python, **FTS5: OK** |
| Disco livre | 82 GB |

A máquina já vive sob pressão de memória (swap praticamente saturado). Adicionar Postgres + pgvector (e eventualmente Docker) consumiria RAM residente para um requisito que ainda não existe na Fase 1 (concorrência de escrita, busca vetorial, múltiplos clientes).

## 2. Alternativas consideradas

1. **SQLite em arquivo local (WAL + FTS5)** — a mais simples; zero processos residentes; já disponível no sistema.
2. **PostgreSQL + pgvector desde o início** — atende os gatilhos futuros, mas exige instalação, serviço residente e RAM; sem necessidade medida na Fase 1.
3. **Postgres via Docker/WSL2** — sem Docker no host; a seção 6.1 já o desaconselha na fase inicial.

## 3. Decisão

**Alternativa 1: SQLite**, com as seguintes condições:

- Arquivo em `storage/athenai.db` (fora do Git, conforme `.gitignore`).
- Ativado **WAL** e **FTS5** na criação do banco.
- Acesso **exclusivamente via SQLAlchemy 2**; schema versionado com **Alembic**; backup automático local antes de cada migração (seção 8).
- Busca textual inicial com **FTS5**; busca vetorial **não** existe nesta fase.

**Gatilhos de migração para PostgreSQL + pgvector** (seção 6.1, cumulativos com medição):

1. necessidade real de concorrência de escrita;
2. busca vetorial que o SQLite não atenda **em desempenho medido**;
3. necessidade de acesso por múltiplos clientes;
4. qualquer mudança exige: RAM do stack completo < 60% dos 8 GB **medido**, e a migração passa por novo ADR.

## 4. Consequências e custo de reverter

- **Positivas:** sem serviço residente, sem Docker, orçamento de RAM preservado, backup trivial (cópia de arquivo), testes rápidos.
- **Negativas:** sem busca vetorial nativa (busca híbrida da Fase 3 começa só com FTS5; pgvector só entra junto com Postgres, por ADR); sem concorrência de escrita — aceitável porque o produto é de uso pessoal, processo único.
- **Custo de reverter:** baixo, porque todo acesso passa pela camada SQLAlchemy — a troca de backend não altera regras de negócio, apenas a URL de conexão e as migrações. Risco real está nas extensões específicas (FTS5→pgvector), tratado na avaliação da Fase 3.
