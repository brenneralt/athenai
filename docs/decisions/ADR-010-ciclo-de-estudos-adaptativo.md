# ADR-010 — Ciclo de estudos adaptativo (sequência contínua persistente)

**Data:** 06/12/2026
**Status:** **Aceito** — escopo especificado pelo usuário (17 cenários de aceitação);
**Etapas 1, 2 e 3 implementadas** — Etapa 3 integrada ao fluxo principal em
13/12/2026 (prompt 01, lote 4; ver §6).
**Autor:** Agente (pedido do usuário; auditoria inicial do sistema)

## Contexto

A auditoria prévia (Etapa 0) mostrou que o planejamento existente **não
executava** nada:

| O que existia | Limitação |
|---|---|
| `contests/planejamento.py` — `gerar_plano_semanal` | cálculo **puro, em memória**: horas/dias por disciplina até a prova; nada é persistido |
| `questions.models.PreparationPlan` / `PlanBlock` | modelo de **grade semanal** (horas por disciplina na semana); **nunca criado** em nenhum ponto do código — só lido em `cli.py cmd_resumo` |
| `revisao.py` | é revisão **humana de edital** (ADR-006), não revisão de estudo |
| `Topic` (contests) | só texto e página — **sem estado pedagógico** |
| Sessão/estudo de ciclo | **inexistente**: nenhum `study_session`, nenhum ponteiro de posição |

Ou seja: não havia sequência executável, retomada automática, registro de
tempo efetivamente estudado nem histórico de execução. O pedido do usuário
definiu um Ciclo de Estudos Adaptativo em **3 etapas testáveis**, com 17
cenários de aceitação e regras explícitas de não fazer.

## Problema

1. Sem posição persistida, reiniciar a aplicação perdeia onde o estudante
   parou (cenário 4).
2. Sem distinção entre *concluir*, *interromper*, *adiar* e *pular*, era
   fácil avançar a sequência sem o estudante ter estudado (cenários 2, 3, 5).
3. Sem separar `duracao_planejada_min` de `duracao_realizada_min`, o
   histórico fingia cumprimento (cenário 6).
4. Reescrever o planejamento (ou criar um segundo módulo de planejamento)
   duplicaria regras já testadas e violaria a regra "não duplicar
   funcionalidades".
5. Grade semanal fixa como mecanismo principal está **proibida** pelo
   pedido: a execução é por bloco, não por dia.

## Decisão

### 1. Persistência: reaproveitar `preparation_plan` + duas tabelas novas

- `preparation_plan` (existente, nunca gravado) passa a ser **o ciclo**:
  estado `ativo`, datas, horas vindas do planejamento reverso e o ponteiro
  **`bloco_atual_id`** (coluna nova, sem FK — criada na mesma migração).
- **`study_block`** (nova): unidade da sequência — `ordem`, `tipo`
  (`estudo|revisao|questoes|reforco|simulado`), `disciplina_nome` e
  `topico_texto` **desnormalizados** (revisar um edital recria
  `discipline`/`topic` e não pode apagar o histórico), FKs `SET NULL`,
  `duracao_planejada_min` × `duracao_realizada_min`, `estado`,
  `justificativa`.
- **`study_session`** (nova): execução de um bloco — `inicio`, `fim`,
  `estado` (`em_andamento|encerrada`), `resultado`
  (`concluido|interrompido`), `motivo`, `minutos`.
- `plan_block` (grade semanal) **continua existindo** como agregado de
  horas do planejamento reverso — é uma coisa diferente de um bloco
  executável e não foi substituído.

**Alternativa rejeitada:** criar um modelo de plano novo e separado
(duplicaria `preparation_plan`); guardar a sequência em JSON dentro do
plano (impedia sessões, histórico e consulta por bloco).

### 2. Serviço `athenai/contests/ciclo.py` — regras em código, sem LLM

- `criar_ciclo(db, position_id)` monta a sequência por **rodízio entre
  disciplinas** (ordenadas por peso; cada disciplina aparece cedo, sem que
  uma com 40 tópicos domine o início) e **reaproveita**
  `gerar_plano_semanal` para horas/dias/reservas/avisos — não reimplementa
  cálculo nenhum do `planejamento.py`.
- `proximo_bloco` é determinístico e explicável:
  `em_andamento|interrompido → pendente → adiado`, desempate por `ordem`.
- `iniciar_bloco`, `encerrar_bloco(resultado=...)`, `adiar_bloco`,
  `pular_bloco(motivo obrigatório)`, `concluir_ciclo`.
- **Invariante central:** encerrar com `interrompido` **nunca avança** a
  sequência — o ponteiro é recalculado a partir do estado real e o próprio
  bloco continua sendo o próximo (cenários 3 e 5).
- Uma única sessão `em_andamento` por ciclo; iniciar com sessão aberta é
  recusado antes de qualquer escrita (sem duplicação — cenário 2).
- `estado_ciclo(db)` entrega o dicionário da interface com rótulos
  legíveis (`disciplina — tópico`); **o usuário nunca lida com ID**
  (cenário 1) — entrada pela chave do edital + nome do cargo.

### 3. CLI e GUI

- CLI: `athenai ciclo iniciar|status|bloco-iniciar|bloco-encerrar|bloco-adiar|bloco-pular|concluir`
  (todos com `--json`), seguindo o padrão de despacho do repositório; a CLI
  é a **única fonte de regra de negócio**.
- GUI: rota `GET /ciclo` + ações `POST /ciclo/*` como camada fina sobre
  `run_cli()` (subprocess), devolvendo o partial `_ciclo_painel.html`
  (mesmo padrão HTMX das demais páginas). Item "Ciclo" na navegação.

### 4. Migração `0012ciclo` — somente aditiva

`down_revision = 0011professor_ibge`. Cria as duas tabelas, índices e a
coluna `preparation_plan.bloco_atual_id`. **Não remove nem altera** nada:
planos, blocos semanais, disciplinas, tópicos e histórico anteriores
permanecem válidos. Testada em banco temporário com dados legados
existentes (cenário 17) e com `downgrade` de volta para `0011`.

### 5. Etapa 2 — estados pedagógicos, dificuldades e revisões (06/12/2026)

Migração `0013etapa2` (somente aditiva, `down_revision = 0012ciclo`):

- **`topic.estado_pedagogico`** (`novo` → `em_desenvolvimento` →
  `consolidado`): estado do **estudo**, não do edital. Estudar ou registrar
  dificuldade move `novo` → `em_desenvolvimento`; **`consolidado` nunca é
  definido por estudar nem por ausência de erros** — só por evidência de
  domínio (Etapa 3). Servidor com `server_default='novo'` preserva dados
  legados.
- **`study_difficulty`** (nova): dificuldade registrada durante a sessão,
  ligada ao **bloco, à sessão e ao tópico** (FK + cópias desnormalizadas).
  É histórico — retomadas posteriores **acumulam**, nunca apagam o
  registro anterior (cenário 7). Exige sessão aberta e motivo.
- **`study_block.card_id`** (nova coluna): bloco de `revisao` ligado ao
  **cartão SM-2** que o originou — é o que torna a sincronização
  idempotente sem criar um segundo mecanismo de revisão. SQLite não aceita
  FK em `ALTER TABLE`, então a migração usa `batch_alter_table`
  (copy-and-move) preservando dados e constraints existentes.
- **`sincronizar_revisoes`**: reaproveita `obter_revisoes_pendentes`
  (mecanismo SM-2 existente em `questions/tentativas.py`) e acrescenta
  `tipo="revisao"` na sequência do ciclo. Idempotente por vigência: bloco
  em aberto ou concluído na mesma data de vencimento cobre a revisão;
  vencer de novo gera nova atividade **preservando** a anterior. O cartão
  não é alterado — incluir no ciclo é atividade, não reprogramação.
- **`_recomendar_reforco`**: ao concluir bloco com dificuldade registrada,
  acrescenta `tipo="reforco"` **no fim da sequência** (não duplica enquanto
  houver reforço aberto para o mesmo assunto). O ciclo **avança** — o
  estudante não fica travado no assunto difícil (cenário 8) — e só encerra
  quando o reforço também for resolvido.
- CLI: `athenai ciclo dificuldade --motivo` e `athenai ciclo revisoes`
  (ambos com `--json`); GUI: `POST /ciclo/dificuldade` e
  `POST /ciclo/revisoes` como camada fina sobre o CLI.

**Limites que a Etapa 2 mantém:** não cria pontuação de prioridade por
desempenho (Etapa 3 — cenários 10–14); `DOMINIO_PADRAO = 0.5` em
`planejamento.py` continua sendo risco conhecido, tratado na Etapa 3
(ausência de dados **não** é domínio 50%). Não reescreve o Knowledge
Engine, não cria segundo módulo de planejamento, não integra TEC
Concursos, não usa scraping. Concluir um bloco registra que a
**atividade foi feita**, nunca que o conteúdo foi aprendido.

### 6. Etapa 3 integrada ao fluxo principal (13/12/2026, prompt 01 lote 4)

- **Domínio sem medição = `None`** (planejamento trata como lacuna total e
  agenda estudo; nunca domínio presumido — a constante legada do valor
  médio foi removida, sem consumidores).
- **`proximo_bloco` é a fonte única da escolha**: sessão aberta →
  interrompido mais antigo → pendente/adiado por `prioridade_evidencia`
  (lacuna × peso × urgência) → `ordem`. A evidência **nunca** desempata
  dentro de sessão/interrompido: interromper continua sem avançar a
  sequência e o próximo exibido é sempre o bloco da sessão aberta
  (duas violações encontradas por auditoria QA independente do prompt 01
  foram corrigidas com testes próprios).
- **Recálculo no encerramento**: `encerrar_bloco` recalcula e persiste
  domínio, retenção e transferência de cada tópico e refaz as prioridades
  antes de atualizar o ponteiro; prioridade volta a `None` quando a
  medição some (nada de evidência obsoleta ordenando em silêncio).
- **Explicabilidade**: `estado_ciclo` expõe `dominio`,
  `prioridade_evidencia` e `amostra_tentativas` do próximo bloco, e o
  motivo declara a evidência ("domínio medido X% (lacuna Y%) · prioridade Z").
- **Pendente, sem inventar**: nenhum cenário define o limiar para
  `estado_pedagogico = consolidado`; por isso ele continua não atribuído
  automaticamente (só evidência futura com limiar aprovado o define).

### 7. Tentativas ligadas à sessão de execução (14/12/2026, prompt 02)

**Problema:** `Attempt` tinha `tipo_sessao`, mas nenhuma ligação com
`StudySession` — impossível responder "quantas questões foram resolvidas
nesta sessão?", "quais erros ocorreram neste estudo?" ou produzir um resumo
por execução sem misturar histórico de outras sessões.

**Decisão:** coluna opcional **`attempt.study_session_id`**
(FK → `study_session.id`, `ON DELETE SET NULL`, nullable) como **contexto de
execução**, nunca como nova fonte de verdade: a tentativa continua sendo a
resposta; `ErrorAnalysis` continua sendo a análise do erro; o SM-2 não muda
de comportamento. **Nenhuma tabela nova** — `learning_event`,
`study_activity` ou afins são rejeitados; a memória de aprendizagem segue
sendo o ADR-009 (proposta separada).

**Regras (validadas em código, GEMINI 4.3):**

- O vínculo só grava se: a sessão existe, está `em_andamento`, o bloco
  pertence a um ciclo com plano `ativo`, e a questão é compatível com a
  **disciplina e o assunto do bloco** (igualdade normalizada — sem fuzzy).
  Divergência **recusa apenas o vínculo** com mensagem clara; a resposta
  pela modalidade independente continua disponível.
- **Nunca** vincula retroativamente: tentativas antigas permanecem com
  `study_session_id = NULL`, sem inferência por timestamps.
- **Nunca** vincula automaticamente a sessão já encerrada.
- Responder por página sem sessão ativa preserva o comportamento anterior
  (`NULL`), inclusive `tipo_sessão`, assistência, tempo e confiança.

**Migração `0027_attempt_study_session`** (aditiva; `batch_alter_table`
porque o SQLite não aceita FK em `ALTER TABLE`, mesmo padrão da `0013etapa2`;
`downgrade` remove só a coluna). Cadeia auditada antes de criar o arquivo:
head real = `0026_questao_anulada`. **Não aplicada ao banco real nesta
execução** — só bancos temporários e cópias controladas (AGENTS.md §4).

**Alternativas rejeitadas:** tabela genérica de eventos de estudo
(estutura paralela sem necessidade); inferir a sessão a partir de
`Attempt.data` × `StudySession.inicio/fim` (inferência silenciosa, frágil
com sessões sobrepostas e impossível para tentativas antigas).

## Consequências

- **Etapa 1:** cenários **1–6, 15 e 17** cobertos por 28 testes novos
  (13 unitários do serviço, 11 de integração CLI/migração, 4 de GUI).
- **Etapa 2:** cenários **7, 8 e 9** cobertos por 21 testes novos
  (16 unitários do serviço, 4 de integração CLI, 1 de GUI) — todos em
  banco temporário (`tmp_path`); suíte completa verde (**589 testes**).
- A GUI `/plano` continua mostrando "Nenhum plano ativo" para planos
  antigos nunca gravados — comportamento existente, não alterado.
- Etapa 3 (cenários 10–14): implementada e **integrada ao fluxo principal**
  em 13/12/2026 (§6) — antes existia isolada em funções próprias sem
  ligar `estado_ciclo`/`proximo_bloco`.

## Referências

- Pedido do usuário: "Ciclo de Estudos Adaptativo" + 17 cenários de
  aceitação (06/12/2026).
- `GEMINI.md` 4.3 (regras em código), 4.4 (origem declarada), 5.5 (plano),
  16/17 (testes).
- [ADR-006](ADR-006-editais-trilhas-e-mencoes.md) (revisão humana de
  edital — não confundir com revisão de estudo),
  [ADR-009](ADR-009-memoria-de-aprendizagem-sem-tabelas-novas.md)
  (memória de aprendizagem, proposto).
