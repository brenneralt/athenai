# ADR-008 — Importação de exportação JSON do Telegram Desktop para o Knowledge Engine

**Data:** 03/12/2026 (revisão da mesma data)
**Status:** Aceito — substitui a proposta inicial de crawler MTProto
**Autor:** Usuário + Agente

## Contexto

O usuário participa de canais e grupos do Telegram com materiais de estudo
(apostilas, videoaulas, editais, questões) e quer que esse conteúdo entre no
Knowledge Engine (Fase 3) para busca e para o Professor (ADR-007) citar
fontes.

**Proposta inicial (superseded):** crawler via MTProto (`telethon`/`pyrogram`)
com full-history scan, follow automático de links `t.me/...` e scan incremental
agendado. Sobrescreveria o GEMINI 15.6 ("MTProto/full-history scan não
aprovados").

**Evidência que mudou a decisão:** o usuário avaliou o risco real de **ban da
conta pessoal do Telegram** por uso de userbot (ToS do Telegram proíbem
automatização de conta de usuário) e **não aceitou** esse risco: a conta é
pessoal e a perda dela custa mais do que o ganho da automação. Percurso:
MTProto proposto → usuário rejeitou ("não vale o risco de ban") → adotada a
alternativa mais simples e sem risco.

## Decisão

Importação **manual e sob demanda** do export nativo do Telegram Desktop, sem
qualquer cliente MTProto, sem login automático, sem follow de links:

1. O usuário exporta no Telegram Desktop:
   *Configurações → Avançado → Exportar dados do Telegram → JSON* (com mídia).
2. `athenai conhecimento importar-telegram <pasta>` lê o `result.json`:
   - **Canais e supergrupos públicos** viram um `Document` TXT cada (corpus das
     mensagens), processado pelo pipeline normal (`process_document` +
     `index_chunks_fts5`), com chunking padrão.
   - **Arquivos de mídia** (PDF/TXT/MD) incluídos na exportação entram por
     `ingest_file` (dedup por hash SHA-256).
   - **Links `t.me/...`** são apenas **coletados e listados** no relatório —
     nunca seguidos automaticamente.
   - Grupos privados só entram com `--privados`; chats pessoais e bots nunca
     entram.
   - Filtro por palavras-chave (padrão:
     `curso,apostila,material,edital,concurso,videoaula,pdf`; `--termos ""`
     indexa tudo).

### O que foi implementado (T1–T4)

| Item | Entregável | Status |
|------|-----------|--------|
| T1 | Parser do `result.json` → `Document` + chunks FTS5 (`knowledge/telegram_import.py`) | ✅ entregue |
| T2 | Comando `athenai conhecimento importar-telegram <pasta>` | ✅ entregue |
| T3 | Extração de links `t.me/...` coletados no relatório (sem seguir) | ✅ entregue |
| T4 | Incremental por re-importação: upsert pelo caminho estável do corpus (`storage/telegram/<chat_id>_<nome>.txt`), reprocessa sem duplicar; mídia dedup por hash | ✅ entregue |

Re-importar o mesmo export é idempotente (mesmos documentos, mesmos chunks).
A atualização é **manual**: rodar o comando de novo após novo export.

### O que ficou deliberadamente fora

- Cliente MTProto (`telethon`/`pyrogram`), sessão, flood handling — risco de
  ban, GEMINI 15.6 permanece válido na prática.
- Follow automático de links `t.me/...` e join em canais — risco de ban e de
  conteúdo desconhecido.
- Agendamento automático (cron/APScheduler) — sem crawler, não há o que
  agendar; o gatilho é o usuário.
- `athenai telegram status` — sem sessão persistente para checar.

## Teste de utilidade (GEMINI 3.5)

1. **Melhora a preparação?** Sim — materiais que já chegaram ao usuário via
   Telegram ficam buscáveis junto com PDFs locais, com citação pelo Professor.
2. **Existe forma mais simples?** Esta **é** a forma mais simples: o Telegram
   Desktop exporta tudo de uma vez, sem código de rede, sem sessão, sem
   dependência nova.
3. **Custo de manutenção?** Baixo — um parser de JSON local, sem dependência
   nova (só `json` da stdlib). O custo é o gesto manual do export, aceitável
   para uso pessoal.

## Alternativas consideradas

| Alternativa | Por que não |
|-------------|-------------|
| Crawler MTProto (proposta inicial) | Risco de ban da conta pessoal não aceito pelo usuário; ToS proíbem userbot |
| Bot API + encaminhar ao bot | Não dá acesso a histórico antigo; exige gesto manual por mensagem |
| MTProto passivo (só `/indexar`) | Continua userbot (mesmo risco de ban); não resolve |
| Export JSON do Telegram Desktop ✅ | Sem rede, sem risco, histórico completo, mídia incluída; custo = gesto manual |

## Consequências

- **Positivas:** zero risco de ban; sem dependência nova; histórico completo
  disponível no Knowledge Engine; links `t.me` listados para decisão humana.
- **Negativas:** atualização manual (novo export a cada importação desejada);
  mensagens de chats privados exigem flag explícita; não segue links.
- **Reversão:** trivial — o comando e o módulo são isolados
  (`knowledge/telegram_import.py`); remover não afeta o resto do sistema.

## Validação

- Testes unitários: `tests/unit/test_telegram_parser.py` (25) — extração de
  texto (string/lista mista), links (convite, joinchat, `c/<chat>/<msg>`,
  pontuação, domínios alheios), filtro de termos, corpus (serviço/vazio pulados).
- Testes de integração: `tests/integration/test_telegram_import.py` (12) —
  criação/indexação/busca FTS5, exclusão de privado/pessoal, flag `--privados`,
  idempotência de re-importação, mídia real (PDF gerado com PyMuPDF), dedup,
  erros de arquivo, falha por chat não aborta o lote.
- Suíte completa: **508 passed** (03/12/2026, comando registrado no
  PROJECT_STATUS.md).
- Smoke test end-to-end: export de exemplo importado via
  `.venv/bin/athenai conhecimento importar-telegram`, busca FTS5 localizou o
  conteúdo e a remoção de teste deixou o banco limpo.

## Integração com o Professor (ADR-007, próxima sessão)

- Corpora do Telegram são `Document` TXT normais: entram em `professor_document`
  e nas menções `@Documento` como qualquer PDF local.
- Sugestão de convenção: nomear os `Document` pelo nome do canal (já é o caso:
  `<chat_id>_<Nome_do_Canal>.txt`), facilitando a menção `@Nome_do_Canal`.
