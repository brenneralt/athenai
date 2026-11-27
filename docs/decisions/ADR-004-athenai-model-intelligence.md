# ADR-004: AthenAI Model Intelligence (AMI) — proposta de subsistema futuro

- **Data:** 26 de novembro de 2026
- **Status:** Proposto e aprovado para registro no backlog; implementação não autorizada nesta etapa.
- **Escopo:** evolução futura do Model Gateway existente, sem alterar a Fase 1.
- **Referência:** Especificação Mestra v4.0 (`GEMINI.md`), especialmente seções 3 (governança), 4 (princípios), 6 (arquitetura), 12 (segurança) e 14 (roadmap).

## 1. Contexto e problema

O AthenAI já possui um Model Gateway básico na Fase 1: seleção de provedor por tarefa, fallback, validação Pydantic, registro de uso e adaptador Gemini via REST. Esse gateway atende ao escopo atual, mas não oferece ainda um sistema completo de inteligência de modelos.

A proposta é evoluí-lo futuramente para o **AthenAI Model Intelligence (AMI)**: uma camada independente de provedores que classifica tarefas, aplica políticas, seleciona modelos compatíveis, registra justificativas, acompanha resultados e adapta rankings com base em evidências operacionais.

A funcionalidade é de horizonte futuro. Não deve interromper a Fase 1, alterar a ordem de entregas, criar módulos vazios ou consumir o tempo reservado aos estudos.

## 2. Decisões consolidadas

| Dimensão | Decisão |
|---|---|
| Autonomia | Adaptativa |
| Seleção | Automática entre modelos cadastrados, avaliados e autorizados |
| Explicabilidade | Sempre disponível |
| Custos | Free First |
| Dados pessoais | Local All |
| Experimentação deliberada | Exige aprovação |
| Provedores | Independentes |
| Gateway | Opcional e substituível |
| Aprendizado | Baseado em resultados observados |
| Alteração de políticas | Controlada pelo usuário |

### 2.1 Autonomia adaptativa

O AMI poderá selecionar modelos automaticamente, comparar capacidades, aplicar políticas, ajustar rankings com base em execuções normais, executar fallback compatível, monitorar resultados e recomendar alterações.

Não poderá ultrapassar limites financeiros, autorizar provedores novos, transmitir dados pessoais a serviços externos, executar experimentos não aprovados ou modificar políticas fundamentais sem autorização.

### 2.2 Política de custos — Free First

Priorizar modelos gratuitos aprovados e tecnicamente adequados. Modelos locais poderão ser priorizados quando forem adequados e vantajosos. Modelos pagos só poderão ser utilizados mediante justificativa e autorização explícita, respeitando limites financeiros configurados.

O sistema não deverá escolher um modelo gratuito incompatível apenas para evitar custos. Se nenhum modelo gratuito atender aos requisitos, deverá explicar a limitação e solicitar autorização para uma alternativa paga.

### 2.3 Privacidade — Local All

Todas as informações pessoais deverão permanecer no ambiente local, incluindo histórico, saúde e condicionamento físico, desenvolvimento pessoal, rotina, calendário, finanças, perfil e dados privados de estudos e projetos.

Requisitos obrigatórios:

1. Nenhum dado pessoal poderá ser enviado a provedores externos.
2. Informações sensíveis deverão ser processadas localmente.
3. Tarefas com contexto pessoal deverão usar modelos locais ou processamento local.
4. A separação de conteúdo pessoal e genérico poderá ser usada quando necessária.
5. Dados desidentificados só poderão sair do ambiente local se não houver possibilidade razoável de reidentificação; remover nomes, isoladamente, não basta.
6. O sistema deverá minimizar dados em prompts, logs e relatórios.
7. Na dúvida sobre a classificação, o conteúdo deverá ser tratado como pessoal.

A classificação de privacidade é uma restrição eliminatória e prevalece sobre qualidade, custo, latência e pontuação. O bloqueio deverá ocorrer antes do envio, na camada de aplicação, e não depender de instruções no prompt.

### 2.4 Experimentação — Approval Required

O acompanhamento passivo de execuções normais é permitido. Testes deliberados exigem aprovação prévia e escopo definido (modelos, finalidade, dados permitidos, limites e duração).

Exigem aprovação: novos provedores/modelos, benchmarks, testes A/B, comparações deliberadas, uso de tarefas reais em avaliações experimentais e mudanças em estratégias experimentais de roteamento.

Dados pessoais não poderão ser usados em experimentos externos. Aprendizado passivo não autoriza alterar políticas fundamentais nem executar testes deliberados.

## 3. Arquitetura proposta

O AMI será um módulo interno do monólito modular, sem microsserviços por padrão. Componentes:

### 3.1 Task Analyzer
Identifica tipo e complexidade da tarefa, capacidades necessárias, contexto, visão, chamadas de ferramentas, sensibilidade dos dados, prioridade de qualidade, custo e latência. Deve priorizar metadados do módulo solicitante; classificador baseado em IA é opcional para casos ambíguos.

### 3.2 Model Registry
Catálogo de provedores e modelos, com identificador e versão, capacidades declaradas e verificadas, contexto, modalidades, tool calling, disponibilidade, custo, termos, classificação de privacidade, data de verificação e estado de aprovação. Deve distinguir declarações do fabricante de resultados observados.

### 3.3 Capability Matcher
Compara requisitos e capacidades. Requisitos obrigatórios são filtros eliminatórios: pontuação alta não compensa ausência de uma capacidade necessária.

### 3.4 Policy Engine
Aplica regras nesta ordem:
1. Privacidade e segurança.
2. Permissões e autorizações.
3. Requisitos obrigatórios.
4. Limites financeiros.
5. Qualidade.
6. Velocidade e eficiência.

Nenhum componente de seleção pode contornar essas regras.

### 3.5 Routing Engine
Consulta o Registry, elimina incompatíveis, aplica políticas, compara candidatos, calcula pontuações específicas por tarefa, seleciona o modelo, registra justificativa e encaminha ao adaptador.

Uma pontuação inicial poderá ser uma soma ponderada de critérios. Pesos variam por tarefa. Pontuação não substitui requisitos obrigatórios nem representa probabilidade de sucesso. Incerteza e tamanho da amostra devem ser considerados.

### 3.6 Performance Tracker
Registra latência, tokens, custo estimado, disponibilidade, erros, falhas de ferramentas, consistência, avaliações de qualidade e necessidade de nova tentativa. Resultados devem ser segmentados por categoria e complexidade.

### 3.7 Decision Log
Mantém solicitação, perfil da tarefa, candidatos, exclusões e motivos, políticas aplicadas, modelo selecionado, pontuação, incertezas, dados disponíveis e versão da estratégia. A explicação deverá ser derivada desses registros, não inventada posteriormente.

### 3.8 Fallback Manager
Trata limites de requisição, indisponibilidade, timeout, autenticação, contexto excedido, respostas inválidas e falhas de ferramentas. Todo fallback deverá reavaliar compatibilidade. Operações com efeitos colaterais não podem ser repetidas sem idempotência.

### 3.9 Evaluation Engine
Combina métricas técnicas, validações determinísticas, avaliações humanas, testes aprovados e histórico por categoria. Não deve inferir qualidade apenas por extensão da resposta, confiança declarada ou avaliação subjetiva isolada.

## 4. Fluxo de execução proposto

1. Um módulo solicita uma capacidade ao AMI.
2. Task Analyzer identifica requisitos.
3. A camada de privacidade classifica e controla os dados.
4. Policy Engine aplica restrições.
5. Capability Matcher identifica modelos compatíveis.
6. Routing Engine seleciona o candidato.
7. Decision Log registra a decisão e sua justificativa.
8. Adaptador executa a solicitação.
9. Performance Tracker registra métricas.
10. Evaluation Engine avalia o resultado.
11. Dados operacionais elegíveis podem influenciar rankings futuros.

## 5. Adaptadores e provedores

A interface de provedores deverá ser padronizada e permitir adaptadores para:

- FreeLLMAPI (experimental, não obrigatório).
- APIs diretas.
- Ollama e outros runtimes locais.
- Outros gateways compatíveis.

O AthenAI deverá manter a possibilidade de comunicação direta com provedores, sem depender de um intermediário. A abstração poderá contemplar chat completions, streaming, tool calling, visão, embeddings, limites de contexto, metadados de uso e erros. Capacidades não suportadas deverão ser declaradas explicitamente.

## 6. Aprendizado adaptativo

Evolução em quatro estágios:

1. **Conhecimento técnico:** cadastro, documentação e capacidades verificadas por testes aprovados.
2. **Experiência operacional:** métricas das execuções normais.
3. **Adaptação:** rankings ajustados por desempenho em tarefas semelhantes.
4. **Otimização:** experimentação controlada, sempre mediante aprovação.

O AMI deverá reduzir vieses de seleção, segmentar resultados por tarefa e complexidade, registrar tamanho de amostra e permitir reversão. Rankings podem adaptar-se; políticas de privacidade, permissões e limites não.

## 7. Orquestração de múltiplos modelos

Futuramente, o AMI poderá coordenar modelos em etapas (por exemplo, elaboração, verificação e resolução de divergências), somente quando houver benefício demonstrável de qualidade, custo e latência. Não será padrão executar múltiplos modelos em todas as tarefas.

## 8. Modelo de dados proposto

Entidades candidatas:

- providers
- models
- model_capabilities
- model_benchmarks
- task_profiles
- routing_policies
- routing_decisions
- model_executions
- model_evaluations
- provider_health
- model_performance
- experiment_approvals

SQLite continua sendo o banco atual conforme ADR-002. Não adotar PostgreSQL/pgvector apenas por causa desta proposta. Avaliar migração somente pelos gatilhos já definidos no ADR-002. pgvector poderá ser considerado posteriormente, mas não é requisito para roteamento.

## 9. Integração com módulos

Módulos solicitam capacidades ao AMI; não selecionam diretamente provedores. Exemplos futuros: explicação e correção no Professor; análise documental no Knowledge Engine; interpretação de editais no Contest Intelligence; planejamento; análise local de registros pessoais; processamento local de dados de saúde e fitness.

O AMI fornecerá interface interna estável, identificador de decisão e metadados de execução. A lógica de domínio e as regras determinísticas permanecem nos módulos correspondentes.

## 10. Segurança e governança

- Credenciais fora do código-fonte e protegidas localmente.
- Permissões mínimas e controle de acesso.
- Classificação de dados antes do roteamento.
- Bloqueio técnico de transmissão de dados pessoais.
- Controle de gastos e autorização para modelos pagos.
- Aprovação e escopo para experimentos.
- Auditoria das decisões e alterações de política.
- Retenção e minimização de logs.
- Proteção contra repetição de operações com efeitos colaterais.

## 11. Tecnologias candidatas

- Python e interfaces tipadas.
- Integração com o Model Gateway existente.
- SQLAlchemy e Alembic.
- SQLite inicialmente, respeitando ADR-002.
- Adaptadores próprios para provedores.
- Ollama para execução local, se o hardware e a tarefa permitirem.
- FreeLLMAPI como gateway experimental opcional.

FastAPI, Redis, Kafka, microsserviços ou frameworks agênticos não são requisitos desta proposta. Não adicionar infraestrutura sem necessidade medida.

## 12. Roadmap futuro (não autorizado para execução agora)

1. **Fundação:** Registry, adaptadores, perfis de tarefa, classificação de privacidade, Policy Engine e seleção baseada em regras.
2. **Roteamento:** Matcher, Routing Engine, pontuação, fallback, Decision Log e explicabilidade.
3. **Observabilidade:** Performance Tracker, Evaluation Engine, métricas e consulta histórica.
4. **Aprendizado:** rankings adaptativos, detecção de degradação e reversibilidade.
5. **Orquestração:** múltiplos modelos, revisão cruzada e experimentação aprovada.

A ordem e o momento de entrada no roadmap ativo dependem de revisão de escopo e autorização do usuário. Até lá, o AMI permanece no backlog futuro. Não criar diretórios, módulos vazios, stubs ou infraestrutura "para o futuro".

## 13. Critérios de aceitação futuros

O AMI só será considerado validado quando demonstrar:

1. Seleção adequada para tarefas distintas.
2. Bloqueio de modelos incompatíveis.
3. Prioridade real a modelos gratuitos adequados.
4. Bloqueio de uso pago sem autorização.
5. Bloqueio de envio de dados pessoais a provedores externos, inclusive em fallback.
6. Fallback apenas para alternativas compatíveis.
7. Registro e explicação reproduzível das decisões.
8. Histórico de desempenho segmentado.
9. Experimentos condicionados à aprovação.
10. Independência de gateway específico.
11. Integração funcional com pelo menos dois módulos.
12. Estabilidade dentro das limitações medidas do hardware.

## 14. Consequências e relação com decisões existentes

- O Model Gateway já implementado permanece válido como base; AMI é evolução futura, não substituição imediata.
- O AMI não altera o escopo nem a ordem da Fase 1.
- A política Local All é mais restritiva que o comportamento permissivo de APIs externas descrito genericamente na especificação atual. Ao implementar o AMI, essa política deverá ser aplicada como regra específica e prevalente para o subsistema; qualquer ampliação do fluxo de dados exige nova aprovação explícita.
- Free First não significa usar modelos gratuitos incompatíveis.
- O hardware atual (i5-1235U, 8 GB RAM) exige medição antes de assumir que modelos locais serão viáveis.
- O custo imediato é apenas documentação e manutenção da proposta; custo de implementação ainda não estimado.

## 15. Princípio arquitetural

Os módulos definem o que precisam realizar. O AMI determina como utilizar os recursos de IA disponíveis, respeitando capacidades, privacidade, autorização, custo e qualidade.

A autonomia cresce conforme a confiabilidade demonstrada, sem remover explicabilidade, controle do usuário ou soberania dos dados.
