# ADR-014 — Jornada acadêmica (estudante universitário): moldura de disciplina para materiais, questões e dificuldades

**Data:** 19/12/2026 (revisada em 20/12/2026)
**Status:** **Aprovado parcialmente** — Decisão 1: aprovada e implementada (migration 0028); Decisão 2: aprovada pelo usuário em 22/12/2026 no recorte de identificação nullable (migration 0031 implementada e testada; aplicação ao banco real pendente de autorização separada); Decisões 3–4: propostas, aguardam aprovação expressa do usuário.
**Autor:** Agente, a pedido do usuário, com base na auditoria dos relatos dos agentes do laboratório (B1/B2/B3, 2026-12-19).
**Relaciona-se com:** ADR-010 (ciclo de estudos adaptativo), ADR-012 (correções de estabilidade C1), ADR-013 (melhorias P0 de uso), ADR-005 (GUI executa pela CLI), GEMINI.md (governança de mudanças).

> Escopo de autorização: a **Decisão 1** foi aprovada pelo usuário em 20/12/2026 (congelamento de funcionalidades da data) e implementada nesta entrega. A **Decisão 2** foi aprovada pelo usuário em 22/12/2026 (escolha explícita pela migration 0031 — `question.banca/ano/orgao/cargo` nullable + origem `academica` no importador CLI/GUI), implementada e testada em bancos temporários e em cópia do banco real; **não aplicada ao banco real** nesta etapa. As **Decisões 3–4 continuam propostas**: nenhuma delas será implementada sem aprovação expressa posterior.

## 1. Contexto

A jornada B1 (estudante universitário, disciplina fictícia "Cálculo I — Módulo Funções") mostrou que, para este perfil, a aplicação tem moldura de concurso: todo PDF de estudo entra como "edital" (via upload em Editais e Trilhas), não há "disciplinas" materializáveis, o Ciclo/Estudar não nasce e não há caminho de dificuldade/revisão fora do banco de questões. Os demais perfis (A, B, B2, B3) também expuseram lacunas correlatas (B1-ANEXOS-01/02, B1-CICLO-01, B1-QUESTOES-01, B1-DIFULDADE-01), mas a decisão aqui se ancora no perfil universitário, em que a ausência de estrutura de disciplina impede o ciclo de medir o estudante de verdade.

Fontes: relato B1-001 (`laboratorio-athenai/runtime/jornadas/B1-001/relatorio.md`) e consolidação C1 (`laboratorio-athenai/relatorios/RELATORIO_CONSOLIDADO_C1.md`).

## 2. Problema (evidência)

| ID | Problema | Evidência |
|---|---|---|
| B1-ANEXOS-01 | Conhecimento falha com `FOREIGN KEY constraint failed` quando IDs de oportunidade/edital são pré-preenchidos invisíveis à interface. | B1-001, "Conhecimento não importa PDFs de estudo". |
| B1-ANEXOS-02 | Material de estudo (PDFs de disciplina) só entra como "edital", com revisão de campos de concurso (13 campos "pendente (ausente no edital)"); não há caminho "disciplina/assunto". | B1-001, "Material de estudo só entra como edital". |
| B1-CICLO-01 | Ciclo/Estudar inalcançáveis: "Nenhum edital conferido com disciplinas" — a extração dos PDFs de funções não produziu "disciplinas". | B1-001, "Ciclo/Estudar inalcançáveis". |
| B1-QUESTOES-01 | Lista em PDF não tem caminho como questões respondíveis/registráveis; importação exige JSON; nenhum exercício do chat virou tentativa/revisão. | B1-001, "Lista em PDF incompatível com o banco de questões". |
| B1-DIFULDADE-01 | Dificuldade/revisão exigem questão no banco ("Responder uma questão acima primeiro"); a dificuldade declarada no chat não vira item de revisão. | B1-001, "Sem caminho de dificuldade/revisão para estudo fora do banco". |

## 3. Decisões

1. **Materiais de estudo entram como "disciplina/assunto"** (equivalente a trilha de disciplina / tópicos do ciclo), não como edital: o upload de PDF fora de edital cria/reassocia disciplina e assunto, com revisão proporcional ao conteúdo (não aos 13 campos de concurso). — **Implementada em 20/12/2026** (colunas `document.disciplina_nome`/`document.assunto_texto`, migration 0028, tags na importação CLI/GUI; sem backfill de materiais existentes).
2. **Questões em PDF de exercícios** passam a ser importáveis como questões (enunciado/alternativas) quando o formato permitir; a lista em PDF de exercícios passa a ter caminho de resposta/registro. — **Aprovada pelo usuário em 22/12/2026** no recorte de identificação: migration `0031_questao_academica` (banca/ano/orgão/cargo nullable) + modo acadêmico no importador JSON (CLI `--academica` e checkbox na GUI), implementados e testados; aplicação ao banco real pendente de autorização separada. A importação de PDF de exercícios já existia via ADR-013 P0-1 (enunciados sem gabarito); com a 0031, o caminho acadêmico completo (PDF/JSON → questão respondível) fica destravado assim que a migration for aplicada.
3. **Dificuldade e revisão** ficam disponíveis para estudo fora do banco, vinculadas ao alvo (disciplina/tópico ou bloco), não apenas por questão respondida. — *Proposta, não autorizada.*
4. **Ciclo/Estudar** nasce para o perfil universitário com as disciplinas materializadas a partir dos materiais, respeitando os mecanismos existentes (ADR-010 `proximo_bloco()`, ADR-012 R3 para IDs). — *Proposta, não autorizada.*

Alternativas consideradas: (a) tratar os PDFs de estudo como editais (rejeitado: é a causa raiz observada); (b) manter tudo como texto de conversa (rejeitado: impede medição por tentativas/revisões); (c) exigir que o usuário crie "disciplinas" manualmente (insuficiente: a jornada B1 não teve essa ação).

## 4. Custos

- Materiais como disciplina/assunto: mudança de ingestão e revisão (médio-alto).
- Importador de PDF de questões: parser de PDF (médio-alto; já em discussão no ADR-013 P0-1).
- Dificuldade/revisão fora do banco: ligação ao alvo por disciplina/tópico (baixo).
- Ciclo para o perfil: reuso de `proximo_bloco()` e sequência existente (baixo).

## 5. Consequências e limites

- **Escopo desta entrega: apenas a Decisão 1.** As Decisões 2–4 não autorizam implementação; nenhuma etapa delas será implementada antes de aprovação expressa do usuário (congelamento de funcionalidades de 20/12/2026 vigente).
- A Decisão 1 é aditiva e nullable: nenhum backfill; materiais e editais existentes permanecem sem tag até reimport.
- Itens já corrigidos no HEAD/working tree (importador de questões em PDF, IDs opcionais no Conhecimento, orçamento de contexto do Professor, dificuldade por disciplina/tópico) são tratados separadamente e permanecem válidos.
- Pendências correlatas fora do escopo desta proposta: B1-AULAS-01, B1-PROFESSOR-01/02/04, B1-AVALIACAO-01, B1-ANEXOS-01 (FK) — podem ser propostas em ADRs próprios.
