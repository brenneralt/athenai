# Equipe Multiagente Nativa no OpenCode — AthenAI

Configuração da equipe de agentes especializados usando exclusivamente o sistema nativo do **OpenCode v2.4.3** (schema e permissões **V2**).

## 1. Arquitetura e Relação entre `build`, `plan` e Subagentes

- **`build` (agente principal, `mode: primary`):** Coordenador padrão de desenvolvimento. Executa tarefas simples diretamente e delega automaticamente para subagentes quando a natureza ou o risco da tarefa exigir, respeitando as regras de [`build-delegation.md`](../.opencode/instructions/build-delegation.md).
- **`plan` (agente principal, `mode: primary`):** Agente nativo de planejamento somente leitura (edita apenas arquivos de plano em `~/.opencode/plan/*`). Usado antes de mudanças complexas; não implementa código nem delega modificações.
- **Subagentes (`mode: subagent`):** Executam em **sessões-filhas isoladas** com contexto próprio, acionados automaticamente pelo `build` via ferramenta `subagent` (sem necessidade de `@qa`, `@explore` ou `@documentos` manuais), e retornam relatórios estruturados ao `build`.

| Agente | Arquivo | Modo | Limite (`steps`) | Função Principal |
|---|---|---|---|---|
| `build` | [`opencode.jsonc`](../opencode.jsonc) + [`build-delegation.md`](../.opencode/instructions/build-delegation.md) | `primary` | — | Coordenação, implementação e controle de consumo |
| `qa` | [`.opencode/agents/qa.md`](../.opencode/agents/qa.md) | `subagent` | 15 | Auditoria independente, testes, regressões, GUI/CLI e migrations em banco temporário |
| `explore` | [`.opencode/agents/explore.md`](../.opencode/agents/explore.md) | `subagent` | 20 | Investigação arquitetural, dependências, causa raiz e impacto (sobrescreve o built-in) |
| `documentos` | [`.opencode/agents/documentos.md`](../.opencode/agents/documentos.md) | `subagent` | 20 | Manutenção de `README.md`, `docs/**`, ADRs e roadmaps |

## 2. Permissões Efetivas (V2)

No OpenCode V2, as regras são avaliadas em ordem e **a última regra correspondente vence**:

- **`qa`:** `edit: *:deny`, `subagent: *:deny`, `shell: *:ask`, allowlist de leitura Git (`git status/diff/log/show *`), `deny` explícito para `git commit/push/reset/clean/rebase`, `rm`, `alembic upgrade/downgrade` e `*athenai.db*`.
- **`explore`:** `edit: *:deny`, `subagent: *:deny`, `shell: *:ask` (sobrescrevendo o `shell: *:allow` do built-in), allowlist de inspeção (`git status/diff/log/show`, `ls`, `find`, `grep`, `rg`), `deny` para `git commit/push/reset/clean` e `rm`.
- **`documentos`:** `shell: *:deny`, `subagent: *:deny`, `edit: *:deny` seguido de `allow` apenas para `docs/**` e `README.md`, com `deny` explícito para `AGENTS.md`, `GEMINI.md`, `*.env*`, `src/**`, `tests/**`, `migrations/**` e `opencode.json*`.
- **`build`:** `subagent` restrito exclusivamente a `qa`, `explore` e `documentos`; `edit` negado em `*.env*`; `git push *` exige `ask`; force push (`--force`, `-f`, `--force-with-lease`, `+`) bloqueado com `deny`; operações destrutivas (`reset --hard`, `clean`, `branch -d/-D`, `rebase`) e `alembic upgrade/downgrade` exigem `ask`.

## 3. Como Identificar Sessões-Filhas no OpenCode Desktop

1. No **OpenCode Desktop**, cada chamada de `subagent` feita pelo `build` aparece na linha do tempo da sessão principal como um bloco de delegação expansível contendo o nome do subagente (`qa`, `explore` ou `documentos`), a descrição da tarefa e o status de execução.
2. Na barra lateral de sessões, as sessões-filhas ficam vinculadas à sessão-pai (`parent_id`), permitindo abrir o histórico isolado de cada subagente para inspecionar os passos e tool calls executados.
3. Via CLI, o vínculo pode ser auditado em `~/.local/share/opencode/opencode.db` (tabela `session_v2`, coluna `parent_id`).

## 4. Contexto, Instruções e Limitações da Versão

- **Herança de instruções:** `AGENTS.md` e `.opencode/instructions/build-delegation.md` são injetados automaticamente pelo OpenCode em sessões principais e subagentes.
- **Limitação controlada (`GEMINI.md`):** `GEMINI.md` (~54 KB) não é injetado integralmente em `instructions` para não saturar a RAM (8 GB) nem as cotas de modelo dos subagentes (`steps` 15–20); os subagentes são instruídos via `AGENTS.md` e seus prompts a consultar apenas as seções pertinentes sob demanda.
- **Execução CLI:** `opencode-cli run --standalone` inicia um servidor isolado que pode não herdar variáveis de ambiente configuradas apenas no serviço em segundo plano (`opencode serve --service`); recomenda-se usar `opencode-cli run` conectado ao serviço ativo ou OpenCode Desktop.
