"""Ciclo contínuo de estudos (ADR-010, Etapa 1) — cenários de aceitação.

Cenários cobertos por este arquivo (serviço `athenai.contests.ciclo`):

 1. Criar ciclo com várias disciplinas e tópicos
 2. Avançar corretamente para o próximo bloco
 3. Retomar o ciclo após interromper uma sessão
 4. Persistência da posição após reiniciar a aplicação
 5. Não avançar indevidamente em sessões interrompidas
 6. Registrar tempo planejado e tempo efetivamente estudado
15. Preservar o histórico ao recalcular ou reorganizar o ciclo

Os cenários 7–14 e 16 pertencem às Etapas 2/3 ou já são cobertos por
testes existentes — não são implementados aqui de propósito (GEMINI: não
criar funcionalidade prematura só para o teste passar).

Cada teste roda em banco SQLite de `tmp_path` (`Base.metadata.create_all`);
nenhum teste toca em `storage/athenai.db`.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select

from athenai.contests import ciclo
from athenai.contests.models import Discipline, NoticeVersion, Position, Topic
from athenai.core.database import Base, make_engine, make_session_factory
import athenai.core.models  # noqa: F401  (registra as tabelas na Base)
import athenai.profile.models  # noqa: F401
import athenai.interview.models  # noqa: F401
import athenai.contests.models  # noqa: F401
import athenai.questions.models  # noqa: F401
from athenai.questions.models import (
    Attempt,
    ErrorAnalysis,
    PreparationPlan,
    Question,
    SpacedRepetitionCard,
    StudyBlock,
    StudySession,
)

# Base de datas dos testes: prova sempre no futuro, independente do dia.
HOJE = date.today()
PROVA = HOJE + timedelta(days=60)

# Edital de teste com disciplinas de pesos diferentes (3 disciplinas, 5 tópicos)
DISCIPLINAS_PADRAO: list[tuple[str, float, list[str]]] = [
    ("Língua Portuguesa", 5.0, ["Interpretação de texto", "Concordância verbal"]),
    ("Matemática", 4.0, ["Porcentagem", "Regra de três"]),
    ("Informática", 2.0, ["Sistemas operacionais"]),
]

# Versão de 3 blocos (um por disciplina) para os cenários 2, 5 e 6
DISCIPLINAS_3: list[tuple[str, float, list[str]]] = [
    ("Língua Portuguesa", 5.0, ["Interpretação de texto"]),
    ("Matemática", 4.0, ["Porcentagem"]),
    ("Informática", 2.0, ["Sistemas operacionais"]),
]


# ---------- fixtures e apoio ----------


@pytest.fixture()
def caminho_banco(tmp_path):
    """Arquivo SQLite novo com o esquema completo (temporário por teste)."""
    arquivo = tmp_path / "ciclo.db"
    engine = make_engine(arquivo)
    Base.metadata.create_all(engine)
    engine.dispose()
    return arquivo


def _abrir(caminho):
    """Abre engine + sessão — usado para simular reinício da aplicação."""
    engine = make_engine(caminho)
    return engine, make_session_factory(engine)()


@pytest.fixture()
def db(caminho_banco):
    engine, sessao = _abrir(caminho_banco)
    yield sessao
    sessao.close()
    engine.dispose()


def _semear(db, disciplinas=None, *, chave="ibge-teste-2027") -> Position:
    """Cria edital conferido + cargo + disciplinas com tópicos."""
    edital = NoticeVersion(
        chave=chave,
        arquivo="edital.pdf",
        hash_sha256="ab" * 32,
        versao=1,
        texto_por_pagina=[],
        extracao_estado="conferido",
        extracao={"datas": {"prova_objetiva": {"valor": PROVA.isoformat()}}},
        identificacao="IBGE — Teste 2027",
    )
    db.add(edital)
    db.flush()
    pos = Position(
        notice_version_id=edital.id,
        nome="Recenseador",
        origem="declarado e conferido",
        estado_revisao="confirmado",
    )
    db.add(pos)
    db.flush()
    for nome, peso, topicos in (disciplinas or DISCIPLINAS_PADRAO):
        disc = Discipline(position_id=pos.id, nome=nome, peso=peso)
        db.add(disc)
        db.flush()
        for texto in topicos:
            db.add(Topic(discipline_id=disc.id, texto=texto))
    db.commit()
    return pos


def _contar(db, modelo) -> int:
    return db.execute(select(func.count()).select_from(modelo)).scalar_one()


def _sessoes(db) -> list[StudySession]:
    return list(db.execute(select(StudySession).order_by(StudySession.id)).scalars())


# ---------- Cenário 1 ----------


class TestCenario1CriarCiclo:
    """Criar ciclo com várias disciplinas e tópicos."""

    def test_ciclo_criado_com_blocos_disciplina_topico_ordem_duracao(self, db):
        pos = _semear(db)
        plano = ciclo.criar_ciclo(db, pos.id, duracao_padrao_min=45)

        assert plano.estado == "ativo"
        blocos = list(plano.sequencia)
        # 5 tópicos no total → 5 blocos, um por tópico
        assert len(blocos) == 5
        assert [b.ordem for b in blocos] == [1, 2, 3, 4, 5]
        for bloco in blocos:
            assert bloco.disciplina_nome
            assert bloco.topico_texto
            assert bloco.duracao_planejada_min == 45
            assert bloco.estado == "pendente"

    def test_sequencia_e_persistida_no_banco(self, db, caminho_banco):
        pos = _semear(db)
        plano = ciclo.criar_ciclo(db, pos.id)
        db.commit()
        plano_id = plano.id
        db.close()

        engine, nova = _abrir(caminho_banco)
        try:
            assert _contar(nova, StudyBlock) == 5
            existente = nova.get(PreparationPlan, plano_id)
            assert existente is not None
            assert [b.ordem for b in existente.sequencia] == [1, 2, 3, 4, 5]
            assert existente.bloco_atual_id == existente.sequencia[0].id
        finally:
            nova.close()
            engine.dispose()

    def test_nao_cria_blocos_com_referencias_inexistentes(self, db):
        pos = _semear(db)
        plano = ciclo.criar_ciclo(db, pos.id)

        disciplinas_validas = {d.id for d in db.scalars(select(Discipline))}
        topicos_validos = {
            t.id: t.discipline_id for t in db.scalars(select(Topic))
        }
        for bloco in plano.sequencia:
            if bloco.discipline_id is not None:
                assert bloco.discipline_id in disciplinas_validas
            if bloco.topico_id is not None:
                assert bloco.topico_id in topicos_validos
                # o tópico precisa pertencer à disciplina do bloco
                assert topicos_validos[bloco.topico_id] == bloco.discipline_id

    def test_todas_disciplinas_e_topicos_aparecem_na_sequencia(self, db):
        pos = _semear(db)
        plano = ciclo.criar_ciclo(db, pos.id)
        assert {b.disciplina_nome for b in plano.sequencia} == {
            "Língua Portuguesa", "Matemática", "Informática"
        }
        assert {b.topico_texto for b in plano.sequencia} == {
            "Interpretação de texto", "Concordância verbal",
            "Porcentagem", "Regra de três", "Sistemas operacionais",
        }

    def test_usuario_visualiza_sequencia_sem_informar_ids(self, db):
        """A interface entrega rótulo legível — o usuário nunca lida com ID."""
        pos = _semear(db)
        ciclo.criar_ciclo(db, pos.id)

        estado = ciclo.estado_ciclo(db)
        rotulos = [b["rotulo"] for b in estado["sequencia"]]
        assert rotulos[0] == "Língua Portuguesa — Interpretação de texto"
        assert estado["ciclo"]["total_blocos"] == 5
        assert estado["proximo"]["id"] is not None

        # opções de entrada do formulário também são rótulos, não IDs
        disponiveis = ciclo.posicoes_disponiveis(db)
        assert disponiveis and "Recenseador" in disponiveis[0]["rotulo"]


# ---------- Cenário 2 ----------


class TestCenario2AvancarParaProximoBloco:
    """Iniciar e concluir o primeiro bloco avança a posição para o segundo."""

    @pytest.fixture()
    def plano3(self, db):
        pos = _semear(db, DISCIPLINAS_3)
        plano = ciclo.criar_ciclo(db, pos.id)
        db.commit()
        return plano

    def test_concluir_avanca_e_preserva_historico(self, db, plano3):
        primeiro, segundo, terceiro = list(plano3.sequencia)
        assert plano3.bloco_atual_id == primeiro.id

        sessao = ciclo.iniciar_bloco(db, primeiro.id)
        db.flush()
        assert sessao.estado == "em_andamento"
        assert primeiro.estado == "em_andamento"

        ciclo.encerrar_bloco(db, primeiro.id, resultado="concluido")
        db.commit()

        # sessão registrada como concluída
        sessoes = _sessoes(db)
        assert len(sessoes) == 1
        assert sessoes[0].resultado == "concluido"
        assert sessoes[0].estado == "encerrada"
        # o primeiro permanece no histórico (não some nem é reescrito)
        assert primeiro.id in {b.id for b in plano3.sequencia}
        assert primeiro.estado == "concluido"
        # a posição avança para o segundo
        assert plano3.bloco_atual_id == segundo.id
        proximo = ciclo.estado_ciclo(db)["proximo"]
        assert proximo["id"] == segundo.id
        assert proximo["ordem"] == 2

    def test_nao_duplica_sessao_nem_avanca_duas_vezes(self, db, plano3):
        primeiro, segundo, terceiro = list(plano3.sequencia)

        ciclo.iniciar_bloco(db, primeiro.id)
        db.flush()
        # segunda tentativa com sessão aberta: recusada, nada é duplicado
        # (a recusa acontece antes de qualquer escrita — não há o que desfazer)
        with pytest.raises(ciclo.ErroCiclo):
            ciclo.iniciar_bloco(db, primeiro.id)
        assert _contar(db, StudySession) == 1

        ciclo.encerrar_bloco(db, primeiro.id, resultado="concluido")
        db.flush()
        # concluir duas vezes: recusado (bloco já finalizado)
        with pytest.raises(ciclo.ErroCiclo):
            ciclo.encerrar_bloco(db, primeiro.id, resultado="concluido")
        assert plano3.bloco_atual_id == segundo.id
        assert _contar(db, StudySession) == 1
        assert _contar(db, StudyBlock) == 3

        # avançar de novo abre sessão no SEGUNDO bloco, não no primeiro
        ciclo.iniciar_bloco(db)
        db.flush()
        assert _sessoes(db)[-1].block_id == segundo.id


# ---------- Cenário 3 ----------


class TestCenario3RetomarAposInterrupcao:
    """A sessão interrompida fica visível, sem avanço automático."""

    def test_interrupcao_e_identificada_e_permite_retomar_ou_encerrar(self, db, caminho_banco):
        pos = _semear(db, DISCIPLINAS_3)
        plano = ciclo.criar_ciclo(db, pos.id)
        primeiro = plano.sequencia[0]
        db.commit()

        t0 = datetime(2026, 12, 6, 20, 0, tzinfo=timezone.utc)
        ciclo.iniciar_bloco(db, primeiro.id, agora=t0)
        db.flush()
        ciclo.encerrar_bloco(
            db, primeiro.id, resultado="interrompido", motivo="chamou no trabalho",
            agora=t0 + timedelta(minutes=7),
        )
        db.commit()

        # "o estudante retorna ao AthenAI posteriormente": nova sessão de banco
        db.close()
        engine, retorno = _abrir(caminho_banco)
        try:
            estado = ciclo.estado_ciclo(retorno)
            # o sistema identifica a sessão interrompida e o estado em que ficou
            assert estado["sessao_em_andamento"] is None
            assert estado["sequencia"][0]["estado"] == "interrompido"
            assert estado["sequencia"][0]["justificativa"] == "chamou no trabalho"
            # não é considerado concluído e a posição não avança
            assert estado["proximo"]["id"] == primeiro.id
            assert "Retomar" in estado["proximo"]["motivo"]
            assert estado["ciclo"]["concluidos"] == 0

            # e ele pode retomar a atividade…
            sessao = ciclo.iniciar_bloco(retorno, primeiro.id)
            retorno.flush()
            assert sessao.block_id == primeiro.id
            assert _contar(retorno, StudySession) == 2
            ciclo.encerrar_bloco(retorno, primeiro.id, resultado="interrompido",
                                 motivo="retomou e parou")
            retorno.flush()
            # …ou encerrar a atividade de forma explícita
            ciclo.encerrar_bloco(retorno, primeiro.id, resultado="concluido")
            retorno.flush()
            assert retorno.get(PreparationPlan, plano.id).bloco_atual_id != primeiro.id
        finally:
            retorno.close()
            engine.dispose()


# ---------- Cenário 4 ----------


class TestCenario4PersistenciaAposReinicio:
    """A posição sobrevive ao encerramento e à abertura da aplicação."""

    def test_reinicio_preserva_concluidos_e_proximo(self, db, caminho_banco):
        pos = _semear(db, DISCIPLINAS_3)
        plano = ciclo.criar_ciclo(db, pos.id)
        primeiro, segundo, terceiro = list(plano.sequencia)

        for bloco in (primeiro, segundo):
            ciclo.iniciar_bloco(db, bloco.id)
            db.flush()
            ciclo.encerrar_bloco(db, bloco.id, resultado="concluido")
            db.flush()
        db.commit()
        db.close()

        # "a aplicação é encerrada e iniciada novamente"
        engine, reiniciado = _abrir(caminho_banco)
        try:
            estado = ciclo.estado_ciclo(reiniciado)
            assert estado["ciclo"]["estado"] == "ativo"
            assert estado["ciclo"]["concluidos"] == 2
            assert [b["estado"] for b in estado["sequencia"][:2]] == [
                "concluido", "concluido"
            ]
            # o terceiro continua sendo o próximo
            assert estado["proximo"]["id"] == terceiro.id
            assert estado["proximo"]["ordem"] == 3
            assert estado["ciclo"]["bloco_atual"] == (
                f"{terceiro.disciplina_nome} — {terceiro.topico_texto}"
            )
            # nada foi reiniciado: 3 blocos e 2 sessões
            assert _contar(reiniciado, StudyBlock) == 3
            assert _contar(reiniciado, StudySession) == 2
            # a posição não vive só em memória: o ponteiro está no registro
            plano_rec = reiniciado.get(PreparationPlan, plano.id)
            assert plano_rec.bloco_atual_id == terceiro.id
        finally:
            reiniciado.close()
            engine.dispose()


# ---------- Cenário 5 ----------


class TestCenario5InterromperNaoAvanca:
    """Interromper preserva o tempo estudado e não libera o próximo bloco."""

    def test_sessao_interrompida_preserva_tempo_sem_avancar(self, db, caminho_banco):
        pos = _semear(db, DISCIPLINAS_3)
        plano = ciclo.criar_ciclo(db, pos.id, duracao_padrao_min=60)
        primeiro, segundo, terceiro = list(plano.sequencia)
        db.commit()

        t0 = datetime(2026, 12, 6, 8, 0, tzinfo=timezone.utc)
        ciclo.iniciar_bloco(db, primeiro.id, agora=t0)
        db.flush()
        # estudou 20 minutos e foi interrompido
        ciclo.encerrar_bloco(
            db, primeiro.id, resultado="interrompido", motivo="urgência",
            agora=t0 + timedelta(minutes=20),
        )
        db.commit()

        sessao = _sessoes(db)[0]
        assert sessao.estado == "encerrada"
        assert sessao.resultado == "interrompido"
        # o tempo efetivamente estudado é preservado
        assert sessao.minutos == 20
        assert primeiro.duracao_realizada_min == 20

        # o bloco não é concluído e o próximo não é liberado automaticamente
        assert primeiro.estado == "interrompido"
        assert plano.bloco_atual_id == primeiro.id
        estado = ciclo.estado_ciclo(db)
        assert estado["proximo"]["id"] == primeiro.id
        assert estado["ciclo"]["concluidos"] == 0

        # e o estudante pode retomar ou finalizar explicitamente
        ciclo.iniciar_bloco(db, primeiro.id, agora=t0 + timedelta(minutes=40))
        db.flush()
        assert primeiro.estado == "em_andamento"
        ciclo.encerrar_bloco(db, primeiro.id, resultado="concluido",
                             agora=t0 + timedelta(minutes=60))
        db.commit()
        assert primeiro.estado == "concluido"
        assert plano.bloco_atual_id == segundo.id


# ---------- Cenário 6 ----------


class TestCenario6TempoPlanejadoVsRealizado:
    """O tempo estudado é registrado à parte do tempo planejado."""

    def test_registra_35_de_60_sem_completar_artificialmente(self, db, caminho_banco):
        pos = _semear(db, DISCIPLINAS_3)
        plano = ciclo.criar_ciclo(db, pos.id, duracao_padrao_min=60)
        primeiro = plano.sequencia[0]
        db.commit()

        t0 = datetime(2026, 12, 6, 9, 0, tzinfo=timezone.utc)
        ciclo.iniciar_bloco(db, primeiro.id, agora=t0)
        db.flush()
        ciclo.encerrar_bloco(db, primeiro.id, resultado="concluido",
                             agora=t0 + timedelta(minutes=35))
        db.commit()

        # tempo planejado continua 60; realizado é 35 (não é completado até 60)
        assert primeiro.duracao_planejada_min == 60
        assert primeiro.duracao_realizada_min == 35
        assert primeiro.duracao_realizada_min < primeiro.duracao_planejada_min

        # o histórico diferencia os dois números
        estado = ciclo.estado_ciclo(db)
        bloco_json = estado["sequencia"][0]
        assert bloco_json["duracao_planejada_min"] == 60
        assert bloco_json["duracao_realizada_min"] == 35
        assert estado["ciclo"]["tempo_planejado_min"] == 180  # 3 blocos × 60
        assert estado["ciclo"]["tempo_realizado_min"] == 35

        # o registro permanece disponível após reiniciar a aplicação
        db.close()
        engine, reiniciado = _abrir(caminho_banco)
        try:
            rec = reiniciado.get(PreparationPlan, plano.id)
            assert rec.sequencia[0].duracao_planejada_min == 60
            assert rec.sequencia[0].duracao_realizada_min == 35
            sessao = _sessoes(reiniciado)[0]
            assert sessao.minutos == 35
        finally:
            reiniciado.close()
            engine.dispose()


# ---------- Cenário 15 (transversal) ----------


class TestCenario15PreservarHistorico:
    """Reorganizar (operações suportadas) não apaga nem duplica histórico."""

    @pytest.fixture()
    def com_historico(self, db):
        """Ciclo com 1 bloco concluído, 1 interrompido e registros pedagógicos."""
        pos = _semear(db)
        plano = ciclo.criar_ciclo(db, pos.id)
        primeiro, segundo, terceiro = list(plano.sequencia)[:3]

        t0 = datetime(2026, 12, 6, 7, 0, tzinfo=timezone.utc)
        ciclo.iniciar_bloco(db, primeiro.id, agora=t0)
        db.flush()
        ciclo.encerrar_bloco(db, primeiro.id, resultado="concluido",
                             agora=t0 + timedelta(minutes=40))
        db.flush()
        ciclo.iniciar_bloco(db, segundo.id, agora=t0 + timedelta(minutes=50))
        db.flush()
        ciclo.encerrar_bloco(db, segundo.id, resultado="interrompido",
                             motivo="dificuldade no conteúdo",
                             agora=t0 + timedelta(minutes=70))
        db.flush()

        # dificuldade registrada + revisão em aberto (histórico pedagógico)
        questao = Question(
            banca="Cesgranrio", ano=2026, orgao="IBGE", cargo="Recenseador",
            disciplina="Matemática", assunto="Porcentagem",
            enunciado="Qual é o valor?", gabarito="A", origem="oficial",
        )
        db.add(questao)
        db.flush()
        tentativa = Attempt(
            question_id=questao.id, resposta="B", acerto=False,
            tempo_segundos=90, confianca_declarada=80,
            nivel_assistencia="independente", tipo_sessao="estudo",
        )
        db.add(tentativa)
        db.flush()
        db.add(ErrorAnalysis(
            attempt_id=tentativa.id, question_id=questao.id,
            causa="desconhecimento", origem_causa="confirmada",
        ))
        db.add(SpacedRepetitionCard(
            escopo_tipo="assunto", escopo_id=questao.id,
            escopo_chave="assunto:porcentagem",
            proxima_revisao=HOJE + timedelta(days=2),
        ))
        db.commit()
        return plano, [primeiro, segundo, terceiro]

    def test_reorganizacao_preserva_sessoes_tempos_e_registros(self, db, com_historico):
        plano, (primeiro, segundo, terceiro) = com_historico

        ids_sessoes = [s.id for s in _sessoes(db)]
        ids_blocos = [b.id for b in plano.sequencia]
        minutos_primeiro = primeiro.duracao_realizada_min
        dificuldades_antes = [r.id for r in db.scalars(select(ErrorAnalysis))]
        revisoes_antes = [r.id for r in db.scalars(select(SpacedRepetitionCard))]

        # reorganização = as operações suportadas da Etapa 1 que mudam a fila:
        # adiar o bloco recomendado e pular outro com justificativa.
        ciclo.adiar_bloco(db, segundo.id, motivo="vou retomar amanhã")
        db.flush()
        ciclo.pular_bloco(db, plano.sequencia[-1].id, motivo="fora do edital")
        db.commit()

        # sessões concluídas/interrompidas preservadas, sem duplicação
        assert [s.id for s in _sessoes(db)] == ids_sessoes
        assert _sessoes(db)[0].resultado == "concluido"
        assert _sessoes(db)[1].resultado == "interrompido"
        # tempos efetivamente estudados preservados
        assert primeiro.duracao_realizada_min == minutos_primeiro
        # blocos não duplicados
        assert [b.id for b in plano.sequencia] == ids_blocos
        # dificuldades e revisões continuam no histórico
        assert [r.id for r in db.scalars(select(ErrorAnalysis))] == dificuldades_antes
        assert [r.id for r in db.scalars(select(SpacedRepetitionCard))] == revisoes_antes

        # a posição é recalculada de forma coerente e explicável: o interrompido
        # foi adiado, então o próximo passa a ser o pendente de menor ordem
        estado = ciclo.estado_ciclo(db)
        assert plano.bloco_atual_id == terceiro.id
        assert estado["proximo"]["id"] == terceiro.id
        assert estado["proximo"]["motivo"]

    def test_recriar_ciclo_e_recusado_sem_apagar_historico(self, db, com_historico):
        plano, _ = com_historico
        blocos_antes = _contar(db, StudyBlock)
        sessoes_antes = _contar(db, StudySession)
        estado_antes = plano.estado
        posicao_existente = db.execute(select(Position)).scalars().first()

        with pytest.raises(ciclo.ErroCiclo):
            ciclo.criar_ciclo(db, posicao_existente.id)

        assert _contar(db, StudyBlock) == blocos_antes
        assert _contar(db, StudySession) == sessoes_antes
        assert plano.estado == estado_antes
        assert plano.bloco_atual_id is not None
