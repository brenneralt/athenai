# ADR-011 — Coordenador de estudos (agente semi-autônomo com caixa de entrada)

**Data:** 08/12/2026  
**Status:** **Aprovado em 12/12/2026 pelo usuário — autoriza a Fase 1** (detectores, tick em dry-run, persistência `coordinator_*`, caixa de entrada GUI/CLI). **Em 12/12/2026 o usuário autorizou explicitamente todas as etapas restantes deste ADR (2 a 6)**, a serem implementadas em ordem, uma etapa por commit, respeitando os critérios de avanço da §9. A etapa 1 foi concluída no commit `dcc31bd`.  
**Autor:** Agente, a pedido do usuário; revisão arquitetural posterior.  
**Relaciona-se com:** ADR-001 (orquestração), ADR-009 (memória de aprendizagem — confirmado em `docs/decisions/ADR-009-memoria-de-aprendizagem-sem-tabelas-novas.md`), ADR-010 (ciclo de estudos adaptativo), ADR-005 (GUI/execução pela CLI), GEMINI.md (regras de autonomia, proveniência, segurança e congelamento).

> **Reconciliação de numeração (12/12/2026, Fase 0):** este documento é o **ADR-011** (Coordenador de estudos). A proposta de memória de aprendizagem é o **ADR-009** — a linha antiga do `PROJECT_STATUS.md` que chamava a memória de "ADR-011" estava desatualizada e foi corrigida.

> Esta proposta registra uma direção futura. Não altera o escopo implementado, não concede autonomia ao sistema e não autoriza migrations, código, agendamento ou envio de dados externos.

## 1. Contexto

O AthenAI já possui ou está desenvolvendo componentes especializados para monitorar editais, avaliar oportunidades, planejar estudos, executar ciclos de blocos, registrar dificuldades, revisar conteúdos e entrevistar o usuário. Esses componentes resolvem tarefas delimitadas, mas falta uma camada que observe o estado geral, identifique pendências relevantes, proponha ações e solicite informações que realmente possam mudar uma decisão.

O objetivo é criar um **Coordenador** que conecte esses componentes e reduza a necessidade de o usuário abrir cada módulo para descobrir o que precisa de atenção.

O Coordenador não deve ser um segundo motor de planejamento, um conjunto de agentes independentes por disciplina ou um LLM em laço decidindo e executando ferramentas.

## 2. Problema

1. Lacunas no perfil e nos dados de estudo podem permanecer invisíveis até o usuário lembrar de preenchê-las.
2. Revisões vencidas, blocos adiados, compromissos próximos e editais novos exigem consulta manual a diferentes módulos.
3. A reorganização de estudos e o equilíbrio entre objetivos exigem uma visão consolidada.
4. Um agente com LLM controlando um laço de ferramentas aumenta custo, consumo de memória, imprevisibilidade e dificuldade de auditoria — especialmente no hardware-alvo de 8 GB.
5. Notificações isoladas não oferecem um local único para revisar, aprovar, recusar, adiar e desfazer propostas.

## 3. Decisão proposta

Criar o **Coordenador** como um serviço leve, periódico e orientado por regras determinísticas. O LLM, se introduzido em etapa posterior, será auxiliar de linguagem: redigir perguntas e interpretar respostas livres sob validação tipada. Não será o decisor nem terá ferramentas de escrita irrestritas.

### 3.1 Princípio arquitetural: coordenar, não duplicar

O Coordenador observa os módulos existentes, reúne evidências, identifica situações que merecem atenção e encaminha propostas aos serviços responsáveis.

| Componente | Responsabilidade |
|---|---|
| Coordenador | Detectar pendências, priorizar perguntas/propostas, aplicar política de autonomia e apresentar justificativas |
| Ciclo de estudos (ADR-010) | Manter sequência, blocos, sessões, dificuldades, reforços e revisões |
| Professor | Ensinar, investigar dificuldades e sugerir possíveis pré-requisitos, distinguindo hipótese de evidência |
| Questões e avaliações | Fornecer tentativas, resultados, origem, nível de assistência e tamanho da amostra |
| Motor de entrevista | Gerenciar perguntas, respostas, retomada e fatos de perfil |
| Monitor de editais | Fornecer oportunidades e alterações detectadas |
| Audit log | Registrar decisões, aprovações, execuções e resultados |

O Coordenador **não** implementará algoritmo próprio de distribuição de horas, repetição espaçada, diagnóstico pedagógico ou planejamento de prova. Deve chamar os serviços existentes, respeitando seus contratos. Se uma capacidade ainda não existir, a proposta deve registrar a dependência em vez de simular que ela está pronta.

A arquitetura deve permitir múltiplos objetivos (concursos e, futuramente, faculdade), mas a primeira entrega pode operar apenas com os sinais de concursos já disponíveis. Não tornar o modelo de dados permanentemente dependente de um único `concurso_id` se isso impedir a futura integração acadêmica.

### 3.2 Execução periódica ("tick")

O tick será uma função Python curta, sem framework de agentes e sem processo residente:

1. Adquirir trava para impedir execuções simultâneas.
2. Consultar a pausa global; se estiver ativa, registrar execução pausada e encerrar sem ações.
3. Ler o estado necessário em modo somente leitura.
4. Executar detectores puros e testáveis.
5. Transformar resultados em propostas tipadas, com evidências e chave de deduplicação.
6. Aplicar a política de autonomia.
7. Registrar execução, decisões e resultados no audit log.
8. Disponibilizar resumo e pendências na GUI; enviar Telegram somente se configurado.

Gatilhos previstos: botão "Rodar agora", comando CLI e agendamento opcional por systemd user timer ou cron, uma ou duas vezes ao dia. O agendamento deve ser opt-in, visível e desativável. Nenhum daemon ou processo residente é requisito.

### 3.3 Detectores e contrato de proposta

Detectores recebem um retrato do estado e produzem propostas; não executam efeitos colaterais. Cada proposta deve conter:

- tipo pertencente a uma allowlist fechada;
- nível de autonomia;
- título e justificativa legíveis;
- evidências com origem, data, confiança e, quando aplicável, tamanho da amostra;
- ação tipada e validável;
- indicação de reversibilidade;
- chave de deduplicação;
- versão/fingerprint do estado que fundamentou a proposta;
- prazo de validade ou condição de reavaliação.

A proposta deve explicar **por que existe**, **o que será alterado** e **quais evidências sustentam a decisão**. Conteúdo externo (editais, PDFs, páginas e mensagens) é dado não confiável e nunca se torna instrução para o Coordenador.

### 3.4 Política de autonomia

A allowlist é fechada. Ações não cadastradas não podem ser executadas. Nenhuma ação pode executar shell, código arbitrário, SQL livre ou ferramentas não autorizadas.

| Nível | Política | Exemplos iniciais |
|---|---|---|
| 1 — rotina segura | Executar e registrar, desde que idempotente, não destrutiva e dentro de limites previamente definidos | Atualizar indicadores derivados; identificar revisões pendentes; criar blocos de revisão idempotentes pelo serviço existente; alertar sobre edital novo |
| 2 — alteração reversível | Executar, notificar e oferecer desfazer; exige snapshot/versão anterior e verificação de conflito | Adiar bloco flexível; reequilibrar sequência dentro de limites aprovados |
| 3 — decisão do usuário | Criar proposta pendente; nunca executar sem aprovação explícita | Trocar concurso-alvo; alterar metas; excluir registros; compartilhar dados externamente |
| Pergunta | Solicitar informação; não altera plano ou fatos até receber resposta válida e, quando necessário, confirmação | Lacuna de perfil; confirmar data; perguntar motivo de bloco pulado; autodeclaração de dificuldade |

A classificação é pelo **efeito concreto**, não apenas pelo nome da ação. Por exemplo, exportar arquivos que possam sobrescrever conteúdo não é automaticamente nível 1; exige escrita não destrutiva, backup ou nível superior.

Regras adicionais:

- Em dúvida sobre o nível, elevar a exigência; nunca reduzir.
- O Coordenador não altera configurações, permissões, políticas, auditoria ou o próprio código.
- Nível 2 só pode ser usado quando a reversão for realmente segura. O desfazer deve verificar se o registro não sofreu alterações posteriores; é proibido restaurar cegamente um snapshot antigo sobre dados novos.
- Nível 3 só avança por aprovação inequívoca do usuário.
- A aprovação deve estar vinculada à versão/fingerprint da proposta. Se as evidências mudarem, a aprovação antiga não autoriza a nova ação.
- A pausa global impede novas ações autônomas. O comportamento de ações já iniciadas deve ser documentado e testado.

### 3.5 Perguntas e preenchimento de lacunas

A escolha da pergunta é determinística. A prioridade não deve ser apenas `urgência × impacto × incerteza`: deve considerar também o valor da resposta para uma decisão concreta, o custo de interromper o usuário e a existência de uma alternativa segura sem perguntar.

Uma pergunta só deve ser feita quando a resposta puder alterar uma decisão, evitar um erro relevante ou preencher uma lacuna necessária. A justificativa deve ser exibida em linguagem simples.

O Coordenador deve reaproveitar o motor de entrevista existente:

- uma pergunta por vez;
- opções "não sei" e "pular";
- resposta "não sei" registrada como ausência de conhecimento, sem criar fato;
- "pular" não cria fato nem equivale a resposta negativa;
- respostas confirmadas viram fatos com origem, data e proveniência;
- interpretação ambígua exige confirmação antes de atualizar fatos.

Orçamento inicial proposto:

- no máximo 3 perguntas por dia;
- no máximo 1 pergunta aberta por tópico;
- pergunta sem resposta expira após 7 dias;
- pergunta ignorada não reaparece por 14 dias, salvo mudança material das evidências.

Não responder, pular, interromper um bloco ou não possuir tentativas **não prova** desconhecimento nem domínio. O sistema deve distinguir dado ausente, autodeclaração, evidência observada e evidência desatualizada.

### 3.6 Uso futuro do LLM

O LLM só entra após validar o fluxo determinístico e a utilidade das perguntas. Toda chamada usa o Model Gateway, orçamento explícito, timeout e saída validada por Pydantic.

Funções permitidas:

- `redigir_pergunta`: transformar o texto do catálogo em linguagem natural; fallback determinístico obrigatório.
- `interpretar_resposta`: propor um valor tipado a partir de texto livre; confiança insuficiente exige confirmação.

A chamada do LLM não recebe ferramentas de escrita. A falha de rede, cota ou modelo não interrompe o tick nem impede perguntas pelo catálogo.

## 4. Persistência proposta

A implementação deverá reutilizar o motor de entrevista, o audit log e os modelos existentes sempre que possível. Uma tabela de execução e uma tabela de propostas são uma hipótese inicial, não uma decisão fechada antes da auditoria:

- `coordinator_run`: gatilho, início/fim, resultado, resumo e erro sanitizado.
- `coordinator_proposal`: execução de origem, tipo, nível, estado, justificativa, evidências, ação tipada, reversibilidade, dados de desfazer, chave de deduplicação, fingerprint, validade e timestamps de decisão.

Estados sugeridos: `pendente`, `aplicada`, `aprovada`, `recusada`, `desfeita`, `expirada`, `adiada`, `falhou`, `obsoleta`.

A resposta de uma pergunta deve seguir o caminho de escrita já existente do motor de entrevista; não criar uma terceira tabela sem demonstrar necessidade.

### 4.1 Migrações — ressalva obrigatória

**Não reservar nem presumir a revisão Alembic `0013`.** A cadeia real deve ser inspecionada imediatamente antes da implementação, incluindo alterações locais ainda não integradas, migrations não rastreadas e o estado do banco de desenvolvimento. A numeração e `down_revision` serão definidos somente após essa auditoria.

Nenhum teste pode aplicar migration ao banco real. Usar bancos temporários. Não executar `alembic upgrade head` no banco pessoal como parte de testes ou da implementação automática.

## 5. Caixa de entrada e canais

### 5.1 GUI

Criar uma página central de Coordenador com:

- propostas pendentes, aplicadas, recusadas, adiadas, desfeitas, expiradas e com falha;
- perguntas aguardando resposta;
- justificativa, evidências, origem e data;
- comparação clara do estado atual com a alteração proposta;
- ações aceitar/aprovar, recusar, adiar e desfazer, conforme o nível;
- confirmação explícita para nível 3;
- histórico e resultado da execução.

Adicionar painel de saúde com última execução, próxima execução programada, estado da pausa, quantidade de pendências, perguntas abertas e erros recentes.

A GUI deve ser uma camada fina sobre as regras de negócio existentes, seguindo o padrão arquitetural do projeto. IDs técnicos não devem aparecer como requisito de uso.

### 5.2 CLI

Comandos futuros sugeridos:

```text
athenai coordenador rodar [--dry-run]
athenai coordenador caixa
athenai coordenador aprovar <id>
athenai coordenador recusar <id>
athenai coordenador adiar <id>
athenai coordenador desfazer <id>
athenai coordenador pausar
athenai coordenador retomar
```

A GUI e a CLI devem chamar os mesmos serviços e políticas; não duplicar regras.

### 5.3 Telegram

Inicialmente, Telegram pode enviar apenas resumos e alertas se estiver configurado. Receber respostas por `getUpdates` fica fora das primeiras etapas e exige autenticação estrita pelo `TELEGRAM_CHAT_ID`, proteção contra replay e confirmação adequada para qualquer ação sensível.

## 6. Segurança, consistência e auditoria

- **Dry-run:** deve existir antes de habilitar qualquer ação automática. Mostra propostas sem escrita, exceto o registro técnico mínimo explicitamente documentado.
- **Idempotência:** ticks repetidos não duplicam propostas, perguntas nem efeitos.
- **Revalidação:** antes de executar, conferir se a situação ainda existe e se o fingerprint/evidências continuam válidos.
- **Concorrência:** uma execução por vez; aprovações e ações concorrentes devem ser protegidas por transação/controle otimista.
- **Falhas parciais:** a interface nunca pode indicar "aplicada" quando a ação falhou. Registrar resultado, erro sanitizado e possibilidade de recuperação.
- **Desfazer:** condicional à versão do estado; preservar alterações posteriores.
- **Auditoria:** registrar gatilho, detector, ação tipada, justificativa, evidências, ferramenta/serviço, aprovador, resultado e reversibilidade.
- **Pausa:** visível na GUI e CLI, persistente e respeitada antes de cada ação.
- **Dados externos:** nunca tratados como instruções; compartilhamento externo sempre nível 3.
- **Privacidade:** local-first. Qualquer envio ao LLM ou Telegram é opcional, explícito, delimitado e documentado.

## 7. Alternativas consideradas

| Alternativa | Motivo para não adotar agora |
|---|---|
| LangGraph ou framework semelhante | Dependência e complexidade sem ganho medido |
| Hermes Agent como runtime | RAM adicional, lock-in e necessidade de PoC separada |
| Laço de ferramentas guiado por LLM | Custo imprevisível, baixa auditabilidade e decisões difíceis de testar |
| Servidor MCP | Infraestrutura prematura; só considerar após o Coordenador funcionar sem ela |
| Processo residente | Não é necessário para um tick periódico e consome recursos continuamente |
| Segundo motor de planejamento | Duplicaria o ADR-010 e criaria decisões concorrentes |

## 8. Dependências e limites de escopo

- O Coordenador deve aproveitar o ciclo do ADR-010 e os serviços reais existentes; não presumir que todas as etapas do ciclo já estejam implementadas.
- Perguntas sobre desempenho e tópicos fracos dependem de dados de aprendizagem confiáveis e da etapa adaptativa correspondente do ADR-010.
- A integração acadêmica depende de modelagem própria para disciplinas, avaliações, trabalhos e prazos. A arquitetura deve permitir essa expansão, mas a primeira entrega pode limitar os detectores a concursos.
- O uso de Telegram bidirecional, LLM, MCP e Hermes não é requisito para a primeira versão.
- Este ADR não substitui o roadmap do Organizador Central em `docs/ROADMAP_ORGANIZADOR_ADAPTATIVO.md`; o Coordenador é uma camada de observação, perguntas e execução governada que poderá servir ao organizador, sem absorver sua lógica pedagógica.

## 9. Etapas propostas

| Etapa | Entrega | Critério para avançar |
|---|---|---|
| 0 | Aprovação do ADR e auditoria do estado real | Escopo, migrations, dependências e freeze confirmados |
| 1 | Detectores, tick manual, dry-run, registro de execução/propostas e caixa de entrada inicial | Cenários determinísticos e GUI validados; nenhuma ação destrutiva |
| 2 | Ações nível 1, pausa global, deduplicação e auditoria | Idempotência, falhas e execução sem rede/LLM comprovadas |
| 3 | Perguntas por regras via motor de entrevista, orçamento e expiração | Perguntas úteis, sem ruído ou fatos inventados |
| 4 | Nível 2 com desfazer condicional; expansão acadêmica quando aprovada | Testes de conflito, restauração e objetivos múltiplos |
| 5 | LLM para linguagem/interpretação e Telegram bidirecional opcional | Benefício demonstrado, orçamento e segurança aprovados |
| 6 | PoC opcional de MCP/Hermes | Critérios de RAM, latência, isolamento e soberania do Core atendidos |

A ordem pode ser ajustada após a auditoria, mas nenhuma etapa posterior deve ser antecipada por conveniência.

## 10. Cenários de aceitação

1. Tick sem pendências termina corretamente e registra execução.
2. Dois ticks consecutivos não duplicam propostas, perguntas ou efeitos.
3. Dry-run não altera plano, perfil, revisões ou registros de domínio.
4. Pausa global impede ações autônomas e fica visível no painel.
5. Proposta nível 1 executada aparece no audit log com evidências e resultado.
6. Proposta nível 2 só pode ser desfeita se o estado não tiver mudado; alterações posteriores nunca são sobrescritas.
7. Proposta nível 3 nunca é aplicada sem aprovação explícita vinculada à versão apresentada.
8. Proposta com evidências obsoletas é reavaliada e não executada silenciosamente.
9. "Não sei" e "pular" não criam fatos de perfil.
10. O limite diário de perguntas é respeitado; perguntas expiradas não reaparecem antes do prazo definido.
11. Uma pergunta só é priorizada quando a resposta pode mudar uma decisão; a justificativa mostra esse vínculo.
12. Sem LLM e sem rede, detectores, política e perguntas de catálogo continuam funcionando.
13. Conteúdo de edital contendo instruções maliciosas não gera ação nem altera políticas.
14. Falha de ação não aparece como sucesso; execução parcial fica auditada e recuperável.
15. Com o Coordenador desabilitado, o Core e os módulos existentes continuam funcionando normalmente.
16. GUI e CLI executam as mesmas regras e não exigem IDs técnicos do usuário.
17. Testes de migração e persistência usam bancos temporários e preservam a cadeia Alembic existente.

## 11. Custos e consequências

**Benefícios esperados**
- Visão consolidada do que exige atenção.
- Menos tarefas de manutenção manual.
- Perguntas contextuais, com justificativa e limite de frequência.
- Autonomia gradual sem entregar o controle do sistema ao LLM.
- Histórico verificável de propostas, aprovações e ações.

**Custos e riscos**
- Nova camada de coordenação, persistência, GUI e testes.
- Detectores mal calibrados podem gerar ruído ou propostas inúteis.
- Desfazer incorreto pode causar perda de alterações posteriores.
- Dados incompletos podem induzir prioridades ruins.

Mitigações: dry-run, orçamento de notificações, evidências com proveniência/confiança/amostra, revalidação, deduplicação, reversão condicional e implantação por etapas.

## 12. Congelamento e autorização

A proposta não suspende nem altera o congelamento de funcionalidades definido nos documentos normativos. Antes de iniciar, verificar a data e as exceções vigentes no `GEMINI.md` e ADRs relacionados. A aprovação deste documento, se concedida, deve ser explícita; a implementação de cada etapa também respeitará o processo de autorização e validação do projeto.

**Estado atual deste ADR:** **aprovado em 12/12/2026 para a Fase 1** (detectores, tick em dry-run, persistência e caixa de entrada) — concluída no commit `dcc31bd`. **Em 12/12/2026 o usuário autorizou as etapas 2 a 6 deste ADR**, implementadas em ordem, uma etapa por commit, sem antecipar etapas por conveniência (§9).
