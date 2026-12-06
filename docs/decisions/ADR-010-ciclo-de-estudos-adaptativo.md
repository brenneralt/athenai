# ADR-010 — Ciclo de estudos adaptativo (sequência contínua persistente)

**Data:** 06/12/2026
**Status:** **Aceito** — escopo especificado pelo usuário (17 cenários de aceitação);
Etapa 1 implementada nesta sessão; Etapas 2 e 3 pendentes.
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

### 5. Limites do que esta decisão NÃO faz

- **Não** cria estado pedagógico de tópico (Etapa 2 — cenários 7–9).
- **Não** cria pontuação de prioridade por desempenho (Etapa 3 —
  cenários 10–14); `planejamento.py` continua com `DOMINIO_PADRAO = 0.5`,
  risco conhecido registrado na Etapa 0 e que será tratado na Etapa 3
  (regra: ausência de dados **não** é domínio 50%).
- **Não** reescreve o Knowledge Engine, não cria segundo módulo de
  planejamento, não integra TEC Concursos, não usa scraping.
- Concluir um bloco registra que a **atividade foi feita**, nunca que o
  conteúdo foi aprendido.

## Consequências

- Cenários **1–6, 15 e 17** (Etapa 1 + transversal) cobertos por 28 testes
  novos (13 unitários do serviço, 11 de integração CLI/migração, 4 de GUI)
  em banco temporário; suíte completa verde.
- A GUI `/plano` continua mostrando "Nenhum plano ativo" para planos
  antigos nunca gravados — comportamento existente, não alterado.
- Etapas 2 e 3 ficam documentadas pelos cenários 7–14 e 16, a implementar
  em sessões seguintes **sem** antecipar funcionalidade.

## Referências

- Pedido do usuário: "Ciclo de Estudos Adaptativo" + 17 cenários de
  aceitação (06/12/2026).
- `GEMINI.md` 4.3 (regras em código), 4.4 (origem declarada), 5.5 (plano),
  16/17 (testes).
- [ADR-006](ADR-006-editais-trilhas-e-mencoes.md) (revisão humana de
  edital — não confundir com revisão de estudo),
  [ADR-009](ADR-009-memoria-de-aprendizagem-sem-tabelas-novas.md)
  (memória de aprendizagem, proposto).
