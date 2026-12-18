# ADR-013 — Melhorias P0 de uso: banco acessível, erros visíveis, "comece aqui"

**Data:** 17/12/2026
**Status:** **Aprovado em 17/12/2026 pelo usuário** — correções/melhorias de uso real (permitidas após o congelamento de 20/12/2026, GEMINI §13 / AGENTS §3.9), na ordem abaixo. São itens P0 da síntese de feedback dos agentes do laboratório (`laboratorio-athenai/SINTESE_FEEDBACK_AGENTES.md`, §5).
**Autor:** Agente, a pedido do usuário, com base no consenso de 3/4 perfis (A1, A2, B2) da síntese.
**Relaciona-se com:** ADR-005 (GUI executa pela CLI), ADR-010 (ciclo adaptativo), ADR-012 (correções de estabilidade C1), GEMINI.md (4.3 regras em código, 12.1 conteúdo externo não é instrução).

## 1. Contexto

A síntese de feedback dos agentes do laboratório (A1 iniciante, A2 intermediária, A3 testador de erros, B2 concurso) identificou três padrões repetidos por personas independentes que **bloqueiam o uso real**: o banco de questões é inacessível (exige JSON técnico), os erros falham em silêncio ou com jargão, e a primeira abertura não guia o usuário. Estes são os itens P0 da síntese — o núcleo do que deve mudar antes de qualquer melhoria pedagógica.

## 2. Problema (evidência da síntese e relatórios)

| ID | Problema | Evidência |
|---|---|---|
| **P0-1** | **Banco de questões inacessível.** O importador exige JSON técnico; sem questões, o ciclo não mede nada, o desempenho fica vazio, o reforço nasce só de texto à mão, e o algoritmo de adaptação é invisível. 3/4 perfis (A1, A2, B2) apontaram isso como bloqueador. | A2-QUESTOES-01, B2-002-QUESTOES-01, B2-001 (simulado fora da app), A1 (modo "estudar do zero" ausente). |
| **P0-2** | **Erros falham em silêncio ou com jargão.** Professor sem resposta por 32 s sem sinal; "Gerar plano" com erro invisível; importar sem arquivo sem aviso; SQL/traceback na tela; Top-K −5 aceito. 3/4 perfis (A1, A2, A3) reclamaram. | A1-PROFESSOR-01, A2-PROFESSOR-01, A3-CONHECIMENTO-02/03, A3-QUESTOES-02, A3-RECUPERACAO-01. |
| **P0-3** | **Primeira abertura sem guia.** 12 itens de menu crus; cada página assume que o usuário sabe o que é edital, JSON e "chave de IA". Tour de 3 passos ou trilha de primeira semana resolveria. 3/4 perfis (A1, A2, B2) pediram. | A1-PRIMEIRO-ACESSO-01, A2-NAVEGACAO-01, B2-001 ("comece aqui" edital→conferir→materiais→bloco). |

## 3. Decisão

1. **P0-1 — Banco de questões acessível.**
   - Importador que aceite **PDF de questões sem gabarito** (extrair enunciado/alternativas por página) e **JSON de exemplo clicável** (template pré-preenchido para download/edição).
   - Remover dependência de "Oportunidade ID"/"Edital ID" digitados: resolver pelo contexto ou tornar opcionais (padrão do ADR-012 R3).
   - Objetivo: qualquer aluno consegue povoar o banco sem conhecimento técnico; o ciclo passa a medir de verdade.

2. **P0-2 — Erros sempre visíveis + linguagem comum.**
   - **Três estados por ação:** sucesso (confirmação explícita), erro (frase de uso em português com o que fazer), processando (sinal visível com opção de cancelar quando aplicável).
   - **Detalhe técnico acessível, não escondido:** mensagem principal em linguagem comum + link/expandível "ver detalhes" (traceback/SQL vai lá, não na tela principal).
   - **Validação de números impossíveis:** limites mínimos/máximos por campo (ex.: Top-K ≥ 1, Limite ≥ 1) com mensagem clara.
   - **Preservar rascunho:** não perder o que o usuário digitou ao voltar/recarregar/errar; avisar antes de descartar.
   - **Deleção com segurança:** confirmação real mostrando o que será apagado; remover "Confirmar (não perguntar)".
   - Reforça/acompanha o já feito no ADR-012 (R1/R2), estendendo aos demais formulários e àções.

3. **P0-3 — "Comece aqui" guiado.**
   - Na **1ª abertura** (usuário novo, sem edital/plano): tour de 3 passos — (1) quem sou/perfil, (2) meu objetivo (edital ou estudo livre), (3) primeiro bloco.
   - Trilha de primeira semana orientada pela própria app (checklist visível: edital → conferir → materiais → primeiro bloco).
   - Progressivo: some quando o usuário já cumpriu (não repete toda vez).

## 4. Alternativas consideradas

- **P0-1:** (a) manter JSON como único caminho — rejeitado: é a causa raiz da barreira (3/4 perfis); (b) só JSON de exemplo — insuficiente: PDF é o formato real das provas; escolheu-se PDF + JSON de exemplo + IDs resolvidos.
- **P0-2:** (a) só o `#avisoHtmx` do ADR-012 — insuficiente: não cobre todos os estados nem a validação de números; (b) esconder detalhe técnico por completo — rejeitado: A3 pediu "acessível", não "escondido"; escolheu-se frase de uso + "ver detalhes" expandível.
- **P0-3:** (a) docs/FAQ estático — rejeitado: A1 pediu "lugar único", mas um tour ativo resolve melhor a primeira vez; (b) onboarding obrigatório sempre — rejeitado: perturba usuários experientes; escolheu-se tour só na 1ª abertura, com saída.

## 5. Custos

- P0-1: parser de PDF de questões (novo código de extração), template JSON, ajuste de rotas/IDs — esforço **médio-alto**.
- P0-2: extensão dos padrões do ADR-012 a mais formulários/rotas + validadores numéricos + confirmação de deleção — esforço **médio**.
- P0-3: novo componente de tour/trilha + estado "já viu" — esforço **médio-baixo**.
- Todos: novos testes; re-execução dos cenários do laboratório para validar (A1/A2/A3/B2).

## 6. Consequências e limites

- **Não entra aqui:** itens P1–P3 da síntese (diagnóstico inicial com pesos, laço erros→revisões→desempenho, simulado no fluxo, aviso de bloco sem material, mobile, acessibilidade, offline, exportação, lembretes). P1 exige mudança no ciclo (ADR-010); P3 exige nova fase do laboratório.
- P0-1 não resolve sozinho a adaptação: destrava a **medição**, mas o laço erros→revisões→desempenho é P1.
- P0-2 complementa o ADR-012; não substitui (R1/R2/R3/R5 permanecem).
- P0-3 não substitui onboarding profundo; é o primeiro passo.

## 7. Verificação (pendente — a implementar)

- [x] **P0-1 (17/12/2026) — implementado e coberto por testes:** importar PDF de questões pela GUI sem JSON (`questoes importar-pdf`, upload em `/questoes/importar` com detecção `.pdf`/`.json`); template JSON clicável em `/questoes/template` + botão na página; upload de arquivo no lugar do caminho digitado; IDs de banca/ano/órgão/cargo continuam opcionais. Testes: `tests/unit/test_importador_pdf.py` (6 novos) + `test_gui_questoes.py`/`test_gui_erros_visiveis.py` atualizados; suíte completa verde; ruff limpo. **Pendência:** validação ao vivo na GUI (banco populado de verdade → "Praticar" com itens → desempenho com tentativas) fica para a re-execução do cenário A1.
- [x] **P0-2 (17/12/2026) — implementado e coberto por testes:**
  - **Deleção segura:** checkbox "Confirmar (não perguntar)" removido; botão desabilitado até escolher a questão; `hx-confirm` nomeando a questão e listando o que será apagado (tentativas, erros, revisões); rota sempre envia `--forcar` (a confirmação real é do navegador).
  - **Números impossíveis:** inputs Top-K com `min=1`/`max=100`; `_inteiro_valido` no servidor devolve mensagem de uso (não silenciosamente o padrão) para valor ≤0, não numérico ou >100 — CLI não é chamado (A3-CONHECIMENTO-03).
  - **Detalhe técnico acessível:** `cmd_result` em falha mostra mensagem amigável + `<details>` "ver detalhes" com exit/stderr escapado (A3-CONHECIMENTO-02); log do processo mantido.
  - **Rascunho preservado:** campos com `data-rascunho` gravam em localStorage; restauram ao carregar/trocar via HTMX; só descartam após envio bem-sucedido — erro do servidor mantém o texto (A3-RECUPERACAO-01, A3-TRILHAS-01). Aplicado à identificação do edital e nome da trilha.
  - Testes: `test_conhecimento_importar_validacao.py` (+3), `test_gui_erros_visiveis.py` (+3), `test_gui_questoes.py` (+1, deleção), `test_erros_amigaveis_importacao.py`/`test_gui.py` (contrato do `cmd_result` atualizado para `<details>`). Suíte completa verde; ruff limpo.
- [x] **P0-3 (17/12/2026) — implementado e coberto por testes:** tour "Comece aqui" no Dashboard — função `_tour_primeiro_acesso` (`gui/main.py`) monta 3 passos com destino real (objetivo → `/editais`, materiais → `/conhecimento`, primeiro bloco → `/estudar` ou `/plano`), com estado derivado só do banco (edital existe? há documentos? há tentativa?). Critérios de ocultação: (1) todos os passos concluídos → some; (2) usuário existente (tem tentativa avaliada) → some; (3) botão "Ocultar" → `app.js` guarda `athenai:tour:oculto` em localStorage e remove o painel (sobrevive a recarregar). Painel em `dashboard.html` com `aria-labelledby`, chips de estado e link por passo. Testes: `test_gui.py` (+5: aparece p/ novo, some p/ estudado, permanece com 2/3, passo concluído marcado, botão+JS). Suíte completa verde; ruff limpo.
- [x] Suíte completa verde + ruff limpo (P0-1, P0-2, P0-3).
- [x] **Validação ao vivo do operador (18/12/2026)** — itens (a) tour, (b) upload, (d) deleção, (e) Top-K e (f) rascunho confirmados na GUI (seção 7.1).
- [ ] Re-execução de cenário A1 (iniciante, rodada **A1-004**) para validar P0-3 e P0-2 de ponta a ponta com ambiente íntegro (validação ao vivo na GUI).

### 7.1 Rodada A1-003 (18/12/2026) — achados, incidente de ambiente e Fase 1

**Incidente de ambiente (operador):** a GUI da A1-003 (porta 8020) subiu com
banco temporário **sem migrations** — pulei o `alembic upgrade head` previsto
em `scripts/ambiente/ambiente.sh`. Os sintomas "no such table" e os vereditos
parciais de (b), (c) e (d) são artefato de ambiente, não do código. Ambiente
religado íntegro (53 tabelas) e revalidado.

**Vereditos ao vivo após religação (banco íntegro, operador — 18/12/2026):**

| Item | Resultado | Evidência |
|---|---|---|
| (a) tour | ✅ | aparece na 1ª abertura; progresso "1 de 3 concluído(s)" ao importar material; some ao registrar tentativa; "Ocultar" persiste após recarregar |
| (b) upload | ✅ | template baixado (879 bytes); importação JSON → "2 importada(s), 0 ignorada(s)" |
| (d) deleção | ✅ | caixa "Confirmar (não perguntar)" inexistente; `hx-confirm` nomeia a questão exata: *Apagar a questão "…Qual é o resultado de 2 + 2?"? …não pode ser desfeito* |
| (e) Top-K | ✅ | aviso literal "Top-K precisa ser pelo menos 1 (você digitou -5)" (A1-003) |
| (f) rascunho | ✅ | busca do Conhecimento, Top-K e pergunta do Professor preservados após recarregar; limpos após envio bem-sucedido |
| (c) erros visíveis | ✅ (Fase 1 + testes) | ver abaixo; caminho feliz do Professor respondido sem jargão |

**Fase 1 — correções de código (18/12/2026, escopo aprovado pelo usuário):**

- `_mensagem_de_uso` (`gui/main.py`): saída do CLI que parece técnica
  (traceback, `no such table`, SQLAlchemy, FTS5, `.env`, `api_key`) vira
  frase de uso na tela; o original vai para o log do processo. Aplicado a:
  `_lista_cli` (abertura de Questões), `_resumo` (painel "Alguns dados não
  puderam ser lidos" do Dashboard), balão do Professor (fallback sem JSON e
  `status=erro`) e fragmento de alternativas de questão. Mensagem de uso
  dita pelo CLI passa intacta.
- `cmd_result`: além do traceback, mensagem principal com marcador técnico
  também vira frase amigável (o detalhe continua no `<details>` "ver detalhes").
- `importador.py`: `_texto_erro_questao` — erro por questão com SQL/constraint
  vira "não foi possível salvar os dados desta questão (detalhe no log)";
  validação PT-BR do arquivo passa intacta.
- Rascunho estendido: `conhecimento-busca`, `conhecimento-busca-topk`,
  `conhecimento-pergunta`, `conhecimento-pergunta-topk`, `professor-pergunta`.
  Atributo `data-rascunho-forcar` para campo com valor padrão no HTML
  (Top-K restaura por cima do default) e o reset pós-envio volta ao
  `defaultValue` do HTML (em vez de vazio).
- Testes: `test_gui.py` (+7), `test_importador_pdf.py` (+2 — inclui
  reabilitação do logger no padrão do repositório). `node --check` no `app.js`.

**Limite conhecido:** outros pontos de `_texto(result)` em páginas não
citadas pela A1-003 (ciclo, estudar, foco, diagnóstico) mantêm o comportamento
anterior — varredura ampla fica fora do escopo aprovado.

**Contaminação de navegador:** o "histórico de outro estudo" do Professor na
A1-003 veio do `localStorage` do perfil do navegador (`professor.html`), não do
banco; e o `app.js` antigo servido do cache do browser atrasou a checagem do
rascunho. Na A1-004: limpar dados do site (127.0.0.1:8020) antes de começar.

### 7.2 Rodada A1-004 (18/12/2026) — vereditos, causas-raiz e Fase 2

**Resumo dos vereditos (agente no laboratório, ambiente íntegro):**

| Item | Veredito | Causa-raiz provada (leitura de código, não simulação) |
|---|---|---|
| (a) Tour + trilha livre | **PARCIAL** (passa quando há edital, falha com trilha livre) | `_tour_primeiro_acesso` (gui/main.py:1180) passo 1 checa apenas `concurso` (PreparationPlan), nunca trilhas (`CargoTrack`). Trilha livre não marca passo 1 como concluído → "1 de 3" em vez de "2 de 3". |
| (b) PDF: praticar sem gabarito | **PARCIAL / PASSA-com-ressalva** (importa 2, mas invisível nos seletores) | `cmd_questoes_listar` (cli.py:2360) filtra `gabarito.is_not(None)` quando `--todas` não é passado → questões de PDF (sempre `gabarito=None`) ocultadas sem explicação. |
| (c) Planejamento 422 | **PARCIAL** (erro genérico "Formulário incompleto") | Rota `/plano/gerar` (app.js:211) usa `mensagemDeFalha` genérica para 422; servidor tem `Form(...)` estrito → campo `edital_chave` vazio não nomeia o campo na tela. |
| (d) Deleção | **PASSA** | `hx-confirm` nomeia a questão exata. |
| (e) Top-K | **PASSA** | aviso literal "Top-K precisa ser pelo menos 1". |
| (f) Rascunho | **PASSA** | busca, Top-K, Professor preservados; limpos após envio OK. |

**Decisões do usuário via perguntas (18/12/2026):**

1. **(b) "Explicar + listar leitura (Recommended)"** — mensagem de sucesso da importação PDF explica que questões vêm sem gabarito → leitura, fora do "Responder"; nova seção "No acervo, sem gabarito (leitura)" em `/questoes` via `questoes listar --todas`. Praticar sem correção **deferido** para decisão pós-freeze (registrado neste ADR).
2. **Commit:** single selective commit após Fase 2 (script `/tmp/staging_seletivo.py` existe; preserva hunks do usuário em `cli.py`, `gui/main.py`, `tentativas.py`).
3. **Próximo passo:** A1-005 focado (itens a/b/c), passo 0 = limpar dados do site via UI do navegador (não console); GUI validada pelo operador primeiro.

**Fase 2 — implementação aprovada (18/12/2026, usuário: "Vamos executar"):**

| Item | Mudança | Arquivo(s) |
|---|---|---|
| **F2-a** Tour/trilha | `resumo` ganha `trilhas.total` via `listar_trilhas`; passo 1 do tour concluído se `concurso OR trilhas>0` | `cli.py` (cmd_resumo), `gui/main.py` (`_tour_primeiro_acesso`), `contests/trilhas.py` |
| **F2-b** PDF leitura | Sucesso do `importar-pdf` avisa "sem gabarito → leitura"; `/questoes` ganha seção "No acervo, sem gabarito (leitura)" alimentada por `listar --todas` filtrando `gabarito=None` + `fonte_arquivo` (marca PDF). Não toca seletores/`registrar_tentativa`/métricas. | `cli.py` (`cmd_questoes_importar_pdf`), `gui/main.py` (`questoes_page`), `templates/questoes.html` |
| **F2-c** Planejamento 422 | GUI valida `edital_chave` vazio antes do CLI → `_aviso_erro("Falta preencher: Edital (chave)…")`; app.js `mensagemDeFalha` parseia 422 `detail` (FastAPI: `loc=["body","campo"]`) → foca input, `aria-invalid`, mostra rótulo legível; remove "(404)" do jargão. | `gui/main.py` (`plano_gerar`), `static/app.js` (`mensagemDeFalha`), `templates/plano.html` |

**Testes Fase 2:**
- Tour com trilha: `_tour_primeiro_acesso` passo 1 `concluido=True` quando `trilhas.total>0` e sem edital.
- Leitura: `/questoes` renderiza seção só com questões PDF (`gabarito=None` + `fonte_arquivo`); JSON sem gabarito não aparece.
- Plano vazio: POST sem `edital_chave` → 400 GUI (não 422 CLI) com mensagem "Falta preencher: Edital (chave)".
- Suíte completa verde + ruff + `node --check`.

**Smoke em temp DB fresco (GUI 8020, `/tmp/opencode/athenai-p0/athenai.db`):**
- Trilha criada → tour "1 de 3"; material + tentativa → tour some; PDF importado → seção leitura aparece; plano sem edital → campo nomeado.

**Atualização docs (esta seção + PROJECT_STATUS.md).**

**Commit seletivo único (Fase 1 + Fase 2) — sem push.**

**Próximo:** A1-005 prompt focado (a/b/c), passo 0 = limpar site data via UI do navegador, validação do operador na GUI.

### 7.3 Rodada A1-005 (18/12/2026) — vereditos da validação guiada

**Ambiente:** GUI em `http://127.0.0.1:8020` (via `athenai gui --porta 8020`), banco temporário `/tmp/opencode/athenai-p0/athenai.db` recriado com `alembic upgrade head`; dados: template JSON importado (2 questões com gabarito), PDF `/tmp/opencode/questoes_enunciados.pdf` importado (2 questões sem gabarito), trilha "Trilha de revisão" criada.

**Vereditos:**

| Item | Veredito | Evidência |
|---|---|---|
| (a) Tour + trilha livre | **PASSA** | Dashboard mostra painel "Comece aqui" com "1 de 3 concluído(s)"; o passo "Diga seu objetivo" tem classe `is-concluido` (chip de check) — concluído porque `trilhas.total > 0` (F2-a). |
| (b) PDF: praticar sem gabarito | **PASSA** (seção leitura) | `/questoes` mostra a seção "No acervo, sem gabarito (leitura)" com as 2 questões do PDF, cada uma com badge "Sem gabarito"; elas NÃO aparecem no seletor "Responder Questão" (só as 2 questões com gabarito). |
| (c) Planejamento 422 | **PARCIAL** | Clicar "Gerar plano" com Edital (chave) vazio → na área de resultado aparece "Falta preencher: Edital (chave) — selecione ou digite a chave do edital." (POST sem edital_chave também retorna esse fragment). Porém o campo "Edital (chave)" não recebeu `aria-invalid="true"` nem ganhou foco (verificado no navegador: `aria_invalid=null`, `focused=false`). |

**Ocorrências:**

- **(b') RESOLVIDO** — a mensagem de sucesso de `questoes importar-pdf` agora inclui a nota "Nota: as questões importadas vêm sem gabarito (enunciados apenas) — fora do 'Responder'; para consulta, veja a seção 'No acervo, sem gabarito (leitura)' na página /questoes." (também corrigido um typo na chave `ignoradas_duplicatas` → `ignoradas_duplicadas` que crashava a mensagem).
- **(c') RESOLVIDO** — a rota `/plano/gerar` agora retorna 422 JSON (formato FastAPI); o `mensagemDeFalha` do `app.js` processa: mensagem 'Falta preencher: Edital (chave)', marca `aria-invalid='true'`, foca o input `#plano-edital` e remove a marcação na interação do usuário.

**Limitação do passo 0:** a limpeza de site data via `chrome://settings/clearBrowserData` não foi executável (navegação a chrome:// bloqueada pelas ferramentas); o navegador desta sessão não havia visitado a GUI antes, então o site data já estava limpo (estado fresco natural).
