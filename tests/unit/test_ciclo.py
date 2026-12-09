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

Os cenários 10–14 pertencem à Etapa 3 e 16 é transversal — não são
implementados aqui de propósito (GEMINI: não criar funcionalidade
prematura só para o teste passar).

Cada teste roda em banco SQLite de `tmp_path` (`Base.metadata.create_all`);
nenhum teste toca em `storage/athenai.db`.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone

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
        ciclo.encerrar_bloco(db, primeiro.id, resultado="concluido")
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
        ciclo.encerrar_bloco(db, primeiro.id, resultado="concluido")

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
        ciclo.encerrar_bloco(db, primeiro.id, resultado="concluido")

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
        ciclo.encerrar_bloco(db, primeiro.id, resultado="concluido")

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
        ciclo.encerrar_bloco(db, primeiro.id, resultado="concluido")

        reforcos = [b for b in plano.sequencia if b.tipo == "reforco"]
        assert len(reforcos) == 1
        assert _contar(db, StudyDifficulty) == 2  # histórico preservado

    def test_reforco_entra_na_sequencia_e_o_ciclo_so_encerra_com_ele(self, db):
        pos = _semear(db)
        plano = ciclo.criar_ciclo(db, pos.id)
        primeiro = plano.sequencia[0]
        ciclo.iniciar_bloco(db, primeiro.id)
        ciclo.registrar_dificuldade(db, primeiro.id, motivo="refazer")
        ciclo.encerrar_bloco(db, primeiro.id, resultado="concluido")

        # conclui todos os blocos originais restantes
        while True:
            proximo = ciclo.proximo_bloco(db, plano)
            if proximo is None or proximo.tipo == "reforco":
                break
            ciclo.iniciar_bloco(db, proximo.id)
            ciclo.encerrar_bloco(db, proximo.id, resultado="concluido")

        # o reforço é o próximo — e o ciclo ainda não pode encerrar
        assert ciclo.proximo_bloco(db, plano).tipo == "reforco"
        with pytest.raises(ciclo.ErroCiclo):
            ciclo.concluir_ciclo(db)

        reforco = ciclo.proximo_bloco(db, plano)
        ciclo.iniciar_bloco(db, reforco.id)
        ciclo.encerrar_bloco(db, reforco.id, resultado="concluido")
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
        ciclo.encerrar_bloco(db, criados[0].id, resultado="concluido")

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
        ciclo.encerrar_bloco(db, primeira[0].id, resultado="concluido")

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
            ciclo.encerrar_bloco(db, bloco.id, resultado="concluido")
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
        ciclo.encerrar_bloco(db, primeiro.id, resultado="concluido")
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
            ciclo.encerrar_bloco(db, primeiro.id, resultado="concluido")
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
        ciclo.encerrar_bloco(db, primeiro.id, resultado="concluido")

        # Verifica histórico preservado
        from sqlalchemy import select
        sessoes = db.execute(select(StudySession).where(StudySession.block_id == primeiro.id)).scalars().all()
        dificuldades = db.execute(select(StudyDifficulty).where(StudyDifficulty.block_id == primeiro.id)).scalars().all()

        assert len(sessoes) == 1
        assert len(dificuldades) == 1
        assert dificuldades[0].motivo == "dificil"
        assert topico.estado_pedagogico == "em_desenvolvimento"
