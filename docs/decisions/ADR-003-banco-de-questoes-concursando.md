# ADR-003: Banco de questões — manter o Concursando separado e importar por arquivo

- **Data:** 24 de novembro de 2026
- **Status:** Aceito (decisão do usuário, seção 18.6)
- **Contexto:** GEMINI.md, seções 2.1 e 10.1 — "Não construa um segundo banco de questões sem essa decisão."

## 1. Contexto e problema

Existe o projeto **Concursando/ConcursoQuestões** (`github.com/brenneralt/Concursando`): SPA React+Vite servida no GitHub Pages, com **17.698 questões** em `data/questoes.json`, contas/progresso em Supabase (nuvem) e pipeline próprio de extração em Python (`parser/`).

A especificação (seção 2.1) descrevia esse projeto como "FastAPI + SQLite" — **divergência real**: ele é React + Supabase + JSON. A Fase 2 do AthenAI precisa de um banco de questões; sem decisão, existiria risco de construir um segundo banco paralelo.

## 2. Alternativas consideradas

1. **Manter separado + importar por arquivo** (a mais simples) — o AthenAI importa o JSON/oficiais de provas quando a Fase 2 começar; o app existente segue intacto.
2. Absorver os dados no AthenAI (migrar 17.698 questões para o banco local, abandonando Supabase/SPA para questões).
3. Integrar de fato (união dos sistemas) — maior esforço; só faz sentido se o app web for mantido como interface do AthenAI.

## 3. Decisão

**Alternativa 1 (escolha do usuário em 24/11/2026):**

- O Concursando continua existindo e sendo mantido separadamente.
- O AthenAI **não cria um segundo banco até a Fase 2**; quando ela começar, **importa por arquivo** o catálogo (`data/questoes.json`) e/ou provas oficiais baixadas, respeitando as regras da seção 10.1:
  - fonte = provas oficiais de bancas baixadas manualmente; **sem scraping** de plataformas comerciais;
  - cada questão guarda banca, ano, órgão, cargo, disciplina, assunto, gabarito, texto de apoio e origem;
  - questões geradas por IA, se houver, rotuladas e separadas nas estatísticas;
  - o JSON do Concursando entra com origem **"importado"**.
- Nenhuma mudança no repositório Concursando é feita pelo AthenAI (seção 16.1: não sobrescrever o que é do usuário).

## 4. Justificativa, consequências e custo de reverter

- **Justificativa:** importação por arquivo é reversível, não duplica esforço, preserva o app que já funciona e mantém o foco da Fase 1 (Contest Intelligence).
- **Consequências:** o progresso/estatísticas de contas do Supabase ficam fora do AthenAI (só o catálogo de questões é importado); sincronização automática futura exigiria novo ADR.
- **Custo de reverter:** baixo — trocar para "absorver" depois significa importar de novo com esquema próprio; nenhum código de importação existe ainda.
