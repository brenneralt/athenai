# ADR-006 — Editais e Trilhas, upload visual e menções `@` no Professor

- **Status:** Aceito (1º de dezembro de 2026)
- **Contexto:** a GUI entregue na ADR-005 cobre Dashboard, Professor, Simulados, Questões, Planejamento, Conhecimento e Configuração. O gerenciamento de editais continua dependente da CLI (`athenai edital importar|extrair|revisar`), com caminhos de arquivo e IDs numéricos escritos pelo usuário. O usuário pediu que o fluxo de editais seja inteiramente visual: enviar PDF, revisar a extração, associar o cargo a uma trilha de estudo e usar os documentos no Professor por menções `@`.
- **Decisão:**

  1. **Nova seção principal "Editais e Trilhas"** na sidebar, tornando a navegação de 7 para 8 itens. Esta seção concentra upload, listagem, extração, revisão, trilhas e comparação. A ADR-005 mantém as demais diretrizes visuais.
  2. **`CargoTrack` (Trilha de Cargo)** como entidade de domínio própria, com relação **muitos-para-muitos** com `Position` (association object `cargo_track_position`), registrando papel (`principal`/`historico`/`semelhante`), estado (`pendente`/`confirmado`), data, observação e origem. Uma trilha pode reunir posições de órgãos, bancas e anos diferentes. **Apagar ou arquivar uma trilha não remove `Position`, `Document`, `DocumentChunk` ou tentativas.**
  3. **Upload visual de PDF** em `storage/editais/` (derivado de `Settings.db_path`, fora do Git), nome interno `{sha256}.pdf`, gravação atômica, limite `ATHENAI_UPLOAD_MAX_MB` (padrão 50), validação de extensão/MIME/assinatura `%PDF-`. O nome original é metadado de exibição (`notice_version.nome_original`), nunca caminho.
  4. **Revisão humana na GUI** mantendo as regras da 9.2: extração bruta nunca é sobrescrita, correções entram no overlay `correcoes`, origem "declarado e conferido", e somente `finalizar_revisao` libera materialização. A GUI continua camada fina: novos **subcomandos não interativos** da CLI (`edital revisar --listar|--confirmar|--corrigir|--finalizar`).
  5. **Menções `@` no Professor** como referências **estruturadas** (`fontes_json`) com tipos `document`, `notice_version` e `cargo_track`, validadas e resolvidas no servidor. A recuperação é **restrita às fontes selecionadas**; sem trechos na seleção, a resposta diz isso explicitamente e **não** cai para o acervo global.
  6. **Comparação histórica de editais** com normalização textual determinística sobre `Discipline`/`Topic`; equivalências aproximadas são **sugestões** confirmáveis pelo usuário (`topic_equivalence`). Sem embeddings, sem banco vetorial.

- **Consequências:**

  - O sidebar passa a ter 8 itens; rotas novas em `/editais` e `/trilhas` mantêm a linguagem visual do ADR-005.
  - Migração Alembic `0008` cria `cargo_track`, `cargo_track_position`, `topic_equivalence` e adiciona `notice_version.nome_original`.
  - O Professor ganha um filtro real de escopo no FTS5 (reuso de `search_chunks(document_ids=)`) sem duplicar mecanismo de busca.
  - Sem JavaScript, o upload é envio de formulário com `<input type=file>` e o autocomplete de fontes vira `<select multiple>`; a conversa continua funcionando.
  - O limite de 50 MB e o streaming do upload evitam pressão na RAM de 8 GB.
