# Propostas futuras — aprendizagem adaptativa e preparação para concursos

> **Status:** backlog proposto em 12/12/2026. Não implementado e sem autorização automática de execução.
>
> Este documento registra funcionalidades e princípios identificados na análise de repositórios externos. Não altera ADRs aceitos, não substitui o escopo de desenvolvimento ativo e não autoriza copiar código de terceiros. A implementação deverá ocorrer em lotes pequenos, depois da conclusão e auditoria do trabalho já em andamento.

## 1. Objetivo e relação com o AthenAI atual

Aproveitar ideias úteis de sistemas de preparação para concursos e estudo para fortalecer o AthenAI sem trocar sua arquitetura local-first, sua stack Python/FastAPI/HTMX/SQLite, o Knowledge Engine, o Model Gateway ou os serviços de domínio existentes.

**ADR-010 continua sendo a referência para o ciclo adaptativo.** As ideias desta proposta complementam a Etapa 3 e descrevem capacidades posteriores. Não criar um segundo planejador nem uma segunda fonte de verdade para sessões, tentativas, revisões ou progresso.

A implementação deve respeitar:
- regras de negócio determinísticas sempre que possível; usar LLM para interpretação e avaliação semântica, não para aritmética, identificação de gabarito ou alteração silenciosa de dados;
- proveniência explícita: questão oficial, questão importada, questão gerada por IA, material do usuário ou fonte externa;
- dados ausentes significam **desconhecido**, não domínio presumido, erro ou acerto;
- explicabilidade: recomendações exibem os fatores relevantes e a razão da escolha;
- preservação do histórico: atualização de edital, material ou método não apaga tentativas nem progresso;
- autoria e licença respeitadas, sem incorporar dependências ou frameworks só porque aparecem nos projetos analisados.

## 2. Capacidades propostas

### 2.1 Motor adaptativo baseado em evidências e próxima melhor atividade

**Referências conceituais:** StudyForge (planner, mastery e recommend) e meu-edital (allocation e performance).

Evoluir o ADR-010 para que a escolha da próxima atividade considere, quando houver evidência:
- peso da disciplina/assunto no edital e quantidade ou valor de questões;
- desempenho recente por assunto, com janela temporal configurável e amostra visível;
- tentativas, acertos, erros, repetição de erros e intervalo entre tentativas;
- retenção estimada pelo mecanismo de revisão existente;
- estado pedagógico e dificuldade registrada pelo estudante;
- assuntos não estudados, revisões vencidas e atividades interrompidas;
- data da prova, fase de preparação e tempo realmente disponível.

Criar uma operação de domínio equivalente a **“próxima melhor atividade”**, que retorne uma ação concreta (estudar, praticar, revisar, refazer erro ou simular), duração sugerida, assunto, razão e evidências utilizadas. Deve respeitar a disponibilidade declarada e não transformar tarefas perdidas em uma dívida infinita.

**Cuidados:** não copiar diretamente coeficientes, cortes ou fórmulas dos projetos. Calibrar com testes e dados do AthenAI. Exigir amostra mínima ou reduzir a confiança quando houver poucas tentativas. Não considerar leitura de aula como comprovação de domínio. Não atribuir domínio 0,5 quando não há dados. Questões oficiais e geradas por IA não devem ter o mesmo peso probatório por padrão. A saída deve indicar “dados insuficientes” quando necessário.

### 2.2 Sessão integrada de estudo

**Referência conceitual:** sessão contínua do StudyForge.

Oferecer uma sessão única, retomável, que intercale itens coerentes com a prioridade atual:
1. regra, explicação ou trecho de material curto, quando necessário;
2. questões oficiais/importadas ainda não respondidas;
3. questões geradas por IA, identificadas como tais e usadas como complemento;
4. cartões/revisões vencidos;
5. erros anteriores ainda não corrigidos por uma nova evidência;
6. questões de provas anteriores relacionadas ao assunto.

A sessão deve:
- ter tamanho e duração ajustáveis;
- respeitar disciplina/assunto escolhido ou seleção adaptativa;
- permitir pausar, retomar, concluir e abandonar sem falsificar progresso;
- registrar cada resposta no mesmo histórico de tentativas já usado pelo AthenAI;
- atualizar desempenho e recomendações sem duplicar registros;
- explicar por que cada item foi incluído;
- oferecer uma modalidade de reta final que priorize revisão, erros e provas anteriores, sem proibir conteúdos novos quando houver justificativa.

### 2.3 Simulados adaptativos e diagnóstico

**Referência conceitual:** modos do StudyForge.

Evoluir os simulados existentes para contemplar:
- diagnóstico inicial;
- simulado completo proporcional ao peso do edital;
- simulado por disciplina ou assunto;
- revisão de erros;
- foco adaptativo em pontos fracos;
- simulado de reta final, com maior aderência à banca e à composição da prova.

A distribuição deve ser determinística, respeitar o estoque disponível por assunto e nunca inventar questões oficiais. Ao faltar questão real, oferecer questões geradas como modalidade complementar, sem misturar sua origem ou suas métricas com as oficiais. Relatórios devem mostrar resultado geral, resultado por disciplina/assunto, tempo, itens em branco/anulados quando aplicável, evolução ao longo dos simulados e recomendações justificadas.

### 2.4 Professor fundamentado no conhecimento e no histórico do estudante

**Referências conceituais:** fluxo pedagógico do skill-professor-concurso-publico e organização de fontes da engenharia reversa de concursos.

O Professor deverá cruzar, conforme a pergunta:
- documentos e trechos recuperados pelo Knowledge Engine;
- legislação e fontes primárias cadastradas;
- questões reais/importadas relacionadas ao tópico;
- questões geradas, claramente identificadas;
- erros, dúvidas e dificuldades anteriores do estudante;
- edital e peso do assunto.

A resposta deverá distinguir o que veio de documentos, questões, memória de estudo e inferência do modelo. Quando houver fonte, indicar documento, página/trecho ou referência da questão. Se a busca não encontrar evidência suficiente, informar a lacuna e não apresentar teoria genérica como se viesse do acervo pessoal.

A mesma integração deve funcionar pela CLI e pela GUI. A geração de aula não pode ignorar o Knowledge Engine por um caminho de execução diferente. Questões reais podem servir como exemplos do estilo da banca, mas não devem ser reescritas como se fossem questões oficiais nem ter sua autoria/proveniência perdida.

### 2.5 Versionamento e reconciliação de editais

**Referência conceitual:** concurso-prep, diff_editais.py e reconciliar.py do repositório concursos.

Tratar uma nova publicação ou retificação como nova versão comparável, não como substituição destrutiva. O sistema deverá:
- comparar conteúdo programático e metadados por cargo;
- classificar itens como mantidos, novos, removidos ou alterados;
- sugerir correspondências mesmo com pequenas mudanças de redação ou nome;
- indicar confiança e correspondências ambíguas para revisão humana;
- mostrar impacto nas trilhas, planos, materiais e progresso;
- simular as alterações antes de aplicá-las;
- preservar a versão anterior, tentativas e sessões;
- manter vínculos históricos dos tópicos equivalentes e registrar a origem da reconciliação.

Não remover, renomear ou fundir tópicos automaticamente quando a equivalência for incerta. A aplicação deve ser transacional, auditável e reversível quando tecnicamente possível. Compatibilizar com as regras já existentes em ADR-006 e ADR-010.

### 2.6 Aferição do material contra provas reais

**Referência conceitual:** concurso-afere.

Criar uma ferramenta de auditoria que responda: **“o material disponível no Knowledge Engine é suficiente para resolver questões reais desta prova?”**

Fluxo proposto:
1. código determinístico identifica prova, caderno, cargo, questões, alternativas e gabarito oficial;
2. valida a correspondência entre prova e gabarito e sinaliza anuladas ou dúvidas;
3. relaciona questão, disciplina e tópico, registrando incerteza;
4. recupera os trechos de conhecimento potencialmente relevantes;
5. prepara uma avaliação estruturada por questão;
6. o Professor/LLM avalia se o material contém os conceitos necessários, apontando evidências e lacunas;
7. validador rejeita avaliações incompletas, sem fonte ou com inconsistências;
8. relatório apresenta cobertura por assunto, profundidade, questões não respondíveis e ações corretivas.

O LLM não define gabarito, não inventa nota e não substitui validação determinística. Questões ambíguas ou mapeamentos incertos devem ficar pendentes de revisão humana. Incluir ressalva metodológica quando o material e a prova derivam do mesmo edital: coincidência de tópicos não prova profundidade suficiente.

### 2.7 Estratégias de estudo configuráveis e análise de erros

**Referência conceitual:** engenharia-reversa-concursos.

Oferecer estratégias pedagógicas opcionais, não uma metodologia obrigatória para todos os usuários ou disciplinas. Uma estratégia orientada a provas objetivas pode propor:
- contato teórico inicial curto para familiarização;
- prática com questões da banca e do nível pretendido;
- correção ativa após cada tentativa;
- classificação da causa do erro (lacuna conceitual, interpretação, distração, desconhecimento de regra, chute ou outra categoria justificável);
- registro do conceito decisivo e da fonte de correção;
- criação sugerida de flashcard a partir do erro;
- repetição posterior da questão ou de questão equivalente.

O estudante deve revisar e aceitar cartões e classificações sugeridos. Não converter automaticamente toda questão errada em cartão; evitar cartões redundantes ou que ocultem contexto. Manter estratégias alternativas para aprendizagem conceitual, disciplinas universitárias e conteúdos que exigem resolução longa.

### 2.8 Check-ins, disponibilidade real e indicadores de progresso

**Referência conceitual:** concurso-planeja.

Permitir check-ins leves por período para atualizar:
- minutos disponíveis por dia;
- rotina e dias de estudo;
- o que foi efetivamente concluído no plano anterior;
- tópicos que ficaram difíceis;
- mudanças de prioridade ou data de prova.

O planejamento deve usar o tempo real disponível, acomodar rotina variável e replanejar o que não foi feito sem tratar toda pendência como atraso acumulado. Exibir indicadores por assunto e disciplina: tentativas, acertos, taxa recente, número de amostras, minutos, última atividade, revisões pendentes e confiança da estimativa. Preservar dados brutos para permitir recalcular indicadores.

### 2.9 Avaliação de FSRS e interoperabilidade com Anki

**Referência conceitual:** StudyForge/FSRS e engenharia-reversa-concursos/Anki.

Avaliar tecnicamente FSRS e interoperabilidade de importação/exportação com Anki, mas sem substituir automaticamente o mecanismo SM-2 existente. A decisão deve comparar qualidade de agendamento, migração do histórico, custo de manutenção, compatibilidade com cartões já existentes e consistência das revisões do ciclo. Evitar dois agendadores concorrentes para o mesmo cartão. Qualquer migração exige plano, teste com cópia de dados, preservação do histórico e opção de retorno.

## 3. Sequência proposta de implementação

Esta sequência é uma recomendação de dependências, não autorização para começar. O trabalho atualmente em execução no repositório deve ser concluído, revisado e validado primeiro.

| Ordem | Lote futuro | Resultado esperado | Dependências principais |
|---|---|---|---|
| 0 | Concluir e auditar o escopo ativo | Base atual estável; divergências de documentação e GUI resolvidas | Prompt de implementação já em execução |
| 1 | Motor adaptativo e próxima melhor atividade | Etapa 3 do ADR-010 completa com evidência, incerteza e justificativas | Dados de tentativas/proveniência, ciclo atual |
| 2 | Sessão integrada e simulados adaptativos | Uma jornada retomável que alimenta o histórico único | Lote 1 e fluxos de questões/simulados |
| 3 | Professor fundamentado | Respostas apoiadas por documentos, questões e erros com proveniência | Knowledge Engine, importador e tentativas consistentes |
| 4 | Versionamento/reconciliação de editais | Comparação e atualização segura sem perda de histórico | IDs/relacionamentos estáveis, trilhas e ciclo |
| 5 | Aferição do material contra provas | Relatório confiável de cobertura e profundidade, com revisão humana | Provas/gabaritos confiáveis, Knowledge Engine e Professor |
| 6 | Check-ins, estratégia pedagógica e indicadores | Adaptação à rotina e estratégias selecionáveis | Lotes 1–3 e métricas estáveis |
| 7 | Avaliar FSRS/Anki | Decisão baseada em benchmark e migração segura, se houver ganho | Histórico de cartões e revisões consistente |

**Não juntar todos os lotes em uma única execução de código.** Cada lote deverá ter especificação/critério de aceite, auditoria de código existente, implementação incremental, testes unitários e de integração com banco temporário, validação da GUI e atualização documental antes de avançar.

## 4. Regras de implementação e aceite

- Reutilizar os modelos, serviços, CLI, GUI e Model Gateway do AthenAI. Antes de criar tabela, serviço ou tela, verificar se já existe equivalente.
- O planejador e o motor adaptativo devem ser determinísticos e testáveis; o LLM não escolhe arbitrariamente prioridades numéricas.
- Guardar proveniência, versão, amostra e fonte de cada evidência; nunca misturar questão oficial e gerada sem distinção visível.
- Não transformar ausência de dados em domínio presumido. Mostrar amostra e incerteza.
- Recomendações precisam explicar os fatores que contribuíram para a decisão e permitir auditoria.
- Operações de reconciliação devem oferecer simulação/dry-run, confirmação humana para conflitos e preservação de histórico.
- Testar cenários sem dados, amostras pequenas, questões anuladas, gabarito ausente, duplicidade de importação, retificação, tópicos renomeados, rotina variável, prova próxima e banco sem questões suficientes.
- Não instalar novos frameworks, serviços residentes, bancos ou dependências pesadas sem prova de necessidade e compatibilidade com o hardware-alvo.
- Não copiar código, prompts, textos ou materiais de terceiros antes de conferir licença, atribuição e compatibilidade. Preferir reimplementação independente das ideias.

## 5. Repositórios analisados e limites de reutilização

A análise foi exploratória e concentrou-se nos arquivos citados; não constitui auditoria completa nem comprova que todos os recursos anunciados estejam funcionando em produção.

| Repositório | Partes examinadas / inspiração | Licença observada | Orientação |
|---|---|---|---|
| [StudyForge](https://github.com/lucas312132/StudyForge) | learning/planner.ts, mastery.ts, recommend.ts, session.ts, simulado.ts, srs.ts, edital/analyze.ts | MIT | Referência forte para lógica de planejamento, domínio, sessão e simulados. Atribuir e preservar licença se algum código for copiado; preferir adaptar a lógica à arquitetura AthenAI. |
| [concursos](https://github.com/sebagonella/concursos) | concurso-planeja, concurso-prep, diff_editais.py, reconciliar.py e concurso-afere | MIT | Referência forte para check-ins, planejamento, versionamento e aferição. Preservar avisos e licença caso reutilize trechos de código. |
| [engenharia-reversa-concursos](https://github.com/thalleskayke6/engenharia-reversa-concursos) | protocolo de três camadas, correção ativa, análise de erros e Anki | CC BY 4.0 | A sistematização atribui o método a Valter Rodrigues. Se o texto/método for adaptado diretamente, creditar a autoria, linkar a fonte e indicar mudanças. |
| [skill-professor-concurso-publico](https://github.com/thalleskayke6/skill-professor-concurso-publico) | organização do fluxo entre fontes, NotebookLM, Obsidian e questões | Licença não comercial própria | **Não incorporar** scripts, prompts, conteúdo, sínteses ou derivados ao AthenAI. Usar apenas a ideia geral de cruzar fontes e criar implementação original; verificar licença antes de qualquer reutilização. |
| [meu-edital](https://github.com/diegorezm/meu-edital) | cycle.ts, allocation.ts, performance.ts e reviews.ts | FSL-1.1-ALv2 | Licença contém restrição de uso concorrente. Não copiar código ou criar derivado; usar somente como referência conceitual, sujeito a revisão jurídica se a intenção mudar. |
| [QuestoesDeConcursoBot](https://github.com/GabrielRF/QuestoesDeConcursoBot) | organização de questões por banca/concurso/matéria e alternativas | GPL-3.0 | Não copiar código para o AthenAI sem avaliar as obrigações copyleft na distribuição. Aproveitar apenas a necessidade funcional e desenhar schema próprio. |

### Princípio de proveniência das referências

As referências acima servem para localizar as ideias e arquivos consultados. A descrição de uma funcionalidade não significa que o AthenAI deva reproduzir o comportamento exato, os parâmetros ou as limitações do projeto de origem. Decisões finais dependem de testes com o código e os dados do próprio AthenAI.

## 6. Critério global de conclusão

Uma capacidade só poderá ser marcada como concluída quando estiver **implementada, testada, integrada aos fluxos reais, validada na GUI quando aplicável e documentada**. Código isolado, teste unitário isolado ou item no roadmap não equivalem a funcionalidade concluída.
