"""Testes de integração para Simulados (GEMINI 10.4)."""

import json
import tempfile
from pathlib import Path

import pytest

from athenai.questions import (
    DisciplinaComposicao,
    ErroComposicaoInvalida,
    ErroEstadoInvalido,
    ErroSimulado,
    gerar_simulado,
    iniciar_simulado,
    responder_item_simulado,
    concluir_simulado,
    gerar_relatorio_simulado,
    listar_simulados,
    importar_questoes_json,
    SimuladoItem,
    Simulado,
)
from athenai.questions.models import Question, Attempt
from athenai.contests.models import NoticeVersion, Position, Discipline, ORIGEM_CONFERIDO
from athenai.core.config import Settings
from athenai.core.database import Base, make_engine, make_session_factory


@pytest.fixture(scope="session")
def engine():
    engine = make_engine(Settings(db_path=Path(":memory:")).db_path)
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def Sessao(engine):
    return make_session_factory(engine)


@pytest.fixture(scope="session")
def db_com_questoes_ibge(Sessao):
    """Fixture que importa questões do IBGE Recenseador 2026 e cria estrutura de edital."""
    with Sessao() as db:
        # 1. Importar questões do IBGE Recenseador 2026
        fixture_path = Path(__file__).parent.parent / "fixtures" / "questoes_ibge_recenseador_2026.json"
        with open(fixture_path, "r", encoding="utf-8") as f:
            dados = json.load(f)

        banca = dados["banca"]
        ano = dados["ano"]
        orgao = dados["orgao"]
        cargo = dados["cargo"]
        questoes = dados["questoes"]

        # Escrever questões em arquivo temporário (formato: lista de questões)
        with tempfile.NamedTemporaryFile(mode="w", suffix=".json", delete=False, encoding="utf-8") as tmp:
            json.dump(questoes, tmp, ensure_ascii=False)
            tmp_path = Path(tmp.name)

        try:
            estatisticas = importar_questoes_json(
                db,
                tmp_path,
                origem="importado",
                banca_default=banca,
                ano_default=ano,
                orgao_default=orgao,
                cargo_default=cargo,
            )
            db.commit()
            assert estatisticas["importadas"] == 14
            assert estatisticas["ignoradas_duplicadas"] == 0
        finally:
            tmp_path.unlink()

        # 2. Criar estrutura de edital para diagnóstico
        nv = NoticeVersion(
            chave="ibge-03-2026",
            versao=1,
            arquivo="ibge_2026_recenseador.pdf",
            hash_sha256="hash_teste_ibge_2026",
            extracao_estado="conferido",
            texto_por_pagina=[{"pagina": 1, "texto": "teste"}],
        )
        db.add(nv)
        db.flush()

        pos = Position(
            notice_version_id=nv.id,
            nome=cargo,
            origem=ORIGEM_CONFERIDO,
            estado_revisao="confirmado",
        )
        db.add(pos)
        db.flush()

        # Disciplinas do edital - usando as reais do edital v11
        for disc_nome in ["Língua Portuguesa", "Matemática", "Conhecimentos Técnicos"]:
            d = Discipline(position_id=pos.id, nome=disc_nome)
            db.add(d)

        db.commit()

        yield {
            "banca": banca,
            "ano": ano,
            "orgao": orgao,
            "cargo": cargo,
            "edital_chave": "ibge-03-2026",
            "posicao_id": pos.id,
        }


class TestSimulados:
    """Testes de simulados completos."""

    def test_gerar_simulado_com_fixture_ibge(self, Sessao, db_com_questoes_ibge):
        """Testa geração de simulado usando a fixture IBGE."""
        with Sessao() as db:
            edital_chave = db_com_questoes_ibge["edital_chave"]
            cargo = "Recenseador"

            # Fixture tem: Língua Portuguesa (8), Raciocínio Lógico (6)
            composicao = [
                DisciplinaComposicao(disciplina="Língua Portuguesa", qtd=5, peso=1.0),
                DisciplinaComposicao(disciplina="Raciocínio Lógico", qtd=3, peso=1.0),
            ]

            simulado = gerar_simulado(
                db,
                edital_chave=edital_chave,
                cargo=cargo,
                nome="Simulado Teste IBGE",
                composicao=composicao,
                seed=42,
            )

            assert simulado.id is not None
            assert simulado.estado == "rascunho"
            assert simulado.total_questoes == 8
            assert simulado.edital_chave == edital_chave
            assert simulado.cargo == cargo

            # Verificar itens
            itens = db.query(SimuladoItem).filter_by(simulado_id=simulado.id).all()
            assert len(itens) == 8

            # Verificar distribuição por disciplina
            por_disc = {}
            for item in itens:
                por_disc[item.disciplina] = por_disc.get(item.disciplina, 0) + 1

            assert por_disc.get("Língua Portuguesa", 0) == 5
            assert por_disc.get("Raciocínio Lógico", 0) == 3

    def test_gerar_simulado_questoes_insuficientes_gera_parcial_com_aviso(
        self, Sessao, db_com_questoes_ibge
    ):
        """Pedir 100 com 8 no banco: gera parcial com aviso (não falha)."""
        with Sessao() as db:
            edital_chave = db_com_questoes_ibge["edital_chave"]
            cargo = "Recenseador"

            composicao = [
                DisciplinaComposicao(disciplina="Língua Portuguesa", qtd=100, peso=1.0),
            ]

            simulado = gerar_simulado(
                db,
                edital_chave=edital_chave,
                cargo=cargo,
                nome="Simulado Parcial",
                composicao=composicao,
            )

            assert simulado.total_questoes == 8
            assert len(simulado.avisos) == 1
            assert "faltam 92" in simulado.avisos[0]

    def test_gerar_simulado_nenhuma_questao_gera_erro(self, Sessao):
        """Falha só quando o banco não tem NENHUMA questão para a composição."""
        with Sessao() as db:
            composicao = [
                DisciplinaComposicao(disciplina="Disciplina Inexistente", qtd=10),
            ]

            with pytest.raises(ErroComposicaoInvalida, match="nenhuma questão"):
                gerar_simulado(
                    db,
                    edital_chave="ibge-03-2026",
                    cargo="Recenseador",
                    nome="Simulado Impossível",
                    composicao=composicao,
                )

    def test_fluxo_completo_simulado(self, Sessao, db_com_questoes_ibge):
        """Testa fluxo completo: gerar → iniciar → responder → concluir → relatório."""
        with Sessao() as db:
            edital_chave = db_com_questoes_ibge["edital_chave"]
            cargo = "Recenseador"

            # Fixture tem: Língua Portuguesa (8), Raciocínio Lógico (6)
            composicao = [
                DisciplinaComposicao(disciplina="Língua Portuguesa", qtd=4, peso=1.0),
                DisciplinaComposicao(disciplina="Raciocínio Lógico", qtd=3, peso=1.0),
            ]

            # 1. Gerar
            simulado = gerar_simulado(
                db,
                edital_chave=edital_chave,
                cargo=cargo,
                nome="Simulado Completo",
                composicao=composicao,
                seed=123,
            )
            simulado_id = simulado.id
            assert simulado.estado == "rascunho"

            # 2. Iniciar
            simulado = iniciar_simulado(db, simulado_id)
            assert simulado.estado == "em_andamento"
            assert simulado.iniciado_em is not None

            # 3. Responder todas as questões (acertar as 4 primeiras, errar as 3 últimas)
            itens = db.query(SimuladoItem).filter_by(simulado_id=simulado_id).order_by(SimuladoItem.ordem).all()
            for i, item in enumerate(itens):
                if i < 4:
                    resposta = item.gabarito  # acertar
                else:
                    resposta = "A" if item.gabarito != "A" else "B"  # errar

                item_resp = responder_item_simulado(
                    db, simulado_id, item.ordem, resposta, tempo_segundos=60, confianca_declarada=80
                )
                assert item_resp.resposta == resposta
                if i < 4:
                    assert item_resp.acerto is True
                else:
                    assert item_resp.acerto is False

            # 4. Concluir
            simulado = concluir_simulado(db, simulado_id)
            assert simulado.estado == "concluido"
            assert simulado.concluido_em is not None
            assert simulado.acertos == 4
            assert simulado.total_questoes == 7
            assert simulado.taxa_acerto == pytest.approx(57.14, rel=0.01)

            # 5. Relatório
            relatorio = gerar_relatorio_simulado(db, simulado_id)
            assert relatorio.simulado_id == simulado_id
            assert relatorio.total_questoes == 7
            assert relatorio.acertos == 4
            assert relatorio.taxa_acerto == pytest.approx(57.14, rel=0.01)
            assert len(relatorio.por_disciplina) == 2

            # Verificar que tentativas foram registradas no banco de questões
            tentativas = db.query(Attempt).filter_by(tipo_sessao="simulado").all()
            assert len(tentativas) == 7
            for t in tentativas:
                assert t.nivel_assistencia == "avaliacao"
                assert t.tipo_sessao == "simulado"

    def test_responder_questao_ja_respondida(self, Sessao, db_com_questoes_ibge):
        """Testa erro ao responder questão já respondida."""
        with Sessao() as db:
            edital_chave = db_com_questoes_ibge["edital_chave"]
            cargo = "Recenseador"

            composicao = [
                DisciplinaComposicao(disciplina="Língua Portuguesa", qtd=2, peso=1.0),
            ]

            simulado = gerar_simulado(
                db, edital_chave=edital_chave, cargo=cargo, nome="Teste", composicao=composicao
            )
            iniciar_simulado(db, simulado.id)

            # Responder primeira vez
            responder_item_simulado(db, simulado.id, 1, "A")
            db.commit()

            # Tentar responder de novo
            with pytest.raises(ErroSimulado, match="já foi respondido"):
                responder_item_simulado(db, simulado.id, 1, "B")

    def test_concluir_duas_vezes_nao_duplica_tentativas(self, Sessao, db_com_questoes_ibge):
        """Reconcluir levanta ErroEstadoInvalido e não registra tentativas de novo."""
        with Sessao() as db:
            simulado = gerar_simulado(
                db,
                edital_chave=db_com_questoes_ibge["edital_chave"],
                cargo="Recenseador",
                nome="Simulado Reconclusão",
                composicao=[DisciplinaComposicao(disciplina="Língua Portuguesa", qtd=2, peso=1.0)],
                seed=7,
            )
            simulado_id = simulado.id
            iniciar_simulado(db, simulado_id)
            itens = (
                db.query(SimuladoItem)
                .filter_by(simulado_id=simulado_id)
                .order_by(SimuladoItem.ordem)
                .all()
            )
            itens[0].resposta = itens[0].gabarito
            itens[0].acerto = True
            itens[1].resposta = "pulei"
            itens[1].acerto = None
            db.commit()

            antes = db.query(Attempt).filter_by(tipo_sessao="simulado").count()
            concluir_simulado(db, simulado_id)
            depois = db.query(Attempt).filter_by(tipo_sessao="simulado").count()
            assert depois == antes + 1  # só a respondida; pulada não vira tentativa

            with pytest.raises(ErroEstadoInvalido):
                concluir_simulado(db, simulado_id)
            assert db.query(Attempt).filter_by(tipo_sessao="simulado").count() == depois

    def test_concluir_sem_iniciar(self, Sessao, db_com_questoes_ibge):
        """Testa erro ao concluir simulado que não foi iniciado."""
        with Sessao() as db:
            edital_chave = db_com_questoes_ibge["edital_chave"]
            cargo = "Recenseador"

            composicao = [
                DisciplinaComposicao(disciplina="Língua Portuguesa", qtd=2, peso=1.0),
            ]

            simulado = gerar_simulado(
                db, edital_chave=edital_chave, cargo=cargo, nome="Teste", composicao=composicao
            )
            # Não iniciou

            with pytest.raises(ErroEstadoInvalido):
                concluir_simulado(db, simulado.id)

    def test_relatorio_sem_concluir(self, Sessao, db_com_questoes_ibge):
        """Testa erro ao gerar relatório de simulado não concluído."""
        with Sessao() as db:
            edital_chave = db_com_questoes_ibge["edital_chave"]
            cargo = "Recenseador"

            composicao = [
                DisciplinaComposicao(disciplina="Língua Portuguesa", qtd=2, peso=1.0),
            ]

            simulado = gerar_simulado(
                db, edital_chave=edital_chave, cargo=cargo, nome="Teste", composicao=composicao
            )
            iniciar_simulado(db, simulado.id)
            # Não concluiu

            with pytest.raises(ErroEstadoInvalido):
                gerar_relatorio_simulado(db, simulado.id)

    def test_listar_simulados(self, Sessao, db_com_questoes_ibge):
        """Testa listagem de simulados."""
        with Sessao() as db:
            edital_chave = db_com_questoes_ibge["edital_chave"]
            cargo = "Recenseador"

            composicao = [
                DisciplinaComposicao(disciplina="Língua Portuguesa", qtd=2, peso=1.0),
            ]

            # Gerar dois simulados
            sim1 = gerar_simulado(
                db, edital_chave=edital_chave, cargo=cargo, nome="Simulado 1", composicao=composicao
            )
            sim2 = gerar_simulado(
                db, edital_chave=edital_chave, cargo=cargo, nome="Simulado 2", composicao=composicao
            )

            simulados = listar_simulados(db, edital_chave)
            assert len(simulados) >= 2

            # Verificar ordem (mais recente primeiro)
            assert simulados[0].id == sim2.id
            assert simulados[1].id == sim1.id

    def test_simulado_com_peso_diferente(self, Sessao, db_com_questoes_ibge):
        """Testa cálculo de nota ponderada com pesos diferentes."""
        with Sessao() as db:
            edital_chave = db_com_questoes_ibge["edital_chave"]
            cargo = "Recenseador"

            # Usar disciplinas que existem na fixture
            composicao = [
                DisciplinaComposicao(disciplina="Língua Portuguesa", qtd=4, peso=2.0),  # peso 2
                DisciplinaComposicao(disciplina="Raciocínio Lógico", qtd=3, peso=1.0),  # peso 1
            ]

            simulado = gerar_simulado(
                db,
                edital_chave=edital_chave,
                cargo=cargo,
                nome="Peso Diferente",
                composicao=composicao,
                seed=999,
            )
            iniciar_simulado(db, simulado.id)

            # Responder: acertar todas de LP (peso 2), errar todas de RL (peso 1)
            itens = db.query(SimuladoItem).filter_by(simulado_id=simulado.id).order_by(SimuladoItem.ordem).all()
            for item in itens:
                if item.disciplina == "Língua Portuguesa":
                    responder_item_simulado(db, simulado.id, item.ordem, item.gabarito)
                else:
                    responder_item_simulado(db, simulado.id, item.ordem, "A" if item.gabarito != "A" else "B")

            simulado = concluir_simulado(db, simulado.id)

            # Nota ponderada: LP 100% * 2 + RL 0% * 1 = 200 / 3 = 66.67%
            assert simulado.nota_ponderada is not None
            assert simulado.nota_ponderada == pytest.approx(66.67, rel=0.01)

            relatorio = gerar_relatorio_simulado(db, simulado.id)
            assert relatorio.nota_ponderada == pytest.approx(66.67, rel=0.01)

    def test_resposta_pulei(self, Sessao, db_com_questoes_ibge):
        """Testa resposta 'pulei' não conta como erro nem acerto."""
        with Sessao() as db:
            edital_chave = db_com_questoes_ibge["edital_chave"]
            cargo = "Recenseador"

            composicao = [
                DisciplinaComposicao(disciplina="Língua Portuguesa", qtd=3, peso=1.0),
            ]

            simulado = gerar_simulado(
                db,
                edital_chave=edital_chave,
                cargo=cargo,
                nome="Com Pulei",
                composicao=composicao,
                seed=111,
            )
            iniciar_simulado(db, simulado.id)

            itens = db.query(SimuladoItem).filter_by(simulado_id=simulado.id).order_by(SimuladoItem.ordem).all()
            # Acertar 1, pular 1, errar 1
            responder_item_simulado(db, simulado.id, itens[0].ordem, itens[0].gabarito)
            responder_item_simulado(db, simulado.id, itens[1].ordem, "pulei")
            responder_item_simulado(db, simulado.id, itens[2].ordem, "A" if itens[2].gabarito != "A" else "B")

            simulado = concluir_simulado(db, simulado.id)

            # total_questoes permanece o total do simulado (3), mas acertos/taxa usam apenas respondidas
            # respondidas = 2 (1 acerto + 1 erro, pulei não conta como respondida para taxa)
            assert simulado.total_questoes == 3  # total de questões no simulado
            assert simulado.acertos == 1
            assert simulado.taxa_acerto == 50.0

            relatorio = gerar_relatorio_simulado(db, simulado.id)
            assert relatorio.total_questoes == 2  # relatório mostra respondidas
            assert relatorio.acertos == 1

    def test_concluir_simulado_atomico_rollback_em_erro(self, Sessao, db_com_questoes_ibge, monkeypatch):
        """B6: concluir_simulado deve ser atômico - se falhar no meio, estado e tentativas 'avaliacao' fazem rollback."""
        import athenai.questions.simulados as simulados_mod
        original_registrar = simulados_mod.registrar_tentativa

        call_count = {"count": 0}

        def registrar_tentativa_com_erro(*args, **kwargs):
            call_count["count"] += 1
            if call_count["count"] == 3:  # Falha na 3ª tentativa
                raise RuntimeError("Erro simulado durante registro")
            return original_registrar(*args, **kwargs)

        monkeypatch.setattr(simulados_mod, "registrar_tentativa", registrar_tentativa_com_erro)

        with Sessao() as db:
            edital_chave = db_com_questoes_ibge["edital_chave"]
            cargo = "Recenseador"

            composicao = [
                DisciplinaComposicao(disciplina="Língua Portuguesa", qtd=2, peso=1.0),
                DisciplinaComposicao(disciplina="Raciocínio Lógico", qtd=2, peso=1.0),
            ]

            simulado = gerar_simulado(
                db, edital_chave=edital_chave, cargo=cargo, nome="Atomic Test", composicao=composicao
            )
            iniciar_simulado(db, simulado.id)

            # Limpar tentativas anteriores de outros testes (banco compartilhado session-scoped)
            db.query(Attempt).filter_by(tipo_sessao="simulado", nivel_assistencia="avaliacao").delete()
            db.commit()

            # Definir respostas diretamente nos itens (sem chamar responder_item_simulado que faz commit)
            itens = db.query(SimuladoItem).filter_by(simulado_id=simulado.id).order_by(SimuladoItem.ordem).all()
            for item in itens:
                item.resposta = item.gabarito
                item.tempo_segundos = 60
                item.confianca_declarada = 80
                item.acerto = True
            # NÃO fazer commit aqui - as respostas ficam na transação

            # Tentar concluir - deve falhar e fazer rollback
            with pytest.raises(RuntimeError, match="Erro simulado durante registro"):
                concluir_simulado(db, simulado.id)

            # Verificar rollback: simulado deve permanecer em "em_andamento"
            db.rollback()  # Limpar estado da sessão após exceção
            simulado_check = db.get(Simulado, simulado.id)
            assert simulado_check.estado == "em_andamento"
            assert simulado_check.concluido_em is None
            assert simulado_check.acertos == 0  # default, não alterado
            assert simulado_check.taxa_acerto == 0.0

            # Verificar que nenhuma tentativa 'avaliacao' foi persistida (rollback do concluir_simulado)
            tentativas_avaliacao = db.query(Attempt).filter_by(tipo_sessao="simulado", nivel_assistencia="avaliacao").all()
            assert len(tentativas_avaliacao) == 0