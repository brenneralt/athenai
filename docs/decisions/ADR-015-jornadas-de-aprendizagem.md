# ADR-015 — Jornadas de aprendizagem simultâneas: entidade `learning_journey`, evidência comum vista por jornada e camada pedagógica por estado de evidência

**Data:** 20/12/2026
**Status:** **Aprovado** em 20/12/2026 — aprovação expressa do usuário (pergunta
direta na sessão, resposta: "Aprovar e iniciar Etapa 1"). **Autorizada a Etapa 1**
(fechar o ciclo pedagógico no IBGE); demais etapas exigem aprovação própria,
etapa a etapa (congelamento 20/12/2026, `AGENTS.md` §3.9). Anteriormente
**Proposto** (mesmo dia, auditoria da Etapa 0).
**Autor:** Agente (pedido do usuário; auditoria Etapa 0 em
`docs/auditoria-etapa0-jornadas.md`).

## Contexto

O usuário passou a administrar **múltiplos objetivos de estudo ao mesmo tempo**:

1. **Universidade** — Cálculo I e Probabilidade (sem edital, sem banca, sem data de
   prova de concurso);
2. **Concurso IBGE** (prova jan/2027) — jornada curta e prioritária;
3. **Base de concursos 2027** — conteúdo reaproveitável sem prazo próprio.

O sistema hoje só concebe **um plano de concurso por vez**, amarrado a `Position`
(`PreparationPlan.position_id` NOT NULL, `questions/models.py:395`) e à data de prova do
edital (`contests/ciclo.py:303`), com `plano_ativo()` global único
(`contests/ciclo.py:111`, 22 ocorrências consumindo o símbolo). A evidência de
aprendizagem, porém, **já é comum** — tentativas ligam a questões por
`disciplina`+`assunto`, sem noção de jornada — e o miolo pedagógico (domínio,
retenção, transferência, prioridade por evidência, gate R8, reforço, revisões,
detectores do Coordenador) existe e está testado.

## Problema

A auditoria Etapa 0 (`docs/auditoria-etapa0-jornadas.md`) confirmou com
arquivo+função+teste:

- **Falta** qualquer entidade de jornada: `Goal` (`profile/models.py:53`) é meta
  declarada de leitura, sem escopo, sem critério de sucesso, sem ligação ao estudo.
- **Falta** priorização entre objetivos: `_proximo_passo`
  (`gui/main.py:454`) escolhe dentro do plano ativo único; o Coordenador só propõe.
- **Falta** questão válida fora do molde banca/órgão/cargo
  (`questions/models.py:97`, `importador.py:213-220`) — impede o caminho
  universitário (evidência B1-QUESTOES-01 do ADR-014).
- **Parcial** a progressão: concluir exige prova de estudo (R8,
  `ciclo.py:447-522`), mas `concluido` sempre avança (`ciclo.py:537-556`);
  `proximo_bloco` reordena pendentes por lacuna medida (`ciclo.py:133`) e a
  reprodução B2 mostrou que **3 tentativas bastam para um tópico de peso 2
  ultrapassar tópicos de peso 5/4 não medidos** — e **pré-requisitos não são
  atravessados** (`TopicPreRequisito` só é consumido por visualização,
  `grafo.py:527`).
- **Parcial** o diagnóstico: exige edital conferido e sorteia amostra fixa por
  disciplina, sem adaptatividade (`tentativas.py:488,558`).

O risco de não decidir: cada novo objetivo vira um hack sobre
`PreparationPlan`/`Question`, ou o usuário é forçado a escolher **um** objetivo por
vez — contrariando o uso real declarado.

## Alternativas

**A (mais simples) — estender `PreparationPlan` e `Question` in place.**
`position_id` vira nullable + discriminador `tipo_jornada` (`concurso`/`academico`);
`banca/orgao/cargo` ganham defaults honestos ("não aplicável"); `plano_ativo` ganha
um filtro de jornada ativa.
*Custo:* `PreparationPlan` vira entidade multifacetada (colunas de concurso nulas
metade do tempo); `Question` perde a garantia de identificação de prova usada por
simulados, diagnóstico, importador, vault e benchmark (181 ocorrências de `banca`);
`plano_ativo` continua sendo uma junta global escondida atrás de um filtro — a
próxima amarra vira outra funcionalidade de `plano_ativo`. Sem entidade de prazo por
objetivo, a priorização entre jornadas continua sem chave de ordenação.

**B — reusar `Goal` como jornada.**
`Goal` ganha escopo, critérios e estado pedagógico.
*Custo:* mistura meta declarada (perfil, nível 1 de autonomia) com objeto
operacional de estudo; consumidores atuais de `Goal` (`cli.py:3427`,
`planejamento.py:36`) passam a ver estudo dentro de "metas"; reversão toca dados de
perfil.

**C — entidade nova `learning_journey` + evidência comum vista por jornada
(escolhida na consulta ao usuário, 20/12/2026).**
Tabela nova `learning_journey` (tipo, prazo, estado, prioridade declarada, critério
de sucesso, âncora opcional para `Goal`/`Position`/`Opportunity`);
`PreparationPlan.journey_id` **nullable** com backfill da jornada IBGE; questões
permanecem exigindo identificação **de origem**, mas o molde passa a aceitar origem
acadêmica (disciplina/assunto sem banca/órgão/cargo) — a identificação obrigatória é
por tipo de jornada, não eliminada; domínio/retenção/transferência continuam **um
só por conteúdo** (evidência comum) e passam a ser **lidos por jornada** (mesma
evidência, contexto de leitura diferente).

## Decisão (proposta)

1. **Entidade nova `learning_journey`** (alternativa C). `PreparationPlan` continua
   sendo o **plano de execução** de uma jornada de concurso, opcionalmente ligado;
   jornada universitária não nasce `PreparationPlan` na Etapa 1.
2. **Evidência comum, vista por jornada.** Nenhuma tentativa/domínio duplicado.
   A leitura por jornada define: quais conteúdos entram no escopo, qual o critério
   de sucesso e qual o prazo — não uma cópia das métricas.
3. **Ordem de implementação (reconciliada com a consulta ao usuário):**
   - **Etapa 1 — fechar o ciclo pedagógico no IBGE primeiro** (prioridade GEMINI §2
     preservada): diagnóstico → lacuna por tópico com amostra e déficit honesto →
     ajuda decrescente → prática independente → retenção → progressão **por
     evidência**; pré-requisito bloqueia conteúdo dependente; acerto assistido nunca
     conta domínio; `concluido` deixa de ser sinônimo de avanço quando o conteúdo
     não tem evidência mínima (critérios numéricos definidos aqui abaixo).
   - **Etapa 2 — casca multi-jornadas:** `learning_journey` + `journey_id` nullable
     + backfill da jornada IBGE; fim do `plano_ativo` global (passa a ser
     `plano_ativo(db, journey)`); `Question` aceita origem acadêmica.
   - **Etapa 3 — camada estratégica determinística** (código, nunca LLM): rankear
     atenção entre jornadas por prazo, lacuna medida, revisão vencida,
     pré-requisito bloqueante, importância declarada e sobreposição útil; alimenta
     o card "Estudar agora".
   - **Etapa 4 — camada pedagógica por estado de evidência:** a atividade
     (diagnosticar → explicar → guiada → independente → variação → reteste) é
     escolhida pelo estado do conteúdo, não pela posição na fila pré-gerada.
   - **Etapa 5 — avaliações por modalidade:** universidade = problemas novos +
     retenção no semestre; concurso = simulado (acerto/tempo); base comum =
     retenção do já medido. Mesma evidência, leituras distintas.
   - **Etapa 6 — capacidade entre jornadas:** distribuição semanal com folga e
     déficit honesto (reusa reservas do planejamento reverso, Apêndice D); datas
     viram `JourneyEvent` (prova/trabalho/inscrição), sem sync de calendário
     externo.

### Critérios de aceitação (números transparentes, ajustáveis, heurísticas — Apêndice D)

- **Progressão por evidência (Etapa 1):** concluir um bloco de conteúdo **exige**
  ≥3 tentativas independentes no tópico **ou** estado pedagógico
  `em_desenvolvimento` com pelo menos 1 acerto independente recente; sem isso,
  `concluido` vira `interrompido` com aviso honesto (não bloqueia o estudante — ele
  pode pular com justificativa). *Troca:* estes limiares são parâmetro nomeado no
  código (`ciclo.py`), com teste, nunca número mágico em prompt.
- **Domínio consolidado** mantém o critério atual do ADR-010 (base independentes +
  uma segunda evidência, `ciclo.py:1190`) — já é honesto; o que muda é **quem lê**.
- **Amostra mínima × peso (correção da B2b):** um tópico medido com amostra mínima
  **não ultrapassa** tópicos de maior peso sem medição sem passar por um aviso de
  "evidência fraca" no ranking — ou, alternativamente, tópico recém-medido com
  amostra = mínimo entra com lacuna **atenuada**. *Decisão de número fica para a
  Etapa 1, com teste B2b/B2c como regressão.*
- **Pré-requisito (correção da B2b/B2):** bloco cujo tópico tem pré-requisito não
  consolidado pode ser estudado, mas **não consolida** (e não ultrapassa na fila)
  antes do pré-requisito atingir o critério.
- **Diagnóstico:** devolve lacuna por tópico com **amostra visível** e **déficit
  declarado** (já existe aviso de déficit — entrega `04cb723`); seleção adaptativa
  fica para a Etapa 4.

## Justificativa e critérios de troca

- Serve **primeiro o IBGE** (Etapa 1), cumprindo a prioridade de concursos do
  `GEMINI.md` §2/§19 — a tensão com "múltiplas jornadas primeiro" foi resolvida
  mantendo o desenho multi-jornada **só como decisão de modelo** nesta ADR.
- Evidência comum evita a armadilha de "sei para o IBGE, não sei para a faculdade"
  virar duas cópias divergentes: os fatos são um só, os **critérios de sucesso** é
  que são por jornada.
- **Critérios para rejeitar/substituir esta ADR:** se a Etapa 1 no IBGE não
  demonstrar ganho mensurável (ciclo fecha com evidência honesta sem reabrir bloco
  por chute), ou se o custo da migration `journey_id` + backfill aparecer maior que
  a alternativa A em teste de regressão real.

## Consequências e custo de reverter

- **Aditivas:** tabela nova `learning_journey`, coluna `journey_id` nullable
  (backfill = jornada IBGE única), `Question` ganha modalidade de origem. Downgrade
  remove só o novo (padrão das migrations 0012–0028).
- **Compartilhadas (difíceis de reverter):** fim do `plano_ativo` global afeta 4
  arquivos de negócio (`ciclo.py`, `cli.py`, `coordenador/execucao.py`,
  `coordenador/perguntas.py`); relaxar `banca/orgao/cargo` NOT NULL afeta
  importador, simulados, diagnóstico, vault e benchmark — todos com testes existentes
  que viram a rede de regressão.
- **Não faz:** não sincroniza calendário externo, não usa LLM na priorização,
  não duplica domínio por jornada, não altera `GEMINI.md` (uma ADR de mudança de
  prioridade seria necessária se a Etapa 1 fosse outra coisa que não o IBGE).

## Relacionados

- Auditoria de base: `docs/auditoria-etapa0-jornadas.md` (matriz + B2 + inventário).
- `ADR-010` (ciclo adaptativo, 17 cenários) — miolo preservado; Etapa 1 refina
  progressão sem reescrever as invariantes.
- `ADR-011` (Coordenador, Aprovado) — detetores continuam propondo; a camada
  estratégica desta ADR (Etapa 3) é quem **escolhe** — nova decisão, não extensão
  silenciosa do ADR-011.
- `ADR-014` Decisões 2–4 seguem **não autorizadas**; esta ADR propõe caminho
  alternativo para o problema B1-* sem implementar aquelas decisões.
