"""
CLI do Knowledge Engine (Fase 3).

Comandos:
- athenai conhecimento importar <caminho> [--oportunidade ID] [--edital ID] [--recursivo]
- athenai conhecimento listar [--oportunidade ID] [--edital ID] [--status STATUS]
- athenai conhecimento mostrar <doc_id>
- athenai conhecimento remover <doc_id>
- athenai conhecimento buscar <termo> [--oportunidade ID] [--edital ID] [--limite N]
- athenai conhecimento perguntar <pergunta> [--oportunidade ID] [--edital ID] [--top-k N]
- athenai conhecimento reindexar
"""

import argparse
import logging
import sys
from pathlib import Path
from typing import Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from athenai.core.database import get_session
from athenai.knowledge.ingestion import (
    ingest_file,
    ingest_directory,
    reindex_all_fts5,
)
from athenai.knowledge.models import (
    Document,
    DocumentStatus,
    Professor,
    ProfessorDocument,
    ProfessorEstilo,
    ProfessorProfundidade,
)
from athenai.knowledge.qa import ask_question
from athenai.knowledge.search import search_chunks, count_search_results
from athenai.knowledge.telegram_import import importar_telegram_json, imprimir_relatorio
from athenai.knowledge.evaluation import (
    evaluate_retrieval,
    load_ground_truth,
    save_ground_truth,
    create_ground_truth_template,
    print_evaluation_summary,
    GroundTruthItem,
    EvaluationResult,
)

logger = logging.getLogger(__name__)


def cmd_importar(args: argparse.Namespace) -> int:
    """Importa arquivo ou diretório para o Knowledge Engine."""
    path = Path(args.caminho)
    if not path.exists():
        print(f"Erro: caminho não encontrado: {path}", file=sys.stderr)
        return 1

    with get_session() as db:
        try:
            # R3 — referência validada ANTES de qualquer INSERT: ID inexistente
            # virava FK quebrada/registro órfão no banco (auditoria C1).
            from athenai.contests.models import NoticeVersion, Opportunity

            if args.oportunidade is not None and db.get(Opportunity, args.oportunidade) is None:
                print(
                    f"Erro: oportunidade {args.oportunidade} não existe — use "
                    "`athenai oportunidade lista` para ver os IDs válidos.",
                    file=sys.stderr,
                )
                return 1
            if args.edital is not None and db.get(NoticeVersion, args.edital) is None:
                print(
                    f"Erro: edital {args.edital} não existe — use "
                    "`athenai edital listar` para ver os IDs válidos.",
                    file=sys.stderr,
                )
                return 1
            kwargs = dict(
                opportunity_id=args.oportunidade,
                notice_version_id=args.edital,
            )
            # getattr + normalização: o subcomando pode ser invocado por
            # API/CLI sem os flags (testes usam SimpleNamespace mínimo) e o
            # formulário envia '' — vazio/whitespace vira None, nunca tag
            # string vazia. Contrato de ingest_file não muda.
            disciplina = (getattr(args, "disciplina", None) or "").strip() or None
            assunto = (getattr(args, "assunto", None) or "").strip() or None
            if disciplina is not None:
                kwargs["disciplina_nome"] = disciplina
            if assunto is not None:
                kwargs["assunto_texto"] = assunto

            if path.is_file():
                doc = ingest_file(db, str(path), **kwargs)
                print(f"✓ Documento importado: {doc.filename} (ID: {doc.id}, {doc.total_chunks} chunks)")
            else:
                docs = ingest_directory(
                    db,
                    str(path),
                    opportunity_id=args.oportunidade,
                    notice_version_id=args.edital,
                    recursive=args.recursivo,
                    disciplina_nome=disciplina,
                    assunto_texto=assunto,
                )
                for doc in docs:
                    status = "✓" if doc.status == DocumentStatus.READY else "✗"
                    print(f"  {status} {doc.filename} (ID: {doc.id}, {doc.total_chunks} chunks)")
                print(f"✓ {len(docs)} documento(s) importado(s):")
                for doc in docs:
                    status = "✓" if doc.status == DocumentStatus.READY else "✗"
                    print(f"  {status} {doc.filename} (ID: {doc.id}, {doc.total_chunks} chunks)")
        except UnicodeDecodeError:
            # Arquivo binário/legível como texto: motivo claro, sem traceback
            # e sem deixar transação pendente (R2, auditoria C1).
            db.rollback()
            print(
                "Erro: não foi possível ler o arquivo como texto UTF-8 — "
                "o conteúdo pode não ser o formato esperado (PDF/TXT/MD). "
                "Verifique o arquivo e tente de novo.",
                file=sys.stderr,
            )
            return 1
        except IntegrityError:
            db.rollback()
            print(
                "Erro: conflito de integridade ao gravar o documento "
                "(duplicidade ou referência inválida). Nada foi mantido — "
                "tente de novo.",
                file=sys.stderr,
            )
            return 1
        except Exception as e:
            # Detalhe técnico (traceback) vai para o log; a mensagem para o
            # usuário é o motivo resumido (R2, auditoria C1).
            db.rollback()
            logger.exception("falha ao importar %s", path)
            print(f"Erro ao importar: {e}", file=sys.stderr)
            return 1
    return 0


def cmd_listar(args: argparse.Namespace) -> int:
    """Lista documentos importados."""
    import json
    como_json = bool(getattr(args, "json", False))
    with get_session() as db:
        query = db.query(Document)

        if args.oportunidade:
            query = query.filter(Document.opportunity_id == args.oportunidade)
        if args.edital:
            query = query.filter(Document.notice_version_id == args.edital)
        if args.status:
            query = query.filter(Document.status == args.status)

        docs = query.order_by(Document.created_at.desc()).limit(args.limite).all()

        if not docs:
            if como_json:
                print("[]")
            else:
                print("Nenhum documento encontrado.")
            return 0

        if como_json:
            linhas = []
            for doc in docs:
                linhas.append({
                    "id": doc.id,
                    "filename": doc.filename,
                    "original_path": doc.original_path,
                    "file_hash": doc.file_hash,
                    "file_size": doc.file_size,
                    "doc_type": doc.doc_type.value,
                    "status": doc.status.value,
                    "total_pages": doc.total_pages,
                    "total_chunks": doc.total_chunks,
                    "total_chars": doc.total_chars,
                    "created_at": doc.created_at.isoformat() if doc.created_at else None,
                    "processed_at": doc.processed_at.isoformat() if doc.processed_at else None,
                    "error_message": doc.error_message,
                    "opportunity_id": doc.opportunity_id,
                    "notice_version_id": doc.notice_version_id,
                    "disciplina_nome": doc.disciplina_nome,
                    "assunto_texto": doc.assunto_texto,
                })
            print(json.dumps(linhas, ensure_ascii=False))
        else:
            print(f"{'ID':<6} {'Status':<12} {'Tipo':<6} {'Chunks':<7} {'Páginas':<8} {'Arquivo'}")
            print("-" * 100)
            for doc in docs:
                print(f"{doc.id:<6} {doc.status.value:<12} {doc.doc_type.value:<6} "
                      f"{doc.total_chunks:<7} {doc.total_pages:<8} {doc.filename}")
    return 0


def cmd_mostrar(args: argparse.Namespace) -> int:
    """Mostra detalhes de um documento."""
    with get_session() as db:
        doc = db.query(Document).filter(Document.id == args.doc_id).first()
        if not doc:
            print(f"Documento {args.doc_id} não encontrado.", file=sys.stderr)
            return 1

        print(f"ID: {doc.id}")
        print(f"Arquivo: {doc.filename}")
        print(f"Caminho: {doc.original_path}")
        print(f"Hash: {doc.file_hash}")
        print(f"Tamanho: {doc.file_size:,} bytes")
        print(f"Tipo: {doc.doc_type.value}")
        print(f"Status: {doc.status.value}")
        print(f"Páginas: {doc.total_pages}")
        print(f"Chunks: {doc.total_chunks}")
        print(f"Caracteres: {doc.total_chars:,}")
        print(f"Criado em: {doc.created_at}")
        print(f"Processado em: {doc.processed_at}")
        if doc.error_message:
            print(f"Erro: {doc.error_message}")

        if args.chunks:
            from athenai.knowledge.search import get_document_chunks
            chunks = get_document_chunks(db, doc.id)
            print(f"\n--- Chunks ({len(chunks)}) ---")
            for chunk in chunks[:20]:
                print(f"  [{chunk.chunk_index}] Pág {chunk.page_start}-{chunk.page_end}: "
                      f"{chunk.text_clean[:100]}...")
            if len(chunks) > 20:
                print(f"  ... e mais {len(chunks) - 20} chunks")
    return 0


def cmd_remover(args: argparse.Namespace) -> int:
    """Remove um documento e seus chunks."""
    with get_session() as db:
        doc = db.query(Document).filter(Document.id == args.doc_id).first()
        if not doc:
            print(f"Documento {args.doc_id} não encontrado.", file=sys.stderr)
            return 1

        if not args.forcar:
            resp = input(f"Remover '{doc.filename}' (ID: {doc.id}) e {doc.total_chunks} chunks? [s/N]: ")
            if resp.lower() != "s":
                print("Cancelado.")
                return 0

        # Remove do FTS5 primeiro
        from athenai.knowledge.ingestion import remove_document_fts5
        remove_document_fts5(db, doc.id)

        # Remove documento (cascata remove chunks)
        db.delete(doc)
        db.commit()
        print(f"✓ Documento {doc.id} removido.")
    return 0


def cmd_popular_competencias(args: argparse.Namespace) -> int:
    """Fase 3.0b: cria conceitos/competências propostos dos tópicos do edital."""
    from athenai.contests.models import NoticeVersion, Position
    from athenai.questions.integracao_memoria import popular_conceitos_competencias

    with get_session() as db:
        nv = (
            db.query(NoticeVersion)
            .filter(NoticeVersion.chave == args.chave)
            .order_by(NoticeVersion.versao.desc())
            .first()
        )
        if nv is None:
            print(f"Edital '{args.chave}' não encontrado.", file=sys.stderr)
            return 1
        if nv.extracao_estado != "conferido":
            print(
                f"Edital '{args.chave}' não está conferido (estado: {nv.extracao_estado}) "
                "— revise e finalize antes de popular competências.",
                file=sys.stderr,
            )
            return 1
        posicoes = db.query(Position).filter(Position.notice_version_id == nv.id).all()
        if not posicoes:
            print(f"Edital '{args.chave}' sem cargos materializados.", file=sys.stderr)
            return 1
        total = {"conceitos": 0, "competencias": 0, "vinculos": 0}
        for pos in posicoes:
            criados = popular_conceitos_competencias(db, pos.id)
            for k in total:
                total[k] += criados[k]
            print(
                f"✓ {pos.nome}: {criados['conceitos']} conceito(s), "
                f"{criados['competencias']} competência(s), {criados['vinculos']} vínculo(s) novos"
            )
        db.commit()
    return 0


def cmd_validar_competencias(args: argparse.Namespace) -> int:
    """Fase 3.0b: usuário aprovou a lista — propostas viram ativas."""
    from athenai.core.audit import registrar_auditoria
    from athenai.questions.integracao_memoria import validar_propostas

    with get_session() as db:
        contagem = validar_propostas(db)
        registrar_auditoria(
            db,
            ator="humano",
            acao="competencias_validadas",
            entrada={"contagem": contagem},
            reversivel=True,
        )
        db.commit()
        print(
            f"✓ Validadas: {contagem['conceitos']} conceito(s), "
            f"{contagem['competencias']} competência(s), "
            f"{contagem['vinculos']} vínculo(s) agora ativos"
        )
    return 0


def cmd_buscar(args: argparse.Namespace) -> int:
    """Busca nos documentos via FTS5."""
    with get_session() as db:
        total = count_search_results(
            db,
            args.termo,
            opportunity_id=args.oportunidade,
            notice_version_id=args.edital,
        )

        results = search_chunks(
            db,
            args.termo,
            opportunity_id=args.oportunidade,
            notice_version_id=args.edital,
            limit=args.limite,
            offset=args.offset,
        )

        print(f"Resultados: {total} (mostrando {len(results)})")
        print("-" * 80)

        for i, r in enumerate(results, 1):
            print(f"\n[{i}] {r.document_filename} (Doc ID: {r.document_id}, Chunk: {r.chunk_index})")
            print(f"    Páginas: {r.page_start}-{r.page_end} | Rank: {r.rank:.2f}")
            print(f"    {r.snippet}")

        if args.offset + len(results) < total:
            print(f"\n... use --offset {args.offset + args.limite} para ver mais")
    return 0


def cmd_perguntar(args: argparse.Namespace) -> int:
    """Faz uma pergunta sobre os documentos."""
    with get_session() as db:
        print(f"Pergunta: {args.pergunta}")
        print("Buscando trechos relevantes...")

        response = ask_question(
            db,
            args.pergunta,
            opportunity_id=args.oportunidade,
            notice_version_id=args.edital,
            top_k=args.top_k,
        )

        print(f"\n--- Resposta ---")
        print(response.answer)

        if response.citations:
            print(f"\n--- Fontes ({len(response.citations)}) ---")
            for i, cite in enumerate(response.citations, 1):
                print(f"  [{i}] {cite.document_filename} — Pág. {cite.page_start}-{cite.page_end}")
                print(f"      {cite.text_excerpt[:150]}...")

        if response.model_used:
            print(f"\nModelo: {response.model_used} | Tokens: {response.tokens_used}")
        print(f"Ref: {response.reference_id}")
    return 0


def cmd_reindexar(args: argparse.Namespace) -> int:
    """Reindexa todos os chunks no FTS5."""
    with get_session() as db:
        print("Reindexando FTS5...")
        count = reindex_all_fts5(db)
        db.commit()
        print(f"✓ {count} documento(s) reindexado(s).")
    return 0


def cmd_importar_telegram(args: argparse.Namespace) -> int:
    """
    Importa exportação JSON do Telegram Desktop para o Knowledge Engine (ADR-008).

    Fluxo manual e seguro: o usuário exporta os dados no Telegram Desktop
    (Configurações → Avançado → Exportar dados → JSON) e aponta a pasta aqui.
    Sem MTProto, sem login automático, sem risco de ban.
    """
    from athenai.core.config import Settings

    caminho = Path(args.caminho)
    if not caminho.exists():
        print(f"Erro: caminho não encontrado: {caminho}", file=sys.stderr)
        return 1

    termos = [t.strip() for t in args.termos.split(",") if t.strip()] or None

    with get_session() as db:
        try:
            relatorio = importar_telegram_json(
                db,
                str(caminho),
                db_settings=Settings.from_env(),
                opportunity_id=args.oportunidade,
                notice_version_id=args.edital,
                incluir_privados=args.privados,
                termos=termos,
                importar_arquivos=not args.sem_arquivos,
                chunk_size=args.chunk,
                chunk_overlap=args.sobreposicao,
            )
        except (FileNotFoundError, ValueError) as e:
            print(f"Erro ao importar exportação do Telegram: {e}", file=sys.stderr)
            return 1
    imprimir_relatorio(relatorio)
    return 0


# ===== Professor CRUD (ADR-007) =====

def cmd_professor_listar(args: argparse.Namespace) -> int:
    """Lista professores configurados."""
    import json
    como_json = bool(getattr(args, "json", False))
    with get_session() as db:
        query = db.query(Professor)
        if args.materia:
            query = query.filter(Professor.materia.ilike(f"%{args.materia}%"))
        if args.so_ativos:
            query = query.filter(Professor.ativo == True)
        professores = query.order_by(Professor.nome).all()

        if not professores:
            if como_json:
                print("[]")
            else:
                print("Nenhum professor encontrado.")
            return 0

        if como_json:
            linhas = []
            for p in professores:
                linhas.append({
                    "id": p.id,
                    "nome": p.nome,
                    "materia": p.materia,
                    "instrucoes_pedagogicas": p.instrucoes_pedagogicas,
                    "profundidade": p.profundidade,
                    "estilo_explicacao": p.estilo_explicacao,
                    "ativo": p.ativo,
                    "limit_chunks": p.limit_chunks,
                    "max_tokens": p.max_tokens,
                    "criado_em": p.criado_em.isoformat() if p.criado_em else None,
                    "atualizado_em": p.atualizado_em.isoformat() if p.atualizado_em else None,
                })
            print(json.dumps(linhas, ensure_ascii=False))
        else:
            print(f"{'ID':<6} {'Nome':<25} {'Matéria':<20} {'Profund.':<10} {'Estilo':<12} {'Ativo':<6} {'Chunks':<7} {'Tokens':<7}")
            print("-" * 100)
            for p in professores:
                ativo = "sim" if p.ativo else "não"
                print(f"{p.id:<6} {p.nome[:24]:<25} {p.materia[:19]:<20} {p.profundidade:<10} {p.estilo_explicacao:<12} {ativo:<6} {p.limit_chunks:<7} {p.max_tokens:<7}")
    return 0


def cmd_professor_criar(args: argparse.Namespace) -> int:
    """Cria um novo professor."""
    import json
    with get_session() as db:
        # Valida profundidade
        try:
            profundidade = ProfessorProfundidade(args.profundidade)
        except ValueError:
            print(f"Profundidade inválida: {args.profundidade}. Use: basico, medio, avancado", file=sys.stderr)
            return 1
        # Valida estilo
        try:
            estilo = ProfessorEstilo(args.estilo)
        except ValueError:
            print(f"Estilo inválido: {args.estilo}. Use: direto, pistas, socratico", file=sys.stderr)
            return 1

        # Parse instruções pedagógicas JSON
        instrucoes = None
        if args.instrucoes:
            try:
                instrucoes = json.loads(args.instrucoes)
            except json.JSONDecodeError as e:
                print(f"Erro no JSON de instruções: {e}", file=sys.stderr)
                return 1

        prof = Professor(
            nome=args.nome,
            materia=args.materia,
            instrucoes_pedagogicas=instrucoes,
            profundidade=profundidade.value,
            estilo_explicacao=estilo.value,
            ativo=True,
            limit_chunks=args.limit_chunks,
            max_tokens=args.max_tokens,
        )
        db.add(prof)
        db.commit()
        print(f"✓ Professor criado: {prof.nome} (ID: {prof.id}, Matéria: {prof.materia})")
    return 0


def cmd_professor_mostrar(args: argparse.Namespace) -> int:
    """Mostra detalhes de um professor."""
    import json
    como_json = bool(getattr(args, "json", False))
    with get_session() as db:
        prof = db.query(Professor).filter(Professor.id == args.professor_id).first()
        if not prof:
            print(f"Professor {args.professor_id} não encontrado.", file=sys.stderr)
            return 1

        # Buscar documentos vinculados
        docs_vinculados = db.query(ProfessorDocument).filter(
            ProfessorDocument.professor_id == prof.id
        ).all()
        doc_ids = [d.document_id for d in docs_vinculados]

        if como_json:
            print(json.dumps({
                "id": prof.id,
                "nome": prof.nome,
                "materia": prof.materia,
                "instrucoes_pedagogicas": prof.instrucoes_pedagogicas,
                "profundidade": prof.profundidade,
                "estilo_explicacao": prof.estilo_explicacao,
                "ativo": prof.ativo,
                "limit_chunks": prof.limit_chunks,
                "max_tokens": prof.max_tokens,
                "documentos_vinculados": doc_ids,
                "criado_em": prof.criado_em.isoformat() if prof.criado_em else None,
                "atualizado_em": prof.atualizado_em.isoformat() if prof.atualizado_em else None,
            }, ensure_ascii=False))
        else:
            print(f"ID: {prof.id}")
            print(f"Nome: {prof.nome}")
            print(f"Matéria: {prof.materia}")
            print(f"Instruções pedagógicas: {json.dumps(prof.instrucoes_pedagogicas, ensure_ascii=False) if prof.instrucoes_pedagogicas else '(padrão)'}")
            print(f"Profundidade: {prof.profundidade}")
            print(f"Estilo de explicação: {prof.estilo_explicacao}")
            print(f"Ativo: {'sim' if prof.ativo else 'não'}")
            print(f"Limit chunks: {prof.limit_chunks}")
            print(f"Max tokens: {prof.max_tokens}")
            print(f"Documentos vinculados: {doc_ids if doc_ids else '(nenhum)'}")
            print(f"Criado em: {prof.criado_em}")
            print(f"Atualizado em: {prof.atualizado_em}")
    return 0


def cmd_professor_editar(args: argparse.Namespace) -> int:
    """Edita um professor existente."""
    import json
    with get_session() as db:
        prof = db.query(Professor).filter(Professor.id == args.professor_id).first()
        if not prof:
            print(f"Professor {args.professor_id} não encontrado.", file=sys.stderr)
            return 1

        if args.nome is not None:
            prof.nome = args.nome
        if args.materia is not None:
            prof.materia = args.materia
        if args.profundidade is not None:
            try:
                prof.profundidade = ProfessorProfundidade(args.profundidade).value
            except ValueError:
                print(f"Profundidade inválida: {args.profundidade}. Use: basico, medio, avancado", file=sys.stderr)
                return 1
        if args.estilo is not None:
            try:
                prof.estilo_explicacao = ProfessorEstilo(args.estilo).value
            except ValueError:
                print(f"Estilo inválido: {args.estilo}. Use: direto, pistas, socratico", file=sys.stderr)
                return 1
        if args.ativo is not None:
            prof.ativo = args.ativo
        if args.limit_chunks is not None:
            prof.limit_chunks = args.limit_chunks
        if args.max_tokens is not None:
            prof.max_tokens = args.max_tokens
        if args.instrucoes is not None:
            try:
                prof.instrucoes_pedagogicas = json.loads(args.instrucoes)
            except json.JSONDecodeError as e:
                print(f"Erro no JSON de instruções: {e}", file=sys.stderr)
                return 1

        db.commit()
        print(f"✓ Professor {prof.id} atualizado: {prof.nome}")
    return 0


def cmd_professor_remover(args: argparse.Namespace) -> int:
    """Remove um professor."""
    with get_session() as db:
        prof = db.query(Professor).filter(Professor.id == args.professor_id).first()
        if not prof:
            print(f"Professor {args.professor_id} não encontrado.", file=sys.stderr)
            return 1

        if not args.forcar:
            resp = input(f"Remover professor '{prof.nome}' (ID: {prof.id})? [s/N]: ")
            if resp.lower() != "s":
                print("Cancelado.")
                return 0

        db.delete(prof)
        db.commit()
        print(f"✓ Professor {prof.id} removido.")
    return 0


def cmd_professor_vincular_doc(args: argparse.Namespace) -> int:
    """Vincula um documento a um professor."""
    with get_session() as db:
        prof = db.query(Professor).filter(Professor.id == args.professor_id).first()
        if not prof:
            print(f"Professor {args.professor_id} não encontrado.", file=sys.stderr)
            return 1

        from athenai.knowledge.models import Document
        doc = db.query(Document).filter(Document.id == args.document_id).first()
        if not doc:
            print(f"Documento {args.document_id} não encontrado.", file=sys.stderr)
            return 1

        # Verifica se já está vinculado
        existente = db.query(ProfessorDocument).filter(
            ProfessorDocument.professor_id == prof.id,
            ProfessorDocument.document_id == doc.id,
        ).first()
        if existente:
            print(f"Documento {doc.id} já está vinculado ao professor {prof.id}.")
            return 0

        vinculo = ProfessorDocument(professor_id=prof.id, document_id=doc.id)
        db.add(vinculo)
        db.commit()
        print(f"✓ Documento {doc.id} ('{doc.filename}') vinculado ao professor {prof.id} ('{prof.nome}').")
    return 0


def cmd_professor_desvincular_doc(args: argparse.Namespace) -> int:
    """Desvincula um documento de um professor."""
    with get_session() as db:
        vinculo = db.query(ProfessorDocument).filter(
            ProfessorDocument.professor_id == args.professor_id,
            ProfessorDocument.document_id == args.document_id,
        ).first()
        if not vinculo:
            print(f"Vínculo não encontrado: professor {args.professor_id} + documento {args.document_id}.", file=sys.stderr)
            return 1

        db.delete(vinculo)
        db.commit()
        print(f"✓ Documento {args.document_id} desvinculado do professor {args.professor_id}.")
    return 0


def cmd_avaliar(args: argparse.Namespace) -> int:
    """Avalia qualidade de recuperação do Knowledge Engine."""
    import json
    
    gt_path = Path(args.ground_truth)
    if not gt_path.exists():
        print(f"Erro: arquivo de ground truth não encontrado: {gt_path}", file=sys.stderr)
        return 1
    
    # Carrega ground truth
    ground_truth = load_ground_truth(gt_path)
    if not ground_truth:
        print("Erro: ground truth vazio ou inválido.", file=sys.stderr)
        return 1
    
    print(f"Carregado {len(ground_truth)} perguntas de ground truth.")
    print(f"Executando avaliação com k={args.k}...")
    
    with get_session() as db:
        result = evaluate_retrieval(
            db,
            ground_truth,
            k=args.k,
            opportunity_id=args.oportunidade,
            notice_version_id=args.edital,
            document_ids=args.documentos,
        )
    
    # Imprime resumo
    print_evaluation_summary(result)
    
    # Salva resultado se solicitado
    if args.saida:
        output_path = Path(args.saida)
        with open(output_path, "w", encoding="utf-8") as f:
            f.write(result.to_json())
        print(f"\n✓ Resultado salvo em: {output_path}")
    
    return 0


def cmd_avaliar_template(args: argparse.Namespace) -> int:
    """Cria template de ground truth para o usuário preencher."""
    output_path = Path(args.saida)
    create_ground_truth_template(output_path, args.perguntas)
    print(f"✓ Template criado em: {output_path}")
    print(f"  Perguntas: {len(args.perguntas)}")
    print("  Edite o arquivo e preencha 'relevant_chunk_ids' com os IDs dos chunks relevantes.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="athenai conhecimento",
        description="Knowledge Engine — ingestão, busca e Q&A sobre documentos",
    )
    sub = parser.add_subparsers(dest="comando", required=True)

    # importar
    p_import = sub.add_parser("importar", help="Importar arquivo ou diretório")
    p_import.add_argument("caminho", help="Caminho do arquivo ou diretório")
    p_import.add_argument("--oportunidade", type=int, help="ID da oportunidade")
    p_import.add_argument("--edital", type=int, help="ID do edital")
    p_import.add_argument("--disciplina", type=str, default=None, help="Disciplina associada ao material (opcional)")
    p_import.add_argument("--assunto", type=str, default=None, help="Assunto/tópico do material (opcional)")
    p_import.add_argument("--recursivo", action="store_true", default=True, help="Buscar recursivamente (diretórios)")
    p_import.set_defaults(func=cmd_importar)

    # listar
    p_list = sub.add_parser("listar", help="Listar documentos importados")
    p_list.add_argument("--oportunidade", type=int, help="Filtrar por oportunidade")
    p_list.add_argument("--edital", type=int, help="Filtrar por edital")
    p_list.add_argument("--status", choices=["pending", "processing", "ready", "error"], help="Filtrar por status")
    p_list.add_argument("--limite", type=int, default=50, help="Limite de resultados")
    p_list.add_argument("--json", action="store_true", help="Saída estruturada para a interface")
    p_list.set_defaults(func=cmd_listar)

    # mostrar
    p_show = sub.add_parser("mostrar", help="Mostrar detalhes de um documento")
    p_show.add_argument("doc_id", type=int, help="ID do documento")
    p_show.add_argument("--chunks", action="store_true", help="Listar chunks")
    p_show.set_defaults(func=cmd_mostrar)

    # remover
    p_rm = sub.add_parser("remover", help="Remover documento")
    p_rm.add_argument("doc_id", type=int, help="ID do documento")
    p_rm.add_argument("--forcar", "-f", action="store_true", help="Não confirmar")
    p_rm.set_defaults(func=cmd_remover)

    # popular competências (Fase 3.0b)
    p_pop = sub.add_parser(
        "popular-competencias",
        help="Criar conceitos/competências propostos dos tópicos do edital conferido",
    )
    p_pop.add_argument("chave", help="Chave do edital (ex.: ibge-03-2026)")
    p_pop.set_defaults(func=cmd_popular_competencias)

    # validar propostas (Fase 3.0b: aprovação humana da lista popular)
    p_val = sub.add_parser(
        "validar-competencias",
        help="Validar todas as propostas de conceitos/competências pendentes",
    )
    p_val.set_defaults(func=cmd_validar_competencias)

    # buscar
    p_search = sub.add_parser("buscar", help="Buscar nos documentos (FTS5)")
    p_search.add_argument("termo", help="Termo de busca (suporta operadores FTS5)")
    p_search.add_argument("--oportunidade", type=int, help="Filtrar por oportunidade")
    p_search.add_argument("--edital", type=int, help="Filtrar por edital")
    p_search.add_argument("--limite", type=int, default=10, help="Limite de resultados")
    p_search.add_argument("--offset", type=int, default=0, help="Offset para paginação")
    p_search.set_defaults(func=cmd_buscar)

    # perguntar
    p_ask = sub.add_parser("perguntar", help="Perguntar sobre os documentos")
    p_ask.add_argument("pergunta", help="Pergunta a ser respondida")
    p_ask.add_argument("--oportunidade", type=int, help="Filtrar por oportunidade")
    p_ask.add_argument("--edital", type=int, help="Filtrar por edital")
    p_ask.add_argument("--top-k", type=int, default=5, help="Número de chunks para contexto")
    p_ask.set_defaults(func=cmd_perguntar)

    # reindexar
    p_reindex = sub.add_parser("reindexar", help="Reindexar todos os chunks no FTS5")
    p_reindex.set_defaults(func=cmd_reindexar)

    # importar-telegram (ADR-008)
    p_tg = sub.add_parser(
        "importar-telegram",
        help="Importar exportação JSON do Telegram Desktop (result.json)",
    )
    p_tg.add_argument("caminho", help="Pasta da exportação (com result.json) ou o próprio result.json")
    p_tg.add_argument("--oportunidade", type=int, help="ID da oportunidade")
    p_tg.add_argument("--edital", type=int, help="ID do edital")
    p_tg.add_argument(
        "--privados",
        action="store_true",
        help="Incluir também grupos e canais privados (padrão: só canais e supergrupos públicos)",
    )
    p_tg.add_argument(
        "--termos",
        default="curso,apostila,material,edital,concurso,videoaula,pdf",
        help="Indexar só mensagens com um destes termos (separados por vírgula; vazio = todas)",
    )
    p_tg.add_argument(
        "--sem-arquivos",
        action="store_true",
        help="Não importar PDFs/TXT/MD da pasta de mídia da exportação",
    )
    p_tg.add_argument("--chunk", type=int, default=1000, help="Tamanho do chunk em caracteres")
    p_tg.add_argument("--sobreposicao", type=int, default=200, help="Sobreposição entre chunks")
    p_tg.set_defaults(func=cmd_importar_telegram)

    # Professor CRUD (ADR-007)
    prof = sub.add_parser("professor", help="Gerenciar professores configuráveis por matéria (ADR-007)")
    sub_prof = prof.add_subparsers(dest="subcomando_prof", required=True)

    # professor listar
    p_list = sub_prof.add_parser("listar", help="Listar professores")
    p_list.add_argument("--materia", help="Filtrar por matéria (busca parcial)")
    p_list.add_argument("--so-ativos", action="store_true", help="Apenas professores ativos")
    p_list.add_argument("--json", action="store_true", help="Saída JSON")
    p_list.set_defaults(func=cmd_professor_listar)

    # professor criar
    p_criar = sub_prof.add_parser("criar", help="Criar novo professor")
    p_criar.add_argument("nome", help="Nome do professor")
    p_criar.add_argument("materia", help="Matéria do professor")
    p_criar.add_argument("--profundidade", choices=["basico", "medio", "avancado"], default="medio", help="Nível de profundidade")
    p_criar.add_argument("--estilo", choices=["direto", "pistas", "socratico"], default="direto", help="Estilo de explicação")
    p_criar.add_argument("--instrucoes", help="Instruções pedagógicas em JSON")
    p_criar.add_argument("--limit-chunks", type=int, default=8, help="Limite de chunks para contexto")
    p_criar.add_argument("--max-tokens", type=int, default=3000, help="Máximo de tokens para resposta")
    p_criar.set_defaults(func=cmd_professor_criar)

    # professor mostrar
    p_mostrar = sub_prof.add_parser("mostrar", help="Mostrar detalhes de um professor")
    p_mostrar.add_argument("professor_id", type=int, help="ID do professor")
    p_mostrar.add_argument("--json", action="store_true", help="Saída JSON")
    p_mostrar.set_defaults(func=cmd_professor_mostrar)

    # professor editar
    p_editar = sub_prof.add_parser("editar", help="Editar professor")
    p_editar.add_argument("professor_id", type=int, help="ID do professor")
    p_editar.add_argument("--nome", help="Novo nome")
    p_editar.add_argument("--materia", help="Nova matéria")
    p_editar.add_argument("--profundidade", choices=["basico", "medio", "avancado"], help="Nova profundidade")
    p_editar.add_argument("--estilo", choices=["direto", "pistas", "socratico"], help="Novo estilo")
    p_editar.add_argument("--ativo", type=lambda x: x.lower() == "true", help="Ativar/desativar (true/false)")
    p_editar.add_argument("--limit-chunks", type=int, help="Novo limite de chunks")
    p_editar.add_argument("--max-tokens", type=int, help="Novo máximo de tokens")
    p_editar.add_argument("--instrucoes", help="Novas instruções pedagógicas em JSON")
    p_editar.set_defaults(func=cmd_professor_editar)

    # professor remover
    p_remover = sub_prof.add_parser("remover", help="Remover professor")
    p_remover.add_argument("professor_id", type=int, help="ID do professor")
    p_remover.add_argument("--forcar", "-f", action="store_true", help="Não confirmar")
    p_remover.set_defaults(func=cmd_professor_remover)

    # professor vincular-doc
    p_vincular = sub_prof.add_parser("vincular-doc", help="Vincular documento ao professor")
    p_vincular.add_argument("professor_id", type=int, help="ID do professor")
    p_vincular.add_argument("document_id", type=int, help="ID do documento")
    p_vincular.set_defaults(func=cmd_professor_vincular_doc)

    # professor desvincular-doc
    p_desvincular = sub_prof.add_parser("desvincular-doc", help="Desvincular documento do professor")
    p_desvincular.add_argument("professor_id", type=int, help="ID do professor")
    p_desvincular.add_argument("document_id", type=int, help="ID do documento")
    p_desvincular.set_defaults(func=cmd_professor_desvincular_doc)

    # ===== Avaliação de Recuperação =====

    # avaliar
    p_avaliar = sub.add_parser("avaliar", help="Avaliar qualidade de recuperação (retrieval evaluation)")
    p_avaliar.add_argument("ground_truth", help="Arquivo JSON com ground truth (perguntas + chunk_ids relevantes)")
    p_avaliar.add_argument("--k", type=int, default=10, help="Top-K para avaliação")
    p_avaliar.add_argument("--oportunidade", type=int, help="Filtrar por oportunidade")
    p_avaliar.add_argument("--edital", type=int, help="Filtrar por edital")
    p_avaliar.add_argument("--documentos", type=int, nargs="+", help="IDs dos documentos para escopo")
    p_avaliar.add_argument("--saida", help="Arquivo para salvar resultado JSON")
    p_avaliar.set_defaults(func=cmd_avaliar)

    # avaliar-template
    p_template = sub.add_parser("avaliar-template", help="Criar template de ground truth a partir de perguntas")
    p_template.add_argument("perguntas", nargs="+", help="Perguntas para criar template")
    p_template.add_argument("--saida", required=True, help="Arquivo de saída JSON")
    p_template.set_defaults(func=cmd_avaliar_template)

    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


# --- Funções auxiliares para testes ---

class ErroDocumento(Exception):
    """Erro em operações de documento."""
    pass


def listar_documentos(
    db: Session,
    opportunity_id: Optional[int] = None,
    edital_id: Optional[int] = None,
    status: Optional[str] = None,
    limite: int = 50,
) -> list[Document]:
    """Lista documentos com filtros opcionais."""
    query = db.query(Document)

    if opportunity_id:
        query = query.filter(Document.opportunity_id == opportunity_id)
    if edital_id:
        query = query.filter(Document.notice_version_id == edital_id)
    if status:
        query = query.filter(Document.status == status)

    return query.order_by(Document.created_at.desc()).limit(limite).all()


def obter_documento(
    db: Session,
    doc_id: int,
    incluir_chunks: bool = False,
) -> Optional[Document]:
    """Obtém documento por ID."""
    doc = db.query(Document).filter(Document.id == doc_id).first()
    return doc


def remover_documento(db: Session, doc_id: int, forcar: bool = True) -> bool:
    """Remove documento e seus chunks."""
    doc = db.query(Document).filter(Document.id == doc_id).first()
    if not doc:
        return False

    # Remove do FTS5 primeiro
    from athenai.knowledge.ingestion import remove_document_fts5
    remove_document_fts5(db, doc.id)

    # Remove documento (cascata remove chunks)
    db.delete(doc)
    db.commit()
    return True


if __name__ == "__main__":
    sys.exit(main())