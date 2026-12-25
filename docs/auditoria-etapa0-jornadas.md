# Auditoria Etapa 0 — Ciclo de aprendizagem e múltiplas jornadas

**Data:** 20/12/2026
**Status:** Somente leitura (Gate 0) — nenhum arquivo de código alterado; nenhum
migration executado; nenhum teste de código rodado por formalidade (tarefa
documental, AGENTS §5).
**Branch:** `feat/consolidacao-sistema-estudos` @ `c892612` (18 à frente de `origin`,
working tree limpa antes desta auditoria).
**Propósito:** base factual da **ADR-015 (Proposto)** — responder "existe / parcial /
falta" com **arquivo + função + teste** por linha, reproduzir o cenário B2 e inventariar
consumidores das amarras de plano único.

## 1. Matriz existe / parcial / falta

| # | Capacidade | Estado | Evidência (arquivo → função) | Teste que cobre |
|---|---|---|---|---|
| 1 | Sessão única `/estudar`; tentativas ligadas à sessão | **existe** | `questions/models.py:155` `Attempt.study_session_id`; `questions/tentativas.py:168` `registrar_tentativa` grava o vínculo | `tests/unit/test_vinculo_sessao.py` (vínculo divergente recusado / independente aceito); `tests/integration/test_estudar_e2e.py:261` cenário 07 |
| 2 | Assistência registrada; desempenho só com independentes | **existe** | `questions/tentativas.py:365` `calcular_desempenho_por_assunto` filtra `nivel_assistencia`; `contests/ciclo.py:1071` `_tentativas_independentes_topico` só `independente`/`avaliacao` | `tests/unit/test_questions_fase2.py` (nível de assistência); `tests/unit/test_ciclo.py:1474` cenário 10 |
| 3 | Domínio combinado (independentes + retenção + transferência) | **parcial** | `contests/ciclo.py:1190` `calcular_dominio_topico` — exige `Topic` cujo `texto` casa com `Question.assunto`+`disciplina`; sem tópico de edital → `None` (bloco sem `topico_id` nunca é medido) | `tests/unit/test_ciclo.py:1474,1501,1537,1559` (cenários 10, 12, 13) |
| 4 | Próximo bloco muda com desempenho desigual (B2) | **parcial** — muda **só entre pendentes já medidos** | `contests/ciclo.py:133` `proximo_bloco` desempata por `prioridade_evidencia` (`ciclo.py:172-178`); medição vem da prática independente ou de `encerrar_bloco` (`ciclo.py:550-551`); **pendente sem medição perde para qualquer pendente medido** e **interrompido vence tudo** (invariante grupo 1–2) | Reprodução própria (§2); `tests/unit/test_ciclo.py:1939,1954,1972,2031,2060` |
| 5 | Concluir exige prova de estudo (R8) | **existe, com limiar baixo** | `contests/ciclo.py:447` `encerrar_bloco` — recusa concluir sem sessão aberta **e** sem evidência (`ciclo.py:487-522`): 1 tentativa **ou** 1 dificuldade **ou** ≥1 min basta | `tests/integration/test_ciclo_cli.py:165-206` (R8); `tests/unit/test_ciclo.py:331` |
| 6 | Concluir avança a sequência mesmo com desempenho fraco | **falta (decisão consciente)** | `ciclo.py:537-556` — `concluido` sempre `_avancar_estado_topico` + recalcula prioridade + `_atualizar_ponteiro`; a **qualidade** só reordena pendentes medidos, nunca reabre nem trava o bloco concluído | derivado dos testes de avanço (`test_ciclo.py:236`) + reprodução B2a (§2) |
| 7 | Diagnóstico de entrada | **parcial** | `questions/tentativas.py:488` `iniciar_diagnostico` exige edital `conferido` (ou versão explícita, mesma exigência); `tentativas.py:558` `buscar_questoes_para_diagnostico` sorteia **por disciplina, amostra fixa, sem adaptatividade** e sem mapa de pré-requisitos | `tests/unit/test_questions_fase2.py:867` (versão explícita exige conferido); déficit → aviso (entrega `04cb723`) |
| 8 | Pré-requisitos entre tópicos | **parcial — existe o dado, não existe a regra** | `contests/models.py:396` `TopicPreRequisito`; único consumidor de negócio é `questions/grafo.py:527` `_carregar_pre_requisitos_estruturados` (visualização/exportação). **`proximo_bloco` não atravessa aresta nenhuma** | `tests/unit/questions/test_grafo.py`; `tests/integration/test_migrations_lote_a.py` |
| 9 | Dificuldade declarada muda a ordem | **parcial — mede e agenda, não prioriza** | `contests/ciclo.py:765` `registrar_dificuldade` grava histórico; `ciclo.py:822` `_recomendar_reforco` acrescenta bloco `reforco` **no fim da sequência**; `calcular_prioridade_evidencia` (`ciclo.py:1264`) retorna `None` sem domínio medido — dificuldade **nunca** vira prioridade | `tests/unit/test_ciclo.py:892,911,925` (reforço no fim, não trava ciclo); `:1716` (sem domínio → sem prioridade) |
| 10 | Priorização **entre objetivos** (universidade × IBGE × 2027) | **falta** | `gui/main.py:454` `_proximo_passo` = sessão → revisão → bloco → disciplina mais fraca, **tudo dentro do plano ativo único**; `coordenador/detectores.py` só propõe (caixa de propostas), não escolhe foco | `tests/unit/test_gui.py:325` (prioridades do passo único) |
| 11 | Múltiplas jornadas com prazo próprio | **falta** | `questions/models.py:395` `PreparationPlan.position_id` **NOT NULL**; `contests/ciclo.py:303` `criar_ciclo` exige `data.prova_objetiva` do edital; `ciclo.py:111` `plano_ativo` = **um** plano `ativo` global; `ciclo.py:309-320` recusa segundo ciclo ativo | `tests/unit/test_ciclo.py:570` (recriar ciclo recusado preserva histórico); `tests/integration/test_ciclo_cli.py:140` |
| 12 | Questões universitárias (Cálculo I, Probabilidade) | **falta** | `questions/models.py:97` `Question.banca` **NOT NULL** (+ `orgao`, `cargo`, `ano`); `questions/importador.py:213-220` recusa item sem banca/órgão/cargo | `tests/unit/test_questions_fase2.py:197` `test_importar_campos_obrigatorios_faltando` (validação obrigatória) |
| 13 | Professor não vira "domínio" sem tentativa | **existe por desenho** | `Attempt(` só é instanciado em `tentativas.py:168` (registro) e `core/benchmark.py` (seed de teste); `teaching/professor.py:577` apenas **lê** tentativas para contexto | `tests/unit/test_professor_chat.py` (contexto); `test_vinculo_sessao.py` |
| 14 | Conhecimento reaproveitável entre jornadas | **parcial** | Evidência é comum de verdade: tentativa liga à questão por `assunto`+`disciplina` (`ciclo.py:1071-1095`), sem noção de jornada — **não há duplicação**; mas também **não há leitura por contexto/jornada**: domínio é global por tópico de edital | cenário 10 (`test_ciclo.py:1474`) |
| 15 | Metas declaradas (`Goal`) | **parcial — informativa** | `profile/models.py:53` `Goal` (descrição/prazo/prioridade/estado); consumidor só de leitura em `cli.py:3427` (resumo); `contests/planejamento.py:36` importa `Goal` mas o plano não nasce de meta — nasce de `Position` | `tests/unit/test_profile.py` (`metas_ativas`); `tests/unit/test_interview_motor.py:76,88` (meta com/sem prazo); sem ligação jornada→meta |

## 2. Reprodução do cenário B2 — "desempenho desigual muda o próximo bloco?"

Executada em **bancos SQLite temporários** em `/tmp/opencode/auditoria_b2_*.db`
(script `/tmp/opencode/auditoria_b2.py`; `storage/athenai.db` nunca aberto). Ciclo de 3
blocos (Português peso 5 / Matemática peso 4 / Informática peso 2), prova em +60 dias.

| Execução | Cenário | Resultado observado |
|---|---|---|
| **B2a** | Desempenho **fraco** (1/5) no bloco 1 via sessão; blocos 2 e 3 sem medição | Próximo = **#2 (Matemática)**. O fraco desempenho medido do bloco 1 (`dominio=0.2`, `pri=1.0667`) **não** muda a escolha: o bloco 1 saiu da fila por ter sido concluído, e pendentes sem medição (`pri=None`) ficam na ordem original. **A qualidade do desempenho dentro do bloco concluído é inerte para a ordem.** |
| **B2b** | Prática independente (sem sessão) mede **fraco** (1/5) o tópico do bloco 3; blocos 1 e 2 pendentes sem medição | Próximo = **#3 (Informática)** — o pendente **medido** (`dominio=0.2`, `pri=0.4267`) ultrapassa os dois não medidos (`pri=None`), mesmo com o **menor peso**. **Muda.** |
| **B2c** | Dois pendentes medidos: bloco 1 **forte** (5/5, `pri=0.0`) vs. bloco 2 **fraco** (1/5, `pri=0.8533`) | Próximo = **#2 (Matemática)**. **Muda** — maior lacuna vence dentro do mesmo estado. |

**Conclusão de B2:** a resposta é **"muda, mas só entre pendentes com evidência medida"**.
Três lacunas expostas pela reprodução, relevantes para a ADR-015:

1. **Amostra mínima assimétrica:** 3 tentativas independentes bastam para criar
   `dominio` e, com isso, pôr o tópico **na frente de todos os não medidos** —
   inclusive tópicos de disciplina de **peso maior** (B2b: peso 2 venceu peso 5/4
   não medidos). A medição fraca demais pode ser mais forte que o peso do edital.
2. **Concluir ≠ dominar:** B2a mostra que concluir com desempenho péssimo apenas
   remove a fila; não há mecanismo que **reabra** o bloco por desempenho (é escolha
   de projeto do ADR-010, mantida).
3. **Pré-requisito não protege:** em B2b nada impediu medir/ordenar o tópico
   avançado (Informática) enquanto o pré-requisito (se houvesse aresta) está sem
   evidência — `proximo_bloco` ignora `TopicPreRequisito` (matriz #8).

## 3. Inventário de consumidores das amarras de plano único

Ocorrências em `src/athenai` (contagem literal de texto, inclui comentários):

| Símbolo | Ocorrências | Concentração |
|---|---|---|
| `plano_ativo` | 22 | `contests/ciclo.py` (definição + 8 usos internos), `cli.py` (6), `coordenador/execucao.py` (2), `coordenador/perguntas.py` (1) |
| `position_id` | 39 | `questions/models.py` (`PreparationPlan:395`, `Discipline:328` — ambos NOT NULL), `ciclo.py` (6), `cli.py`, `vault/exportador.py:1352`, `contests/trilhas.py`, `revisao.py` |
| `edital_chave` | 91 | `cli.py` (simulados/diagnóstico/professor), `tentativas.py` (diagnóstico), `vault/exportador.py` |
| `banca` | 181 | `questions/importador.py` (validação), `cli.py`, `questions/grafo.py`, `contests/compatibilidade.py`, `tentativas.py`, `gui/main.py` |

**Implicação para a Etapa 2 da ADR-015:** `plano_ativo` é a junta mais barata de se
afrouxar (1 símbolo, 4 arquivos de negócio) — mas `PreparationPlan.position_id` NOT NULL
e `Question.banca/orgao/cargo` NOT NULL são **requisitos de esquema** (migration +
backfill com valores honestos) e afetam importador, simulados, diagnóstico, vault e
benchmark. `edital_chave`/`banca` não precisam sumir: precisam deixar de ser
**obrigatórios para toda questão válida**.

## 4. Lacuna estrutural confirmada (síntese)

- **Miolo pedagógico intra-jornada:** parcial e funcional — evidência, domínio,
  prioridade, R8, reforço, revisão, detetores do Coordenador existem e têm testes.
- **Camada entre jornadas:** **não existe** — sem entidade de jornada, sem prazo por
  objetivo fora do edital, sem escolha de foco entre objetivos, sem leitura de
  domínio por contexto, sem pré-requisito na ordenação, sem questões fora do molde
  banca/órgão/cargo.
- **Tensão GEMINI §2/§19 registrada:** prioridade declarada de concursos nos próximos
  6 meses; a ADR-015 deve justificar por que o desenho multi-jornadas serve também o
  IBGE primeiro (a Etapa 1 do plano fecha o ciclo **no IBGE**, mantendo a prioridade).

## 5. O que NÃO foi feito (limites respeitados)

- Nenhum arquivo de `src/`, `migrations/`, `tests/` alterado.
- Nenhum migration executado; `storage/athenai.db` não aberto (hash preservado).
- Nenhum teste de código rodado (tarefa documental — AGENTS §5); a reprodução B2
  rodou apenas contra bancos descartáveis em `/tmp/opencode`.
- `.env`, backups `storage/backups/athenai-20261220-*` intactos.
