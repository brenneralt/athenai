"""Benchmarking e métricas finais (Fase 4, GEMINI 13).

Mede tempo, memória e CPU para operações-chave do AthenAI.
"""

from __future__ import annotations

import gc
import os
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Any

try:
    import psutil
    PSUTIL_AVAILABLE = True
except ImportError:
    PSUTIL_AVAILABLE = False


@dataclass
class BenchmarkResult:
    """Resultado de um benchmark."""
    nome: str
    tempo_segundos: float
    memoria_mb: float
    cpu_percent: float
    sucesso: bool = True
    erro: str | None = None
    metadados: dict = field(default_factory=dict)

    def __str__(self) -> str:
        status = "OK" if self.sucesso else f"ERRO: {self.erro}"
        return (
            f"{self.nome}: {self.tempo_segundos:.3f}s, "
            f"{self.memoria_mb:.1f}MB, "
            f"{self.cpu_percent:.1f}% CPU — {status}"
        )


@dataclass
class BenchmarkSuite:
    """Suíte de benchmarks."""
    resultados: list[BenchmarkResult] = field(default_factory=list)

    def adicionar(self, resultado: BenchmarkResult) -> None:
        self.resultados.append(resultado)

    def resumo(self) -> str:
        if not self.resultados:
            return "Nenhum benchmark executado."

        total_tempo = sum(r.tempo_segundos for r in self.resultados)
        max_mem = max(r.memoria_mb for r in self.resultados)
        sucessos = sum(1 for r in self.resultados if r.sucesso)

        linhas = [f"=== Resumo dos Benchmarks ({len(self.resultados)} testes) ==="]
        for r in self.resultados:
            linhas.append(f"  {r}")
        linhas.append("")
        linhas.append(f"Tempo total: {total_tempo:.3f}s")
        linhas.append(f"Pico de memória: {max_mem:.1f}MB")
        linhas.append(f"Sucessos: {sucessos}/{len(self.resultados)}")
        return "\n".join(linhas)

    def salvar_json(self, caminho: Path) -> None:
        import json
        data = {
            "resultados": [
                {
                    "nome": r.nome,
                    "tempo_segundos": r.tempo_segundos,
                    "memoria_mb": r.memoria_mb,
                    "cpu_percent": r.cpu_percent,
                    "sucesso": r.sucesso,
                    "erro": r.erro,
                    "metadados": r.metadados,
                }
                for r in self.resultados
            ],
            "resumo": {
                "total_testes": len(self.resultados),
                "tempo_total_segundos": sum(r.tempo_segundos for r in self.resultados),
                "pico_memoria_mb": max((r.memoria_mb for r in self.resultados), default=0),
                "sucessos": sum(1 for r in self.resultados if r.sucesso),
            }
        }
        caminho.write_text(json.dumps(data, indent=2, ensure_ascii=False))


def _get_process() -> "psutil.Process | None":
    if not PSUTIL_AVAILABLE:
        return None
    return psutil.Process(os.getpid())


@contextmanager
def medir(nome: str) -> Any:
    """Context manager para medir tempo, memória e CPU."""
    gc.collect()
    proc = _get_process()

    if proc:
        mem_inicio = proc.memory_info().rss / 1024 / 1024
        cpu_inicio = proc.cpu_percent(interval=None)
    else:
        mem_inicio = 0
        cpu_inicio = 0

    inicio = time.perf_counter()
    erro = None
    sucesso = True

    try:
        yield
    except Exception as e:
        erro = str(e)
        sucesso = False
        raise
    finally:
        fim = time.perf_counter()
        tempo = fim - inicio

        if proc:
            mem_fim = proc.memory_info().rss / 1024 / 1024
            cpu_fim = proc.cpu_percent(interval=None)
            memoria_mb = max(mem_fim - mem_inicio, 0)
            cpu_percent = max(cpu_fim - cpu_inicio, 0)
        else:
            memoria_mb = 0
            cpu_percent = 0

        resultado = BenchmarkResult(
            nome=nome,
            tempo_segundos=tempo,
            memoria_mb=memoria_mb,
            cpu_percent=cpu_percent,
            sucesso=sucesso,
            erro=erro,
        )
        print(f"[BENCHMARK] {resultado}")


def executar_benchmark(
    nome: str,
    funcao: Callable[[], Any],
    suite: BenchmarkSuite | None = None,
) -> BenchmarkResult:
    """Executa um benchmark individual."""
    gc.collect()
    proc = _get_process()

    if proc:
        mem_inicio = proc.memory_info().rss / 1024 / 1024
        cpu_inicio = proc.cpu_percent(interval=None)
    else:
        mem_inicio = 0
        cpu_inicio = 0

    inicio = time.perf_counter()
    erro = None
    sucesso = True

    try:
        funcao()
    except Exception as e:
        erro = str(e)
        sucesso = False

    fim = time.perf_counter()
    tempo = fim - inicio

    if proc:
        mem_fim = proc.memory_info().rss / 1024 / 1024
        cpu_fim = proc.cpu_percent(interval=None)
        memoria_mb = max(mem_fim - mem_inicio, 0)
        cpu_percent = max(cpu_fim - cpu_inicio, 0)
    else:
        memoria_mb = 0
        cpu_percent = 0

    resultado = BenchmarkResult(
        nome=nome,
        tempo_segundos=tempo,
        memoria_mb=memoria_mb,
        cpu_percent=cpu_percent,
        sucesso=sucesso,
        erro=erro,
    )

    if suite:
        suite.adicionar(resultado)

    return resultado


def rodar_benchmarks_completos() -> BenchmarkSuite:
    """Executa suíte completa de benchmarks do AthenAI."""
    suite = BenchmarkSuite()

    # Importações dos modelos para registrar as tabelas no Base.metadata
    import athenai.core.models  # noqa: F401
    import athenai.profile.models  # noqa: F401
    import athenai.interview.models  # noqa: F401
    import athenai.contests.models  # noqa: F401
    import athenai.questions.models  # noqa: F401
    import athenai.knowledge.models  # noqa: F401

    from athenai.core.database import Base, make_engine, make_session_factory
    from athenai.core.config import Settings
    from pathlib import Path

    print("=== Iniciando benchmarks AthenAI (Fase 4) ===\n")

    # 1. Inicialização do banco (em memória)
    def bench_db_init():
        engine = make_engine(Settings(db_path=Path(":memory:")).db_path)
        Base.metadata.create_all(engine)
        engine.dispose()

    executar_benchmark("db_init_memory", bench_db_init, suite)

    # 2. Importação de questões (JSON pequeno - inline test data)
    def bench_import_questions():
        from athenai.questions.importador import importar_questoes_json
        import json
        import tempfile

        engine = make_engine(Settings(db_path=Path(":memory:")).db_path)
        Base.metadata.create_all(engine)
        Sessao = make_session_factory(engine)
        with Sessao() as db:
            # Create inline test data matching expected format (list of questions)
            test_data = [
                {
                    "disciplina": "Português",
                    "assunto": "Concordância",
                    "enunciado": "Teste 1",
                    "alternativas": {"A": "a", "B": "b", "C": "c", "D": "d"},
                    "gabarito": "A",
                    "origem": "importado"
                },
                {
                    "disciplina": "Matemática",
                    "assunto": "Porcentagem",
                    "enunciado": "Teste 2",
                    "alternativas": {"A": "a", "B": "b", "C": "c", "D": "d"},
                    "gabarito": "B",
                    "origem": "importado"
                },
            ]
            with tempfile.NamedTemporaryFile(mode='w', suffix='.json', delete=False) as f:
                json.dump(test_data, f)
                temp_path = f.name
            try:
                importar_questoes_json(
                    db=db,
                    caminho=Path(temp_path),
                    banca_default="Cebraspe",
                    ano_default=2026,
                    orgao_default="IBGE",
                    cargo_default="Recenseador",
                )
            finally:
                import os
                os.unlink(temp_path)
        engine.dispose()

    executar_benchmark("import_questions_14", bench_import_questions, suite)

    # 3. Busca FTS5 (após ingestão de documento simples)
    def bench_fts5_search():
        from athenai.knowledge.ingestion import ingest_file
        from athenai.knowledge.search import search_chunks
        from athenai.contests.models import NoticeVersion
        from sqlalchemy import text
        import tempfile
        from datetime import date

        engine = make_engine(Settings(db_path=Path(":memory:")).db_path)
        Base.metadata.create_all(engine)
        Sessao = make_session_factory(engine)
        with Sessao() as db:
            # Create FTS5 virtual table and triggers (from migration)
            db.execute(text("""
                CREATE VIRTUAL TABLE document_chunk_fts USING fts5(
                    chunk_id UNINDEXED,
                    document_id UNINDEXED,
                    chunk_index UNINDEXED,
                    page_start UNINDEXED,
                    page_end UNINDEXED,
                    text_clean,
                    tokenize='unicode61'
                );
            """))
            db.execute(text("""
                CREATE TRIGGER document_chunk_fts_ai AFTER INSERT ON document_chunk BEGIN
                    INSERT INTO document_chunk_fts(chunk_id, document_id, chunk_index, page_start, page_end, text_clean)
                    VALUES (new.id, new.document_id, new.chunk_index, new.page_start, new.page_end, new.text_clean);
                END;
            """))
            db.execute(text("""
                CREATE TRIGGER document_chunk_fts_ad AFTER DELETE ON document_chunk BEGIN
                    DELETE FROM document_chunk_fts WHERE chunk_id = old.id;
                END;
            """))
            db.execute(text("""
                CREATE TRIGGER document_chunk_fts_au AFTER UPDATE ON document_chunk BEGIN
                    DELETE FROM document_chunk_fts WHERE chunk_id = old.id;
                    INSERT INTO document_chunk_fts(chunk_id, document_id, chunk_index, page_start, page_end, text_clean)
                    VALUES (new.id, new.document_id, new.chunk_index, new.page_start, new.page_end, new.text_clean);
                END;
            """))
            db.flush()
            
            # Create a simple text file for ingestion
            with tempfile.NamedTemporaryFile(mode='w', suffix='.txt', delete=False) as f:
                f.write("Direito administrativo é um ramo do direito público. " * 100)
                temp_path = f.name
            try:
                # First create a notice_version
                nv = NoticeVersion(chave="teste", versao=1, arquivo="teste.pdf", hash_sha256="abc", data_publicacao=date(2024, 1, 1), texto_por_pagina=[])
                db.add(nv)
                db.flush()
                ingest_file(db, temp_path, notice_version_id=nv.id)
            finally:
                import os
                os.unlink(temp_path)
            search_chunks(db, "direito", limit=10)
        engine.dispose()

    executar_benchmark("fts5_search", bench_fts5_search, suite)

    # 4. Geração de plano reverso
    def bench_planejamento_reverso():
        from athenai.contests.planejamento import gerar_plano_semanal
        from athenai.contests.models import NoticeVersion, Position, Discipline
        from datetime import date

        engine = make_engine(Settings(db_path=Path(":memory:")).db_path)
        Base.metadata.create_all(engine)
        Sessao = make_session_factory(engine)
        with Sessao() as db:
            # Create notice_version first
            nv = NoticeVersion(chave="ibge-03-2026", versao=1, arquivo="teste.pdf", hash_sha256="abc", data_publicacao=date(2024, 1, 1), texto_por_pagina=[])
            db.add(nv)
            db.flush()

            pos = Position(
                notice_version_id=nv.id,
                nome="Recenseador",
                escolaridade_exigida="Fundamental",
                origem="confirmado",
                estado_revisao="revisado",
            )
            db.add(pos)
            db.flush()

            # Update nv with position_id
            nv.position_id = pos.id
            db.flush()

            for i, (nome, qtd, peso) in enumerate([("Língua Portuguesa", 15, 1), ("Matemática", 15, 1), ("Conhecimentos Técnicos", 30, 1)]):
                disc = Discipline(position_id=pos.id, nome=nome, quantidade_questoes=qtd, peso=peso)
                db.add(disc)
            db.commit()

            gerar_plano_semanal(db, pos=pos, hoje=date(2026, 11, 30))
        engine.dispose()

    executar_benchmark("planejamento_reverso", bench_planejamento_reverso, suite)

    # 5. Construção do grafo de conhecimento
    def bench_grafo_construcao():
        from athenai.questions.grafo import construir_grafo
        from athenai.questions.models import Question, Attempt

        engine = make_engine(Settings(db_path=Path(":memory:")).db_path)
        Base.metadata.create_all(engine)
        Sessao = make_session_factory(engine)
        with Sessao() as db:
            q1 = Question(banca="FGV", ano=2023, orgao="TCU", cargo="Analista", disciplina="Direito", assunto="Administrativo", enunciado="Q1", gabarito="A", origem="importado")
            q2 = Question(banca="FGV", ano=2023, orgao="TCU", cargo="Analista", disciplina="Direito", assunto="Constitucional", enunciado="Q2", gabarito="B", origem="importado")
            db.add_all([q1, q2])
            db.flush()
            db.add_all([
                Attempt(question_id=q1.id, resposta="A", acerto=True, nivel_assistencia="independente", tipo_sessao="estudo"),
                Attempt(question_id=q2.id, resposta="B", acerto=False, nivel_assistencia="independente", tipo_sessao="estudo"),
            ])
            db.commit()
            construir_grafo(db)
        engine.dispose()

    executar_benchmark("grafo_construcao", bench_grafo_construcao, suite)

    # 6. Professor adaptativo - estimativa de domínio
    def bench_professor_dominio():
        from athenai.questions.teaching.professor import ProfessorContext, estimar_dominio_habilidade
        from athenai.questions.tentativas import registrar_tentativa
        from athenai.questions.models import Question

        engine = make_engine(Settings(db_path=Path(":memory:")).db_path)
        Base.metadata.create_all(engine)
        Sessao = make_session_factory(engine)
        with Sessao() as db:
            q = Question(banca="CESPE", ano=2023, orgao="IBGE", cargo="Recenseador", disciplina="Português", assunto="Acentuação", enunciado="Q", gabarito="A", origem="importado")
            db.add(q)
            db.flush()
            for _ in range(10):
                registrar_tentativa(db, q.id, "A", nivel_assistencia="independente", tipo_sessao="estudo")
            db.commit()

            ctx = ProfessorContext(edital_chave="ibge-03-2026", disciplinas=["Português"], prioridades={})
            estimar_dominio_habilidade(ctx, "Português")
        engine.dispose()

    executar_benchmark("professor_dominio", bench_professor_dominio, suite)

    # 7. Simulado - geração e conclusão
    def bench_simulado():
        from athenai.questions.simulados import gerar_simulado, iniciar_simulado, concluir_simulado, DisciplinaComposicao
        from athenai.questions import SimuladoItem
        from athenai.questions.models import Question
        from athenai.contests.models import NoticeVersion, Position, Discipline
        from datetime import date

        engine = make_engine(Settings(db_path=Path(":memory:")).db_path)
        Base.metadata.create_all(engine)
        Sessao = make_session_factory(engine)
        with Sessao() as db:
            # Create notice_version first
            nv = NoticeVersion(chave="ibge-03-2026", versao=1, arquivo="teste.pdf", hash_sha256="abc", data_publicacao=date(2024, 1, 1), texto_por_pagina=[])
            db.add(nv)
            db.flush()

            pos = Position(
                notice_version_id=nv.id,
                nome="Recenseador",
                escolaridade_exigida="Fundamental",
                origem="confirmado",
                estado_revisao="revisado",
            )
            db.add(pos)
            db.flush()

            nv.position_id = pos.id
            db.flush()

            for i, (nome, qtd, peso) in enumerate([("Português", 5, 1), ("Matemática", 5, 1)]):
                disc = Discipline(position_id=pos.id, nome=nome, quantidade_questoes=qtd, peso=peso)
                db.add(disc)
            db.flush()

            for i in range(10):
                d = "Português" if i < 5 else "Matemática"
                q = Question(banca="Cebraspe", ano=2023, orgao="IBGE", cargo="Recenseador", disciplina=d, assunto="Geral", enunciado=f"Q{i}", gabarito="A", origem="importado")
                db.add(q)
            db.commit()

            sim = gerar_simulado(
                db,
                edital_chave="ibge-03-2026",
                cargo="Recenseador",
                nome="Simulado Teste",
                composicao=[
                    DisciplinaComposicao(disciplina="Português", qtd=5),
                    DisciplinaComposicao(disciplina="Matemática", qtd=5),
                ],
                seed=42,
            )
            iniciar_simulado(db, sim.id)
            items = db.query(SimuladoItem).filter_by(simulado_id=sim.id).all()
            for item in items:
                db.query(SimuladoItem).filter_by(id=item.id).update({"resposta": "A", "tempo_segundos": 60})
            db.commit()
            concluir_simulado(db, sim.id)
        engine.dispose()

    executar_benchmark("simulado_completo", bench_simulado, suite)

    print(f"\n{suite.resumo()}")
    return suite


if __name__ == "__main__":
    suite = rodar_benchmarks_completos()
    suite.salvar_json(Path("benchmark_results.json"))
    print("\nResultados salvos em benchmark_results.json")