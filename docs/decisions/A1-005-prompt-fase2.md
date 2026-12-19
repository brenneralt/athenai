# A1-005 — Prompt focado (itens a/b/c), Fase 2

## Contexto
A1-004 identificou 3 itens parcialmente/residualmente pendentes que dependem de ajustes finos em F2-a/F2-b/F2-c. Este prompt visa validar esses ajustes com o operador via GUI, depois de limpar dados do site (step 0).

## Itens a/b/c

### (a) Tour + trilha livre (F2-a)
- **Problema**: `_tour_primeiro_acesso` (gui/main.py) passo 1 só checa `concurso` (PreparationPlan), nunca `trilhas` (`CargoTrack`). Trilha livre não marca passo 1 como concluído → tour mostra "1 de 3" em vez de "2 de 3".
- **O que testar**: Criar uma trilha livre (sem edital) e verificar se o tour passo 1 fica concluído (`trilhas.total > 0`). O tour deve mostrar "1 de 3" ou avançar corretamente.
- **Aceite**: O tour passo 1 está concluído quando `conc is not None or trilhas > 0`.

### (b) PDF: praticar sem gabarito (F2-b)
- **Problema**: `cmd_questoes_listar` filtra `gabarito.is_not(None)` quando `--todas` não é passado → questões de PDF (sempre `gabarito=None`) ocultadas sem explicação na seção `/questoes`.
- **O que testar**: Importar um PDF de questões (sem gabarito), ir à página `/questoes`, e verificar:
  1. A nova seção "No acervo, sem gabarito (leitura)" aparece com as questões importadas.
  2. As questões aparecem com a label "Sem gabarito" e a descrição "Questões importadas de PDF (enunciados sem gabarito). Não aparecem em 'Responder Questão' nem nas métricas. Use para leitura e revisão do enunciado."
  3. As questões NÃO aparecem no seletor "Responder Questão" nem nas métricas de desempenho.
- **Aceite**: Seção "leitura" visível; questões sem gabarito não vão para responder/métricas; mensagem de sucesso do importar-pdf explica "sem gabarito → leitura".

### (c) Planejamento 422 (F2-c)
- **Problema**: Rota `/plano/gerar` usa `Form(...)` estrito para `edital_chave` → campo vazio retorna 422 com mensagem genérica "Formulário incompleto", não nomeia o campo na tela.
- **O que testar**: Acessar a página `/plano`, clicar em "Gerar plano semanal" sem preencher "Edital (chave)", e verificar:
  1. A mensagem de erro é "Falta preencher: Edital (chave) — selecione ou digite a chave do edital." (mensagem amigável, campo nomeado).
  2. O campo recebe `aria-invalid="true"`.
  3. O foco vai para o campo "Edital (chave)".
- **Aceite**: Mensagem clara nomeando o campo; campo com `aria-invalid`; foco automático.

## Step 0 — Limpar dados do site via UI do navegador (não console)
**Importante**: Dados anteriores (especialmente `athenai:tour:oculto` do A1-003) podem persistir no localStorage e causar comportamento inconsistente.

### Procedimento
1. No navegador, abrir `chrome://settings/clearBrowserData` (ou equivalente em seu navegador).
2. Selecionar "Todo o tempo" no período.
3. Marcar:
   - "Cookies e outros dados de sites auxiliares"
   - "Imagens e arquivos em cache"
4. Clicar em "Limpar dados".
5. **Não** usar `console.log` ou `localStorage.clear()` via DevTools console nesta etapa — a limpeza deve ser feita pela UI.
6. Reiniciar o servidor GUI (`pkill -f athenai gui; cd athenai && ATHENAI_DB_PATH=/tmp/opencode/athenai-p0/athenai.db .venv/bin/python -m athenai.gui.main --host 127.0.0.1 --porta 8020 &`).
7. Acessar http://127.0.0.1:8020/ e verificar se o tour "Comece aqui" aparece do zero (estado fresco).

## Validação pelo operador (GUI first)
Após o step 0, o operador deve:

1. **Validar item (a)**: Verificar o tour com trilha livre. O tour deve reconhecer trilhas como progresso. Anotar se o passo 1 está concluído corretamente.
2. **Validar item (b)**: Importar o PDF de teste em `/tmp/opencode/questoes_teste.pdf` e verificar a seção "No acervo, sem gabarito (leitura)" na página /questoes. Confirmar que as questões aparecem com o rótulo adequado e não aparecem no seletor de resposta.
3. **Validar item (c)**: Ir à página /plano, tentar gerar um plano sem edital, e confirmar a mensagem "Falta preencher: Edital (chave) — selecione ou digite a chave do edital." com foco no campo e `aria-invalid`.

## Critério de pronto
- Os 3 itens (a/b/c) são validados manualmente pelo operador via GUI após a limpeza do site.
- Eventuais falhas são documentadas como occurrences no formato padrão.
- Após validação bem-sucedida, A1-005 pode ser arquivado como concluído.

## Próxima etapa
Após aprovação do operador, este prompt pode ser arquivado. A próxima tarefa após A1-005 é a execução de cenários de uso real (UREAL-001 @B1, CREAL-001 @B2), dependendo do fornecimento de PDFs públicos e da data da prova-profutura.
## Resultados da validação (18/12/2026)

Validação executada com GUI em `http://127.0.0.1:8020`, banco temporário `/tmp/opencode/athenai-p0/athenai.db` recriado com migrations e dados: template JSON (2 questões com gabarito), PDF `/tmp/opencode/questoes_enunciados.pdf` (2 questões sem gabarito) e trilha "Trilha de revisão".

1. **(a) Tour + trilha livre — PASS.** Dashboard mostra painel "Comece aqui" com "1 de 3 concluído(s)"; o passo "Diga seu objetivo" tem classe `is-concluido` (chip de check) — concluído porque `trilhas.total > 0`.
2. **(b) PDF: seção leitura — PASS.** `/questoes` mostra a seção "No acervo, sem gabarito (leitura)" com as 2 questões do PDF (badge "Sem gabarito"); elas NÃO aparecem no seletor "Responder Questão".
3. **(c) Planejamento 422 — PASS.** Com Edital (chave) vazio, clicar "Gerar plano" mostra "Falta preencher: Edital (chave) — selecione ou digite a chave do edital." no resultado. E o campo recebe `aria-invalid="true"` e ganha foco via `mensagemDeFalha` do `app.js`.

**Ocorrências:**
- (b') RESOLVIDO — a mensagem de sucesso de `questoes importar-pdf` agora inclui a nota "Nota: as questões importadas vêm sem gabarito (enunciados apenas) — fora do 'Responder'; para consulta, veja a seção 'No acervo, sem gabarito (leitura)' na página /questoes."
- (c') RESOLVIDO — a rota `/plano/gerar` agora retorna 422 JSON (formato FastAPI); o `mensagemDeFalha` do `app.js` processa: mensagem 'Falta preencher: Edital (chave)', marca `aria-invalid='true'`, foca o input `#plano-edital` e remove a marcação na interação do usuário.

**Passo 0:** não executável (navegação a chrome:// bloqueada); estado de site data já estava limpo (navegador não havia visitado a GUI antes).
