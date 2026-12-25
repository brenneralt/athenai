# PLANO de pendências — AthenIA (23/12/2026)

Checklist com arquivos exatos e o que fazer em cada um.

## A. Diagnóstico QConcursos-style (executado em 23/12/2026)

- [x] `/diagnostico` sem campos de sessão/item: botão **Começar** ou **Continuar de onde parei**.
- [x] Tela única por questão com enunciado, alternativas completas clicáveis e contador automático.
- [x] Confiança opcional persistida em `diagnostic_item.confianca`: chutei/acho/certeza.
- [x] Botões Responder, Pular e Próxima; conclusão automática na última questão.
- [x] Resultado por disciplina e assunto; diagnóstico concluído recalcula domínio/prioridade dos tópicos.
- [x] Partial compartilhado `_questao_tela.html` usado por Diagnóstico, Questões e Simulados.
- [x] Migration aditiva `0033_diagnostic_item_confianca` criada e testada em banco temporário.
- [x] Aplicar `0033` ao banco real somente após backup e autorização separada.
- [x] Aplicar `0034_diagnostic_item_attempt` ao banco real (backup novo em
      `~/athenai-preservacao-2026-12-25/athenai-pre0034.db` + autorização
      expressa) e rodar `reconciliar_diagnostico_para_tentativas` na
      sessão #1 (5 tentativas IDs 14–18, idempotente). Casamento
      assunto→competência ("Porcentagem"/"Probabilidade condicional")
      segue pendente.
- [x] Corrigir continuidade quando há sessão vazia mais recente.
- [ ] Validar visualmente a resolução completa das 5 questões no navegador.
- [ ] Commitar e publicar esta etapa na branch de trabalho.

## B. Menu lateral (já concluído)


- [x] `tests/unit/test_gui_estudar.py` (~linha 227, `test_menu_sem_item_novo`):
      o teste exige `/estudar` FORA da sidebar, contrato que mudou. Renomear
      para `test_menu_marca_estudar_ativo`, remover a asserção
      `'href="/estudar"' not in ...` e afirmar que o link existe e fica ativo
      (`aria-current="page"`) na página `/estudar`.
- [x] `src/athenai/gui/templates/base.html` (lista `itens`, linhas 36–49):
      revisar os itens `('estudar', '/estudar', 'bi-play-circle', 'Estudar')` e
      `('diagnostico', '/diagnostico', 'bi-bullseye', 'Diagnóstico')` na ordem
      Dashboard → Professor → Professores → Simulados → Questões → Estudar →
      Diagnóstico → Ciclo → Foco → Coordenador → Planejamento → Conhecimento →
      Editais e Trilhas → Configuração.
- [x] `tests/unit/test_gui.py` (`ORDEM_MENU`, linha 50): manter `/estudar` e
      `/diagnostico` na ordem exata do template (teste `test_ordem_do_menu`).
- [x] Verificação e publicação: `.venv/bin/python -m pytest tests/unit/test_gui.py
      tests/unit/test_gui_estudar.py -q`; depois suíte completa e
      `.venv/bin/ruff check src tests migrations`; commit
      `fix(gui): menu lateral inclui Estudar e Diagnóstico` e push.

## B. Uso real imediato (depende do usuário; sem código)

- [ ] Responder o diagnóstico da sessão #1 (5 itens de Matemática):
      GUI `/diagnostico` → sessão 1, item 1; ou
      `.venv/bin/athenai diagnostico ibge-03-2026 --continuar 1`.
- [ ] Iniciar o primeiro bloco do ciclo IBGE: GUI `/estudar` (ou
      `athenai ciclo bloco-iniciar`).

## C. Provas de Probabilidade (aguardando o usuário enviar)

- [ ] Importar os enunciados primeiro numa CÓPIA
      (`ATHENAI_DB_PATH=/tmp/opencode/audit/prova.db`), validar, depois no real:
      `athenai questoes importar-pdf <pdf> --disciplina "Probabilidade e Estatística"`
      (sem gabarito) ou `athenai questoes importar <json> --academica` (com gabarito).
- [ ] Registrar as respostas do usuário como tentativas (sem código novo):
      `athenai questoes responder <id> <resposta> --assistencia ...`.
- [ ] Anotar as dificuldades reportadas: GUI `/estudar` ou
      `athenai ciclo dificuldade --motivo "..."` (grava `StudyDifficulty` e
      intervenção `orientacao` em `src/athenai/contests/ciclo.py::registrar_dificuldade`).
- [ ] Popular competências de Probabilidade e pedir aprovação antes de validar:
      `src/athenai/questions/integracao_memoria.py::popular_conceitos_competencias`
      (hoje deriva de tópicos de edital; para material acadêmico sem edital,
      avaliar fonte por disciplina/assunto do documento) →
      `athenai conhecimento validar-competencias` somente após o usuário aprovar.
- [ ] Gerar e ler a análise: `athenai questoes desempenho` e Professor com
      `--disciplina "Probabilidade e Estatística"`.

## D. Listas de exercícios (o usuário ainda não as tem)

- [ ] Importar como questões acadêmicas quando existirem:
      `athenai questoes importar <json> --academica`
      (validação em `src/athenai/questions/importador.py`).

## E. Conteúdo não ingerível (materiais já enviados)

- [ ] Vídeos (102 arquivos, 27 GB): decidir transcrição automática (exigiria
      dependência nova) ou legenda manual `.srt`; hoje
      `src/athenai/knowledge/ingestion.py` aceita só PDF/TXT/MD.
- [ ] Notebooks `.ipynb` e planilhas `.csv`: decidir conversão para texto/MD
      (utilitário de conversão) antes de importar ao Knowledge Engine.

## F. ADR-015 e ADR-014 (etapas futuras)

- [ ] Etapas 5 (leituras por modalidade) e 6 (capacidade entre jornadas) do
      `docs/decisions/ADR-015-jornadas-de-aprendizagem.md`: documentar e
      implementar quando autorizadas.
- [ ] `docs/decisions/ADR-014-jornada-academica.md` Decisões 3–4 seguem
      propostas — só implementar com aprovação expressa do usuário.

## G. Integrações opcionais

- [ ] Vault Obsidian: `vault_config.caminho` está NULL no banco real;
      configurar em `/config` da GUI ou `athenai vault` se quiser exportar.
- [ ] Telegram: preencher `TELEGRAM_BOT_TOKEN`/`TELEGRAM_CHAT_ID` no `.env`
      se quiser alertas.

## H. Operação e riscos

- [ ] HD externo NTFS + WAL: não desconectar durante o uso; backups externos
      em `~/athenai-preservacao-2026-12-22/` já existem (pré-0030/0031/0032,
      pré-conhecimento, pré-IBGE, pré-ciclo...).
- [ ] `.env` com permissão 777 no NTFS: decidir mover o projeto para um
      filesystem POSIX se quiser permissões restritas de verdade.
