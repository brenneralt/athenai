# ADR-001: Adoção do Hermes Agent como Runtime Externo via MCP e Soberania do AthenAI Core

* **Data:** 23 de Novembro de 2026  
* **Status:** Aprovado (Condicionado à Prova de Conceito)  
* **Decisores:** Arquiteto de Software & Usuário (Brenner)  

---

## 1. Contexto

A especificação inicial do **AthenAI (v3.0)** previa a construção de um ecossistema completo de agentes orquestrados via LangGraph, acompanhado de um Model Gateway proprietário completo com roteamento, retries e rate limiting. 

Durante a análise arquitetural, avaliou-se o projeto de código aberto **Hermes Agent** (Nous Research, licença MIT), que já implementa um runtime agêntico maduro com persistência de sessões, execução em segundo plano, agendamento de rotinas, integração com múltiplos modelos e suporte nativo a canais de mensageria como Telegram, WhatsApp, Discord e CLI.

Entretanto, uma adoção acrítica do Hermes apresentaria riscos severos de acoplamento, perda de controle de dados e limitação de modelagem científica (já que a memória conversacional do Hermes não substitui o banco relacional e psicométrico necessário para o AthenAI).

---

## 2. Problema

1. **Risco de Redundância e Complexidade Prematura:** Construir do zero gateways de mensageria (Telegram/WhatsApp), loops ReAct e agendadores enquanto também se constrói o AthenAI compete com o objetivo prioritário de aprovação em concursos em 6 meses.
2. **Risco de Dependência (Lock-in):** Construir o AthenAI como meras "skills" dentro do Hermes tornaria o sistema refém de uma ferramenta de terceiros, violando o princípio de soberania e independência do projeto.
3. **Restrições de Hardware (8 GB RAM):** Executar paralelamente múltiplos runtimes de agentes (LangGraph + Hermes + containers) comprometeria a estabilidade da máquina host (Intel Core i5-1235U).

---

## 3. Decisão Arquitetural

Adota-se uma **topologia desacoplada baseada no padrão MCP (Model Context Protocol)**:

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

### Diretrizes Centrais da Decisão:

1. **AthenAI Core Soberano e Independente:**
   * O núcleo de regras de negócio, perfil do candidato, verificação estrita de requisitos de editais, cálculos psicométricos (BKT), estratégias multi-edital e grafo de conhecimento residem e são executados exclusivamente no AthenAI Core em Python puro e PostgreSQL.
   * O AthenAI Core funciona de forma 100% autônoma, mesmo se o Hermes estiver inativo ou desinstalado.

2. **AthenAI como Servidor MCP:**
   * O AthenAI expõe ferramentas com contratos tipados e estritos via **Model Context Protocol (MCP)**.
   * O Hermes atua exclusivamente como um **Cliente MCP**, invocando ferramentas autorizadas (ex.: `consultar_perfil`, `analisar_edital`, `listar_concursos_compativeis`).
   * O Hermes não tem acesso direto ao banco de dados PostgreSQL nem ao sistema de arquivos host sem passar pelas ferramentas do servidor MCP.

3. **Substituição do LangGraph por Lógica Determinística em Python:**
   * Remove-se a exigência de usar LangGraph nas fases iniciais. Lógicas de negócio, cálculos de compatibilidade e regras de elegibilidade serão implementadas em funções determinísticas, testáveis e enxutas em Python/Pydantic.
   * Runtimes agênticos avançados serão avaliados apenas se houver necessidade não suprida.

4. **Adiantamento do Model Gateway Proprietário:**
   * Não será construída uma infraestrutura redundante de rate-limiting e roteamento de modelos no backend inicial. O gerenciamento de modelos do Hermes e bibliotecas padrão atendem à necessidade imediata.

---

## 4. Prova de Conceito Obrigatória (PoC)

A integração definitiva do Hermes fica estritamente condicionada à aprovação de uma **Prova de Conceito (PoC)** estruturada em 7 etapas:

* [ ] **1. Isolamento:** Instalação do Hermes em ambiente isolado sem afetar a árvore do AthenAI Core.
* [ ] **2. Provedores & Cotas:** Configuração do Google AI Studio / Groq e medição do consumo real de cotas em loops agênticos.
* [ ] **3. Ferramentas MCP Mínimas:** Criação de 3 ferramentas MCP (`consultar_perfil`, `listar_oportunidades`, `analisar_edital`).
* [ ] **4. Comunicação Estruturada:** Conexão bem-sucedida entre Hermes e o servidor MCP do AthenAI.
* [ ] **5. Contenção e Permissões:** Garantia de que o Hermes não consegue executar ações fora do contrato MCP.
* [ ] **6. Auditoria de Hardware (8 GB RAM):** Medição do consumo de memória, CPU e impacto no Linux host.
* [ ] **7. Teste de Soberania:** Desligamento do processo do Hermes com verificação de que o AthenAI Web/Core permanece 100% operacional.

---

## 5. Consequências

### Positivas:
* **Foco no Domínio:** Economia de centenas de horas de desenvolvimento em infraestrutura de mensageria, permitindo foco total em Contest Intelligence e aprovação em concursos.
* **Flexibilidade Total:** Troca ou remoção do Hermes a qualquer momento sem alteração de uma única linha de código do AthenAI Core.
* **Interface Móvel Imediata:** Acesso ao sistema via Telegram/WhatsApp pelo smartphone do usuário.
* **Leveza de Código:** Eliminação de bibliotecas pesadas de orquestração agêntica no Core.

### Negativas / Riscos Mitigados:
* *Consumo de Cotas de API:* Risco do Hermes gastar cotas gratuitas com conversação excessiva. **Mitigação:** Ferramentas MCP devolverão saídas concisas e estruturadas.
* *Consumo de Memória:* Risco de overhead. **Mitigação:** Testes rigorosos na PoC antes da adoção final.
