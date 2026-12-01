# Integração AthenAI ↔ Concursando

> **Status:** roadmap documentado em 01/12/2026; sincronização e conectores ainda não implementados.
>
> **Importante:** este documento registra uma direção técnica para avaliação e evolução incremental. Não autoriza implementar automaticamente todas as etapas nem altera por si só o ADR-003.

## 1. Objetivo

Permitir que o AthenAI use o catálogo e, futuramente, os recursos complementares do Concursando sem fundir os dois projetos, duplicar suas responsabilidades ou perder dados.

Repositórios:
- Concursando: https://github.com/brenneralt/Concursando
- AthenAI: repositório pessoal privado.

## 2. Responsabilidades

### Concursando — catálogo e biblioteca compartilhada

É a fonte canônica de:
- catálogo compartilhado de questões;
- assuntos e taxonomia pública;
- recursos complementares aprovados (vídeos, documentos, aulas e links), quando a biblioteca for implementada;
- metadados de proveniência, autoria, licença, visibilidade e aprovação desses recursos.

O Concursando continua funcional sem o AthenAI.

### AthenAI — ambiente pessoal de estudo e inteligência

É a fonte canônica de:
- tentativas, acertos/erros, causas de erro e revisões pessoais;
- simulados e planejamento individual;
- conversas com o Professor;
- documentos pessoais e indexação local no Knowledge Engine;
- notas, contexto e observações privadas do usuário.

Essas informações não são sincronizadas de volta ao Concursando neste desenho.

### Direção de dados inicial

**Concursando → AthenAI, somente leitura.**

Não implementar sincronização bidirecional de questões, progresso, conversas ou documentos privados. Uma necessidade futura de enviar contribuições do AthenAI ao Concursando exige fluxo separado, consentimento e revisão de acesso.

## 3. Estado atual verificado

### Concursando

- Frontend React + Vite publicado no GitHub Pages.
- Catálogo mantido em `data/questoes.json`; o build o copia para `public/dados/questoes.json`.
- O arquivo `materiais.json` é opcional e, quando existe, também é publicado em `public/dados/`.
- O catálogo tem um identificador próprio por questão e campos como banca, ano, órgão, cargo, nível, disciplina, assunto, enunciado, alternativas, gabarito, anulação e `material_id`.
- O Supabase atual armazena autenticação, perfis e progresso; a biblioteca comunitária descrita em [sua visão de produto](https://github.com/brenneralt/Concursando/blob/main/docs/visao-produto-biblioteca-conhecimento.md) ainda é roadmap, não deve ser tratada como recurso implementado.
- O catálogo é grande (aproximadamente 24 MB no JSON versionado observado em 01/12/2026), então a sincronização deve evitar downloads repetidos desnecessários.

### AthenAI

- Possui importador JSON por arquivo em `src/athenai/questions/importador.py`.
- O modelo `Question` atual não representa todos os campos do Concursando: alternativas, anulação e ID de origem não são preservados integralmente pelo importador atual.
- O Knowledge Engine importa documentos PDF, TXT e Markdown e indexa trechos com FTS5.
- O modelo `Document` não tem hoje uma relação direta genérica com questões ou recursos do Concursando.
- A GUI atual pode importar questões por caminho de arquivo; não existe ainda sincronização por URL.

A implementação não pode assumir que o importador atual já é compatível com o contrato completo.

## 4. Etapa A — adaptar o contrato de importação

Antes de qualquer sincronização remota, criar um adaptador específico para o schema do Concursando.

Campos a preservar:
- ID original estável;
- banca, ano, órgão, cargo e nível;
- disciplina e assunto;
- enunciado;
- alternativas;
- gabarito, inclusive estados sem gabarito quando o schema permitir;
- indicador de questão anulada;
- `material_id` e metadados do material quando presentes;
- origem, arquivo/página e demais metadados de proveniência disponíveis.

Requisitos:
1. Não perder campos silenciosamente.
2. Identificar questão por origem + ID externo estável (por exemplo, `concursando:<id>`), e não pela posição no JSON.
3. Criar migração Alembic para os campos ou tabela de referência externa necessários.
4. Manter a chave primária local do AthenAI independente da chave do Concursando.
5. Preservar tentativas, erros, revisões e relações locais durante atualizações.
6. Ser idempotente e transacional.
7. Produzir relatório de importadas, atualizadas, inalteradas, duplicadas e rejeitadas.
8. Validar o schema completo antes de persistir; se houver incompatibilidade, abortar sem importação parcial.
9. Manter compatibilidade com a importação por arquivo já existente.

A regra de deduplicação atual por metadados da prova não substitui a identidade externa estável.

## 5. Etapa B — sincronização unidirecional do catálogo

Depois do adaptador, permitir que o AthenAI consulte os artefatos públicos publicados pelo Concursando.

Diretriz:
- fonte: JSON publicado no GitHub Pages ou endpoint público equivalente;
- leitura: somente GET, sem token administrativo e sem escrita no Concursando;
- configuração: URL e versão do schema explícitas;
- execução: comando explícito e ação na GUI; não baixar os 24 MB a cada inicialização;
- eficiência: usar ETag/Last-Modified quando suportados e considerar manifesto com versão, data, schema e SHA-256;
- atualização: importar o primeiro catálogo integralmente; depois aplicar somente inclusões e alterações;
- remoções: ausência em um snapshot não apaga questão local; usar marcação explícita ou revisão;
- falhas: manter o último catálogo válido e mostrar o motivo da falha.

A URL final do artefato publicado deve ser confirmada por teste de integração antes de ser colocada como padrão. Não presumir que o caminho local do repositório seja acessível na publicação.

Comando conceitual futuro: `athenai concursando sincronizar`. O nome final deve seguir o padrão da CLI existente.

## 6. Etapa C — biblioteca de recursos no Concursando

A biblioteca é independente de `material_id`/`materiais.json`.

- `material_id` continua representando o texto de apoio original da questão.
- Um recurso complementar representa vídeo, PDF, documento, aula, resumo ou link de estudo.
- O mesmo recurso pode estar relacionado a vários assuntos e questões.
- Uma questão ou assunto pode ter vários recursos.

Modelo conceitual no Concursando:
- recurso: título, descrição, tipo, provedor, URL canônica, autoria/contribuidor, proveniência, licença/condição de uso, visibilidade, estado editorial e timestamps;
- relação recurso ↔ assunto;
- relação recurso ↔ questão.

Começar por cadastro manual de links, deduplicação, aprovação/arquivamento e controle de acesso. A implementação depende da validação da Etapa 1 (RLS e administrador) no Supabase real.

Não hospedar vídeos no banco ou no frontend. Não expor recursos privados no JSON público estático.

## 7. Etapa D — consumo de recursos e Knowledge Engine

Quando a biblioteca estiver disponível:
1. AthenAI importa metadados públicos/aprovados dos recursos.
2. Questões e assuntos podem exibir recursos relacionados.
3. Links de vídeos são abertos na plataforma de origem.
4. O usuário pode selecionar PDFs/documentos próprios ou autorizados para ingestão local.
5. O Knowledge Engine extrai e indexa o documento selecionado; não copia todo o acervo comunitário para a máquina.
6. Uma relação explícita associa documento/recurso local a uma ou mais questões/assuntos.
7. Duplicatas de arquivo são controladas por hash e o usuário vê título, origem, páginas e estado de ingestão.

A primeira versão de vídeo é apenas uma referência com metadados e URL. Não baixar vídeos, transcrições de cursos privados ou materiais protegidos automaticamente. Indexar transcrições somente quando houver origem legítima e permissão para esse uso.

## 8. Fontes: YouTube, Drive e arquivos locais

- **YouTube:** armazenar URL e metadados básicos; a busca por assunto pode abrir resultados no YouTube. Não presumir autorização para baixar, transcrever ou indexar qualquer vídeo.
- **Google Drive:** começar com link fornecido pelo usuário ou arquivo selecionado localmente. OAuth/API completa só se o cadastro manual for insuficiente. A permissão do Drive permanece válida como controle de acesso; link privado não se torna público por ser cadastrado.
- **Arquivos locais:** primeira opção para material pessoal. Indexar somente após seleção explícita do usuário e validação de formato, tamanho e proveniência.
- **Compartilhamento:** não tornar público um recurso apenas porque um colaborador consegue acessá-lo.

## 9. Telegram — restrição explícita para qualquer ingestão por IA

**Não implementar MTProto como leitor de histórico completo nem como coletor automático de grupos/canais.**

Os [Termos de Licenciamento de Conteúdo do Telegram](https://telegram.org/tos/content-licensing) proíbem scraping, indexação, coleta, agregação ou uso de dados da plataforma para treinar, ajustar, validar, desenvolver, aprimorar, avaliar ou implantar sistemas de IA/ML. A exceção descrita pelo Telegram pode ser concedida somente quando todos os usuários relevantes oferecem consentimento individual, explícito, informado, afirmativo e contínuo, limitado ao conteúdo e ao chat/canal/contexto específico. Consentimento de um chat não se transfere aos demais.

Os [Termos para desenvolvedores de bots](https://telegram.org/tos/bot-developers) também proíbem coleta para criar grandes datasets ou produtos de IA, incluindo scraping de grupos/canais. Há condições próprias para dados enviados voluntariamente a um bot, incluindo aviso claro e consentimento individual, ativo e revogável; isso não elimina os demais termos de licenciamento, direitos autorais e privacidade.

Política do AthenAI:
- MTProto pode tecnicamente consultar o histórico disponível à conta, mas essa capacidade não é autorização para coletar ou reutilizar o conteúdo.
- Não criar varredura de todos os chats, exportação em massa, cópia de arquivos ou indexação automática.
- Não enviar mensagens/arquivos de terceiros para LLM, RAG, agentes ou Knowledge Engine sem autorização verificada para aquele conteúdo e contexto.
- Uma mensagem encaminhada pelo titular ou um arquivo enviado a um bot não é, por si só, autorização para qualquer processamento por IA.
- Qualquer exceção exige revisão prévia dos termos vigentes, consentimento individual de todos os usuários relevantes no contexto exato, consentimento contínuo/retirável e verificação dos direitos do material. Não presumir que a exceção esteja concedida.
- Até que exista uma avaliação de conformidade aprovada, Telegram fica fora dos conectores automáticos de ingestão e pesquisa de conteúdo.
- Credenciais, API hash, cookies e sessões nunca entram no Git nem em logs. Alertas de saída via bot são um caso distinto e não autorizam coleta do conteúdo de conversas.

Termos consultados em 01/12/2026. Revisar fontes oficiais novamente antes de qualquer mudança.

## 10. Ordem de execução e critérios de entrada

| Ordem | Entrega | Pré-condição |
|---|---|---|
| 0 | Documentar contrato e limites (este arquivo) | Concluído |
| 1 | Adaptador de importação sem perda de campos | Revisar schema atual e ADR-003 |
| 2 | Sincronização pública, unidirecional e incremental | Etapa 1 + URL/versionamento confirmados |
| 3 | Biblioteca manual de recursos no Concursando | RLS e administrador validados no Supabase real |
| 4 | Relações recurso ↔ assunto/questão e consumo no AthenAI | Biblioteca aprovada e contrato estável |
| 5 | Ingestão local seletiva de documentos autorizados | Relação local + política de arquivos |
| 6 | Classificação assistida e agentes para fila de revisão | Pipeline manual medido e critérios de qualidade definidos |
| 7 | Qualquer integração Telegram | Bloqueada até revisão de conformidade específica; não assumir MTProto |

## 11. Limites de escopo

- Não fundir repositórios.
- Não trocar SQLite do AthenAI ou Supabase do Concursando por outro banco.
- Não introduzir Redis, Kafka, Docker ou serviço residente para esta integração.
- Não criar sincronização bidirecional por padrão.
- Não enviar dados pessoais, tentativas, conversas ou arquivos privados do AthenAI ao Concursando.
- Não colocar dados de acesso privado no catálogo JSON público.
- Não implementar AMI, Hermes, OpenBot, agentes autônomos ou um servidor MCP como dependência desta primeira integração.
- Não implementar as etapas só porque estão documentadas. Cada etapa requer revisão do escopo, testes e aprovação própria.

## 12. Relação com ADR-003

O [ADR-003 — Banco de questões e Concursando](decisions/ADR-003-banco-de-questoes-concursando.md) mantém a decisão vigente de manter os projetos separados e importar por arquivo.

A sincronização por URL descrita aqui é uma evolução proposta do mecanismo de transporte, não uma mudança silenciosa da decisão. Antes de implementá-la, revisar o ADR-003 e registrar a decisão sobre atualização automática, frequência, origem publicada e comportamento offline.
