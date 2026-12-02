"""Pacote de serviços de aplicação de editais (ADR-006).

Coordena `athenai.contests` (NoticeVersion/Position) e `athenai.knowledge`
(Document/indexação) sem duplicar regras de negócio:

- `storage`  — upload seguro de PDF (validação, hash, gravação atômica);
- `pipeline` — importar edital + indexar no Knowledge Engine no mesmo fluxo;
- `trilhas`  — CRUD e associações de Trilha de Cargo;
- `comparacao` — comparação histórica determinística de editais.
"""
