# ADR-005: Diretrizes de experiência e linguagem visual

- **Data:** 26 de novembro de 2026 (diretrizes) — **30 de novembro de 2026** (autorização e implementação)
- **Status:** **Diretrizes autorizadas e implementadas** em 30/11/2026 (GUI FastAPI + HTMX entregue; ver seção 11).
- **Escopo:** diretrizes de experiência e linguagem visual do AthenAI, agora materializadas na GUI local.
- **Referências:** `GEMINI.md` (especialmente seções 3, 3.5, 3.6, 5, 6 e 14), `docs/ARCHITECTURE.md` e ADR-004 (AMI).

## 1. Contexto

O AthenAI deverá evoluir de uma CLI de estudos para uma experiência integrada, mantendo a missão inicial de mentor para concursos e a visão de longo prazo de Personal AI Operating System.

A especificação mestra permite CLI/TUI na Fase 1 e condiciona qualquer frontend a telas que justifiquem o custo. Este ADR registrou os princípios antes da implementação; a GUI foi autorizada e construída em 30/11/2026 conforme a seção 11.

## 2. Princípios de experiência

1. **Ação antes de decoração:** cada tela deve ajudar o usuário a compreender uma situação, tomar uma decisão ou executar uma tarefa. Evitar dashboards compostos apenas por gráficos e indicadores sem consequência prática.
2. **Hierarquia clara:** mostrar primeiro o que exige atenção; detalhes, evidências e histórico ficam disponíveis sem sobrecarregar a visão inicial.
3. **Contexto preservado:** permitir navegar entre módulos sem perder a tarefa em andamento ou o contexto relevante.
4. **Explicabilidade:** decisões automatizadas devem apresentar motivo, evidências, incerteza e ações possíveis. Isso é especialmente importante no AMI.
5. **Autonomia do usuário:** automações e recomendações devem ser distinguíveis de ações já executadas; decisões importantes continuam sob controle do usuário.
6. **Estado real, nunca simulado:** não exibir métricas, integrações, automações ou módulos como funcionais antes de existirem.
7. **Acessibilidade e legibilidade:** contraste adequado, tipografia legível, estados identificados também por texto/ícone e controles utilizáveis em diferentes tamanhos de tela.
8. **Custo proporcional:** a interface não deve exigir serviços residentes pesados nem competir com o orçamento de tempo destinado aos estudos.

## 3. Organização conceitual da navegação

A seguinte taxonomia é uma referência para quando houver módulos reais. Não implica que todos devam existir no MVP.

- **Visão geral:** resumo do que requer atenção e próximos passos.
- **Assistente:** interação conversacional e acesso contextual às capacidades disponíveis.
- **Inteligência:** memória, exploração do conhecimento e, futuramente, Model Intelligence.
- **Módulos de trabalho:** estudos e concursos; professor; planejamento; desenvolvimento pessoal; saúde e fitness — cada item só aparece quando implementado e autorizado.
- **Sistema:** automações, histórico/auditoria e configurações, conforme sua existência real.

A navegação deve ser extensível sem transformar cada conceito futuro em item visível ou módulo vazio.

## 4. Visão geral e área de trabalho

Como hipótese de layout para desktop, avaliar uma composição com:

- navegação lateral para áreas principais;
- área central dedicada à tarefa ou conteúdo ativo;
- painel contextual opcional para evidências, detalhes e ações relacionadas;
- acesso consistente ao assistente, sem obrigar o usuário a iniciar toda tarefa por uma conversa.

Essas regiões são conceitos, não uma especificação rígida de componentes. Em telas menores, priorizar a tarefa ativa e recolher navegação e contexto secundário.

**Decisão ainda em aberto:** a experiência principal poderá se aproximar de (a) um ambiente de trabalho/OS pessoal com módulos e painéis ou (b) um assistente conversacional com ferramentas ao redor. Não fixar essa escolha antes de um protótipo de baixa fidelidade e validação do fluxo de uso. Uma composição híbrida também poderá ser avaliada.

## 5. Linguagem visual preliminar

Direção visual sugerida, sujeita a prototipagem:

- tema escuro como opção inicial de exploração, sempre acompanhado de tema claro;
- superfícies neutras e discretas, com acentos índigo/roxo usados com moderação;
- verde para estados positivos/saudáveis e amarelo/vermelho para avisos e problemas, sem depender exclusivamente da cor;
- gráficos simples, com unidades, período, origem e tamanho de amostra explícitos;
- espaçamento consistente, poucos elementos simultâneos e ausência de efeitos decorativos que prejudiquem leitura ou desempenho.

Paleta, tipografia, ícones, densidade e comportamento responsivo **foram fixados na implementação de 30/11/2026** (ver seção 11): tema claro, acento índigo/azul, Bootstrap Icons local, espaçamento em tokens `--s-*` e comportamento responsivo validado em 1440/1366/768/390 px.

## 6. AthenAI Model Intelligence

Quando o AMI for autorizado e implementado, sua interface poderá ser organizada em cinco áreas:

1. **Visão geral:** estado dos provedores/modelos, alertas e decisões recentes.
2. **Model Registry:** catálogo, capacidades, origem das informações e estado de aprovação.
3. **Routing Intelligence:** requisitos da tarefa, candidatos, exclusões, modelo escolhido e justificativa.
4. **Performance & Evaluation:** latência, custos, falhas e qualidade por categoria, sempre com tamanho de amostra.
5. **Policies & Governance:** privacidade, limites, permissões, aprovações e histórico de alterações.

A interface deve permitir entender e auditar decisões, não apenas observar pontuações. Nunca apresentar ranking como probabilidade de sucesso. As políticas de privacidade, autorização e custo definidas no ADR-004 prevalecem sobre conveniências visuais.

## 7. Obsidian e grafo de conhecimento

O Obsidian permanece uma camada complementar de exploração e leitura humana, não substitui o banco estruturado nem se torna a interface obrigatória para operar o AthenAI.

Futuras visualizações de grafo devem priorizar relações úteis e navegáveis (por exemplo, questão → assunto → lacuna → material → revisão), com filtros e caminhos de retorno ao registro de origem. Evitar grafos densos que pareçam impressionantes, mas não ajudem a responder perguntas concretas.

## 8. Limites e não objetivos

Este ADR **não autoriza** (mantido como guardas, mesmo após a implementação da GUI em 30/11/2026):

- ~~criar frontend, páginas, componentes ou protótipos funcionais~~ — **superado**: autorizado pelo usuário em 30/11/2026 e entregue (seção 11);
- ~~introduzir React, Vite, Tailwind ou outra dependência~~ — **mantido**: a GUI usa apenas FastAPI, HTMX local e CSS/JS próprios;
- criar módulos ou navegação para funcionalidades ainda não implementadas;
- alterar a ordem, o prazo ou o escopo das fases concluídas;
- implementar o AMI ou outros módulos de longo prazo;
- alterar a especificação mestra congelada.

A interface entrou no roadmap ativo por **decisão direta do usuário em 30/11/2026**, com benefício claro (dashboard, Professor, simulados, questões, planejamento, conhecimento e configuração já existiam como CLI) e custo contido: nenhum serviço residente novo, nenhuma dependência externa.

## 9. Próximo passo quando houver autorização

Concluído: a autorização foi recebida em 30/11/2026 e a GUI foi implementada sem protótipo separado — a validação foi feita sobre os fluxos reais já existentes (capturas de tela em 1440/1366/768/390 px, com e sem JavaScript).

## 10. Consequências

- A equipe passa a ter princípios para avaliar futuras propostas de UI sem assumir que o produto já possui interface gráfica.
- A direção visual e a arquitetura de navegação permanecem revisáveis.
- Nenhum custo de runtime, dependência ou manutenção é introduzido agora.
- A CLI atual e a prioridade da Fase 1 permanecem inalteradas.

## 11. Implementação (30 de novembro de 2026)

A GUI local entregue nesta sessão concretiza as seções 2, 4 e 5 deste ADR:

**Stack (restrições do usuário):**
- FastAPI + Jinja2 + HTMX (navegação e swap de fragmentos) — **sem React/Vue/Angular, sem reescrita do backend, sem Redis/Docker/microserviços**.
- **Zero CDN:** todos os assets são locais em `gui/static/vendor/` (HTMX, Bootstrap Icons, fontes). Nenhuma URL externa nas páginas (verificado por teste).
- JavaScript **vanilla**, sem framework; microinterações e animações delegadas (eventos globais + `htmx:afterSwap`), respeitando `prefers-reduced-motion`.

**Navegação (seção 3):** ordem Dashboard, Professor, Simulados, Questões, Planejamento, Conhecimento, Configuração — apenas módulos que existem de fato. Layout lateral fixo no desktop; em telas ≤992 px vira gaveta com botão "Abrir menu" (no-JS: navegação vira barra horizontal rolável, nunca escondida).

**Linguagem visual (seção 5):** tema claro com superfícies neutras, acento índigo/azul, verde/âmbar/vermelho para estados **sempre acompanhados de ícone ou texto**; gráficos e contadores mostram origem e período; espaçamento consistente (`--s-*`) e tipografia local.

**Estado real, nunca simulado (princípio 6):**
- Dashboard lê `athenai resumo` (JSON) — cada número vem de uma contagem; sem dados mostra estado vazio honesto ("nenhuma revisão agendada"), nunca zero fabricado.
- Professor é conversa real: `POST /professor/conversar` → CLI `athenai professor conversar` → busca FTS5 no Knowledge Engine → Model Gateway. Fontes exibidas **somente** quando houve consulta ao acervo; sem provedor disponível, erro explícito com o `base_url` tentado.
- Histórico do chat é client-side (JSON oculto, últimas 12 rodadas) — servidor sem estado; sem JS, o formulário faz POST de página inteira.

**Regra de implementação (seção 4 do ADR-001 aplicada à GUI):** a GUI executa **o mesmo código** da CLI via `run_cli` (binário `athenai` do ambiente, `ATHENAI_DB_PATH` fixado no subprocesso) — nenhuma lógica de negócio duplicada no servidor web.
