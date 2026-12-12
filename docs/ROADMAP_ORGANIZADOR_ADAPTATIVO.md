# Roadmap — Organizador Central e Priorização Adaptativa

> **Status:** proposta futura — não implementada e não autorizada como mudança de código.
> **Escopo:** evolução do planejamento/ciclo de estudos do AthenAI para coordenar múltiplos objetivos, disciplinas, professores e compromissos.

## 1. Visão

O AthenAI deverá ter um **Organizador Central** que decida, de forma explicável e revisável pelo usuário, qual atividade de estudo merece atenção agora, por quanto tempo e por qual motivo.

Não deve ser apenas um calendário que distribui horas igualmente entre matérias. Deve combinar dificuldade individual, domínio demonstrado, importância do conteúdo, urgência, pré-requisitos e disponibilidade real.

O organizador atende tanto a:

- **Concursos:** editais, cargos, disciplinas, tópicos, pesos, incidência quando houver fonte confiável, banca, data da prova, questões e desempenho.
- **Faculdade:** disciplinas, ementas, aulas/materiais, avaliações, trabalhos, prazos, dependências conceituais e dificuldade percebida/demonstrada.
- **Outros objetivos de aprendizagem:** somente se forem explicitamente cadastrados pelo usuário e suportados pelo produto.

## 2. Princípio arquitetural

O Organizador Central não será um agente autônomo separado por matéria nem um conjunto de agentes que negociam entre si.

Será um serviço coordenador do monólito modular, com regras determinísticas e testáveis. Professores e módulos especializados fornecem contexto e evidências; o organizador transforma esses dados em prioridades e atividades.

Responsabilidades:

| Componente | Responsabilidade |
|---|---|
| **Professor** | Ensinar, esclarecer dúvidas, identificar dificuldades e pré-requisitos possivelmente frágeis, distinguindo hipótese de evidência confirmada |
| **Knowledge Engine** | Fornecer trechos recuperados de materiais associados à disciplina, edital, prova ou professor |
| **Questões e avaliações** | Fornecer tentativas, acertos/erros, origem da questão e desempenho com tamanho de amostra |
| **Ciclo de estudos** | Registrar execução, duração, interrupções, dificuldades, reforços e revisões |
| **Organizador Central** | Calcular prioridades, explicar a decisão, montar/recalibrar a sequência e respeitar disponibilidade e compromissos |

O LLM pode auxiliar a interpretar linguagem natural, resumir evidências ou sugerir pré-requisitos. Não deve decidir sozinho a pontuação, alterar o histórico ou escrever diretamente no cronograma sem validação pelas regras do sistema.

## 3. Entradas para a priorização

A prioridade de uma atividade poderá considerar:

1. **Dificuldade individual:** dificuldade declarada pelo usuário e dificuldades registradas durante sessões. A dificuldade declarada deve ser identificada como percepção, não como domínio medido.
2. **Domínio demonstrado:** tentativas independentes, avaliações, revisões e evolução ao longo do tempo. Assistência utilizada e origem das questões precisam ser consideradas.
3. **Importância no objetivo:** peso do tópico no edital ou relevância/objetivo de aprendizagem da disciplina da faculdade.
4. **Urgência:** data da prova, avaliação, entrega ou prazo associado.
5. **Pré-requisitos:** conceitos anteriores necessários para compreender o tópico atual.
6. **Recência e retenção:** tempo desde o último estudo e revisões pendentes.
7. **Disponibilidade:** horas e blocos de tempo que o usuário realmente informou ter.
8. **Custo de oportunidade:** evitar que uma disciplina com muitos tópicos monopolize o ciclo e impedir que uma atividade urgente seja continuamente adiada.

Cada fator deve indicar sua fonte, data e nível de confiança. Dados ausentes devem ser tratados como **desconhecidos**, nunca convertidos silenciosamente em domínio médio ou dificuldade zero.

## 4. Perfis de objetivo: concurso e faculdade

O motor de priorização pode ser compartilhado, mas os critérios e pesos devem variar por tipo de objetivo.

### 4.1 Concurso

Entradas específicas:

- edital e versão vigente;
- cargo e disciplinas/tópicos;
- peso ou quantidade de questões, quando disponível;
- data da prova;
- questões vinculadas ao edital, banca e assunto;
- desempenho independente e revisões;
- materiais de estudo associados.

### 4.2 Faculdade

Entradas específicas:

- curso e disciplinas;
- ementa e tópicos;
- calendário de provas, trabalhos e entregas;
- peso das avaliações, se informado;
- dependências entre conceitos;
- materiais e aulas;
- dificuldade e progresso observados.

O sistema não deve presumir que toda disciplina da faculdade tem uma prova ou prazo cadastrado. Deve permitir compromissos recorrentes e avaliações pontuais, com origem e confirmação do usuário.

## 5. Comportamento esperado

Exemplo ilustrativo:

| Atividade | Contexto | Evidências | Efeito esperado |
|---|---|---|---|
| Cálculo I — limites | Faculdade | Dificuldade recorrente e pré-requisito frágil | Aumentar prioridade e recomendar reforço de base |
| Português — interpretação | Concurso | Bom desempenho recente, revisão próxima | Agendar revisão curta, sem monopolizar o ciclo |
| Direito Administrativo | Concurso | Baixo desempenho e alta relevância no edital | Aumentar prioridade, respeitando a data da prova |

O sistema deve responder:

- **O que estudar agora?**
- **Por que isso está acima das outras atividades?**
- **Qual tópico ou pré-requisito específico precisa de atenção?**
- **Quanto tempo foi reservado e por quê?**
- **O que fazer se o usuário não entender ou não conseguir concluir?**
- **Quando essa atividade será reconsiderada?**

Se o usuário não compreender um conteúdo, o ciclo não deve travar nem marcar o tópico como aprendido. Deve registrar a dificuldade, permitir seguir para outra atividade e programar uma retomada/reforço coerente.

## 6. Fluxo funcional pretendido

~~~text
Editais / provas / disciplinas / avaliações / materiais
                         |
                         v
          Professores + Knowledge Engine
                         |
                         v
       Evidências de estudo e desempenho
                         |
                         v
                Organizador Central
       (prioridade explicável + disponibilidade)
                         |
                         v
            Ciclo de estudos / calendário
                         |
                         v
             Execução pelo usuário
                         |
                         v
     Sessões + questões + revisões + dificuldades
                         |
                         +------> recalibração
~~~

O calendário deve ser uma visualização e uma restrição de disponibilidade, não substituir o ciclo contínuo por uma grade semanal rígida. O ciclo continua sendo a sequência de atividades; o calendário ajuda a encaixá-las nos horários disponíveis.

## 7. Interface desejada

A GUI deve esconder IDs técnicos e permitir:

- cadastrar um objetivo como **Concurso** ou **Faculdade**;
- associar edital, disciplina, professor, materiais, prova, avaliação ou prazo;
- informar disponibilidade e duração preferida dos blocos;
- visualizar a próxima atividade e o motivo da prioridade;
- visualizar prioridades por objetivo e disciplina;
- ajustar, adiar ou rejeitar uma recomendação;
- registrar dificuldade sem precisar navegar por IDs;
- visualizar histórico e evidências que fizeram a prioridade mudar.

Ações importantes devem ser possíveis pela GUI. CLI e banco continuam sendo interfaces técnicas, não exigências para o uso cotidiano.

## 8. Evolução em etapas

A implementação deve ser incremental e começar por auditoria do código existente.

### Etapa A — Auditoria e contrato de dados

- Auditar planejamento, ciclo, modelos de objetivos/disciplina/tópico, questões, revisões, disponibilidade, Professor e GUI.
- Identificar quais dados já existem e quais faltam.
- Definir contrato de prioridade, fontes, confiança e explicabilidade.
- Não criar tabelas ou módulos duplicados antes de demonstrar a necessidade.

### Etapa B — Priorização explicável para concursos

- Integrar dados reais de desempenho, peso do edital, urgência, revisões e dificuldade.
- Corrigir a semântica de ausência de dados: sem evidência não significa domínio de 50%.
- Mostrar fatores que aumentaram ou reduziram a prioridade.
- Validar com cenários pequenos e dados conhecidos antes de usar recomendações automaticamente.

### Etapa C — Objetivos acadêmicos e múltiplos calendários

- Representar disciplinas da faculdade, avaliações, trabalhos e prazos sem forçar o modelo de edital.
- Permitir múltiplos objetivos simultâneos (por exemplo, faculdade e concurso).
- Evitar conflito de horários e distribuir esforço segundo urgência, importância e dificuldade.
- Preservar ciclos e históricos independentes por objetivo, com visão consolidada.

### Etapa D — Integração pedagógica

- Receber do Professor dificuldades e pré-requisitos como evidências tipadas, distinguindo inferência de confirmação.
- Recomendar reforços e retomadas no ciclo.
- Usar flashcards e integrações externas somente quando aprovados em seus próprios escopos.
- Não implementar memória pedagógica redundante se os dados existentes forem suficientes.

## 9. Restrições e critérios de segurança

- Preservar a arquitetura **local-first**. Qualquer envio de conteúdo ou histórico a serviços externos deve ser opcional, explícito e documentado.
- Não exigir API, credencial, scraping ou serviço residente para o motor de prioridade.
- Não adicionar framework de agentes, microsserviços, filas ou banco separado para esta evolução.
- Não substituir o FTS5 nem reescrever o Knowledge Engine como parte desta iniciativa.
- Não usar pontuação opaca ou apresentar estimativas como fatos.
- Não marcar tópico como consolidado apenas porque uma sessão foi concluída.
- Não usar ausência de tentativas como prova de domínio ou de dificuldade.
- Preservar histórico quando o edital, a ementa ou o calendário forem atualizados.
- Recomendações devem ser explicáveis, ajustáveis e reversíveis pelo usuário.

## 10. Critérios de aceitação

A iniciativa só poderá ser considerada entregue quando:

1. O sistema priorizar atividades usando evidências rastreáveis e dados ausentes explicitamente identificados.
2. A mesma entrada produzir resultado determinístico e testável.
3. Cada recomendação explicar seus fatores, fontes e limitações.
4. O ciclo respeitar disponibilidade, urgência e múltiplos objetivos sem perder o histórico.
5. Dificuldade registrada resultar em reforço/retomada sem declarar aprendizagem automaticamente.
6. Concurso e faculdade usarem critérios próprios, sem distorcer um tipo de objetivo para caber no outro.
7. A GUI permitir operar o fluxo sem IDs técnicos.
8. Testes cobrirem amostras pequenas, dados ausentes, conflitos de prazo, mudanças de edital/calendário, interrupções e recalibração.
9. A suíte completa e os testes de migração passarem em bancos temporários.
10. Documentação e status distinguirem claramente o que foi implementado, testado e ainda é proposta.

## 11. Relação com o que já existe

Esta proposta **não declara** que o Organizador Central esteja implementado.

Ela deverá evoluir o planejamento reverso e o Ciclo de Estudos Adaptativo documentado no ADR-010, reaproveitando modelos, serviços e evidências existentes sempre que adequados. A prioridade por pontuação explicável prevista como etapa posterior do ADR-010 é uma dependência natural, mas não equivale, sozinha, ao organizador multiobjetivo descrito aqui.

Antes de iniciar qualquer etapa, verificar o estado real do Git, os documentos normativos e as funcionalidades presentes. Respeitar o congelamento de funcionalidades e obter aprovação explícita para mudanças de escopo.

## 12. Decisões ainda necessárias

- Como o usuário quer informar dificuldade: escala manual, inferência do Professor, ou ambas.
- Como ponderar urgência versus dificuldade quando há conflitos.
- Como representar períodos acadêmicos, disciplinas simultâneas e avaliações recorrentes.
- Como distribuir esforço entre objetivos concorrentes.
- Quais recomendações podem ser aplicadas automaticamente e quais exigem confirmação.

Essas decisões devem ser tomadas com exemplos reais e testes de aceitação, não por suposição do agente de desenvolvimento.
