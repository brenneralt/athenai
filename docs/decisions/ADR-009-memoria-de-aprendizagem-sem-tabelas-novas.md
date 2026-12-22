# ADR-009 — Memória de aprendizagem derivada do histórico (sem novas tabelas)

**Data:** 03/12/2026
**Status:** **Encerrado — substituído em 21/12/2026** pela fundação de aprendizagem
representada na migration `0030_competencias` (ainda não aplicada ao banco real e
não integrada ao fluxo pedagógico). Este ADR permanece como registro histórico da
decisão original de **não** criar tabelas novas; a decisão posterior de modelar
evidências, assertivas e snapshots em tabelas próprias o substitui conceitualmente.
**Autor:** Agente (recomendação da auditoria ADR-007, seção 5)

## Contexto

A auditoria do Professor (ADR-007, Opção A) entregou recuperação seletiva
correta, mas o Professor ainda explica "no escuro": ele não sabe o que o
aluno já errou, revisou ou domina. O pedido do usuário foi **apenas analisar
e registrar** — não implementar nesta etapa.

Já existe dado de aprendizagem espalhado no banco (nenhuma tabela nova
necessária):

| Tabela | O que guarda | Origem |
|--------|--------------|--------|
| `attempt` | resposta, acerto, tempo, confiança, nível de assistência, data | medido |
| `error_analysis` | causa provável do erro (desconhecimento, interpretação, atenção, aplicação, pegadinha) | medido/inferido |
| `spaced_repetition_card` | revisões, estado, próxima revisão | medido |
| `question` | disciplina, assunto, banca, dificuldade | oficial |

O GEMINI 10.3 já determina "estimativas simples e explicáveis" e adia
BKT/IRT. O GEMINI 10.4/5.6 determina que o professor ajuste a ajuda com
base em evidências persistentes.

## Problema

1. O contexto do chat (`_montar_contexto`) só recebe disciplina/assunto
   declarados — não recebe evidência medida de desempenho.
2. Sem isso, não é possível futuramente adaptar `profundidade`/`estilo` ou
   a escala de assistência (GEMINI 5.6) com base em fatos.
3. Risco real se a memória for construída como "mais um módulo": duplicar
   dado, misturar evidência documental (fontes citáveis) com evidência de
   desempenho (histórico do aluno) e inflar o contexto do modelo.

## Decisão (proposta)

Construir a memória de aprendizagem como **camada de leitura sobre as
tabelas existentes**, nunca como nova fonte documental:

1. **Função determinística** `memoria_aprendizagem(db, *, disciplina=None,
   assunto=None, janela_dias=90)` em `athenai/questions/` que agrega:
   - taxa de acerto recente com **tamanho da amostra visível**
     (ex.: "4 acertos em 9 — amostra pequena");
   - erros recorrentes por causa (top 3);
   - revisões pendentes/vencidas do assunto;
   - nível de assistência médio nas últimas questões.
2. **Separação rígida:** a memória entra no prompt como
   `CONTEXTO DO ALUNO (evidências de desempenho — não é fonte de conteúdo)`,
   nunca em `TRECHOS DO ACERVO` nem nas `fontes` citadas. Onde o histórico
   já entra hoje (`_montar_historico`), a memória entra ao lado — com limite
   fixo de ~600 caracteres.
3. **Regras em código** (GEMINI 4.3): agregação é SQL/Python tipado e
   testado; o modelo não calcula taxa nem prioriza.
4. **Origem declarada** (GEMINI 4.4): tudo que a memória carrega é
   `medido` ou `inferido`, com data — nunca `oficial`.

### Alternativas consideradas

| Alternativa | Por que não (ainda) |
|-------------|---------------------|
| Tabela nova `learning_event` | Duplica `attempt`/`error_analysis` sem ganho; custo de migração e manutenção |
| Bayesian Knowledge Tracing / IRT | GEMINI 10.3: adiar até haver volume que justifique; exige ADR próprio |
| Enviar histórico bruto de tentativas ao modelo | Infla contexto, mistura origens, quebra 4.7 (amostra invisível) |

## Custos e consequências

- **Custo:** baixo — 1 função + 1 ponto de injeção no prompt + testes
  unitários de agregação. Sem migração, sem dependência nova, sem RAG
  secundário.
- **Consequência positiva:** base para adaptar ensino com evidência,
  separando o que é conteúdo (documentos citáveis) do que é desempenho
  (histórico do aluno).
- **Consequência de risco:** contexto do modelo cresce até ~600 chars por
  pergunta (mitigado por limite fixo e janela de 90 dias).
- **Congelamento:** não implementar antes de 20/12/2026 sem autorização
  (seção 3.4) — esta fase da auditoria está encerrada.

## Recomendações futuras (não implementadas agora)

1. **Capacidades pedagógicas** conectadas às estruturas já existentes —
   sem novo módulo: explicar, resolver guiado, diagnosticar, verificar
   compreensão, avaliar domínio e recomendar revisão são **modos** da
   escala de assistência (GEMINI 5.6) aplicados sobre `chat.conversar` e
   `spaced_repetition_card`, não funções paralelas.
2. **Reformulação inteligente de consultas:** opcional, 1 chamada no
   máximo, só em turno seguinte com histórico (ex.: "e como ela funciona
   na prática?" → acrescenta "primeira lei de Newton" à query FTS5).
   Desligável por padrão; nunca múltiplas chamadas de LLM.
3. Ajuste automático de `profundidade`/`estilo` do professor só depois que
   a memória (item 1) existir e com regras reversíveis e auditáveis.

## Aprovação pendente

- [ ] Usuário aprova a camada de leitura sobre `attempt`/`error_analysis`
      como memória de aprendizagem (sem tabela nova).
- [ ] Data de implementação respeitando o congelamento de 20/12/2026.
