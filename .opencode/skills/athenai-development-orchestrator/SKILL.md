# athenai-development-orchestrator — Skill de orquestração de desenvolvimento

## Visão Geral

Skill para orquestrar o desenvolvimento do AthenAI com suporte a subagentes especializados. Flow: Diagnóstico → Planejamento → Execução → Verificação → Correção → Relatório.

## Subagentes Disponíveis

| Subagente | Nome | Função |
|-----------|------|--------|
| `orchestrator` | Orchestrator | Coordena o fluxo geral e delega tarefas |
| `architect` | Architect/Auditor | Análise de código, auditoria de pendências, revisão de contratos |
| `developer` | Developer | Implementação de correções, escrita de testes |
| `reviewer` | Independent Reviewer/Tester | Verificação de qualidade, execução de testes |

## Fluxo de Trabalho

```
Diagnóstico → Planejamento → Execução → Verificação → Correção → Relatório
```

### Estados

| Estado | Descrição | Próxima Etapa |
|--------|-------------|---------------|
| `diagnosticando` | Análise do código e identificação de pendências | `planejando` |
| `planejando` | Definição de correções necessárias | `executando` |
| `executando` | Implementação das correções | `verificando` |
| `verificando` | Execução de testes e validação | `corrigindo` ou `concluindo` |
| `corrigindo` | Ajustes após falhas de verificação | `verificando` |
| `concluindo` | Relatório final e sincronização de documentação | Fim |

## ✅ Pendências da Auditoria — **TODAS CONCLUÍDAS (29/11/2026)**

### 1. Overlay de revisão de editais — **CONCLUÍDO**
- **Arquivo:** `src/athenai/contests/revisao.py`
- **Correção:** `obter_valor_final()` agora aceita chaves com e sem sufixo `.valor` (compatibilidade retroativa com materialização de Requirements/Topics)
- **Teste:** `test_revisar_com_correcao_aplica_overlay` passing

### 2. Contratos de modelos — **VERIFICADOS E COMPLETOS**
- **Arquivo:** `src/athenai/contests/models.py`
- **Status:** Todos os campos conforme GEMINI.md Apêndice B
- **Campos confirmados:** `estado_revisao` (confirmado/corrigido), `extracao_estado` (pendente/extraido/conferido), elegibilidade computada em runtime

### 3. Biblioteca de editais — **APRESENTAÇÃO MELHORADA**
- **Arquivo:** `src/athenai/contests/biblioteca.py` + `src/athenai/cli.py`
- **Melhoria:** `listar_concursos()` carrega `extracao.json` e mostra órgão, cargos, banca, data da prova
- **CLI:** `athenai biblioteca listar` exibe informações extraídas

### 4. Testes de regressão — **277 TESTES PASSING**
- **Status:** `uv run pytest -q` → 277 passed (22 unit + 8 integration Fase 3 + 5 integração Knowledge↔Planejamento + 241 anteriores)
- **Sem regressões** introduzidas pelas correções

---

## 🎯 Próximas Tarefas Recomendadas (PROJECT_STATUS.md)

### Fase 2 — Expansão (GEMINI 10.4)
- [ ] **Simulados:** geração, execução, correção, relatório
- [ ] **Planejamento reverso Fase 2:** integração com banco de questões e desempenho
- [ ] **Integração edital/cargos/disciplinas** com questões importadas

### Fase 3 — Validação Real (GEMINI 14.5)
- [x] ✅ **Importar PDF real** do edital IBGE 03/2026 (144 páginas → 775 chunks limpos) — bug de loop infinito em `chunk_text` corrigido
- [x] ✅ **Validação completa** pipeline PDF real → Knowledge Engine → Plano enriquecido (referências reais com página/snippet)
- [x] ✅ **Integração Knowledge Engine** com planejamento reverso — `integracao_conhecimento.py` + `athenai plano --com-conhecimento` validados

### Configuração de Produção
- [ ] `GEMINI_API_KEY` para validar Model Gateway
- [ ] `TELEGRAM_BOT_TOKEN`/`TELEGRAM_CHAT_ID` para alertas reais
- [ ] Confirmação de inscrição no IBGE 03/2026 (encerrou 25/11/2026)

---

## Comandos Disponíveis

### Diagnóstico (concluído)
```bash
# Auditoria já realizada - pendências resolvidas
```

### Verificação Contínua
```bash
uv run pytest -q                    # suite completa (277 testes)
uv run pytest tests/integration/    # testes de integração
uv run pytest tests/unit/test_eligibilidade.py tests/unit/test_compatibilidade.py -v
```

### Relatório
```bash
cat docs/PROJECT_STATUS.md          # status atualizado
uv run alembic current              # migração atual: 596a2416cc87 (head)
```

---

## Regras Permanentes (GEMINI.md)

- **Fase 3 concluída:** 29/11/2026 — Knowledge Engine com ingestão, chunking, busca FTS5, Q&A + integração com planejamento reverso validada com PDF real (144 páginas, 775 chunks limpos)
- **277 testes passando:** 22 unitários + 8 de integração + 5 da integração Knowledge↔Planejamento + 241 anteriores (inclui regressão do loop infinito em `chunk_text`, sanitizador FTS5, e clean_text remove marca d'água)
- **Disciplinas da v11 corrigidas:** composição real da prova (Língua Portuguesa 15q, Matemática 15q, Conhecimentos Técnicos 30q, todos peso 1) + tópicos do Anexo III
- **Texto limpo:** marca d'água `pcimarkpci` + rodapé `pciconcursos` removidos → snippets puros
- **CLI `athenai conhecimento` totalmente funcional**
- **ADR-001:** Funções simples na Fase 1; LangGraph/Hermes/MCP só com PoC
- **ADR-002:** SQLite WAL+FTS5; PostgreSQL só se gatilhos medidos atingidos
- **ADR-003:** Concursando separado; importação por arquivo na Fase 2
- **ADR-004:** AMI é futuro, não implementado
- **ADR-005:** Diretrizes visuais preliminares, sem frontend autorizado

## Decisões do Usuário

- Fase 3 concluída (29/11/2026)
- Data da prova-alvo: IBGE 03/2026 em 31/01/2027
- Hardware: i5-1235U, 8 GB RAM, swap saturado
- Prova-alvo: IBGE 03/2026 (Recenseador)
- **Sem teto de horas** desde 27/11/2026 — controle por congelamento 20/12/2026

## Pendências reais

- **`GEMINI_API_KEY`**: para validar Model Gateway com chamada real de LLM
- **`TELEGRAM_BOT_TOKEN`/`TELEGRAM_CHAT_ID`**: para alertas reais
- **Confirmação de inscrição no IBGE 03/2026**: encerrou 25/11/2026, pagamento até 27/11 — pendente do usuário

## Pendências resolvidas

- ✅ Tarefa 10 da Fase 1 (Diagnóstico de entrada): superada pela Fase 2 — `athenai diagnostico` já funcional com 14 questões testadas
- ✅ Tarefa 4 da Fase 1 (Importação PDF): concluída em 28/11/2026 (atualizada aqui)

## Preservação de Decisões Existentes

Esta skill NÃO deve:
- Implementar AMI
- Alterar a stack tecnológica
- Criar módulos vazios
- Modificar ADRs existentes
- Alterar a estrutura de banco de dados sem migração

## Uso

Esta skill é invocada para orquestrar o desenvolvimento contínuo do AthenAI pós-Fase 3.
Estado atual: **CONCLUÍDO** (auditoria finalizada + integração Knowledge ↔ Planejamento validada + texto limpo) → **PRÓXIMO: SIMULADOS** (Fase 2 GEMINI 10.4)