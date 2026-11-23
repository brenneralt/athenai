# PROJETO ATHENAI — ESPECIFICAÇÃO MESTRA DE DESENVOLVIMENTO
## Versão 3.0 — Personal AI Operating System

---

## 1. Visão Geral e Missão

O **AthenAI** é um sistema pessoal de inteligência artificial local-first, modular, extensível e independente de fornecedores de modelos.

O AthenAI não é um chatbot convencional, uma simples ferramenta de produtividade ou uma alternativa ao NotebookLM. Ele foi concebido como um **Personal AI Operating System**: um ecossistema capaz de organizar conhecimento, apoiar aprendizagem contínua, acompanhar objetivos, planejar atividades, monitorar indicadores pessoais, identificar padrões longitudinais e executar tarefas autorizadas.

### Objetivo Prioritário Imediato
> **MAXIMIZAR A PROBABILIDADE DE APROVAÇÃO EM CONCURSOS PÚBLICOS NOS PRÓXIMOS SEIS MESES.**
> Região prioritária: **Ceará (CE) e Paraíba (PB)**, com expansão estratégica sob demanda.

A remuneração, a carreira e a localização são fatores relevantes, mas a estratégia inicial prioriza a **compatibilidade competitiva do candidato com as oportunidades e a possibilidade realista de preparação no período disponível**.

---

## 2. Princípios Fundamentais

1. **Local-first & Privacidade:** Histórico, registros, avaliações, saúde e grafos sob controle local. Uso de APIs externas é opcional e sob controle do usuário.
2. **Independência de Provedores (Model Gateway):** Suporte desacoplado a Google Gemini, DeepSeek, OpenAI, Anthropic, Ollama e outros.
3. **Autonomia Controlada (High):** Agentes com alta autonomia para tarefas rotineiras e autorizadas, auditoria total, reversibilidade e bloqueio com aprovação explícita para ações críticas.
4. **Autonomia Progressiva do Usuário:** A IA amplia capacidades humanas, sem substituir o raciocínio crítico ou criar dependência cognitiva.
5. **Evidências e Rastreabilidade:** Distinção rigorosa entre fatos, fontes oficiais, observações, relatos, inferências e recomendações.
6. **Modularidade Pragmática:** Monólito modular inicial com baixo acoplamento. Nada de microsserviços prematuros.
7. **Utilidade antes de Complexidade:** Entregas incrementais verificáveis. O sucesso é medido pela utilidade real, não por linhas de código ou quantidade de agentes.

---

## 3. Arquitetura Tecnológica e Topologia Desacoplada

O AthenAI adota uma arquitetura **local-first com soberania do Core**, comunicando-se com clientes externos e runtimes de agentes via **Model Context Protocol (MCP)**:

```
[ Usuário ] ──► [ Telegram / WhatsApp / CLI ]
                           │
                           ▼
               ┌────────────────────────┐
               │   HERMES AGENT         │  ◄── Cliente MCP / Gateway conversacional
               └───────────┬────────────┘
                           │ Protocolo MCP (JSON-RPC)
                           ▼
        ┌──────────────────────────────────────┐
        │         ATHENAI CORE                 │  ◄── Servidor MCP + Backend Soberano
        │  • Perfil & Elegibilidade (Regras)   │
        │  • Algoritmos de BKT & Roteamento    │
        │  • PostgreSQL + pgvector             │
        └──────────────────▲───────────────────┘
                           │ REST / HTTP
               ┌───────────┴────────────┐
               │     ATHENAI WEB        │  ◄── Interface Web direta e soberana
               └────────────────────────┘
```

| Camada | Tecnologias Selecionadas | Função Arquitetural |
|---|---|---|
| **AthenAI Core (Backend)** | Python, FastAPI, Pydantic, SQLAlchemy, Alembic | Regras de negócio, elegibilidade estrita, BKT, algoritmos determinísticos |
| **Servidor MCP** | SDK Oficial MCP (Python) | Expõe ferramentas tipadas (`analisar_edital`, `consultar_perfil`) |
| **Persistência Estruturada** | PostgreSQL com extensão `pgvector` | Fonte oficial única de evidências, histórico, tarefas e vetores |
| **Interface Web Soberana** | React, TypeScript, Vite, TailwindCSS | Operação e visualização direta sem depender de agentes externos |
| **Gateway & Agentes (Externo)** | Hermes Agent (Nous Research, MIT) | Cliente MCP, mensageria (Telegram/WhatsApp), agendamento e loops conversacionais |
| **Exploração Humana & Grafo** | Obsidian (Markdown local + Frontmatter YAML) | Navegação visual do grafo de conhecimento e leitura humana |
| **Documentos & OCR** | PyMuPDF, Docling, python-docx | Extração estruturada de editais e materiais de estudo |
| **Modelos Cognitivos** | Google AI Studio (Free Tier), Groq, Ollama (1B-3B) | Interpretação profunda, síntese e tutoria sem custos de API |

> Detalhes da decisão e critérios da Prova de Conceito (PoC) documentados em [`docs/decisions/ADR-001-hermes-agent-runtime-and-mcp-integration.md`](docs/decisions/ADR-001-hermes-agent-runtime-and-mcp-integration.md).

---

## 4. Módulos do Sistema

### 4.1 Contest Intelligence (Prioridade Máxima)
* **Opportunity Monitor:** Acompanhamento de editais publicados, inscrições abertas, comissões, bancas e retificações (fontes oficiais).
* **Edital Analyzer:** Extração estruturada de requisitos, cargos, etapas, pesos de prova, critérios e conteúdo programático.
* **Candidate Profile:** Modelagem contínua de qualificações, histórico acadêmico, conhecimentos dominados e tempo disponível.
* **Eligibility Engine:** Avaliação estrita e documental de elegibilidade (evitando suposições automáticas de equivalência).
* **Compatibility Engine & Dynamic Routing:** Cálculo explicável de adequação, prontidão e recalibração dinâmica de rotas.
* **Strategic Ranking & Multi-Edital Strategy:** Maximização do aproveitamento entre múltiplos concursos sem dispersão de foco.
* **Preparation Strategy & Progress Monitor:** Planos de estudo direcionados, acompanhamento de acertos, tempos e análise de erros.

### 4.2 Knowledge Engine
* Biblioteca inteligente local de PDFs, DOCX, Markdown e materiais de estudo.
* Chunking semântico, indexação híbrida (lexical + vetorial) e citações verificáveis com página/seção.

### 4.3 Learning Engine & Professor Inteligente
* Modelagem do estudante via **Bayesian Knowledge Tracing (BKT)** e análise diagnóstica de causa-raiz dos erros.
* Tutoria socrática, pistas progressivas, active recall e repetição espaçada.

### 4.4 Personal Planner & Calendar Engine
* Planejador integrado de compromissos fixos, estudos, faculdade e descanso.
* Calendário interno robusto com sincronização controlada e bidirecional (Google Calendar, CalDAV).

### 4.5 Health & Fitness Engine
* Registro e progressão de força, mobilidade, capacidade funcional e adesão a protocolos profissionais (fisioterapia).

### 4.6 Personal & Human Development
* Diário de experiências, linha do tempo, hipóteses comportamentais e relatórios técnicos para profissionais.
* Auditoria de dependência cognitiva e desafios deliberados para expansão da autonomia humana.

### 4.7 Life Coordinator & Knowledge Graph
* Coordenação transversal entre módulos (prevenção de sobrecarga e conflitos de rotina).
* Grafo de entidades e relações persistido em PostgreSQL/pgvector e explorado visualmente via Obsidian.

---

## 5. Estrutura do Repositório

```text
athenai/
├── apps/
│   ├── web/                    # Frontend React + Vite + TypeScript
│   └── api/                    # Backend FastAPI + SQLAlchemy
├── packages/
│   ├── core/                   # Modelos compartilhados, configurações e utilitários
│   ├── contest_intelligence/   # Monitores, analisador de editais, elegibilidade e ranking
│   ├── knowledge/              # Processamento documental, chunking e RAG
│   ├── learning/               # BKT, rastreamento de aprendizagem e análise de erros
│   ├── model_gateway/          # Camada desacoplada de provedores de IA (Gemini, Groq, Ollama)
│   └── integrations/           # Adaptadores para Obsidian, calendários e exportações
├── infrastructure/
│   ├── docker/                 # Configurações de containers e ambiente local
│   ├── database/               # Esquemas e scripts de inicialização
│   └── migrations/             # Migrações versionadas (Alembic)
├── docs/                       # Documentação arquitetural, decisões (ADRs) e status
├── storage/                    # Armazenamento local de editais e dados processados
├── tests/                      # Bateria de testes unitários e de integração
└── README.md                   # Especificação Mestra do AthenAI
```

---

## 6. Hardware Alvo & Restrições de Desempenho

O sistema é projetado para operar com estabilidade no seguinte perfil de máquina:
* **Processador:** Intel Core i5-1235U
* **Memória:** 8 GB de RAM
* **Armazenamento:** SSD ~256 GB
* **Sistema Operacional:** Linux / Windows 11

### Diretrizes de Engenharia para o Hardware:
* Modelos cognitivos pesados delegados à nuvem via **Google AI Studio Free Tier** (custo zero, sem consumo de RAM local).
* Modelos locais estritamente ultraleves (1B a 3B) via Ollama, desligáveis quando não necessários.
* Processamento documental em lotes com streaming, sem carregar arquivos gigantes em memória.
* Arquitetura em monólito modular, minimizando o overhead de containers e processos concorrentes.

---

## 7. Roadmap de Execução

- [x] **Fase 0 — Fundação e Diagnóstico:** Inspeção de ambiente, documentação arquitetural e especificações mestras.
- [ ] **Fase 1 — Contest Intelligence MVP:** Perfil do candidato, análise de editais (CE/PB), elegibilidade documental e ranking de compatibilidade.
- [ ] **Fase 2 — Preparação e Acompanhamento:** Banco de questões, registro de acertos/erros e métricas de desempenho por banca.
- [ ] **Fase 3 — Knowledge Engine Direcionado:** Ingestão de materiais, busca híbrida e referências verificáveis.
- [ ] **Fase 4 — Learning Engine e Professor Inteligente:** BKT, tutoria adaptativa e desafios progressivos.
- [ ] **Fase 5 — Personal Planner & Calendar:** Gestão de rotina, proteção de blocos de estudo e sincronização de agenda.
- [ ] **Fase 6 — Health & Fitness:** Acompanhamento funcional e registro de protocolos de treino e fisioterapia.
- [ ] **Fase 7 — Autonomy Engine e Agentes:** Execução rotineira autônoma e fluxos orquestrados.
- [ ] **Fase 8 — Life Coordinator:** Integração multidomínio e gestão de conflitos de rotina.
- [ ] **Fase 9 — Personal & Human Development:** Diário, hipóteses e expansão da autonomia cognitiva.
- [ ] **Fase 10 — Knowledge Graph & Obsidian:** Grafo de entidades e sincronização bidirecional em Markdown.
- [ ] **Fase 11 — Otimização Contínua:** Calibração algorítmica e refinamento de longo prazo.

---

## 8. Licença e Governança

Projeto pessoal sob controle do usuário. Dados sensíveis, registros de saúde e diários pessoais permanecem em armazenamento local estritamente seguro.
