# AthenAI — regras do agente

Este repositório usa **`GEMINI.md`** como especificação permanente do produto e **`AGENTS.md`** como complemento operacional para agentes de desenvolvimento.

## 1. Leitura obrigatória no início da sessão

Antes de executar qualquer tarefa:

1. Leia `GEMINI.md` integralmente.
2. Leia `docs/PROJECT_STATUS.md`.
3. Leia o ADR relacionado à tarefa e confirme seu status.
4. Inspecione o estado real do Git: branch, HEAD, alterações rastreadas, arquivos não rastreados e diferenças em relação ao remoto.
5. Confirme em três linhas: tarefa, critério de pronto (cenários de aceitação) e limites do escopo.

**Política de ADR:**

- **Aprovado:** implementar somente o escopo e a etapa autorizados, respeitando dependências e critérios de aceitação.
- **Proposto:** pode ler, revisar, criticar e documentar; não implementar.
- **Rejeitado, substituído ou obsoleto:** não implementar sem orientação atual do usuário.
- Se o status, a aprovação ou a etapa autorizada forem ambíguos, parar e perguntar.

A documentação não substitui a inspeção do código, dos testes, das migrations e do Git. Se houver divergência, registrar a divergência e não presumir que o documento está correto.

Idioma de trabalho: português do Brasil.

## 2. Autonomia operacional autorizada

O usuário autorizou que o agente execute trabalho rotineiro **dentro de um ADR aprovado**, sem pedir confirmação a cada operação técnica necessária.

O agente PODE:

- Implementar etapas de ADR aprovado, em ordem, sem antecipar etapas futuras.
- Criar e executar testes; corrigir defeitos introduzidos pela própria tarefa; refatorar somente o necessário dentro do escopo.
- Executar comandos de leitura, diagnóstico, medição, testes, lint e análise Git.
- Usar o Model Gateway em testes com mock. Chamadas reais somente dentro da cota gratuita e das políticas já autorizadas.
- Criar migrations Alembic aditivas previstas no ADR aprovado, com `downgrade` e testes em bancos temporários.
- Atualizar documentação de estado e uso quando houver mudança real.
- Fazer **um commit por etapa concluída** e enviar a branch de trabalho ao remoto, desde que todas as condições abaixo sejam atendidas.

### 2.1 Condições obrigatórias para commit e push

Commit e push estão autorizados somente para uma etapa de ADR aprovada ou correção explicitamente solicitada, e exigem:

1. Confirmar repositório, branch atual e remoto de destino.
2. Revisar o diff completo e verificar que cada arquivo pertence à tarefa.
3. Não incluir alterações preexistentes do usuário, arquivos não relacionados ou artefatos gerados sem justificativa.
4. Não incluir `.env`, tokens, chaves, credenciais, bancos de dados reais, backups, dados pessoais ou outros segredos.
5. Rodar os testes e verificações exigidos para a etapa; não commitar como concluída uma etapa com falhas não explicadas.
6. Usar mensagem em português no formato `tipo(módulo): resumo`, referenciando o ADR quando aplicável. Exemplo: `feat(ciclo): ADR-010 etapa 2 — estados pedagógicos`.
7. Fazer push somente da branch de trabalho correspondente. **Não fazer push direto para `main`**, nem mesclar ou abrir/mesclar PR automaticamente.
8. Nunca usar force-push, rebase de commits publicados, reset destrutivo ou reescrita de histórico.
9. Se o push falhar por divergência, conflito ou mudança remota, parar, inspecionar e relatar; não sobrescrever o remoto.

Se qualquer condição não puder ser verificada, não fazer commit/push. Preservar as alterações e explicar o bloqueio.

## 3. Quando parar e pedir aprovação

Parar, explicar brevemente e aguardar instrução do usuário nos seguintes casos:

1. **Escopo:** funcionalidade fora de ADR aprovado, novo ADR para aprovação, mudança de prioridade ou qualquer item que falhe no teste de utilidade do GEMINI.md.
2. **Dados:** excluir arquivos, tabelas ou registros do usuário; executar migration destrutiva; alterar o banco pessoal real; restaurar backup sobre dados atuais; ou executar operação com risco de perda de dados.
3. **Metas e decisões pessoais:** trocar concurso-alvo, alterar metas, compromissos ou datas de prova.
4. **Dependências:** adicionar biblioteca, serviço, framework ou provedor; trocar versão com impacto de API; ou alterar a arquitetura aprovada.
5. **Privacidade e serviços externos:** compartilhar dados com serviço externo, ampliar dados enviados a LLM, habilitar integração cloud, enviar mensagem real pelo Telegram ou conectar nova conta.
6. **Segredos e acesso:** ler, alterar, exibir ou transmitir `.env`, chaves, tokens, credenciais e permissões.
7. **Políticas e governança:** alterar `GEMINI.md`, `AGENTS.md`, regras de autonomia, políticas de privacidade, auditoria ou permissões. O agente pode preparar uma proposta, mas não modifica esses arquivos sem instrução explícita e atual do usuário. Esta regra não impede a execução de uma alteração pontual que o próprio usuário tenha solicitado expressamente.
8. **Git publicado:** force-push, rebase de commits publicados, apagar branches, alterar proteção de branch, mesclar PR ou publicar diretamente em `main`.
9. **Congelamento:** após **20/12/2026**, não iniciar funcionalidades novas sem autorização expressa do usuário. Correções, estabilidade, documentação e conteúdo continuam permitidos, respeitando o GEMINI.md.

A autorização para desenvolver ou publicar código não concede autonomia ao produto AthenAI. Os níveis de autonomia do produto continuam sendo os definidos no GEMINI.md e nos ADRs aprovados.

## 4. Dados, migrations e integridade

- Nunca executar migrations de teste contra `storage/athenai.db` ou outro banco pessoal real.
- Testes de migration devem usar bancos temporários e cobrir upgrade, downgrade, dados legados, integridade e chaves estrangeiras.
- Antes de criar migration, inspecionar toda a cadeia Alembic real, incluindo migrations não rastreadas e alterações locais. Nunca presumir número ou `down_revision`.
- Migration aditiva não é automaticamente segura: avaliar defaults, backfills, estados de registros antigos, índices e efeitos sobre dados existentes.
- Não executar `alembic upgrade head` no banco pessoal como parte de testes ou de uma execução automatizada.
- Não usar `git reset --hard`, `git clean`, stash automático ou comandos equivalentes que possam descartar trabalho.
- Preservar alterações preexistentes. Se não for possível separar com segurança as alterações da tarefa, parar antes de modificar ou commitar.

## 5. Verificação e encerramento da sessão

Uma sessão corresponde a **uma etapa de ADR** ou **um defeito específico**. Não aproveitar a sessão para antecipar etapas ou refatorar áreas não relacionadas.

Antes de encerrar:

1. Executar os testes relevantes durante o desenvolvimento.
2. Para concluir uma etapa de implementação, executar a suíte completa e o linter configurado, quando disponíveis. Se uma verificação não existir ou não puder rodar, declarar isso explicitamente.
3. Validar os fluxos funcionais afetados, não apenas testes unitários. Para mudanças de GUI, verificar renderização, navegação e os fluxos reais afetados; registrar limitações quando não houver navegador disponível.
4. Revisar `git diff`, `git status` e os arquivos não rastreados.
5. Atualizar `docs/PROJECT_STATUS.md` quando o estado do projeto realmente mudar, registrando entregas com evidências, testes/comandos, pendências, riscos e próxima tarefa.
6. Fazer commit e push da branch somente conforme a seção 2.1.
7. Encerrar com três linhas: o que foi entregue, como foi verificado e qual é a próxima tarefa recomendada.

Para tarefas exclusivamente documentais, não executar testes de código sem relação com a alteração apenas por formalidade; validar links, referências, consistência e formatação, e explicar o que não se aplica.

## 6. Regras de parada por falha ou risco

- Se o mesmo teste continuar falhando pela mesma causa após **duas tentativas de correção**, parar. Relatar a causa provável, o que foi tentado e as opções restantes; não insistir às cegas.
- Se a execução ameaçar a máquina (RAM criticamente baixa, swap saturado, disco insuficiente ou processo sem progresso), interromper o processo pesado de forma segura e relatar.
- Medir o consumo antes de introduzir qualquer serviço residente ou processo contínuo.
- Se uma instrução atual do usuário conflitar com um ADR aprovado ou com o GEMINI.md, apontar o conflito antes de agir, aplicando a ordem de precedência definida no GEMINI.md.
- Não declarar sucesso sem evidência verificável. Diferenciar implementado, testado, validado visualmente e publicado.

## 7. Prioridade: colocar o AthenAI em uso real

Enquanto o AthenAI não estiver sendo utilizado de ponta a ponta no cotidiano, tarefas que destravem o uso real têm prioridade sobre novas funcionalidades.

A validação de uso real deve avançar, conforme os módulos e integrações efetivamente disponíveis, por estes fluxos:

- conversar com o Professor usando materiais reais;
- perguntar sobre documentos e editais e verificar citações/cobertura da extração;
- criar e executar uma trilha sem exigir que o usuário descubra IDs técnicos;
- resolver questões e acompanhar resultados;
- iniciar, executar e retomar o ciclo de estudos;
- validar uma chamada real ao LLM pelo gateway dentro da cota autorizada;
- configurar e testar o vault do Obsidian e os alertas do Telegram quando o usuário fornecer/configurar os dados necessários.

A semana de uso real é um objetivo de validação e priorização, não um bloqueio para corrigir defeitos que impedem o próprio uso. Não declarar um fluxo validado apenas porque os testes automatizados passaram.

## 8. Separação entre agente de desenvolvimento e autonomia do produto

Estas regras tratam exclusivamente do agente que desenvolve o repositório.

Elas **não** autorizam o AthenAI em execução a alterar metas, escolher concursos, modificar políticas, compartilhar dados, executar ações de nível 2/3 ou operar fora das permissões do usuário. A autonomia do produto permanece subordinada ao GEMINI.md e aos ADRs aprovados.

Um ADR com status **Proposto** — incluindo o ADR-011 enquanto permanecer nesse estado — não autoriza implementação.
