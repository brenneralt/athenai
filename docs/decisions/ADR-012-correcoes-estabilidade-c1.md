# ADR-012 — Correções de estabilidade R1, R2, R3 e R5 (auditoria C1)

**Data:** 16/12/2026
**Status:** **Aprovado em 16/12/2026 pelo usuário** — correções de estabilidade (permitidas após o congelamento de 20/12/2026, GEMINI §13 / AGENTS §3.9), na ordem R1 → R2 → R3 → R5 definida pelo usuário. R4, R8 e R9 permanecem fora do escopo.
**Autor:** Agente, a pedido do usuário, com base na auditoria C1 do laboratório OpenBot (`laboratorio-athenai/relatorios/RELATORIO_CONSOLIDADO_C1.md`, §5).
**Relaciona-se com:** ADR-005 (GUI executa pela CLI), ADR-007 (Professor), GEMINI.md (4.3 regras em código, 12.1 conteúdo externo não é instrução).

## 1. Contexto

A auditoria funcional C1 (P0–P3, §5 do relatório consolidado) identificou defeitos de estabilidade que impedem ou degradam o uso real: erros silenciosos em formulários, crashes com traceback na importação, IDs técnicos fixos na GUI e o servidor travando durante respostas do Professor. O usuário autorizou a correção desses quatro itens, nesta ordem, antes de retomar a trilha do laboratório.

## 2. Problema (evidência da C1)

| ID | Defeito | Evidência |
|---|---|---|
| **R1** | Erro de validação de formulário vira 422 silencioso: o HTMX descarta o corpo e o usuário não vê nada; campos obrigatórios sem `required`. | `gui/static/app.js` (`htmx:responseError` só limpava estado); rotas com `Form(...)` em `gui/main.py`. |
| **R2** | `cmd_result` exibia stderr cru (inclusive traceback); `cmd_questoes_importar` (`cli.py`) e `cmd_importar` (`knowledge/cli.py`) estouravam `UnicodeDecodeError`/`IntegrityError` sem rollback nem mensagem de uso. | `cli.py:2491`, `knowledge/cli.py:78`, `gui/main.py:324`. |
| **R3** | O formulário de conhecimento fixava `value="1"` em oportunidade/edital — importava sempre no primeiro registro; ID inexistente passava direto para o INSERT (FK quebrada/órfã); campo opcional vazio gerava 422. | `templates/conhecimento.html`, `knowledge/models.py:56-62`. |
| **R5** | `/professor/conversar` (e `/questoes/professor`) chamava subprocesso + LLM dentro do handler `async`: o event loop congelava e **o servidor inteiro** parava durante a resposta; sem sinal confiável de espera. | `gui/main.py` (`run_cli` síncrono na rota; o padrão `run_in_threadpool` já existia em `/estudar` e `/ciclo`). |

## 3. Decisão

1. **R1 — erro visível.** Região global `#avisoHtmx` (`role="alert"`) no `base.html`; `app.js` alimenta `htmx:responseError`/`htmx:sendError` com mensagem amigável por classe de status (422/404/500/sem conexão), auto-ocultação em 9 s, detalhe técnico só no `console.error`; `required` nos campos obrigatórios (`questoes`, `conhecimento`, `plano`). O status 422 é preservado (contrato de teste e semântica HTTP).
2. **R2 — mensagem amigável + log.** `cmd_result` registra exit code + stderr completo no logger do processo e, quando o stderr é traceback, substitui o corpo por mensagem amigável. `cmd_questoes_importar` passa a tratar `UnicodeDecodeError`, `IntegrityError` (com `rollback`) e `OSError`; `cmd_importar` do knowledge ganha handlers equivalentes com `rollback` e `logger.exception` para o detalhe.
3. **R3 — IDs opcionais validados.** `value="1"` removido; helper `_id_opcional`/`_inteiro_positivo` normaliza campos opcionais vindos do HTMX (`""` → `None`, nunca 422); o CLI valida existência de `Opportunity`/`NoticeVersion` **antes** de qualquer INSERT e recusa com mensagem apontando o comando correto (`oportunidade lista` / `edital listar`).
4. **R5 — servidor responsivo.** `_resolver_fontes_json`, a validação de menção e o `run_cli` do Professor (conversa e `questoes professor`) rodam via `run_in_threadpool` (padrão já usado no repositório). Espera explícita: `hx-indicator="#aguardeProfessor"` com texto "Aguardando resposta do Professor…" (CSS `.aguarde` só com `.htmx-request`).

## 4. Alternativas consideradas

- **R1:** (a) tratador global `RequestValidationError` devolvendo HTML — mantido como não escolhido porque quebraria o contrato de status 422 dos testes e esconderia o erro do HTMX sem JS de página; (b) só `required` — não cobre falhas de servidor/conexão. Escolheu-se aviso JS + `required` (defesa em profundidade), mantendo 422.
- **R2:** exibir stderr cru com estilo (jargão na tela) — rejeitado: a C1 mostrou que traceback não é informação de uso; log técnico + frase amigável separa público técnico e público do usuário.
- **R3:** tornar os campos `<select>` carregados do servidor — rejeitado por ora: muda a UX e exige endpoint novo (feature, congelamento); normalização + validação no CLI resolve o defeito sem novo escopo.
- **R5:** (a) vários workers uvicorn — não resolve o bloqueio por processo e muda o deploy; (b) SSE/streaming da resposta — refatora o contrato do Professor (feature). `run_in_threadpool` é o padrão existente, de custo mínimo.

## 5. Custos

- ~70 linhas de JS/CSS novos e **35 testes novos em 4 arquivos** (`test_gui_erros_visiveis.py` 11, `test_erros_amigaveis_importacao.py` 8, `test_conhecimento_importar_validacao.py` 10, `test_professor_nao_bloqueia.py` 6); sem migrations, sem dependências novas, sem mudanças de schema.
- O aviso de R1 depende de JavaScript (sem JS, a submissão nativa recarrega a página — comportamento pré-existente).
- Captura do log técnico depende do handler configurado no processo que serviu a GUI (terminal onde `athenai gui` abriu).

## 6. Consequências e limites

- **Não entra aqui:** R4 (cancelamento real de chamada LLM em tempo real), R8, R9 — permanecem pendentes; cancelamento em voo exigiria contrato novo entre GUI e subprocesso (feature, fora do lote).
- Outras rotas da GUI ainda chamam `run_cli` síncrono em handlers `async` (fora do fluxo do Professor); mesma correção pode ser aplicada depois, seguindo o padrão.
- `.digitando` é acionado por qualquer requisição HTMX da página (comportamento pré-existente, registrado, não alterado).

## 7. Verificação (16/12/2026)

- `uv run --extra dev pytest` → **1198 testes passando** (suíte completa, inclui os 40 novos).
- `uv run ruff check src tests` → **All checks passed!**
- GUI validada ao vivo em banco temporário (`/tmp/opencode/gui-r15`, `alembic upgrade head` só nesse banco; `storage/athenai.db` intocado): páginas renderizam sem erros de console; POST `/conhecimento/importar` sem campos → **422 com aviso visível** ("Formulário incompleto ou inválido…"); `required` e IDs opcionais confirmados no DOM; indicador do Professor `display:none` → `flex` com `.htmx-request`; conversa completa devolveu fragmento com mensagem amigável (sem chave de IA) sem travar o servidor.
