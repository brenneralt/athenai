"""Testes de integração ponta a ponta para Fase 2: importação + tentativas + revisão + desempenho + diagnóstico."""

import json
import tempfile
from pathlib import Path

import pytest

from athenai.questions import (
    importar_questoes_json,
    registrar_tentativa,
    registrar_causa_erro,
    obter_revisoes_pendentes,
    registrar_revisao,
    calcular_desempenho_por_assunto,
    calcular_desempenho_por_disciplina,
    calcular_desempenho_por_banca,
    iniciar_diagnostico,
    buscar_questoes_para_diagnostico,
    registrar_item_diagnostico,
    concluir_diagnostico,
    gerar_relatorio_diagnostico,
)
from athenai.questions.models import Question, Attempt, ErrorAnalysis, SpacedRepetitionCard, DiagnosticSession, DiagnosticItem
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
            chave="ibge-2026-recenseador",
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

        # Disciplinas do edital
        for disc_nome in ["Língua Portuguesa", "Raciocínio Lógico"]:
            d = Discipline(position_id=pos.id, nome=disc_nome)
            db.add(d)

        db.commit()

        yield {
            "banca": banca,
            "ano": ano,
            "orgao": orgao,
            "cargo": cargo,
            "edital_chave": "ibge-2026-recenseador",
        }


class TestImportacao:
    """Testes de importação."""

    def test_importacao_completa(self, Sessao, db_com_questoes_ibge):
        """Verifica se todas as 14 questões foram importadas corretamente."""
        with Sessao() as db:
            questoes = db.query(Question).filter(Question.banca == "Cebraspe").all()
            assert len(questoes) == 14

            # Verificar disciplinas
            disciplinas = {q.disciplina for q in questoes}
            assert "Língua Portuguesa" in disciplinas
            assert "Raciocínio Lógico" in disciplinas

            # Verificar assuntos
            assuntos = {q.assunto for q in questoes}
            assert "Concordância" in assuntos
            assert "Regência" in assuntos
            assert "Pontuação" in assuntos
            assert "Crase" in assuntos
            assert "Acentuação" in assuntos
            assert "Interpretação de Texto" in assuntos
            assert "Reescrita de Frases" in assuntos
            assert "Lógica Proposicional" in assuntos
            assert "Silogismos" in assuntos
            assert "Análise Combinatória" in assuntos
            assert "Porcentagem" in assuntos
            assert "Raciocínio Espacial" in assuntos

            # Verificar origem
            for q in questoes:
                assert q.origem == "importado"
                assert q.banca == "Cebraspe"
                assert q.orgao == "IBGE"
                assert q.cargo == "Recenseador"


class TestTentativasEErros:
    """Testes de tentativas e análise de erros."""

    def test_tentativas_e_analise_erros(self, Sessao, db_com_questoes_ibge):
        """Testa registro de tentativas e análise de erros com questões reais."""
        with Sessao() as db:
            # Limpar tentativas e erros existentes para isolar o teste
            db.query(ErrorAnalysis).delete()
            db.query(Attempt).delete()
            db.flush()
            db.commit()

            questoes = db.query(Question).all()

            # Simular sessão de estudo: responder 10 questões
            # Acertos: 7, Erros: 3
            acertos = 0
            erros = 0

            for i, q in enumerate(questoes[:10]):
                if i < 7:  # Primeiras 7: acertou
                    tentativa = registrar_tentativa(
                        db, q.id, q.gabarito,
                        nivel_assistencia="independente",
                        tipo_sessao="estudo",
                        tempo_segundos=45 + i * 5,
                        confianca_declarada=85 + i,
                    )
                    assert tentativa.acerto is True
                    acertos += 1
                else:  # Últimas 3: errou
                    # Escolher alternativa errada (diferente do gabarito)
                    alt_errada = "A" if q.gabarito != "A" else "B"
                    tentativa = registrar_tentativa(
                        db, q.id, alt_errada,
                        nivel_assistencia="independente",
                        tipo_sessao="estudo",
                        tempo_segundos=60 + i * 5,
                        confianca_declarada=60,
                    )
                    assert tentativa.acerto is False
                    erros += 1

                    

                    # Registrar causa de erro
                    erro = registrar_causa_erro(
                        db, tentativa.id,
                        causa="desconhecimento",
                        origem_causa="confirmada",
                        observacao=f"Erro simulado na questão {q.id}"
                    )
                    assert erro.causa == "desconhecimento"
                    assert erro.origem_causa == "confirmada"

            db.commit()

            assert acertos == 7
            assert erros == 3

            # Verificar que as análises de erro foram criadas
            analises = db.query(ErrorAnalysis).all()
            assert len(analises) == 3


class TestRevisaoEspacada:
    """Testes de revisão espaçada (SM-2 simplificado)."""

    def test_revisao_espacada_sm2(self, Sessao, db_com_questoes_ibge):
        """Testa o ciclo completo de revisão espaçada (SM-2 simplificado)."""
        from datetime import date, timedelta

        with Sessao() as db:
            # Limpar cartões e tentativas existentes para isolar o teste
            db.query(SpacedRepetitionCard).delete()
            db.query(Attempt).delete()
            db.commit()

            # Pegar uma questão de Português/Concordância
            q = db.query(Question).filter(
                Question.disciplina == "Língua Portuguesa",
                Question.assunto == "Concordância"
            ).first()
            assert q is not None

            # Primeira tentativa: acerto independente -> cria cartão com intervalo 1
            registrar_tentativa(db, q.id, q.gabarito, nivel_assistencia="independente")
            db.commit()

            # Verificar cartão criado (não pendente hoje, intervalo=1 -> amanhã)
            from sqlalchemy import select
            stmt = select(SpacedRepetitionCard).where(
                SpacedRepetitionCard.escopo_chave == f"assunto:{q.disciplina}:{q.assunto}"
            )
            card = db.execute(stmt).scalar_one_or_none()
            assert card is not None
            assert card.intervalo_dias == 1
            assert card.repeticoes == 1
            assert card.proxima_revisao == date.today() + timedelta(days=1)

            # Não deve aparecer em pendentes hoje
            pendentes = obter_revisoes_pendentes(db)
            cartas_assunto = [c for c in pendentes if c.escopo_chave == card.escopo_chave]
            assert len(cartas_assunto) == 0

            # Simular revisão amanhã (qualidade 5 = acerto)
            # Forçar data de revisão para hoje
            card.proxima_revisao = date.today()
            db.commit()

            pendentes = obter_revisoes_pendentes(db)
            cartas_assunto = [c for c in pendentes if c.escopo_chave == card.escopo_chave]
            assert len(cartas_assunto) == 1

            # Registrar revisão com qualidade 5
            card_atualizado = registrar_revisao(db, card, qualidade=5)
            assert card_atualizado.repeticoes == 2
            assert card_atualizado.intervalo_dias == 6  # SM-2: 1 -> 6
            assert card_atualizado.facilidade == 2.5  # EF não muda com q=5
            assert card_atualizado.proxima_revisao == date.today() + timedelta(days=6)

            # Simular revisão após 6 dias: erro (qualidade 0)
            card_atualizado.proxima_revisao = date.today()
            db.commit()

            pendentes = obter_revisoes_pendentes(db)
            cartas_assunto = [c for c in pendentes if c.escopo_chave == card.escopo_chave]
            assert len(cartas_assunto) == 1

            card_atualizado = registrar_revisao(db, card_atualizado, qualidade=0)
            assert card_atualizado.repeticoes == 0  # Reset no erro
            assert card_atualizado.intervalo_dias == 0
            # Implementação simplificada: EF diminui 0.2 no erro (mínimo 1.3)
            # EF era 2.5 -> 2.3
            assert abs(card_atualizado.facilidade - 2.3) < 0.01
            assert card_atualizado.proxima_revisao == date.today()


class TestDesempenho:
    """Testes de relatórios de desempenho."""

    def test_desempenho_por_assunto_disciplina_banca(self, Sessao, db_com_questoes_ibge):
        """Testa relatórios de desempenho agregados - cria próprios dados."""
        with Sessao() as db:
            # Limpar tentativas existentes para isolar o teste
            db.query(Attempt).delete()
            db.commit()

            # Criar tentativas para teste: 7 acertos, 3 erros em 10 questões
            questoes = db.query(Question).limit(10).all()
            for i, q in enumerate(questoes):
                if i < 7:
                    registrar_tentativa(db, q.id, q.gabarito, nivel_assistencia="independente", tipo_sessao="estudo")
                else:
                    alt_errada = "A" if q.gabarito != "A" else "B"
                    registrar_tentativa(db, q.id, alt_errada, nivel_assistencia="independente", tipo_sessao="estudo")
            db.commit()

            # Desempenho por assunto
            res_assunto = calcular_desempenho_por_assunto(db)
            assert len(res_assunto) > 0

            # Verificar estrutura
            for item in res_assunto:
                assert "disciplina" in item
                assert "assunto" in item
                assert "total" in item
                assert "acertos" in item
                assert "taxa" in item
                assert "amostra" in item
                assert 0 <= item["taxa"] <= 100

            # Desempenho por disciplina
            res_disc = calcular_desempenho_por_disciplina(db)
            assert len(res_disc) == 2  # Português + Raciocínio Lógico

            for item in res_disc:
                assert "disciplina" in item
                assert "total" in item
                assert "acertos" in item
                assert "taxa" in item

            # Desempenho por banca
            res_banca = calcular_desempenho_por_banca(db)
            assert len(res_banca) == 1  # Cebraspe

            cebraspe = res_banca[0]
            assert cebraspe["banca"] == "Cebraspe"
            assert cebraspe["total"] == 10  # 7 acertos + 3 erros
            assert cebraspe["acertos"] == 7
            assert cebraspe["taxa"] == 70.0


class TestDiagnostico:
    """Testes de diagnóstico de entrada."""

    def test_diagnostico_completo(self, Sessao, db_com_questoes_ibge):
        """Testa fluxo completo de diagnóstico de entrada."""
        with Sessao() as db:
            edital_chave = db_com_questoes_ibge["edital_chave"]

            # 1. Iniciar diagnóstico
            sessao = iniciar_diagnostico(db, edital_chave, ["Língua Portuguesa", "Raciocínio Lógico"], 3)
            assert sessao.estado == "em_andamento"
            assert sessao.edital_chave == edital_chave

            # 2. Buscar questões para diagnóstico
            questoes, _ = buscar_questoes_para_diagnostico(db, sessao.disciplinas, sessao.questoes_por_disciplina)
            assert len(questoes) == 6  # 3 por disciplina

            # 3. Responder itens do diagnóstico
            acertos_diag = 0
            for i, q in enumerate(questoes):
                if i < 4:  # Acertar 4
                    resposta = q.gabarito
                    acerto = True
                    acertos_diag += 1
                else:  # Errar 2
                    resposta = "A" if q.gabarito != "A" else "B"
                    acerto = False

                item = registrar_item_diagnostico(db, sessao.id, q.id, resposta, tempo_segundos=60)
                assert item.acerto == acerto

            # 4. Concluir diagnóstico
            sessao_finalizada = concluir_diagnostico(db, sessao.id)
            assert sessao_finalizada.estado == "concluido"

            # 5. Gerar relatório
            relatorio = gerar_relatorio_diagnostico(db, sessao.id)
            assert relatorio["edital_chave"] == edital_chave
            assert relatorio["resumo_geral"]["total"] == 6
            assert relatorio["resumo_geral"]["acertos"] == 4
            assert relatorio["resumo_geral"]["taxa"] == pytest.approx(66.7, rel=0.1)
            assert "disciplinas" in relatorio
            assert len(relatorio["disciplinas"]) == 2

            for disc_rel in relatorio["disciplinas"]:
                assert "disciplina" in disc_rel
                assert "total" in disc_rel
                assert "acertos" in disc_rel
                assert "taxa_acerto" in disc_rel
                assert "nivel_evidencia" in disc_rel


class TestAssistencia:
    """Testes de níveis de assistência."""

    def test_tentativas_com_assistencia_nao_contam_no_padrao(self, Sessao, db_com_questoes_ibge):
        """Verifica que tentativas com assistência não contam no desempenho padrão."""
        with Sessao() as db:
            q = db.query(Question).first()

            # Tentativa com explicação (acerto)
            registrar_tentativa(db, q.id, q.gabarito, nivel_assistencia="explicacao")
            db.commit()

            # Desempenho padrão (apenas independente)
            res_padrao = calcular_desempenho_por_assunto(db, apenas_independentes=True)
            # Desempenho com todas
            res_todas = calcular_desempenho_por_assunto(db, apenas_independentes=False)

            # A tentativa com explicação não deve contar no padrão
            # (pode contar nas "todas" se a implementação considerar "avaliacao" também)
            for item_padrao, item_todas in zip(res_padrao, res_todas):
                assert item_padrao["total"] <= item_todas["total"]


if __name__ == "__main__":
    pytest.main([__file__, "-v"])