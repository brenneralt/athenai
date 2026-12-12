# Roadmap futuro — AthenAI

> **Status:** propostas registradas em 10 e 12/12/2026. Não implementadas e fora do escopo de desenvolvimento atual. A execução depende de priorização e autorização explícita do usuário.
>
> Este arquivo registra funcionalidades futuras sem antecipar código, tabelas, migrações ou dependências. A Especificação Mestra (GEMINI.md) continua sendo a referência normativa; qualquer mudança de escopo exige revisão formal.
>
> **Backlog de aprendizagem:** as propostas de motor adaptativo, próxima melhor atividade, sessões integradas, simulados, Professor fundamentado, versionamento de editais, aferição do material, estratégias pedagógicas e FSRS/Anki estão detalhadas em [docs/PROPOSTAS_FUTURAS_APRENDIZAGEM.md](docs/PROPOSTAS_FUTURAS_APRENDIZAGEM.md). Esse documento também define a sequência sugerida, dependências, critérios e limites de reutilização das referências externas.

## Chefinho — coordenador pessoal integrado ao AthenAI

### Visão e experiência desejada

Criar no próprio AthenAI um assistente conversacional permanente chamado **Chefinho**, acessível por um ícone flutuante, animado e discreto na interface web. Ao abrir o ícone, o usuário conversa com o Chefinho sem sair do AthenAI.

O objetivo não é adicionar somente mais um chatbot. O Chefinho deve atuar como **interlocutor crítico e coordenador pessoal**: compreender objetivos e contexto, consultar os módulos do AthenAI, questionar premissas frágeis, identificar contradições, comparar alternativas e, quando autorizado, encaminhar ações aos agentes ou serviços adequados.

**Decisão de produto registrada:** a experiência-alvo é integrada (AthenAI + Chefinho na mesma interface). O OpenBot não será uma segunda aplicação obrigatória nem uma dependência de runtime. Seu repositório será referência técnica para estudar mecanismos de agentes, filas, delegação, sessões, memória e permissões.

### Papéis internos — funções, não personagens obrigatoriamente separados

Os papéis abaixo são responsabilidades de raciocínio. Não exigem quatro processos ou quatro chamadas de modelo em toda conversa.

| Papel | Responsabilidade |
|---|---|
| **Analista** | Entender a solicitação, recuperar o contexto relevante, separar fatos, preferências, objetivos e hipóteses e formular uma análise inicial. |
| **Contraponto** | Procurar a melhor objeção, premissas frágeis, custos ocultos, contradições e alternativas ignoradas. Deve discordar somente quando houver razões; não deve fabricar oposição. |
| **Planejador** | Comparar caminhos, dependências, riscos, esforço e impacto nos objetivos, propondo prioridades justificadas. |
| **Executor** | Acionar ferramentas e serviços autorizados, acompanhar tarefas, apresentar resultados e solicitar aprovação antes de operações que alterem dados ou estado. |

O Chefinho permanece como a identidade principal e responsável pela síntese. Os papéis internos não precisam aparecer como vários avatares ou interlocutores concorrentes.

### Contrato de comportamento crítico

O Chefinho não deve otimizar para agradar, elogiar ou concordar automaticamente. Também não deve assumir uma postura contrária por princípio.

1. **Concordância fundamentada:** quando a proposta do usuário fizer sentido, concordar e explicar as razões relevantes, sem inventar ressalvas.
2. **Discordância fundamentada:** quando houver erro factual, contradição, risco material ou alternativa claramente melhor, apontar o problema de modo direto e respeitoso.
3. **Contraponto proporcional:** questionar o que pode mudar a decisão; não transformar toda conversa simples em debate ou interrogatório.
4. **Alternativas:** apresentar opções viáveis, custos e consequências, além de uma recomendação quando houver dados suficientes.
5. **Incerteza explícita:** distinguir fatos consultados, dados registrados, inferências e hipóteses; dizer o que não sabe e o que poderia mudar sua conclusão.
6. **Revisabilidade:** explicar quais evidências ou condições fariam o Chefinho rever a recomendação.
7. **Memória responsável:** diferenciar preferências declaradas, objetivos, fatos, hipóteses e observações temporárias; guardar proveniência e data; permitir correção pelo usuário. Não transformar inferências psicológicas em fatos.
8. **Autonomia humana:** aconselhar e preparar ações; não executar mudanças relevantes sem as permissões e aprovações definidas pelo AthenAI.

### Arquitetura futura pretendida

- **Interface:** widget flutuante integrado à GUI atual, com estados visuais (ocioso, pensando, respondendo, aguardando aprovação e erro), acessibilidade e respeito a prefers-reduced-motion.
- **Coordenador:** serviço Python no monólito modular do AthenAI, responsável por interpretar a solicitação, escolher os papéis necessários, distribuir tarefas, sintetizar resultados e registrar decisões.
- **Runtime multiagente:** implementar/adaptar somente os mecanismos necessários ao produto — perfis de agente, mensagens, fila persistente, estados de execução, cancelamento, retomada e entrega de resultados. Preferir contratos tipados e serviços existentes; não introduzir outro aplicativo completo.
- **Modelos:** usar exclusivamente a abstração do Model Gateway, aproveitando provedores e métricas já configurados. Papéis não devem acoplar regras de negócio a um fornecedor.
- **Integração com o Core:** oferecer ferramentas de domínio estreitas e tipadas para consultar estudos, questões, desempenho, ciclo, planejamento, Knowledge Engine e Obsidian. Não conceder acesso direto irrestrito ao banco, shell ou sistema de arquivos.
- **Persistência:** aproveitar SQLite e os modelos existentes quando adequados. Persistir conversas, tarefas, eventos e memórias com origem, estado e histórico; evitar um segundo banco de verdade.
- **Limites iniciais:** no máximo dois subagentes simultâneos no runtime do Chefinho; filas e tentativas limitadas; sem loops autônomos ilimitados ou daemon permanente. O limite deve ser reavaliado somente com medições no hardware-alvo (8 GB de RAM).
- **Auditoria:** registrar agente/papel, tarefa, ferramentas chamadas, resultado, aprovação e efeitos produzidos, sem registrar segredos ou dados desnecessários.

### Estratégia para evitar concordância automática

Não executar um debate multiagente completo em toda mensagem. O fluxo deve ser proporcional:

- Conversa cotidiana ou tarefa simples: Chefinho responde diretamente, usando contexto relevante.
- Decisão com impacto, conflito de objetivos ou incerteza: Analista formula a leitura inicial; Contraponto procura a melhor crítica independente; Chefinho sintetiza.
- Tarefa operacional: Planejador decompõe quando necessário; Executor só atua com ferramentas permitidas e aprovações exigidas.

A qualidade deve ser verificada por um conjunto fixo de cenários que inclua tanto casos em que o usuário está correto (e o sistema deve concordar) quanto casos em que há erro, premissa fraca, risco ou alternativa melhor. Avaliar fundamentação, calibração, utilidade, clareza, taxa de falsas objeções e custo/latência — não contar quantas vezes o sistema discordou.

### Fases futuras sugeridas

1. **Especificação e avaliação:** formalizar contratos, permissões, memória, limites e conjunto de testes comportamentais; realizar análise de arquitetura e de licença.
2. **Chat integrado:** implementar o widget flutuante, histórico persistente e acesso read-only a contexto autorizado do AthenAI.
3. **Contraponto calibrado:** introduzir as funções Analista e Contraponto com síntese do Chefinho, sem exigir múltiplas chamadas em conversas simples.
4. **Orquestração:** adicionar perfis, fila persistente, delegação, estados, cancelamento, retomada e limite de concorrência.
5. **Ações controladas:** conectar Planejador e Executor às ferramentas do Core, inicialmente com confirmação explícita em toda operação de escrita.
6. **Coordenação proativa (posterior):** somente depois de demonstrada confiabilidade, avaliar detecção de conflitos, lembretes e propostas de ação, com limites claros e controle do usuário.

Cada fase deve ter critérios de aceite e testes próprios. Não começar as fases seguintes enquanto a anterior não estiver validada.

### OpenBot como referência técnica e condição de licença

Repositório de referência: [nightly-labs/openbot](https://github.com/nightly-labs/openbot).

A arquitetura e os fluxos do OpenBot podem ser estudados para orientar filas, mensagens entre agentes, sessões, memória, delegação, cancelamento e aprovação. Não assumir que o projeto deve ser copiado integralmente: seu runtime e sua interface usam tecnologias diferentes da stack atual do AthenAI.

O repositório consultado declara **PolyForm Noncommercial 1.0.0** em sua versão atual. Antes de reutilizar ou distribuir qualquer trecho de código, verificar a versão exata do arquivo e da licença, preservar avisos e obrigações de atribuição/distribuição e confirmar que o uso pretendido é permitido. Uso comercial não deve ser presumido como permitido; a licença indica contato com o titular para licença comercial. Preferir adaptar conceitos e reimplementar em Python quando isso reduzir acoplamento e risco.

Referências:
- [Licença do OpenBot](https://github.com/nightly-labs/openbot/blob/main/LICENSE)
- [README e provedores suportados](https://github.com/nightly-labs/openbot)
- [Arquitetura do OpenBot](https://github.com/nightly-labs/openbot/blob/main/docs/ARCHITECTURE.md)
- [Arquitetura de agentes](https://github.com/nightly-labs/openbot/blob/main/docs/architecture/agents.md)

### Fora do escopo desta proposta

- Instalar ou exigir o aplicativo OpenBot como segunda interface.
- Copiar o OpenBot inteiro ou introduzir Electron, Bun e SolidJS sem justificativa.
- Criar agentes-personagens que discordem por obrigação.
- Executar todos os papéis em todas as mensagens.
- Dar acesso geral a terminal, arquivos ou banco.
- Autonomia irrestrita, ações destrutivas automáticas ou execução contínua em segundo plano.
- Substituir o Professor, o Model Gateway ou os serviços de domínio do AthenAI.
- Confundir os subagentes usados no desenvolvimento via OpenCode (Build, Explore, QA e Documentos) com os agentes de runtime do Chefinho.

### Dependências e decisões pendentes

- Não atribuir número de ADR nesta etapa: o status e a numeração do ADR-011 precisam ser reconciliados com a proposta de memória de aprendizagem registrada no PROJECT_STATUS.md.
- Compatibilizar a proposta com o ADR-001 (orquestração simples primeiro; frameworks/runtimes adicionais somente após PoC com ganho mensurável).
- Definir retenção, edição e exclusão das memórias e conversas.
- Definir contratos das ferramentas do Core e níveis de confirmação.
- Medir memória, latência, tokens/custo e estabilidade em carga real.
- A implementação depende de autorização explícita e não deve antecipar o backlog congelado do projeto.
