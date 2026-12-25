"""Ciclo contínuo de estudos (ADR-010) — cenários de aceitação.

Cenários cobertos por este arquivo (serviço `athenai.contests.ciclo`):

 1. Criar ciclo com várias disciplinas e tópicos
 2. Avançar corretamente para o próximo bloco
 3. Retomar o ciclo após interromper uma sessão
 4. Persistência da posição após reiniciar a aplicação
 5. Não avançar indevidamente em sessões interrompidas
 6. Registrar tempo planejado e tempo efetivamente estudado
 7. Dificuldade registrada na sessão (Etapa 2)
 8. Recomendação de retomada/reforço sem travar o ciclo (Etapa 2)
 9. Revisões SM-2 integradas ao ciclo (Etapa 2)
15. Preservar o histórico ao recalcular ou reorganizar o ciclo

Os cenários 10–14 (Etapa 3) estão implementados neste arquivo a partir da
classe TestEtapa3* e integrados ao fluxo principal (prompt 01, lote 4);
16 é transversal.

Cada teste roda em banco SQLite de `tmp_path` (`Base.metadata.create_all`);
nenhum teste toca em `storage/athenai.db`.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

import pytest
from sqlalchemy import func, select

from athenai.contests import ciclo
from athenai.contests.models import (
    Discipline,
    NoticeVersion,
    Position,
    Topic,
    TopicPreRequisito,
)
from athenai.core.database import Base, make_engine, make_session_factory
import athenai.core.models  # noqa: F401  (registra as tabelas na Base)
import athenai.profile.models  # noqa: F401
import athenai.questions.competencias  # noqa: F401  (Fase 3.5: tabelas da fundação)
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
    StudyDifficulty,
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


def _em_2min():
    """Agora + 2 min — evidência de tempo para o gate de conclusão (R8)."""
    return datetime.now(timezone.utc) + timedelta(minutes=2)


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

        ciclo.encerrar_bloco(db, primeiro.id, resultado="concluido", agora=_em_2min())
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

        ciclo.encerrar_bloco(db, primeiro.id, resultado="concluido", agora=_em_2min())
        db.flush()
        # concluir duas vezes: recusado (bloco já finalizado)
        with pytest.raises(ciclo.ErroCiclo):
            ciclo.encerrar_bloco(db, primeiro.id, resultado="concluido", agora=_em_2min())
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
            # …ou encerrar a atividade de forma explícita (o gate R8 exige
            # sessão aberta e evidência — iniciar e concluir com tempo)
            ciclo.iniciar_bloco(retorno, primeiro.id)
            retorno.flush()
            ciclo.encerrar_bloco(retorno, primeiro.id, resultado="concluido",
                                 agora=_em_2min())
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
            ciclo.encerrar_bloco(db, bloco.id, resultado="concluido", agora=_em_2min())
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


# ---------- Cenário 7 (Etapa 2) ----------


class TestCenario7DificuldadeNaSessao:
    """Dificuldade registrada fica ligada à sessão/bloco/tópico (Etapa 2)."""

    def test_dificuldade_fica_ligada_a_sessao_bloco_e_topico(self, db):
        pos = _semear(db)
        plano = ciclo.criar_ciclo(db, pos.id)
        primeiro = plano.sequencia[0]
        sessao = ciclo.iniciar_bloco(db, primeiro.id)

        dif = ciclo.registrar_dificuldade(
            db, primeiro.id, motivo="não sei montar a equação"
        )

        assert dif.block_id == primeiro.id
        assert dif.session_id == sessao.id
        assert dif.topico_id == primeiro.topico_id
        assert dif.disciplina_nome == primeiro.disciplina_nome
        assert dif.topico_texto == primeiro.topico_texto
        assert dif.motivo == "não sei montar a equação"
        assert _contar(db, StudyDifficulty) == 1

    def test_dificuldade_pode_apontar_outra_disciplina_e_topico(self, db):
        """Decisão da auditoria: a dificuldade pode ser de outra disciplina/tópico do ciclo."""
        pos = _semear(db)
        plano = ciclo.criar_ciclo(db, pos.id)
        primeiro = plano.sequencia[0]
        assert primeiro.disciplina_nome == "Língua Portuguesa"
        ciclo.iniciar_bloco(db, primeiro.id)

        dif = ciclo.registrar_dificuldade(
            db,
            primeiro.id,
            motivo="confundo porcentagem com regra de três",
            disciplina="Matemática",
            topico="Porcentagem",
        )
        topico_alvo = db.execute(
            select(Topic).where(Topic.texto == "Porcentagem")
        ).scalar_one()
        assert dif.disciplina_nome == "Matemática"
        assert dif.topico_texto == "Porcentagem"
        assert dif.topico_id == topico_alvo.id
        assert dif.block_id == primeiro.id
        db.refresh(topico_alvo)
        assert topico_alvo.estado_pedagogico == "em_desenvolvimento"
        # o tópico do bloco estudado não é avançado pela dificuldade de outro alvo
        assert db.get(Topic, primeiro.topico_id).estado_pedagogico == "novo"

        ciclo.encerrar_bloco(db, primeiro.id, resultado="concluido", agora=_em_2min())
        reforcos = [b for b in plano.sequencia if b.tipo == "reforco"]
        assert len(reforcos) == 1
        assert reforcos[0].disciplina_nome == "Matemática"
        assert reforcos[0].topico_texto == "Porcentagem"
        assert reforcos[0].topico_id == topico_alvo.id

    def test_dificuldade_so_com_disciplina_do_ciclo(self, db):
        """Informar só a disciplina do ciclo não inventa tópico."""
        pos = _semear(db)
        plano = ciclo.criar_ciclo(db, pos.id)
        primeiro = plano.sequencia[0]
        ciclo.iniciar_bloco(db, primeiro.id)

        dif = ciclo.registrar_dificuldade(
            db, primeiro.id, motivo="base fraca", disciplina="Matemática"
        )
        assert dif.disciplina_nome == "Matemática"
        assert dif.topico_texto is None
        assert dif.topico_id is None

        ciclo.encerrar_bloco(db, primeiro.id, resultado="concluido", agora=_em_2min())
        reforcos = [b for b in plano.sequencia if b.tipo == "reforco"]
        assert len(reforcos) == 1
        assert reforcos[0].disciplina_nome == "Matemática"
        assert reforcos[0].topico_texto is None
        assert reforcos[0].discipline_id is not None

    def test_dificuldade_rejeita_alvo_fora_do_edital(self, db):
        pos = _semear(db)
        plano = ciclo.criar_ciclo(db, pos.id)
        primeiro = plano.sequencia[0]
        ciclo.iniciar_bloco(db, primeiro.id)

        with pytest.raises(ciclo.ErroCiclo, match="não pertence ao edital"):
            ciclo.registrar_dificuldade(
                db, primeiro.id, motivo="x", disciplina="Direito"
            )
        with pytest.raises(ciclo.ErroCiclo, match="não encontrado"):
            ciclo.registrar_dificuldade(
                db, primeiro.id, motivo="x", topico="Juros compostos"
            )
        with pytest.raises(ciclo.ErroCiclo, match="não encontrado"):
            ciclo.registrar_dificuldade(
                db, primeiro.id, motivo="x",
                disciplina="Matemática", topico="Concordância verbal",
            )
        assert _contar(db, StudyDifficulty) == 0

    def test_dificuldade_rejeita_topico_ambiguo_sem_disciplina(self, db):
        pos = _semear(
            db,
            [
                ("Língua Portuguesa", 5.0, ["Interpretação"]),
                ("Língua Inglesa", 3.0, ["Interpretação"]),
            ],
        )
        plano = ciclo.criar_ciclo(db, pos.id)
        primeiro = plano.sequencia[0]
        ciclo.iniciar_bloco(db, primeiro.id)

        with pytest.raises(ciclo.ErroCiclo, match="mais de uma disciplina"):
            ciclo.registrar_dificuldade(
                db, primeiro.id, motivo="x", topico="Interpretação"
            )
        assert _contar(db, StudyDifficulty) == 0

    def test_duas_dificuldades_em_alvos_distintos_geram_dois_reforcos(self, db):
        pos = _semear(db)
        plano = ciclo.criar_ciclo(db, pos.id)
        primeiro = plano.sequencia[0]
        ciclo.iniciar_bloco(db, primeiro.id)
        ciclo.registrar_dificuldade(
            db, primeiro.id, motivo="a",
            disciplina="Matemática", topico="Porcentagem",
        )
        ciclo.registrar_dificuldade(
            db, primeiro.id, motivo="b",
            disciplina="Informática", topico="Sistemas operacionais",
        )
        ciclo.encerrar_bloco(db, primeiro.id, resultado="concluido", agora=_em_2min())

        reforcos = sorted(
            (b for b in plano.sequencia if b.tipo == "reforco"),
            key=lambda b: b.ordem,
        )
        assert [(b.disciplina_nome, b.topico_texto) for b in reforcos] == [
            ("Matemática", "Porcentagem"),
            ("Informática", "Sistemas operacionais"),
        ]
        assert [b.ordem for b in reforcos] == [6, 7]

    def test_estado_expoe_dificuldades_da_sessao_e_revisoes_pendentes(self, db):
        """Lote 5: estado_ciclo lista dificuldades DA SESSÃO e revisões vencidas."""
        from datetime import date, timedelta

        pos = _semear(db)
        plano = ciclo.criar_ciclo(db, pos.id)
        primeiro = plano.sequencia[0]
        ciclo.iniciar_bloco(db, primeiro.id)
        ciclo.registrar_dificuldade(db, primeiro.id, motivo="travei na fórmula")

        # cartão vencido (ontem) e um futuro (não entra)
        db.add(SpacedRepetitionCard(
            escopo_tipo="assunto", escopo_id=1,
            escopo_chave=f"assunto:{primeiro.disciplina_nome}:{primeiro.topico_texto}",
            proxima_revisao=date.today() - timedelta(days=1),
        ))
        db.add(SpacedRepetitionCard(
            escopo_tipo="assunto", escopo_id=2,
            escopo_chave="assunto:Matemática:Porcentagem",
            proxima_revisao=date.today() + timedelta(days=5),
        ))
        db.commit()

        estado = ciclo.estado_ciclo(db)
        difs = estado["sessao_em_andamento"]["dificuldades"]
        assert [d["motivo"] for d in difs] == ["travei na fórmula"]
        assert difs[0]["disciplina"] == primeiro.disciplina_nome
        assert difs[0]["topico"] == primeiro.topico_texto

        assert estado["revisoes_pendentes_total"] == 1
        assert estado["revisoes_pendentes"][0]["disciplina"] == primeiro.disciplina_nome
        assert estado["revisoes_pendentes"][0]["assunto"] == primeiro.topico_texto

    def test_resumir_sessao_conta_so_tentativas_vinculadas(self, db):
        """Lote 7: resumo conta acertos/erros/pulos VINCULADOS + causas + dificuldades."""
        from athenai.questions import registrar_causa_erro, registrar_tentativa

        pos = _semear(db)
        plano = ciclo.criar_ciclo(db, pos.id)
        primeiro = plano.sequencia[0]
        sessao = ciclo.iniciar_bloco(db, primeiro.id)

        questao = Question(
            banca="Cebraspe", ano=2026, orgao="IBGE", cargo="Recenseador",
            disciplina=primeiro.disciplina_nome, assunto=primeiro.topico_texto,
            enunciado="Questão do bloco?", gabarito="A", origem="importado",
        )
        db.add(questao)
        db.commit()

        registrar_tentativa(db, questao.id, "A", study_session_id=sessao.id)
        errada = registrar_tentativa(db, questao.id, "B", study_session_id=sessao.id)
        registrar_causa_erro(db, errada.id, "atencao", origem_causa="confirmada")
        registrar_tentativa(db, questao.id, "PULEI", study_session_id=sessao.id)
        # independente (sem vínculo): NUNCA entra no resumo da sessão
        registrar_tentativa(db, questao.id, "A")
        ciclo.registrar_dificuldade(db, primeiro.id, motivo="fórmula confusa")
        db.commit()

        ciclo.encerrar_bloco(db, primeiro.id, resultado="concluido", agora=_em_2min())
        db.refresh(sessao)

        resumo = ciclo.resumir_sessao(db, sessao)
        assert resumo["resultado"] == "concluido"
        assert resumo["tentativas_total"] == 3
        assert resumo["acertos"] == 1 and resumo["erros"] == 1 and resumo["pulos"] == 1
        assert resumo["causas"] == {"atencao": 1}
        assert resumo["dificuldades"] == ["fórmula confusa"]
        assert resumo["minutos"] == sessao.minutos
        assert primeiro.disciplina_nome in resumo["rotulo"]

        texto = ciclo.resumo_sessao_texto(resumo)
        assert texto.startswith("Resumo da sessão:")
        assert "3 tentativa(s) vinculadas" in texto
        assert "atencao ×1" in texto

    def test_estado_sem_ciclo_tem_revisoes_vazias(self, db):
        """Sem plano: chaves do lote 5 presentes e vazias (contrato estável)."""
        estado = ciclo.estado_ciclo(db)
        assert estado["revisoes_pendentes"] == []
        assert estado["revisoes_pendentes_total"] == 0

    def test_dificuldade_exige_sessao_aberta_e_motivo(self, db):
        pos = _semear(db)
        plano = ciclo.criar_ciclo(db, pos.id)
        primeiro = plano.sequencia[0]

        # sem sessão aberta → recusada
        with pytest.raises(ciclo.ErroCiclo):
            ciclo.registrar_dificuldade(db, primeiro.id, motivo="qualquer")

        ciclo.iniciar_bloco(db, primeiro.id)
        with pytest.raises(ciclo.ErroCiclo):
            ciclo.registrar_dificuldade(db, primeiro.id, motivo="   ")
        assert _contar(db, StudyDifficulty) == 0

    def test_estudo_move_topico_de_novo_para_em_desenvolvimento(self, db):
        """Estudar nunca marca `consolidado` — só sai de `novo`."""
        pos = _semear(db)
        plano = ciclo.criar_ciclo(db, pos.id)
        primeiro = plano.sequencia[0]
        topico = db.get(Topic, primeiro.topico_id)
        assert topico.estado_pedagogico == "novo"

        ciclo.iniciar_bloco(db, primeiro.id)
        ciclo.registrar_dificuldade(db, primeiro.id, motivo="difícil")
        db.refresh(topico)
        assert topico.estado_pedagogico == "em_desenvolvimento"

        # concluir o bloco também não promove a consolidado
        ciclo.encerrar_bloco(db, primeiro.id, resultado="concluido", agora=_em_2min())
        db.refresh(topico)
        assert topico.estado_pedagogico == "em_desenvolvimento"

    def test_dificuldade_e_historico_preservado_na_retomada(self, db, caminho_banco):
        """Interrupção + reinício preservam as dificuldades registradas."""
        pos = _semear(db)
        plano = ciclo.criar_ciclo(db, pos.id)
        primeiro = plano.sequencia[0]
        ciclo.iniciar_bloco(db, primeiro.id)
        ciclo.registrar_dificuldade(db, primeiro.id, motivo="primeira")
        ciclo.encerrar_bloco(
            db, primeiro.id, resultado="interrompido", motivo="saiu"
        )
        db.commit()
        db.close()

        engine, nova = _abrir(caminho_banco)
        try:
            assert _contar(nova, StudyDifficulty) == 1
            # retomar o mesmo bloco e registrar outra dificuldade acumula
            ciclo.iniciar_bloco(nova, primeiro.id)
            ciclo.registrar_dificuldade(nova, primeiro.id, motivo="segunda")
            assert _contar(nova, StudyDifficulty) == 2
            motivos = [
                d.motivo
                for d in nova.execute(
                    select(StudyDifficulty).order_by(StudyDifficulty.id)
                ).scalars()
            ]
            assert motivos == ["primeira", "segunda"]
        finally:
            nova.close()
            engine.dispose()

    def test_bloco_finalizado_nao_aceita_dificuldade(self, db):
        pos = _semear(db)
        plano = ciclo.criar_ciclo(db, pos.id)
        primeiro = plano.sequencia[0]
        ciclo.iniciar_bloco(db, primeiro.id)
        ciclo.encerrar_bloco(db, primeiro.id, resultado="concluido", agora=_em_2min())

        with pytest.raises(ciclo.ErroCiclo):
            ciclo.registrar_dificuldade(db, primeiro.id, motivo="tarde demais")
        assert _contar(db, StudyDifficulty) == 0


# ---------- Cenário 8 (Etapa 2) ----------


class TestCenario8RecomendacaoDeRetomada:
    """Dificuldade vira recomendação de reforço ao fim — sem travar o ciclo."""

    def test_dificuldade_gera_reforco_no_fim_da_sequencia(self, db):
        pos = _semear(db)
        plano = ciclo.criar_ciclo(db, pos.id)
        primeiro = plano.sequencia[0]
        ciclo.iniciar_bloco(db, primeiro.id)
        ciclo.registrar_dificuldade(db, primeiro.id, motivo="desconheço a fórmula")
        ciclo.encerrar_bloco(db, primeiro.id, resultado="concluido", agora=_em_2min())

        reforco = [
            b for b in plano.sequencia
            if b.tipo == "reforco" and b.estado == "pendente"
        ]
        assert len(reforco) == 1
        assert reforco[0].ordem == 6  # depois dos 5 blocos originais
        assert "desconheço" not in reforco[0].justificativa
        assert "dificuldade" in reforco[0].justificativa
        assert reforco[0].disciplina_nome == primeiro.disciplina_nome
        assert reforco[0].topico_texto == primeiro.topico_texto

    def test_reforco_nao_trava_o_ciclo_no_assunto_dificil(self, db):
        """Concluir com dificuldade AVANÇA — o próximo é o bloco seguinte."""
        pos = _semear(db)
        plano = ciclo.criar_ciclo(db, pos.id)
        primeiro, segundo = plano.sequencia[0], plano.sequencia[1]
        ciclo.iniciar_bloco(db, primeiro.id)
        ciclo.registrar_dificuldade(db, primeiro.id, motivo="erro de conceito")
        ciclo.encerrar_bloco(db, primeiro.id, resultado="concluido", agora=_em_2min())

        proximo = ciclo.proximo_bloco(db, plano)
        assert proximo is not None
        assert proximo.id == segundo.id  # NÃO o reforço
        assert plano.bloco_atual_id == segundo.id

    def test_dificuldade_repetida_nao_duplica_reforco(self, db):
        pos = _semear(db)
        plano = ciclo.criar_ciclo(db, pos.id)
        primeiro = plano.sequencia[0]
        ciclo.iniciar_bloco(db, primeiro.id)
        ciclo.registrar_dificuldade(db, primeiro.id, motivo="a")
        ciclo.registrar_dificuldade(db, primeiro.id, motivo="b")
        ciclo.encerrar_bloco(db, primeiro.id, resultado="concluido", agora=_em_2min())

        reforcos = [b for b in plano.sequencia if b.tipo == "reforco"]
        assert len(reforcos) == 1
        assert _contar(db, StudyDifficulty) == 2  # histórico preservado

    def test_concluir_sem_dificuldade_nao_gera_reforco(self, db):
        """B2-002-CICLO-02: no HEAD, reforço só existe se houver dificuldade."""
        pos = _semear(db)
        plano = ciclo.criar_ciclo(db, pos.id)
        primeiro = plano.sequencia[0]
        ciclo.iniciar_bloco(db, primeiro.id)
        # só tempo de estudo, nenhuma dificuldade registrada
        ciclo.encerrar_bloco(db, primeiro.id, resultado="concluido", agora=_em_2min())

        reforcos = [b for b in plano.sequencia if b.tipo == "reforco"]
        assert reforcos == []
        assert _contar(db, StudyDifficulty) == 0

    def test_concluir_reforco_sem_dificuldade_nao_gera_novo_reforco(self, db):
        """Concluir o próprio reforço não encadeia outro bloco."""
        pos = _semear(db)
        plano = ciclo.criar_ciclo(db, pos.id)
        primeiro = plano.sequencia[0]
        ciclo.iniciar_bloco(db, primeiro.id)
        ciclo.registrar_dificuldade(db, primeiro.id, motivo="refazer")
        ciclo.encerrar_bloco(db, primeiro.id, resultado="concluido", agora=_em_2min())
        reforco = next(b for b in plano.sequencia if b.tipo == "reforco")

        ciclo.iniciar_bloco(db, reforco.id)
        ciclo.encerrar_bloco(db, reforco.id, resultado="concluido", agora=_em_2min())

        reforcos = [b for b in plano.sequencia if b.tipo == "reforco"]
        assert len(reforcos) == 1

    def test_reforco_entra_na_sequencia_e_o_ciclo_so_encerra_com_ele(self, db):
        pos = _semear(db)
        plano = ciclo.criar_ciclo(db, pos.id)
        primeiro = plano.sequencia[0]
        ciclo.iniciar_bloco(db, primeiro.id)
        ciclo.registrar_dificuldade(db, primeiro.id, motivo="refazer")
        ciclo.encerrar_bloco(db, primeiro.id, resultado="concluido", agora=_em_2min())

        # conclui todos os blocos originais restantes
        while True:
            proximo = ciclo.proximo_bloco(db, plano)
            if proximo is None or proximo.tipo == "reforco":
                break
            ciclo.iniciar_bloco(db, proximo.id)
            ciclo.encerrar_bloco(db, proximo.id, resultado="concluido", agora=_em_2min())

        # o reforço é o próximo — e o ciclo ainda não pode encerrar
        assert ciclo.proximo_bloco(db, plano).tipo == "reforco"
        with pytest.raises(ciclo.ErroCiclo):
            ciclo.concluir_ciclo(db)

        reforco = ciclo.proximo_bloco(db, plano)
        ciclo.iniciar_bloco(db, reforco.id)
        ciclo.encerrar_bloco(db, reforco.id, resultado="concluido", agora=_em_2min())
        plano = ciclo.concluir_ciclo(db)
        assert plano.estado == "concluido"


# ---------- Cenário 9 (Etapa 2) ----------


def _cartao_vencido(db, *, chave, dias_atras, escopo_id=1) -> SpacedRepetitionCard:
    """Cartão SM-2 existente (mecanismo de revisão já em uso) vencido."""
    card = SpacedRepetitionCard(
        escopo_tipo="assunto",
        escopo_id=escopo_id,
        escopo_chave=chave,
        intervalo_dias=6,
        repeticoes=2,
        proxima_revisao=HOJE - timedelta(days=dias_atras),
        ultima_qualidade=4,
    )
    db.add(card)
    db.commit()
    return card


class TestCenario9RevisoesIntegradas:
    """Revisões SM-2 vencidas viram atividades do ciclo (Etapa 2)."""

    def test_revisao_vencida_vira_bloco_ligado_ao_cartao(self, db):
        pos = _semear(db)
        plano = ciclo.criar_ciclo(db, pos.id)
        card = _cartao_vencido(
            db, chave="assunto:Matemática:Porcentagem", dias_atras=2
        )

        criados = ciclo.sincronizar_revisoes(db)

        assert len(criados) == 1
        bloco = criados[0]
        assert bloco.tipo == "revisao"
        assert bloco.card_id == card.id
        assert bloco.estado == "pendente"
        assert bloco.disciplina_nome == "Matemática"
        assert bloco.topico_texto == "Porcentagem"
        assert bloco.ordem == 6
        assert "vencida" in bloco.justificativa
        # o cartão não é alterado — a revisão é atividade, não reprogramação
        assert card.proxima_revisao == HOJE - timedelta(days=2)

    def test_revisao_casa_com_topico_real_do_edital(self, db):
        pos = _semear(db)
        plano = ciclo.criar_ciclo(db, pos.id)
        _cartao_vencido(db, chave="assunto:Matemática:porcentagem", dias_atras=1)

        criados = ciclo.sincronizar_revisoes(db)

        topico = db.get(Topic, criados[0].topico_id)
        assert topico is not None
        assert topico.texto == "Porcentagem"
        assert criados[0].discipline_id == topico.discipline_id

    def test_sincronizacao_e_idempotente(self, db):
        pos = _semear(db)
        plano = ciclo.criar_ciclo(db, pos.id)
        _cartao_vencido(db, chave="assunto:Informática:Sistemas", dias_atras=3)

        primeira = ciclo.sincronizar_revisoes(db)
        segunda = ciclo.sincronizar_revisoes(db)

        assert len(primeira) == 1
        assert segunda == []
        revisoes = [b for b in plano.sequencia if b.tipo == "revisao"]
        assert len(revisoes) == 1

    def test_revisao_futura_nao_entra_no_ciclo(self, db):
        pos = _semear(db)
        plano = ciclo.criar_ciclo(db, pos.id)
        card = SpacedRepetitionCard(
            escopo_tipo="assunto", escopo_id=9, escopo_chave="assunto:X:Y",
            intervalo_dias=6, repeticoes=2,
            proxima_revisao=HOJE + timedelta(days=5),
        )
        db.add(card)
        db.commit()

        assert ciclo.sincronizar_revisoes(db) == []
        assert not [b for b in plano.sequencia if b.tipo == "revisao"]

    def test_revisao_concluida_nao_duplica_na_mesma_vigencia(self, db):
        """Bloco de revisão concluído cobre a revisão vencida — sem cópia."""
        pos = _semear(db)
        plano = ciclo.criar_ciclo(db, pos.id)
        _cartao_vencido(db, chave="assunto:Matemática:Porcentagem", dias_atras=2)

        criados = ciclo.sincronizar_revisoes(db)
        ciclo.iniciar_bloco(db, criados[0].id)
        ciclo.encerrar_bloco(db, criados[0].id, resultado="concluido", agora=_em_2min())

        assert ciclo.sincronizar_revisoes(db) == []
        revisoes = [b for b in plano.sequencia if b.tipo == "revisao"]
        assert len(revisoes) == 1

    def test_revisao_vencida_de_novo_gera_nova_atividade(self, db):
        """Venceu outra vez depois de concluída → nova atividade, histórico
        da anterior preservado."""
        pos = _semear(db)
        plano = ciclo.criar_ciclo(db, pos.id)
        card = _cartao_vencido(db, chave="assunto:Matemática:Porcentagem", dias_atras=2)

        primeira = ciclo.sincronizar_revisoes(db)
        ciclo.iniciar_bloco(db, primeira[0].id)
        ciclo.encerrar_bloco(db, primeira[0].id, resultado="concluido", agora=_em_2min())

        # a atividade anterior foi criada ontem; o cartão vence de novo hoje
        # (proxima_revisao posterior à criação do bloco → nova vigência)
        # Usar date.today() para evitar flakiness perto da meia-noite UTC
        ontem = date.today() - timedelta(days=1)
        primeira[0].criado_em = datetime.combine(ontem, time(12, 0, tzinfo=timezone.utc))
        card.proxima_revisao = date.today()
        db.flush()

        segunda = ciclo.sincronizar_revisoes(db)
        assert len(segunda) == 1
        revisoes = [b for b in plano.sequencia if b.tipo == "revisao"]
        assert len(revisoes) == 2
        assert revisoes[0].estado == "concluido"  # histórico preservado

    def test_revisao_se_torna_o_proximo_quando_nao_ha_abertos(self, db):
        pos = _semear(db)
        plano = ciclo.criar_ciclo(db, pos.id)
        for bloco in list(plano.sequencia):
            ciclo.iniciar_bloco(db, bloco.id)
            ciclo.encerrar_bloco(db, bloco.id, resultado="concluido", agora=_em_2min())
        assert ciclo.proximo_bloco(db, plano) is None

        _cartao_vencido(db, chave="assunto:Matemática:Porcentagem", dias_atras=1)
        ciclo.sincronizar_revisoes(db)

        proximo = ciclo.proximo_bloco(db, plano)
        assert proximo is not None
        assert proximo.tipo == "revisao"
        assert plano.bloco_atual_id == proximo.id


# ---------- Migration 0014: estado_pedagogico nao_avaliado (Etapa 2) ----------
#
# Estes testes validam o backfill e a semântica do novo estado 'nao_avaliado',
# garantindo que tópicos legados sejam classificados corretamente e que a
# transição para 'em_desenvolvimento' funcione para ambos 'novo' e 'nao_avaliado'.
#
# Data de corte da migration 0013: 2026-12-06 (Create Date do arquivo).
# Todos os tópicos do banco real são de 2026-11-29 → anteriores ao corte.
#


def _topic_criado(db, discipline_id: int, texto: str, estado: str, criado_em: datetime) -> Topic:
    t = Topic(
        discipline_id=discipline_id,
        texto=texto,
        estado_pedagogico=estado,
        criado_em=criado_em,
        atualizado_em=criado_em,
    )
    db.add(t)
    db.flush()
    return t


class TestMigration0014EstadoNaoAvaliado:
    """Testes específicos da migration 0014 (backfill + semântica)."""

    DATA_CORTE = datetime(2026, 12, 6, 0, 0, 0, tzinfo=timezone.utc)

    def test_backfill_topicos_legados_viram_nao_avaliado(self, db):
        """Tópicos criados antes do corte e ainda 'novo' → 'nao_avaliado'."""
        pos = _semear(db)
        disc = pos.disciplinas[0]

        # Legado: 2026-11-29 (antes do corte)
        t1 = _topic_criado(db, disc.id, "Legado 1", "novo",
                           datetime(2026, 11, 29, 20, 56, 53, tzinfo=timezone.utc))
        t2 = _topic_criado(db, disc.id, "Legado 2", "novo",
                           datetime(2026, 11, 29, 20, 56, 53, tzinfo=timezone.utc))

        # Simula backfill da migration 0014
        db.execute(
            Topic.__table__.update()
            .where(Topic.estado_pedagogico == "novo")
            .where(Topic.criado_em < self.DATA_CORTE)
            .values(estado_pedagogico="nao_avaliado")
        )
        db.commit()
        db.refresh(t1)
        db.refresh(t2)

        assert t1.estado_pedagogico == "nao_avaliado"
        assert t2.estado_pedagogico == "nao_avaliado"

    def test_topico_no_dia_corte_mantem_novo(self, db):
        """Tópico criado exatamente no dia do corte (00:00 UTC) mantém 'novo'."""
        pos = _semear(db)
        disc = pos.disciplinas[0]

        # Exatamente no corte: 2026-12-06 00:00:00 UTC
        t = _topic_criado(db, disc.id, "No Corte", "novo", self.DATA_CORTE)

        db.execute(
            Topic.__table__.update()
            .where(Topic.estado_pedagogico == "novo")
            .where(Topic.criado_em < self.DATA_CORTE)
            .values(estado_pedagogico="nao_avaliado")
        )
        db.commit()
        db.refresh(t)

        # Critério é '<', não '<=' → mantém 'novo'
        assert t.estado_pedagogico == "novo"

    def test_topico_apos_corte_mantem_novo(self, db):
        """Tópico criado após o corte mantém 'novo' (default correto)."""
        pos = _semear(db)
        disc = pos.disciplinas[0]

        # Após o corte: 2026-12-07
        t = _topic_criado(db, disc.id, "Novo", "novo",
                          datetime(2026, 12, 7, 10, 0, 0, tzinfo=timezone.utc))

        db.execute(
            Topic.__table__.update()
            .where(Topic.estado_pedagogico == "novo")
            .where(Topic.criado_em < self.DATA_CORTE)
            .values(estado_pedagogico="nao_avaliado")
        )
        db.commit()
        db.refresh(t)

        assert t.estado_pedagogico == "novo"

    def test_topico_ja_em_desenvolvimento_preservado(self, db):
        """Tópico legado que já avançou para 'em_desenvolvimento' não é alterado."""
        pos = _semear(db)
        disc = pos.disciplinas[0]

        # Legado já estudado após migration 0013
        t = _topic_criado(db, disc.id, "Legado Avancado", "em_desenvolvimento",
                          datetime(2026, 11, 29, 20, 56, 53, tzinfo=timezone.utc))

        db.execute(
            Topic.__table__.update()
            .where(Topic.estado_pedagogico == "novo")
            .where(Topic.criado_em < self.DATA_CORTE)
            .values(estado_pedagogico="nao_avaliado")
        )
        db.commit()
        db.refresh(t)

        assert t.estado_pedagogico == "em_desenvolvimento"

    def test_downgrade_reverte_apenas_backfill(self, db):
        """Downgrade reverte só registros atingidos pelo backfill."""
        pos = _semear(db)
        disc = pos.disciplinas[0]

        t1 = _topic_criado(db, disc.id, "Legado 1", "novo",
                           datetime(2026, 11, 29, 20, 56, 53, tzinfo=timezone.utc))
        t2 = _topic_criado(db, disc.id, "Legado 2", "novo",
                           datetime(2026, 11, 29, 20, 56, 53, tzinfo=timezone.utc))
        t3 = _topic_criado(db, disc.id, "No Corte", "novo", self.DATA_CORTE)
        t4 = _topic_criado(db, disc.id, "Novo", "novo",
                           datetime(2026, 12, 7, 10, 0, 0, tzinfo=timezone.utc))
        t5 = _topic_criado(db, disc.id, "Avancado", "em_desenvolvimento",
                           datetime(2026, 11, 29, 20, 56, 53, tzinfo=timezone.utc))
        db.commit()

        # Upgrade (backfill)
        db.execute(
            Topic.__table__.update()
            .where(Topic.estado_pedagogico == "novo")
            .where(Topic.criado_em < self.DATA_CORTE)
            .values(estado_pedagogico="nao_avaliado")
        )
        db.commit()
        for t in [t1, t2, t3, t4, t5]:
            db.refresh(t)

        assert t1.estado_pedagogico == "nao_avaliado"
        assert t2.estado_pedagogico == "nao_avaliado"
        assert t3.estado_pedagogico == "novo"
        assert t4.estado_pedagogico == "novo"
        assert t5.estado_pedagogico == "em_desenvolvimento"

        # Downgrade
        db.execute(
            Topic.__table__.update()
            .where(Topic.estado_pedagogico == "nao_avaliado")
            .where(Topic.criado_em < self.DATA_CORTE)
            .values(estado_pedagogico="novo")
        )
        db.commit()
        for t in [t1, t2, t3, t4, t5]:
            db.refresh(t)

        # Só os atingidos pelo backfill revertem
        assert t1.estado_pedagogico == "novo"
        assert t2.estado_pedagogico == "novo"
        assert t3.estado_pedagogico == "novo"
        assert t4.estado_pedagogico == "novo"
        # t5 nunca foi tocado → permanece
        assert t5.estado_pedagogico == "em_desenvolvimento"

    def test_transicao_nao_avaliado_para_em_desenvolvimento_ao_estudar(self, db):
        """Tópico 'nao_avaliado' vira 'em_desenvolvimento' ao concluir bloco."""
        pos = _semear(db)
        plano = ciclo.criar_ciclo(db, pos.id)
        primeiro = plano.sequencia[0]
        topico = db.get(Topic, primeiro.topico_id)

        # Simula estado pós-backfill: tópico legado
        topico.estado_pedagogico = "nao_avaliado"
        db.commit()
        db.refresh(topico)
        assert topico.estado_pedagogico == "nao_avaliado"

        ciclo.iniciar_bloco(db, primeiro.id)
        ciclo.encerrar_bloco(db, primeiro.id, resultado="concluido", agora=_em_2min())
        db.refresh(topico)

        assert topico.estado_pedagogico == "em_desenvolvimento"

    def test_transicao_nao_avaliado_para_em_desenvolvimento_ao_registrar_dificuldade(self, db):
        """Tópico 'nao_avaliado' vira 'em_desenvolvimento' ao registrar dificuldade."""
        pos = _semear(db)
        plano = ciclo.criar_ciclo(db, pos.id)
        primeiro = plano.sequencia[0]
        topico = db.get(Topic, primeiro.topico_id)

        topico.estado_pedagogico = "nao_avaliado"
        db.commit()
        db.refresh(topico)

        ciclo.iniciar_bloco(db, primeiro.id)
        ciclo.registrar_dificuldade(db, primeiro.id, motivo="conceito confuso")
        db.refresh(topico)

        assert topico.estado_pedagogico == "em_desenvolvimento"

    def test_estudar_nao_gera_consolidado(self, db):
        """Estudar (concluir bloco) nunca promove a 'consolidado' — Etapa 3."""
        pos = _semear(db)

        # Testa ambos os estados iniciais válidos com ciclos separados
        for estado_inicial in ("novo", "nao_avaliado"):
            plano = ciclo.criar_ciclo(db, pos.id)
            primeiro = plano.sequencia[0]
            topico = db.get(Topic, primeiro.topico_id)

            topico.estado_pedagogico = estado_inicial
            db.commit()
            db.refresh(topico)

            ciclo.iniciar_bloco(db, primeiro.id)
            ciclo.encerrar_bloco(db, primeiro.id, resultado="concluido", agora=_em_2min())
            db.refresh(topico)

            assert topico.estado_pedagogico == "em_desenvolvimento"
            assert topico.estado_pedagogico != "consolidado"

            # Pula blocos restantes para poder concluir ciclo
            for b in plano.sequencia[1:]:
                if b.estado not in ("concluido", "pulado"):
                    ciclo.pular_bloco(db, b.id, motivo="limpeza de teste")
            ciclo.concluir_ciclo(db)

    def test_historico_preservado_apos_backfill_e_transicao(self, db):
        """Histórico de sessões e dificuldades intacto após backfill e transições."""
        pos = _semear(db)
        plano = ciclo.criar_ciclo(db, pos.id)
        primeiro = plano.sequencia[0]
        topico = db.get(Topic, primeiro.topico_id)

        topico.estado_pedagogico = "nao_avaliado"
        db.commit()

        ciclo.iniciar_bloco(db, primeiro.id)
        ciclo.registrar_dificuldade(db, primeiro.id, motivo="dificil")
        ciclo.encerrar_bloco(db, primeiro.id, resultado="concluido", agora=_em_2min())

        # Verifica histórico preservado
        from sqlalchemy import select
        sessoes = db.execute(select(StudySession).where(StudySession.block_id == primeiro.id)).scalars().all()
        dificuldades = db.execute(select(StudyDifficulty).where(StudyDifficulty.block_id == primeiro.id)).scalars().all()

        assert len(sessoes) == 1
        assert len(dificuldades) == 1
        assert dificuldades[0].motivo == "dificil"
        assert topico.estado_pedagogico == "em_desenvolvimento"


# =====================================================================
# ETAPA 3 — Cenários 10–14 (Domínio, Retenção, Transferência, Priorização, Ajuste)
# =====================================================================
#
# 10. Domínio exige acertos independentes + retenção (reaplicação) + transferência (variações)
# 11. Priorização por lacuna medida × peso × tempo restante (não por "dificuldade declarada")
# 12. Retenção medida por reaplicação após intervalo
# 13. Transferência medida por acerto em variação de questão
# 14. Ajuste de plano recalcula horas/dias com base em desempenho real
#
# Estes testes usam banco SQLite temporário (tmp_path) — não tocam em storage/athenai.db
# =====================================================================


class TestEtapa3DominioRetenicaoTransferencia:
    """Cenários 10, 12, 13 — Domínio, Retenção, Transferência."""

    @pytest.fixture()
    def db_com_tentativas(self, tmp_path):
        """Cria banco com tentativas simuladas para testar domínio/retenção/transferência."""
        arquivo = tmp_path / "dominio.db"
        engine = make_engine(arquivo)
        Base.metadata.create_all(engine)
        sessao = make_session_factory(engine)()

        # Cria estrutura mínima: edital, cargo, disciplina, tópico, questões
        edital = NoticeVersion(
            chave="ibge-dominio-2027",
            arquivo="edital.pdf",
            versao=1,
            hash_sha256="a" * 64,
            extracao_estado="conferido",
            texto_por_pagina=[],
            extracao={"orgao": "IBGE", "cargos": [{"nome": "Analista", "disciplinas": [{"nome": "Matemática", "peso": 4.0, "assuntos": ["Porcentagem"]}]}]},
        )
        sessao.add(edital)
        sessao.flush()

        cargo = Position(
            notice_version_id=edital.id,
            nome="Analista",
            escolaridade_exigida="superior",
            origem="declarado e conferido",
            estado_revisao="confirmado",
        )
        sessao.add(cargo)
        sessao.flush()

        disciplina = Discipline(
            position_id=cargo.id,
            nome="Matemática",
            peso=4.0,
        )
        sessao.add(disciplina)
        sessao.flush()

        topico = Topic(
            discipline_id=disciplina.id,
            texto="Porcentagem",
        )
        sessao.add(topico)
        sessao.flush()

        # Cria 5 questões DIFERENTES do mesmo assunto (para transferência)
        questoes = []
        for i in range(5):
            q = Question(
                disciplina="Matemática",
                assunto="Porcentagem",
                banca="Cesgranrio",
                ano=2024,
                orgao="IBGE",
                cargo="Analista",
                enunciado=f"Questão {i+1} sobre porcentagem",
                gabarito="A",
                alternativas={"A": "10%", "B": "20%", "C": "30%", "D": "40%", "E": "50%"},
                origem="oficial",
            )
            questoes.append(q)
            sessao.add(q)
        sessao.flush()

        yield sessao, topico.id, [q.id for q in questoes]

        sessao.close()
        engine.dispose()

    def test_cenario_10_dominio_exige_evidencias_minimas(self, db_com_tentativas):
        """Cenário 10: Domínio = None sem evidências suficientes; calculado com evidências."""
        db, topico_id, questao_ids = db_com_tentativas

        # Sem tentativas → domínio None (não 0.5!)
        dom = ciclo.calcular_dominio_topico(db, topico_id)
        assert dom is None, "Sem tentativas → domínio deve ser None (evita DOMINIO_PADRAO=0.5)"

        # Com poucas tentativas independentes (< 3) → ainda None
        t1 = Attempt(question_id=questao_ids[0], resposta="A", acerto=True, nivel_assistencia="independente", tipo_sessao="estudo")
        t2 = Attempt(question_id=questao_ids[1], resposta="B", acerto=False, nivel_assistencia="independente", tipo_sessao="estudo")
        db.add_all([t1, t2])
        db.commit()

        dom = ciclo.calcular_dominio_topico(db, topico_id)
        assert dom is None, "Menos de 3 tentativas independentes → domínio None"

        # Com 3 tentativas independentes → calcula taxa de acerto
        t3 = Attempt(question_id=questao_ids[2], resposta="A", acerto=True, nivel_assistencia="independente", tipo_sessao="estudo")
        db.add(t3)
        db.commit()

        dom = ciclo.calcular_dominio_topico(db, topico_id)
        assert dom is not None
        assert 0.0 <= dom <= 1.0
        # 2 acertos de 3 = ~0.67 (ponderado com pesos default)

    def test_cenario_12_retencao_medida_por_reaplicacao_apos_intervalo(self, db_com_tentativas):
        """Cenário 12: Retenção = acerto mantido após intervalo mínimo (3 dias)."""
        from datetime import datetime, timedelta
        db, topico_id, questao_ids = db_com_tentativas

        base = datetime(2026, 1, 1, 10, 0, 0)

        # Cria pares de tentativas no mesmo assunto
        # Par 1: acerto dia 1, acerto dia 5 (intervalo 4 dias ≥ 3) → retenção OK
        t1 = Attempt(question_id=questao_ids[0], resposta="A", acerto=True, nivel_assistencia="independente", tipo_sessao="estudo", data=base)
        t2 = Attempt(question_id=questao_ids[0], resposta="A", acerto=True, nivel_assistencia="independente", tipo_sessao="estudo", data=base + timedelta(days=4))
        # Par 2: acerto dia 10, erro dia 15 (intervalo 5 dias ≥ 3) → retenção FALHA
        t3 = Attempt(question_id=questao_ids[1], resposta="A", acerto=True, nivel_assistencia="independente", tipo_sessao="estudo", data=base + timedelta(days=10))
        t4 = Attempt(question_id=questao_ids[1], resposta="B", acerto=False, nivel_assistencia="independente", tipo_sessao="estudo", data=base + timedelta(days=15))
        # Par 3: intervalo 2 dias (< 3) → NÃO conta para retenção
        t5 = Attempt(question_id=questao_ids[2], resposta="A", acerto=True, nivel_assistencia="independente", tipo_sessao="estudo", data=base + timedelta(days=20))
        t6 = Attempt(question_id=questao_ids[2], resposta="A", acerto=True, nivel_assistencia="independente", tipo_sessao="estudo", data=base + timedelta(days=21))

        db.add_all([t1, t2, t3, t4, t5, t6])
        db.commit()

        # Testa cálculo direto de retenção
        tentativas = db.execute(
            select(Attempt)
            .join(Question)
            .where(Attempt.acerto.is_not(None))
            .where(Attempt.nivel_assistencia.in_(["independente", "avaliacao"]))
            .where(Question.assunto == "Porcentagem")
            .order_by(Attempt.data)
        ).scalars().all()

        ret = ciclo._calcular_retencao(tentativas)
        # 2 pares válidos (t1-t2, t3-t4), 1 retenção OK (t1-t2)
        assert ret is not None
        assert ret == 0.5  # 1 de 2 pares manteve acerto

    def test_cenario_13_transferencia_medida_por_acerto_em_variacao(self, db_com_tentativas):
        """Cenário 13: Transferência = acerto em questões DIFERENTES do mesmo assunto."""
        db, topico_id, questao_ids = db_com_tentativas

        # Cria tentativas em 3 questões DIFERENTES
        # Questão 0: acerto
        t1 = Attempt(question_id=questao_ids[0], resposta="A", acerto=True, nivel_assistencia="independente", tipo_sessao="estudo")
        # Questão 1: acerto
        t2 = Attempt(question_id=questao_ids[1], resposta="A", acerto=True, nivel_assistencia="independente", tipo_sessao="estudo")
        # Questão 2: erro
        t3 = Attempt(question_id=questao_ids[2], resposta="B", acerto=False, nivel_assistencia="independente", tipo_sessao="estudo")
        # Questão 3: não tentada
        # Questão 4: não tentada

        db.add_all([t1, t2, t3])
        db.commit()

        trans = ciclo._calcular_transferencia(db, topico_id)
        # 3 questões distintas tentadas, 2 acertos = 2/3
        assert trans is not None
        assert abs(trans - 2/3) < 0.01

    def test_cenario_10_dominio_combinado_ponderado(self, db_com_tentativas):
        """Cenário 10: Domínio combina independentes (50%) + retenção (30%) + transferência (20%)."""
        from datetime import datetime, timedelta
        db, topico_id, questao_ids = db_com_tentativas

        base = datetime(2026, 1, 1, 10, 0, 0)

        # 5 tentativas independentes: 4 acertos, 1 erro = 80% independentes
        # Espaçadas a cada 3 dias para criar pares de retenção válidos (intervalo >= 3)
        for i in range(5):
            t = Attempt(
                question_id=questao_ids[i % 3],
                resposta="A",
                acerto=(i != 2),  # erro no índice 2
                nivel_assistencia="independente",
                tipo_sessao="estudo",
                data=base + timedelta(days=i * 3)
            )
            db.add(t)

        # Retenção: pares consecutivos com intervalo ≥ 3 dias
        # t0 (dia 0) → t1 (dia 3): acerto→acerto = OK
        # t1 (dia 3) → t2 (dia 6): acerto→erro = falha
        # t2 (dia 6) → t3 (dia 9): erro→acerto = não conta (primeira não foi acerto)
        # t3 (dia 9) → t4 (dia 12): acerto→acerto = OK

        db.commit()

        dom = ciclo.calcular_dominio_topico(db, topico_id)
        assert dom is not None
        # Independentes: 0.8 (peso 0.5)
        # Retenção: 0.5 (1 OK de 2 pares válidos) (peso 0.3)
        # Transferência: 2/3 questões distintas com acerto (peso 0.2)
        # = 0.8*0.5 + 0.5*0.3 + 0.667*0.2 = 0.4 + 0.15 + 0.133 = 0.683
        assert 0.67 <= dom <= 0.70


class TestEtapa3PriorizacaoEvidencia:
    """Cenário 11 — Priorização por lacuna × peso × urgência."""

    @pytest.fixture()
    def db_com_ciclo(self, tmp_path):
        """Cria ciclo ativo com tópicos que têm domínio calculado."""
        arquivo = tmp_path / "prioridade.db"
        engine = make_engine(arquivo)
        Base.metadata.create_all(engine)
        sessao = make_session_factory(engine)()

        # Edital + cargo
        edital = NoticeVersion(
            chave="ibge-pri-2027",
            arquivo="edital.pdf",
            versao=1,
            hash_sha256="a" * 64,
            extracao_estado="conferido",
            texto_por_pagina=[],
            extracao={"orgao": "IBGE", "cargos": [{"nome": "Analista", "disciplinas": [
                {"nome": "Matemática", "peso": 5.0, "assuntos": ["Porcentagem", "Regra de três"]},
                {"nome": "Português", "peso": 3.0, "assuntos": ["Interpretação"]},
            ]}]},
        )
        sessao.add(edital)
        sessao.flush()

        cargo = Position(
            notice_version_id=edital.id,
            nome="Analista",
            escolaridade_exigida="superior",
            origem="declarado e conferido",
            estado_revisao="confirmado",
        )
        sessao.add(cargo)
        sessao.flush()

        # Disciplinas com pesos diferentes
        disc_mat = Discipline(position_id=cargo.id, nome="Matemática", peso=5.0)
        disc_por = Discipline(position_id=cargo.id, nome="Português", peso=3.0)
        sessao.add_all([disc_mat, disc_por])
        sessao.flush()

        # Tópicos
        topico_mat1 = Topic(discipline_id=disc_mat.id, texto="Porcentagem")
        topico_mat2 = Topic(discipline_id=disc_mat.id, texto="Regra de três")
        topico_por = Topic(discipline_id=disc_por.id, texto="Interpretação")
        sessao.add_all([topico_mat1, topico_mat2, topico_por])
        sessao.flush()

        # Domínios: mat1=0.8 (lacuna 0.2), mat2=0.3 (lacuna 0.7), por=0.5 (lacuna 0.5)
        topico_mat1.dominio = 0.8
        topico_mat2.dominio = 0.3
        topico_por.dominio = 0.5
        sessao.flush()

        # Plano ativo
        plano = PreparationPlan(
            position_id=cargo.id,
            data_inicio=date.today(),
            data_prova=date.today() + timedelta(days=60),
            horas_liquidas_total=120,
            horas_estudo_novo=80,
            horas_revisao=20,
            horas_simulados=15,
            horas_folga=5,
            estado="ativo",
            dias_restantes=30,  # metade do horizonte = urgência 0.5
        )
        sessao.add(plano)
        sessao.flush()

        # Blocos no ciclo
        for i, (top, disc) in enumerate([(topico_mat1, disc_mat), (topico_mat2, disc_mat), (topico_por, disc_por)]):
            b = StudyBlock(
                plano_id=plano.id,
                ordem=i,
                disciplina_nome=disc.nome,
                topico_id=top.id,
                topico_texto=top.texto,
                tipo="estudo",
                duracao_planejada_min=60,
                estado="pendente",
            )
            sessao.add(b)
        sessao.flush()

        yield sessao, plano.id, {
            "mat1": topico_mat1.id,
            "mat2": topico_mat2.id,
            "por": topico_por.id,
        }

        sessao.close()
        engine.dispose()

    def test_cenario_11_prioridade_lacuna_peso_urgencia(self, db_com_ciclo):
        """Prioridade = (1 - dominio) * peso * urgencia."""
        db, plano_id, topicos = db_com_ciclo
        from athenai.questions.models import PreparationPlan
        plano = db.get(PreparationPlan, plano_id)

        # mat1: lacuna=0.2, peso=5.0, urgencia=0.5 → 0.2 * 5 * 0.5 = 0.5
        pri1 = ciclo.calcular_prioridade_evidencia(db, plano, topicos["mat1"], "Matemática", 5.0)
        assert pri1 is not None
        assert abs(pri1 - 0.5) < 0.01

        # mat2: lacuna=0.7, peso=5.0, urgencia=0.5 → 0.7 * 5 * 0.5 = 1.75
        pri2 = ciclo.calcular_prioridade_evidencia(db, plano, topicos["mat2"], "Matemática", 5.0)
        assert pri2 is not None
        assert abs(pri2 - 1.75) < 0.01

        # por: lacuna=0.5, peso=3.0, urgencia=0.5 → 0.5 * 3 * 0.5 = 0.75
        pri3 = ciclo.calcular_prioridade_evidencia(db, plano, topicos["por"], "Português", 3.0)
        assert pri3 is not None
        assert abs(pri3 - 0.75) < 0.01

        # Ordem de prioridade: mat2 (1.75) > por (0.75) > mat1 (0.5)
        # NÃO é por "dificuldade declarada" — é por lacuna MEDIDA × peso × urgência

    def test_cenario_11_sem_dominio_sem_prioridade(self, db_com_ciclo):
        """Tópico sem domínio calculado → prioridade None (evita priorizar por chute)."""
        db, plano_id, topicos = db_com_ciclo
        from athenai.questions.models import PreparationPlan
        from athenai.contests.models import Topic, Position
        plano = db.get(PreparationPlan, plano_id)
        pos = db.get(Position, plano.position_id)

        # Cria tópico sem domínio
        topico_sem = Topic(discipline_id=pos.disciplinas[0].id, texto="Novo tópico")
        db.add(topico_sem)
        db.flush()

        pri = ciclo.calcular_prioridade_evidencia(db, plano, topico_sem.id, "Matemática", 5.0)
        assert pri is None, "Sem domínio → sem prioridade (não chuta)"

    def test_recalcular_prioridades_todos_topicos(self, db_com_ciclo):
        """Recalcula e persiste prioridade_evidencia em todos os tópicos do ciclo."""
        db, plano_id, topicos = db_com_ciclo
        from athenai.questions.models import PreparationPlan
        plano = db.get(PreparationPlan, plano_id)

        resultado = ciclo.recalcular_prioridades_evidencia(db, plano)

        # Todos os 3 tópicos devem ter prioridade
        assert len(resultado) == 3
        for tid, pri in resultado.items():
            assert pri is not None
            topico = db.get(Topic, tid)
            assert topico.prioridade_evidencia == pri


class TestEtapa3AjustePlano:
    """Cenário 14 — Ajuste de plano baseado em desempenho real."""

    @pytest.fixture()
    def db_com_ciclo_concluidos(self, tmp_path):
        """Cria ciclo com blocos concluídos para testar ajuste."""
        arquivo = tmp_path / "ajuste.db"
        engine = make_engine(arquivo)
        Base.metadata.create_all(engine)
        sessao = make_session_factory(engine)()

        edital = NoticeVersion(
            chave="ibge-ajuste-2027",
            arquivo="edital.pdf",
            versao=1,
            hash_sha256="a" * 64,
            extracao_estado="conferido",
            texto_por_pagina=[],
            extracao={"orgao": "IBGE", "cargos": [{"nome": "Analista", "disciplinas": [
                {"nome": "Matemática", "peso": 5.0, "assuntos": ["Porcentagem"]},
            ]}]},
        )
        sessao.add(edital)
        sessao.flush()

        cargo = Position(notice_version_id=edital.id, nome="Analista", escolaridade_exigida="superior", origem="declarado e conferido", estado_revisao="confirmado")
        sessao.add(cargo)
        sessao.flush()

        disc = Discipline(position_id=cargo.id, nome="Matemática", peso=5.0)
        sessao.add(disc)
        sessao.flush()

        topico = Topic(discipline_id=disc.id, texto="Porcentagem")
        topico.dominio = 0.75
        sessao.add(topico)
        sessao.flush()

        plano = PreparationPlan(
            position_id=cargo.id,
            data_inicio=date.today() - timedelta(days=30),
            data_prova=date.today() + timedelta(days=30),
            horas_liquidas_total=120,
            horas_estudo_novo=80,
            horas_revisao=20,
            horas_simulados=15,
            horas_folga=5,
            estado="ativo",
            dias_restantes=30,
        )
        sessao.add(plano)
        sessao.flush()

        # 4 blocos concluídos: 60 min planejados cada, 90 min realizados cada = ritmo 1.5
        for i in range(4):
            b = StudyBlock(
                plano_id=plano.id,
                ordem=i,
                disciplina_nome="Matemática",
                topico_id=topico.id,
                topico_texto="Porcentagem",
                tipo="estudo",
                duracao_planejada_min=60,
                duracao_realizada_min=90,
                estado="concluido",
            )
            sessao.add(b)
        sessao.flush()

        # 2 blocos pendentes
        for i in range(4, 6):
            b = StudyBlock(
                plano_id=plano.id,
                ordem=i,
                disciplina_nome="Matemática",
                topico_id=topico.id,
                topico_texto="Porcentagem",
                tipo="estudo",
                duracao_planejada_min=60,
                estado="pendente",
            )
            sessao.add(b)
        sessao.flush()

        yield sessao, plano.id

        sessao.close()
        engine.dispose()

    def test_cenario_14_ajuste_calcula_ritmo_e_projecao(self, db_com_ciclo_concluidos):
        """Ajuste calcula ritmo real, domínio médio, dias projetados."""
        db, plano_id = db_com_ciclo_concluidos
        from athenai.questions.models import PreparationPlan
        plano = db.get(PreparationPlan, plano_id)

        ajuste = ciclo.ajustar_plano_desempenho_real(db, plano)

        assert ajuste["ritmo_real"] == 1.5  # 360 realizado / 240 planejado
        assert ajuste["dominio_medio"] == 0.75
        assert ajuste["dias_restantes"] == 30
        # Horas restantes: 120 total - 6 realizadas = 114
        # Projetadas: 114 / 1.5 = 76 horas
        # Dias necessários: 76 / (120/60) = 76 / 2 = 38 dias
        assert abs(ajuste["horas_restantes_projetadas"] - 76.0) < 1.0
        assert abs(ajuste["dias_necessarios_projetados"] - 38.0) < 1.0
        assert ajuste["alerta"] is not None  # 38 > 30 * 1.2 = 36 → alerta

    def test_cenario_14_sem_blocos_concluidos_sem_ajuste(self, db_com_ciclo_concluidos):
        """Sem blocos concluídos → retorna estrutura com None e mensagem."""
        db, plano_id = db_com_ciclo_concluidos
        from athenai.questions.models import PreparationPlan, StudyBlock

        # Marca todos como pendentes
        for b in db.execute(select(StudyBlock).where(StudyBlock.plano_id == plano_id)).scalars():
            b.estado = "pendente"
            b.duracao_realizada_min = 0
        db.commit()

        plano = db.get(PreparationPlan, plano_id)
        ajuste = ciclo.ajustar_plano_desempenho_real(db, plano)

        assert ajuste["ritmo_real"] is None
        assert ajuste["dominio_medio"] is None
        assert "Nenhum bloco concluído" in ajuste["alerta"]


class TestEtapa3ProximoBlocoEvidencia:
    """Testa recomendação de próximo bloco considerando prioridade por evidência."""

    @pytest.fixture()
    def db_com_ciclo_prioridade(self, tmp_path):
        arquivo = tmp_path / "proximo_ev.db"
        engine = make_engine(arquivo)
        Base.metadata.create_all(engine)
        sessao = make_session_factory(engine)()

        edital = NoticeVersion(
            chave="ibge-prox-2027",
            arquivo="edital.pdf",
            versao=1,
            hash_sha256="a" * 64,
            extracao_estado="conferido",
            texto_por_pagina=[],
            extracao={"orgao": "IBGE", "cargos": [{"nome": "Analista", "disciplinas": [
                {"nome": "Matemática", "peso": 5.0, "assuntos": ["A", "B"]},
            ]}]},
        )
        sessao.add(edital)
        sessao.flush()

        cargo = Position(notice_version_id=edital.id, nome="Analista", escolaridade_exigida="superior", origem="declarado e conferido", estado_revisao="confirmado")
        sessao.add(cargo)
        sessao.flush()

        disc = Discipline(position_id=cargo.id, nome="Matemática", peso=5.0)
        sessao.add(disc)
        sessao.flush()

        topico_a = Topic(discipline_id=disc.id, texto="A")
        topico_a.dominio = 0.9  # lacuna 0.1 → prioridade baixa
        topico_b = Topic(discipline_id=disc.id, texto="B")
        topico_b.dominio = 0.2  # lacuna 0.8 → prioridade alta
        sessao.add_all([topico_a, topico_b])
        sessao.flush()

        plano = PreparationPlan(
            position_id=cargo.id,
            data_inicio=date.today(),
            data_prova=date.today() + timedelta(days=60),
            horas_liquidas_total=120,
            horas_estudo_novo=80,
            horas_revisao=20,
            horas_simulados=15,
            horas_folga=5,
            estado="ativo",
            dias_restantes=30,
        )
        sessao.add(plano)
        sessao.flush()

        # Ordem original: A (ordem 0), B (ordem 1)
        b1 = StudyBlock(plano_id=plano.id, ordem=0, disciplina_nome="Matemática", topico_id=topico_a.id, topico_texto="A", tipo="estudo", duracao_planejada_min=60, estado="pendente")
        b2 = StudyBlock(plano_id=plano.id, ordem=1, disciplina_nome="Matemática", topico_id=topico_b.id, topico_texto="B", tipo="estudo", duracao_planejada_min=60, estado="pendente")
        sessao.add_all([b1, b2])
        sessao.flush()

        yield sessao, plano.id, topico_a.id, topico_b.id

        sessao.close()
        engine.dispose()

    def test_proximo_evidencia_respeita_ordem_estado_prioriza_por_lacuna(self, db_com_ciclo_prioridade):
        """Dentro do mesmo estado (pendente), ordena por prioridade_evidencia (maior primeiro)."""
        db, plano_id, topico_a_id, topico_b_id = db_com_ciclo_prioridade
        from athenai.questions.models import PreparationPlan
        plano = db.get(PreparationPlan, plano_id)

        # Atualiza prioridades
        ciclo.recalcular_prioridades_evidencia(db, plano)

        # Deve recomendar B (lacuna maior) mesmo sendo ordem 1
        bloco = ciclo.recomendar_proximo_bloco_evidencia(db, plano)
        assert bloco is not None
        assert bloco.topico_id == topico_b_id  # B tem prioridade maior
        assert bloco.topico_texto == "B"

    def test_proximo_evidencia_em_andamento_vence_prioridade(self, db_com_ciclo_prioridade):
        """Bloco em_andamento/interrompido sempre vem antes, independente da prioridade."""
        db, plano_id, topico_a_id, topico_b_id = db_com_ciclo_prioridade
        from athenai.questions.models import PreparationPlan, StudyBlock, StudySession
        plano = db.get(PreparationPlan, plano_id)

        # Coloca bloco A (ordem 0) como em_andamento
        bloco_a = db.execute(select(StudyBlock).where(StudyBlock.plano_id == plano_id, StudyBlock.ordem == 0)).scalar()
        bloco_a.estado = "em_andamento"
        sess = StudySession(block_id=bloco_a.id, inicio=date.today(), resultado=None, minutos=0)
        db.add(sess)
        db.commit()

        bloco = ciclo.recomendar_proximo_bloco_evidencia(db, plano)
        assert bloco is not None
        assert bloco.topico_id == topico_a_id  # A vem primeiro por estar em_andamento


    def test_sessao_aberta_e_interrompido_vencem_evidencia(
        self, db_com_ciclo_prioridade
    ):
        """Invariantes 1–2 acima de evidência (auditoria QA, prompt 01).

        Com sessão aberta em A e B interrompido de lacuna maior, o próximo
        é A (sessão); sem sessão, o interrompido mais antigo (A) — nunca
        avança para o outro interrompido por evidência.
        """
        from athenai.questions.models import PreparationPlan, StudySession

        db, plano_id, _a, _b = db_com_ciclo_prioridade
        plano = db.get(PreparationPlan, plano_id)
        ciclo.recalcular_prioridades_evidencia(db, plano)  # B (lacuna 80%) > A

        bloco_a = db.execute(
            select(StudyBlock).where(StudyBlock.plano_id == plano_id, StudyBlock.ordem == 0)
        ).scalar_one()
        bloco_b = db.execute(
            select(StudyBlock).where(StudyBlock.plano_id == plano_id, StudyBlock.ordem == 1)
        ).scalar_one()
        bloco_a.estado = "em_andamento"
        bloco_b.estado = "interrompido"
        sessao = StudySession(
            block_id=bloco_a.id,
            inicio=datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc),
        )
        db.add(sessao)
        db.flush()

        assert ciclo.proximo_bloco(db, plano).id == bloco_a.id
        estado = ciclo.estado_ciclo(db)
        assert estado["sessao_em_andamento"]["block_id"] == bloco_a.id
        # contexto estruturado da sessão (prompt 02, lote 3): a interface
        # monta links filtrados sem parsing do rótulo
        assert estado["sessao_em_andamento"]["disciplina"] == bloco_a.disciplina_nome
        assert estado["sessao_em_andamento"]["topico"] == bloco_a.topico_texto
        assert estado["proximo"]["id"] == bloco_a.id

        sessao.estado = "encerrada"
        bloco_a.estado = "interrompido"
        db.flush()
        assert ciclo.proximo_bloco(db, plano).id == bloco_a.id

    def test_recalcular_limpa_prioridade_obsoleta(self, db_com_ciclo_prioridade):
        """Domínio que volta a None limpa a prioridade persistida (QA lote 4)."""
        from athenai.questions.models import PreparationPlan

        db, plano_id, _a, topico_b_id = db_com_ciclo_prioridade
        plano = db.get(PreparationPlan, plano_id)
        topico_b = db.get(Topic, topico_b_id)
        topico_b.dominio = None
        topico_b.prioridade_evidencia = 0.99
        db.flush()

        ciclo.recalcular_prioridades_evidencia(db, plano)

        assert topico_b.prioridade_evidencia is None

    def test_estado_ciclo_usa_prioridade_evidencia_no_proximo(
        self, db_com_ciclo_prioridade
    ):
        """O fluxo principal (estado_ciclo/proximo) respeita a evidência (lote 4).

        Antes, a prioridade existia mas `estado_ciclo` usava só estado+ordem:
        o próximo exibido ignorava a lacuna medida.
        """
        from athenai.questions.models import PreparationPlan

        db, plano_id, _topico_a_id, _topico_b_id = db_com_ciclo_prioridade
        plano = db.get(PreparationPlan, plano_id)

        # Sem prioridades persistidas: vale a ordem original (A)
        estado = ciclo.estado_ciclo(db)
        assert estado["proximo"]["topico"] == "A"

        # Com evidência recalculada: B (lacuna 80%) vence a ordem
        ciclo.recalcular_prioridades_evidencia(db, plano)
        estado = ciclo.estado_ciclo(db)
        proximo = estado["proximo"]
        assert proximo["topico"] == "B"
        assert proximo["dominio"] == 0.2
        assert proximo["prioridade_evidencia"] is not None
        assert proximo["amostra_tentativas"] == 0
        assert proximo["motivo"].startswith(
            "Prioridade por evidência: domínio medido 20% (lacuna 80%)"
        )

    def test_encerrar_recalcula_e_persiste_evidencia(self, db_com_ciclo_prioridade):
        """Encerrar recalcula domínio/retenção/transferência e o ponteiro usa evidência."""
        from datetime import datetime, timezone

        from athenai.questions.models import Attempt, PreparationPlan, Question

        db, plano_id, topico_a_id, topico_b_id = db_com_ciclo_prioridade
        plano = db.get(PreparationPlan, plano_id)

        # 3 questões distintas do assunto B, 4 tentativas independentes (todas erro),
        # espaçadas >= 3 dias → domínio 0, retenção 0, transferência 0 medidos.
        questoes_b = []
        for i in range(3):
            q = Question(
                banca="Cebraspe", ano=2026, orgao="IBGE", cargo="Analista",
                disciplina="Matemática", assunto="B",
                enunciado=f"Questão B{i}", gabarito="A", origem="oficial",
                questao_numero=10 + i,
            )
            db.add(q)
            questoes_b.append(q)
        db.flush()
        dias = [1, 4, 8, 12]
        for i, dia in enumerate(dias):
            db.add(Attempt(
                question_id=questoes_b[i % 3].id,
                resposta="B", acerto=False,
                nivel_assistencia="independente", tipo_sessao="estudo",
                data=datetime(2026, 1, dia, 9, 0, tzinfo=timezone.utc),
            ))
        db.flush()

        bloco_a = db.execute(
            select(StudyBlock).where(StudyBlock.plano_id == plano_id, StudyBlock.ordem == 0)
        ).scalar_one()
        ciclo.iniciar_bloco(db, bloco_a.id)
        db.flush()
        ciclo.encerrar_bloco(db, bloco_a.id, resultado="concluido", agora=_em_2min())
        db.commit()

        topico_b = db.get(Topic, topico_b_id)
        assert topico_b.dominio == 0.0
        assert topico_b.retencao == 0.0
        assert topico_b.transferencia == 0.0
        assert topico_b.prioridade_evidencia is not None

        estado = ciclo.estado_ciclo(db)
        assert estado["proximo"]["topico"] == "B"
        assert estado["proximo"]["amostra_tentativas"] == 4
        assert "domínio medido 0%" in estado["proximo"]["motivo"]
        assert plano.bloco_atual_id == estado["proximo"]["id"]


def test_inicio_legivel_sem_iso_cru():
    """`sessao_info.inicio` era ISO com microssegundos na GUI/CLI
    (validação de uso real 13/12/2026) — agora é 'dd/mm HH:MM' local."""
    dt = datetime(2026, 12, 13, 15, 25, 21, 222429, tzinfo=timezone.utc)
    texto = ciclo._inicio_legivel(dt)
    assert texto == dt.astimezone().strftime("%d/%m %H:%M")
    assert "T" not in texto and "." not in texto
    # naive (formato do SQLite) é tratado como UTC, igual a _como_utc
    naive = datetime(2026, 12, 13, 15, 25, 21)
    assert ciclo._inicio_legivel(naive) == naive.replace(tzinfo=timezone.utc).astimezone().strftime("%d/%m %H:%M")
    # date puro (caminhos de teste/legacy) devolve só a data
    assert ciclo._inicio_legivel(date(2026, 12, 13)) == "13/12"
    assert ciclo._inicio_legivel(None) is None


def test_dificuldade_exibe_mesmo_relogio_local_da_sessao(db):
    """B2-002-UI-01: `criado_em` da dificuldade usava UTC cru (3h à frente)."""
    pos = _semear(db, DISCIPLINAS_3)
    plano = ciclo.criar_ciclo(db, pos.id)
    primeiro = plano.sequencia[0]
    inicio = datetime(2026, 12, 17, 13, 22, tzinfo=timezone.utc)
    ciclo.iniciar_bloco(db, primeiro.id, agora=inicio)
    dif = ciclo.registrar_dificuldade(db, primeiro.id, motivo="travei")
    dif.criado_em = inicio
    db.flush()

    info = ciclo.estado_ciclo(db)["sessao_em_andamento"]
    local = inicio.astimezone()
    assert info["inicio"] == local.strftime("%d/%m %H:%M")
    assert info["dificuldades"][0]["criado_em"] == local.strftime("%d/%m/%Y %H:%M")


# ---------- Etapa 1 da ADR-015: progressão por evidência ----------


class TestProgressaoPorEvidencia:
    """Etapa 1 da ADR-015 — concluir bloco exige evidência mínima.

    Gate (parâmetros nomeados em `ciclo.py`, nunca número mágico):
    >= `_MIN_TENTATIVAS_CONCLUSAO` tentativas independentes no tópico, OU
    tópico `em_desenvolvimento` com >= 1 acerto independente nos últimos
    `_DIAS_ACERTO_RECENTE` dias. Sem isso, `concluido` vira `interrompido`
    com aviso honesto (o estudante pode pular com justificativa).
    Tópico sem questões praticáveis fica pela regra mínima do R8.
    """

    @staticmethod
    def _questao_praticavel(db, bloco, **trocas) -> Question:
        """Questão com gabarito no mesmo tópico do bloco (praticável)."""
        dados = dict(
            banca="Cebraspe", ano=2026, orgao="IBGE", cargo="Recenseador",
            disciplina=bloco.disciplina_nome, assunto=bloco.topico_texto,
            enunciado="Questão prática do gate de conclusão?",
            gabarito="A", origem="importado",
        )
        dados.update(trocas)
        questao = Question(**dados)
        db.add(questao)
        db.commit()
        return questao

    @staticmethod
    def _tentar(db, questao, sessao, *, acerto=True, nivel="independente",
                data=None) -> Attempt:
        tentativa = Attempt(
            question_id=questao.id,
            resposta="A" if acerto else "B",
            acerto=acerto,
            nivel_assistencia=nivel,
            tipo_sessao="estudo",
            study_session_id=sessao.id,
        )
        if data is not None:
            tentativa.data = data
        db.add(tentativa)
        db.commit()
        return tentativa

    def test_conclusao_com_uma_tentativa_vira_interrompido_com_aviso(self, db):
        """1 tentativa independente (< 3) → conclusão convertida, sem avanço."""
        pos = _semear(db)
        plano = ciclo.criar_ciclo(db, pos.id)
        primeiro = plano.sequencia[0]
        questao = self._questao_praticavel(db, primeiro)
        sessao = ciclo.iniciar_bloco(db, primeiro.id)
        db.commit()
        self._tentar(db, questao, sessao)

        bloco = ciclo.encerrar_bloco(
            db, primeiro.id, resultado="concluido", agora=_em_2min()
        )
        db.commit()

        # convertido: registrado como interrompido, ponteiro parado
        assert bloco.estado == "interrompido"
        assert plano.bloco_atual_id == primeiro.id
        assert _sessoes(db)[0].resultado == "interrompido"
        # aviso honesto com os números, persistido em justificativa
        assert "evidência mínima" in bloco.justificativa
        assert "1 tentativa(s) independente(s)" in bloco.justificativa
        assert f"mínimo {ciclo._MIN_TENTATIVAS_CONCLUSAO}" in bloco.justificativa
        # estudar sem concluir não promove o estado pedagógico
        topico = db.get(Topic, primeiro.topico_id)
        assert topico.estado_pedagogico == "novo"

    def test_tres_tentativas_independentes_concluem_e_avancam(self, db):
        """Amostra mínima de tentativas independentes → conclusão avança."""
        pos = _semear(db)
        plano = ciclo.criar_ciclo(db, pos.id)
        primeiro = plano.sequencia[0]
        questao = self._questao_praticavel(db, primeiro)
        sessao = ciclo.iniciar_bloco(db, primeiro.id)
        db.commit()
        # 2 acertos + 1 erro: conta tentativa independente, não acerto
        self._tentar(db, questao, sessao, acerto=True)
        self._tentar(db, questao, sessao, acerto=False)
        self._tentar(db, questao, sessao, acerto=True)

        bloco = ciclo.encerrar_bloco(
            db, primeiro.id, resultado="concluido", agora=_em_2min()
        )
        db.commit()

        assert bloco.estado == "concluido"
        db.refresh(plano)
        assert plano.bloco_atual_id != primeiro.id  # ponteiro avançou
        assert _sessoes(db)[0].resultado == "concluido"
        # concluir promove o tópico estudado (Etapa 2 do ADR-010)
        topico = db.get(Topic, primeiro.topico_id)
        assert topico.estado_pedagogico == "em_desenvolvimento"

    def test_tentativas_assistidas_nao_contam_para_o_gate(self, db):
        """Acerto com ajuda (pistas) nunca conta como prática independente."""
        pos = _semear(db)
        plano = ciclo.criar_ciclo(db, pos.id)
        primeiro = plano.sequencia[0]
        questao = self._questao_praticavel(db, primeiro)
        sessao = ciclo.iniciar_bloco(db, primeiro.id)
        db.commit()
        for _ in range(ciclo._MIN_TENTATIVAS_CONCLUSAO):
            self._tentar(db, questao, sessao, nivel="pistas")

        bloco = ciclo.encerrar_bloco(
            db, primeiro.id, resultado="concluido", agora=_em_2min()
        )
        db.commit()

        assert bloco.estado == "interrompido"
        assert "0 tentativa(s) independente(s)" in bloco.justificativa

    def test_em_desenvolvimento_com_acerto_recente_conclui(self, db):
        """Tópico em desenvolvimento + 1 acerto independente recente basta."""
        pos = _semear(db)
        plano = ciclo.criar_ciclo(db, pos.id)
        primeiro = plano.sequencia[0]
        questao = self._questao_praticavel(db, primeiro)
        sessao = ciclo.iniciar_bloco(db, primeiro.id)
        db.commit()
        # dificuldade registrada move `novo` → `em_desenvolvimento`
        ciclo.registrar_dificuldade(db, primeiro.id, motivo="travei na fórmula")
        self._tentar(db, questao, sessao)  # 1 acerto independente recente

        bloco = ciclo.encerrar_bloco(
            db, primeiro.id, resultado="concluido", agora=_em_2min()
        )
        db.commit()

        assert bloco.estado == "concluido"
        db.refresh(plano)
        assert plano.bloco_atual_id != primeiro.id

    def test_acerto_no_limiar_de_recente_conta(self, db):
        """Acerto exatamente `_DIAS_ACERTO_RECENTE` dias atrás é recente."""
        agora = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
        pos = _semear(db)
        plano = ciclo.criar_ciclo(db, pos.id)
        primeiro = plano.sequencia[0]
        questao = self._questao_praticavel(db, primeiro)
        sessao = ciclo.iniciar_bloco(db, primeiro.id, agora=agora)
        db.commit()
        ciclo.registrar_dificuldade(db, primeiro.id, motivo="lembrei depois")
        self._tentar(
            db, questao, sessao,
            data=agora - timedelta(days=ciclo._DIAS_ACERTO_RECENTE),
        )

        bloco = ciclo.encerrar_bloco(
            db, primeiro.id, resultado="concluido", agora=agora
        )
        db.commit()

        assert bloco.estado == "concluido"

    def test_acerto_fora_do_limiar_de_recente_nao_conclui(self, db):
        """1 s além do limiar deixa de ser recente → conversão com aviso."""
        agora = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
        pos = _semear(db)
        plano = ciclo.criar_ciclo(db, pos.id)
        primeiro = plano.sequencia[0]
        questao = self._questao_praticavel(db, primeiro)
        sessao = ciclo.iniciar_bloco(db, primeiro.id, agora=agora)
        db.commit()
        ciclo.registrar_dificuldade(db, primeiro.id, motivo="lembrei depois")
        self._tentar(
            db, questao, sessao,
            data=agora
            - timedelta(days=ciclo._DIAS_ACERTO_RECENTE, seconds=1),
        )

        bloco = ciclo.encerrar_bloco(
            db, primeiro.id, resultado="concluido", agora=agora
        )
        db.commit()

        assert bloco.estado == "interrompido"
        assert "nenhum acerto" in bloco.justificativa

    def test_topico_sem_questoes_praticaveis_pela_regra_minima_r8(self, db):
        """Sem questões no banco não há o que praticar: vale o R8 mínimo.

        Exigir tentativas impossíveis de fazer seria mentir sobre o que o
        sistema consegue medir — o gate só atua onde há o que praticar.
        """
        pos = _semear(db)
        plano = ciclo.criar_ciclo(db, pos.id)
        primeiro = plano.sequencia[0]
        sessao = ciclo.iniciar_bloco(db, primeiro.id)
        db.commit()

        # sessão sem tentativas, mas com tempo (>= 1 min): evidência do R8
        bloco = ciclo.encerrar_bloco(
            db, primeiro.id, resultado="concluido", agora=_em_2min()
        )
        db.commit()

        assert bloco.estado == "concluido"
        db.refresh(plano)
        assert plano.bloco_atual_id != primeiro.id

    def test_questao_sem_gabarito_nao_conta_como_praticavel(self, db):
        """Questão anulada sem gabarito não habilita o gate (não dá para
        praticar); a conclusão fica pela regra mínima do R8."""
        pos = _semear(db)
        plano = ciclo.criar_ciclo(db, pos.id)
        primeiro = plano.sequencia[0]
        self._questao_praticavel(db, primeiro, gabarito=None)
        sessao = ciclo.iniciar_bloco(db, primeiro.id)
        db.commit()

        bloco = ciclo.encerrar_bloco(
            db, primeiro.id, resultado="concluido", agora=_em_2min()
        )
        db.commit()

        assert bloco.estado == "concluido"


# ---------- Etapa 1 da ADR-015: pré-requisito bloqueia dependente ----------


def _medir(db, topico: Topic, respostas: list[tuple[int, bool]]) -> None:
    """Prática independente SEM sessão (mesmo formato da auditoria B2).

    `respostas` = [(índice da questão, acerto)] — questões distintas do
    mesmo assunto, tentativas `independente`. Compartilhado entre as
    classes da Etapa 1 da ADR-015 (pré-requisito e evidência fraca).
    """
    disciplina = topico.disciplina.nome
    questoes: dict[int, Question] = {}
    for idx in sorted({i for i, _ in respostas}):
        questao = Question(
            banca="Cebraspe", ano=2026, orgao="IBGE", cargo="Recenseador",
            disciplina=disciplina, assunto=topico.texto,
            enunciado=f"Variação {idx} — {topico.texto}",
            gabarito="A", origem="oficial",
        )
        db.add(questao)
        db.flush()
        questoes[idx] = questao
    for idx, acerto in respostas:
        db.add(Attempt(
            question_id=questoes[idx].id,
            resposta="A" if acerto else "B",
            acerto=acerto,
            nivel_assistencia="independente",
            tipo_sessao="estudo",
        ))
    db.commit()


def _refazer_evidencia(db, plano) -> None:
    ciclo.atualizar_dominio_todos_topicos(db, plano)
    ciclo.recalcular_prioridades_evidencia(db, plano)
    db.commit()


class TestPreRequisitoBloqueiaDependente:
    """Etapa 1 da ADR-015 (correção da B2b/B2) — `TopicPreRequisito`
    governa fila e consolidação:

    - estudar o conteúdo dependente é livre;
    - concluir NÃO promove o estado pedagógico enquanto o pré-requisito
      não atingir o critério (base de independentes + 2ª evidência);
    - o dependente NÃO ultrapassa a fila (fim do grupo de candidatos);
    - com o pré-requisito consolidado, tudo volta ao normal;
    - o `estado_ciclo` avisa honestamente por quê.
    """

    @staticmethod
    def _aresta(db, dependente: Topic, pre_requisito: Topic) -> None:
        db.add(TopicPreRequisito(
            topico_id=dependente.id,
            pre_requisito_id=pre_requisito.id,
            origem="edital",
            estado="confirmado",
        ))
        db.commit()

    def test_dependente_medido_nao_ultrapassa_a_fila(self, db):
        """B2b com aresta: o dependente medido fica no fim da fila e só
        volta a disputar quando o pré-requisito atinge o critério."""
        pos = _semear(db, DISCIPLINAS_PADRAO)
        plano = ciclo.criar_ciclo(db, pos.id)
        blocos = list(plano.sequencia)
        # DISCIPLINAS_PADRAO em round-robin por peso: 0 LP/Interpretação,
        # 1 Mat/Porcentagem, 2 Inf/Sistemas, 3 LP/Concordância,
        # 4 Mat/Regra de três
        dependente = blocos[4]
        assert dependente.topico_texto == "Regra de três"
        topico_dep = db.get(Topic, dependente.topico_id)
        topico_pre = db.get(Topic, blocos[1].topico_id)
        assert topico_pre.texto == "Porcentagem"

        # B2b reproduzido: prática independente fraca mede o dependente e,
        # sem a aresta, ele vence os não medidos (peso menor, maior lacuna)
        _medir(db, topico_dep, [(0, True), (1, False), (2, False)])
        _refazer_evidencia(db, plano)
        assert topico_dep.dominio is not None
        assert ciclo.proximo_bloco(db, plano).id == dependente.id

        # com a aresta (Regra de três ← Porcentagem), ele para de passar
        self._aresta(db, topico_dep, topico_pre)
        assert ciclo.pre_requisitos_pendentes(db, topico_dep.id) == ["Porcentagem"]
        proximo = ciclo.proximo_bloco(db, plano)
        assert proximo.id != dependente.id
        assert proximo.id == blocos[0].id  # ordem original entre os elegíveis

        # consolidado o pré-requisito (base de3 + 2ª evidência), o
        # dependente volta a disputar — e vence por maior lacuna medida
        _medir(db, topico_pre, [(0, True), (1, True), (0, True)])
        _refazer_evidencia(db, plano)
        assert ciclo.pre_requisitos_pendentes(db, topico_dep.id) == []
        assert ciclo.proximo_bloco(db, plano).id == dependente.id

    def test_concluir_dependente_avanca_sem_promover_estado(self, db):
        """Estudar/encerrar é livre; o que não acontece é a promoção do
        estado pedagógico do tópico dependente (não consolida)."""
        pos = _semear(db, DISCIPLINAS_PADRAO)
        plano = ciclo.criar_ciclo(db, pos.id)
        blocos = list(plano.sequencia)
        dependente = blocos[4]
        topico_dep = db.get(Topic, dependente.topico_id)
        topico_pre = db.get(Topic, blocos[1].topico_id)
        self._aresta(db, topico_dep, topico_pre)

        ciclo.iniciar_bloco(db, dependente.id)
        db.commit()
        bloco = ciclo.encerrar_bloco(
            db, dependente.id, resultado="concluido", agora=_em_2min()
        )
        db.commit()

        # a conclusão segue (R8 por tempo — sem questões praticáveis no
        # banco para o tópico; estudar é livre)…
        assert bloco.estado == "concluido"
        db.refresh(plano)
        assert plano.bloco_atual_id != dependente.id
        # …mas o conteúdo dependente NÃO consolida: o estado pedagógico
        # fica `novo` até o pré-requisito atingir o critério
        assert topico_dep.estado_pedagogico == "novo"

    def test_concluir_dependente_com_pre_requisito_consolidado_promove(self, db):
        """Com o pré-requisito no critério (base + 2ª evidência), a
        conclusão promove o estado normalmente."""
        pos = _semear(db, DISCIPLINAS_PADRAO)
        plano = ciclo.criar_ciclo(db, pos.id)
        blocos = list(plano.sequencia)
        dependente = blocos[4]
        topico_dep = db.get(Topic, dependente.topico_id)
        topico_pre = db.get(Topic, blocos[1].topico_id)
        self._aresta(db, topico_dep, topico_pre)
        # pré-requisito atinge o critério: 3 independentes em 2 questões
        # distintas (base + transferência como 2ª evidência)
        _medir(db, topico_pre, [(0, True), (1, True), (0, True)])
        assert ciclo.pre_requisitos_pendentes(db, topico_dep.id) == []

        ciclo.iniciar_bloco(db, dependente.id)
        db.commit()
        bloco = ciclo.encerrar_bloco(
            db, dependente.id, resultado="concluido", agora=_em_2min()
        )
        db.commit()

        assert bloco.estado == "concluido"
        assert topico_dep.estado_pedagogico == "em_desenvolvimento"

    def test_estado_ciclo_avisa_dependente_sem_pre_requisito(self, db):
        """O aviso honesto aparece enquanto houver dependente retido e
        some quando o pré-requisito atinge o critério."""
        pos = _semear(db, DISCIPLINAS_PADRAO)
        plano = ciclo.criar_ciclo(db, pos.id)
        blocos = list(plano.sequencia)
        topico_dep = db.get(Topic, blocos[4].topico_id)
        topico_pre = db.get(Topic, blocos[1].topico_id)
        self._aresta(db, topico_dep, topico_pre)

        estado = ciclo.estado_ciclo(db)
        avisos = [a for a in estado["avisos"] if "Pré-requisito" in a]
        assert avisos, estado["avisos"]
        assert "Regra de três" in avisos[0]
        # Fase 2 (sob demanda): sem dificuldade observada no dependente,
        # o pré-requisito NÃO bloqueia a recomendação — só a consolidação
        # aguarda o critério completo.
        assert "não bloqueia a recomendação" in avisos[0]

        # com o pré-requisito consolidado, o aviso some (medição ao vivo)
        _medir(db, topico_pre, [(0, True), (1, True), (0, True)])
        depois = ciclo.estado_ciclo(db)
        assert not any("Pré-requisito" in a for a in depois["avisos"])


# ---------- Etapa 1 da ADR-015: amostra mínima × peso (B2b/B2c) ----------


class TestAmostraMinimaXPeso:
    """Etapa 1 da ADR-015 (correção da lacuna #1/B2b) — aviso de evidência
    fraca no recomendado, SEM mudar a ordem (B2c preservado):

    - B2b: medida fraca (amostra mínima) vence os não medidos e o aviso
      denuncia "amostra mínima" + "ultrapassou maior-peso";
    - B2c: dois medidos disputam por lacuna — sem aviso, ordem adaptativa
      intacta;
    - fronteira do limiar: 4 tentativas (> 3) → só o aviso de peso;
    - com sessão aberta não há aviso (é de lá que o estudante continua).
    """

    @staticmethod
    def _avisos_evidencia_fraca(db) -> list[str]:
        return [
            a for a in ciclo.estado_ciclo(db)["avisos"]
            if "Evidência fraca" in a
        ]

    def test_b2b_avisa_amostra_e_peso_sem_mudar_a_ordem(self, db):
        """B2b: o recomendado é a medida fraca (3 tentativas); o aviso
        aparece e a ordem do ciclo NÃO muda."""
        pos = _semear(db, DISCIPLINAS_3)
        plano = ciclo.criar_ciclo(db, pos.id)
        blocos = list(plano.sequencia)
        recomendado = blocos[2]  # Informática/Sistemas — peso 2
        assert recomendado.topico_texto == "Sistemas operacionais"
        topico = db.get(Topic, recomendado.topico_id)

        # B2b reproduzido: prática independente fraca com amostra mínima
        _medir(db, topico, [(0, True), (1, False), (2, False)])
        _refazer_evidencia(db, plano)
        assert topico.dominio is not None

        # ordem preservada (B2c): qualquer medição vence não medido
        assert ciclo.proximo_bloco(db, plano).id == recomendado.id

        avisos = self._avisos_evidencia_fraca(db)
        assert avisos, ciclo.estado_ciclo(db)["avisos"]
        assert "Sistemas operacionais" in avisos[0]
        assert "amostra mínima" in avisos[0]
        # maior-peso sem medição ultrapassado: LP (peso 5, ordem 0)
        assert "ultrapassou" in avisos[0]
        assert "Interpretação de texto" in avisos[0]

        # com sessão aberta no próprio bloco, não há aviso — a continuidade
        # da sessão é o que importa, não a fraqueza da amostra
        ciclo.iniciar_bloco(db, recomendado.id)
        db.commit()
        assert self._avisos_evidencia_fraca(db) == []

    def test_b2c_dois_medidos_disputam_sem_aviso(self, db):
        """B2c: forte (5/5) vs fraco (1/5) — a ordem adaptativa fica e o
        aviso não aparece (não há fraqueza a denunciar no recomendado)."""
        pos = _semear(db, DISCIPLINAS_3)
        plano = ciclo.criar_ciclo(db, pos.id)
        blocos = list(plano.sequencia)
        forte = db.get(Topic, blocos[0].topico_id)   # LP, peso 5
        fraco = db.get(Topic, blocos[1].topico_id)   # Mat, peso 4

        _medir(db, forte, [(0, True), (1, True), (2, True), (3, True),
                           (4, True)])
        _medir(db, fraco, [(0, True), (1, False), (2, False), (3, False),
                           (4, False)])
        _refazer_evidencia(db, plano)

        # ordem adaptativa preservada (B2c): maior lacuna vence dentro do
        # mesmo estado — o fraco (1/5) disputa antes do forte (5/5)
        assert ciclo.proximo_bloco(db, plano).id == blocos[1].id
        assert self._avisos_evidencia_fraca(db) == []

    def test_fronteira_do_limiar_so_aviso_de_peso(self, db):
        """4 tentativas (> limiar 3): a amostra NÃO é mínima, mas o
        aviso de maior-peso ultrapassado continua — gatilhos separados."""
        pos = _semear(db, DISCIPLINAS_3)
        plano = ciclo.criar_ciclo(db, pos.id)
        blocos = list(plano.sequencia)
        topico = db.get(Topic, blocos[2].topico_id)

        _medir(db, topico, [(0, True), (1, False), (2, False), (3, False)])
        _refazer_evidencia(db, plano)
        assert ciclo.proximo_bloco(db, plano).id == blocos[2].id

        avisos = self._avisos_evidencia_fraca(db)
        assert avisos, ciclo.estado_ciclo(db)["avisos"]
        assert "amostra mínima" not in avisos[0]
        assert "ultrapassou" in avisos[0]


# ---------- Fase 2: pré-requisitos sob demanda + jornada no ciclo ----------


class TestPreRequisitoSobDemanda:
    """Fase 2 do plano (ADR-015): o pré-requisito só bloqueia a
    recomendação quando há dificuldade OBSERVADA no dependente; o
    desbloqueio mínimo (1 evidência) devolve o alvo à fila para
    reteste, sem exigir a consolidação do pré-requisito.
    """

    @staticmethod
    def _aresta(db, dependente: Topic, pre_requisito: Topic) -> None:
        db.add(TopicPreRequisito(
            topico_id=dependente.id,
            pre_requisito_id=pre_requisito.id,
            origem="edital",
            estado="confirmado",
        ))
        db.commit()

    def _preparar(self, db):
        pos = _semear(db, DISCIPLINAS_PADRAO)
        plano = ciclo.criar_ciclo(db, pos.id)
        blocos = list(plano.sequencia)
        dependente = blocos[4]
        assert dependente.topico_texto == "Regra de três"
        topico_dep = db.get(Topic, dependente.topico_id)
        topico_pre = db.get(Topic, blocos[1].topico_id)
        assert topico_pre.texto == "Porcentagem"
        self._aresta(db, topico_dep, topico_pre)
        return pos, plano, blocos, topico_dep, topico_pre

    def test_sem_dificuldade_pre_nao_bloqueia_recomendacao(self, db):
        _pos, plano, blocos, topico_dep, _pre = self._preparar(db)
        # dependente praticado só com acertos: nenhuma dificuldade observada
        _medir(db, topico_dep, [(0, True), (1, True), (2, True)])
        _refazer_evidencia(db, plano)

        assert ciclo.bloqueio_observado(db, topico_dep.id) is False
        assert ciclo.pre_requisitos_bloqueantes(db, topico_dep.id) == []
        # a consolidação continua retida (critério completo não atingido)…
        assert ciclo.pre_requisitos_pendentes(db, topico_dep.id) == ["Porcentagem"]
        # …mas a recomendação não é bloqueada: o dependente pode ser o próximo
        assert ciclo.proximo_bloco(db, plano).id == blocos[4].id

    def test_erro_observado_bloqueia_e_desbloqueio_minimo_retoma(self, db):
        _pos, plano, blocos, topico_dep, topico_pre = self._preparar(db)
        _medir(db, topico_dep, [(0, True), (1, False), (2, False)])
        _refazer_evidencia(db, plano)

        assert ciclo.bloqueio_observado(db, topico_dep.id) is True
        assert ciclo.pre_requisitos_bloqueantes(db, topico_dep.id) == ["Porcentagem"]
        assert ciclo.proximo_bloco(db, plano).id != blocos[4].id

        # desbloqueio MÍNIMO: 1 tentativa independente no pré-requisito
        _medir(db, topico_pre, [(0, True)])
        _refazer_evidencia(db, plano)
        assert ciclo.pre_requisitos_bloqueantes(db, topico_dep.id) == []
        # ainda NÃO consolidado (critério completo exige base + 2ª evidência)…
        assert ciclo.pre_requisitos_pendentes(db, topico_dep.id) == ["Porcentagem"]
        # …mas o alvo volta a disputar a fila (reteste) e vence pela lacuna
        assert ciclo.proximo_bloco(db, plano).id == blocos[4].id

    def test_dificuldade_registrada_tambem_dispara_bloqueio(self, db):
        _pos, plano, blocos, topico_dep, _pre = self._preparar(db)
        ciclo.iniciar_bloco(db, blocos[4].id)
        db.commit()
        ciclo.registrar_dificuldade(
            db, blocos[4].id, motivo="travei na conversão de unidades"
        )
        db.commit()

        assert ciclo.bloqueio_observado(db, topico_dep.id) is True
        assert ciclo.pre_requisitos_bloqueantes(db, topico_dep.id) == ["Porcentagem"]

    def test_encerrar_com_bloqueio_avisa_no_motivo(self, db):
        _pos, plano, blocos, topico_dep, _pre = self._preparar(db)
        # 3 independentes (conclui pela progressão por evidência) com 1
        # erro observado no dependente -> bloqueio sob demanda aparece
        _medir(db, topico_dep, [(0, True), (1, True), (2, False)])
        ciclo.iniciar_bloco(db, blocos[4].id)
        db.commit()
        bloco = ciclo.encerrar_bloco(
            db, blocos[4].id, resultado="concluido", agora=_em_2min()
        )
        db.commit()
        assert "Bloqueio observado" in (bloco.justificativa or "")
        assert "Porcentagem" in (bloco.justificativa or "")


class TestCicloComJornada:
    """Fase 2 / ADR-015 Etapa 2: `criar_ciclo` vincula o plano à jornada
    do cargo na mesma transação; `plano_ativo` aceita filtro por jornada.
    """

    def test_criar_ciclo_cria_e_vincula_jornada_do_cargo(self, db):
        from athenai.profile.models import LearningJourney

        pos = _semear(db, DISCIPLINAS_PADRAO)
        plano = ciclo.criar_ciclo(db, pos.id)
        db.commit()

        assert plano.journey_id is not None
        jornada = db.get(LearningJourney, plano.journey_id)
        assert jornada is not None
        assert jornada.tipo == "concurso"
        assert jornada.position_id == pos.id
        assert jornada.prazo == PROVA
        assert jornada.estado == "ativa"
        # filtro por jornada encontra o mesmo plano
        assert ciclo.plano_ativo(db, journey_id=jornada.id).id == plano.id

    def test_criar_ciclo_retomando_plano_vincula_jornada_sem_duplicar(self, db):
        from athenai.profile.models import LearningJourney

        pos = _semear(db, DISCIPLINAS_PADRAO)
        existente = PreparationPlan(
            position_id=pos.id,
            data_inicio=date.today(),
            data_prova=date.today() + timedelta(days=60),
            horas_liquidas_total=120,
            horas_estudo_novo=80,
            horas_revisao=20,
            horas_simulados=15,
            horas_folga=5,
            estado="ativo",
            dias_restantes=60,
        )
        db.add(existente)
        db.commit()

        plano = ciclo.criar_ciclo(db, pos.id)
        db.commit()
        assert plano.id == existente.id
        assert plano.journey_id is not None
        assert _contar(db, LearningJourney) == 1

    def test_criar_ciclo_com_jornada_inexistente_recusa(self, db):
        pos = _semear(db, DISCIPLINAS_PADRAO)
        with pytest.raises(ciclo.ErroCiclo):
            ciclo.criar_ciclo(db, pos.id, journey_id=99999)


# ---------- Fase 3: atividade por estado de evidência + consolidação ----------


class TestAtividadeSugerida:
    """3.2: atividade derivada do estado de evidência do tópico."""

    def test_sem_medicao_diagnostica_e_com_erros_e_guiada(self, db):
        pos = _semear(db, DISCIPLINAS_PADRAO)
        ciclo.criar_ciclo(db, pos.id)
        topico = db.execute(select(Topic)).scalars().first()
        assert ciclo.atividade_sugerida_topico(db, topico) == "diagnosticar"

        _medir(db, topico, [(0, False), (1, True)])
        assert ciclo.atividade_sugerida_topico(db, topico) == "guiada"

    def test_acertos_independentes_sugerem_independente(self, db):
        pos = _semear(db, DISCIPLINAS_PADRAO)
        ciclo.criar_ciclo(db, pos.id)
        topico = db.execute(select(Topic)).scalars().first()
        _medir(db, topico, [(0, True), (1, True)])
        assert ciclo.atividade_sugerida_topico(db, topico) == "independente"

    def test_estado_ciclo_expoe_atividade_sugerida(self, db):
        pos = _semear(db, DISCIPLINAS_PADRAO)
        ciclo.criar_ciclo(db, pos.id)
        estado = ciclo.estado_ciclo(db)
        assert estado["proximo"]["atividade_sugerida"] == "diagnosticar"


class TestDificuldadeViraIntervencao:
    """3.5 (consolidação): registrar dificuldade grava a ocorrência como
    intervenção `orientacao` ligada à sessão (sequência, sem causalidade)."""

    def test_registrar_dificuldade_registra_intervencao(self, db):
        from athenai.questions.competencias import LearningIntervention

        pos = _semear(db, DISCIPLINAS_PADRAO)
        plano = ciclo.criar_ciclo(db, pos.id)
        bloco = list(plano.sequencia)[0]
        ciclo.iniciar_bloco(db, bloco.id)
        db.commit()
        dificuldade = ciclo.registrar_dificuldade(
            db, bloco.id, motivo="travei na interpretação do enunciado"
        )
        db.commit()

        intervencoes = db.execute(select(LearningIntervention)).scalars().all()
        assert len(intervencoes) == 1
        assert intervencoes[0].tipo == "orientacao"
        assert intervencoes[0].session_id == dificuldade.session_id
        assert "travei na interpretação" in intervencoes[0].descricao
