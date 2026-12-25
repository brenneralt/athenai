"""Integração do Ciclo de Estudos (ADR-010, Etapa 1) — CLI e migração.

Cenários cobertos aqui:

 1. Criar ciclo com várias disciplinas e tópicos (pela CLI, sem IDs técnicos)
 2. Avançar corretamente para o próximo bloco (fluxo completo pela CLI)
17. Compatibilidade com ciclos e dados existentes (migração em banco
    temporário contendo dados legados de planejamento)

Banco sempre em `tmp_path` com Alembic real (`test_migracao.py` faz o
mesmo); `storage/athenai.db` nunca é tocado.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import insert, select, text

from athenai.cli import main
from athenai.core.database import make_engine, make_session_factory
from athenai.contests import ciclo
from athenai.contests.models import Discipline, NoticeVersion, Position, Topic
from athenai.contests.planejamento import gerar_plano_semanal
from athenai.questions.models import (
    PlanBlock,
    PreparationPlan,
    StudyBlock,
    StudySession,
)

RAIZ = Path(__file__).resolve().parents[2]

HOJE = date.today()
PROVA = HOJE + timedelta(days=60)

DISCIPLINAS: list[tuple[str, float, list[str]]] = [
    ("Língua Portuguesa", 5.0, ["Interpretação de texto", "Concordância verbal"]),
    ("Matemática", 4.0, ["Porcentagem", "Regra de três"]),
    ("Informática", 2.0, ["Sistemas operacionais"]),
]


def _config(db: Path) -> Config:
    cfg = Config(str(RAIZ / "alembic.ini"))
    cfg.set_main_option("script_location", str(RAIZ / "migrations"))
    return cfg


@pytest.fixture()
def banco(tmp_path, monkeypatch):
    """Banco temporário migrado até o `head` + CLI apontando para ele."""
    caminho = tmp_path / "ciclo_cli.db"
    monkeypatch.setenv("ATHENAI_DB_PATH", str(caminho))
    command.upgrade(_config(caminho), "head")
    return caminho


def _semear(caminho, *, chave="ibge-teste-2027", cargos=("Recenseador",)):
    """Edital conferido com disciplinas/tópicos em todos os cargos pedidos."""
    engine = make_engine(caminho)
    factory = make_session_factory(engine)
    with factory() as db:
        edital = NoticeVersion(
            chave=chave, arquivo="edital.pdf", hash_sha256="cd" * 32, versao=1,
            texto_por_pagina=[], extracao_estado="conferido",
            extracao={"datas": {"prova_objetiva": {"valor": PROVA.isoformat()}}},
            identificacao="IBGE — Teste 2027",
        )
        db.add(edital)
        db.flush()
        for nome_cargo in cargos:
            pos = Position(
                notice_version_id=edital.id, nome=nome_cargo,
                origem="declarado e conferido", estado_revisao="confirmado",
            )
            db.add(pos)
            db.flush()
            for nome, peso, topicos in DISCIPLINAS:
                disc = Discipline(position_id=pos.id, nome=nome, peso=peso)
                db.add(disc)
                db.flush()
                for texto in topicos:
                    db.add(Topic(discipline_id=disc.id, texto=texto))
        db.commit()
    engine.dispose()


def _sessao(caminho):
    engine = make_engine(caminho)
    return engine, make_session_factory(engine)()


# ---------- Cenário 1 (CLI) ----------


class TestCenario1PelaCli:
    """O usuário cria o ciclo pela chave do edital — sem digitar nenhum ID."""

    def test_iniciar_pele_chave_do_edital(self, banco, capsys):
        _semear(banco)
        codigo = main(["ciclo", "iniciar", "ibge-teste-2027", "--duracao", "50"])
        saida = capsys.readouterr().out

        assert codigo == 0
        assert "Ciclo criado com 5 bloco(s) de 50 min" in saida
        assert "CICLO — IBGE — Teste 2027 / Recenseador" in saida

    def test_status_mostra_sequencia_com_rotulos(self, banco, capsys):
        _semear(banco)
        assert main(["ciclo", "iniciar", "ibge-teste-2027"]) == 0
        capsys.readouterr()

        assert main(["ciclo", "status"]) == 0
        saida = capsys.readouterr().out
        assert "Sequência:" in saida
        assert "Língua Portuguesa — Interpretação de texto" in saida
        assert "Matemática — Porcentagem" in saida
        assert "Próximo: [1]" in saida

    def test_status_json_entrega_blocos_para_a_interface(self, banco, capsys):
        _semear(banco)
        assert main(["ciclo", "iniciar", "ibge-teste-2027"]) == 0
        capsys.readouterr()

        assert main(["ciclo", "status", "--json"]) == 0
        dados = json.loads(capsys.readouterr().out)
        assert dados["ciclo"]["total_blocos"] == 5
        assert [b["ordem"] for b in dados["sequencia"]] == [1, 2, 3, 4, 5]
        assert all(b["disciplina"] and b["rotulo"] for b in dados["sequencia"])
        # nenhuma referência inexistente: todo bloco tem disciplina e tópico
        assert all(b["disciplina"] and b["topico"] for b in dados["sequencia"])

    def test_edital_com_dois_cargos_pede_nome_nao_id(self, banco, capsys):
        _semear(banco, cargos=("Recenseador", "Auxiliar"))

        codigo = main(["ciclo", "iniciar", "ibge-teste-2027"])
        saida = capsys.readouterr().out
        assert codigo == 2
        assert "use --cargo" in saida
        assert "Recenseador" in saida and "Auxiliar" in saida  # nomes, não IDs

        codigo = main(["ciclo", "iniciar", "ibge-teste-2027", "--cargo", "auxiliar"])
        assert codigo == 0
        assert "Ciclo criado" in capsys.readouterr().out

    def test_chave_inexistente_erro_claro(self, banco, capsys):
        codigo = main(["ciclo", "iniciar", "nao-existe"])
        assert codigo == 2
        assert "edital não encontrado" in capsys.readouterr().out


# ---------- Cenário 2 (CLI) ----------


class TestCenario2FluxoPelaCli:
    """Iniciar e concluir o primeiro bloco avança o ciclo — pela CLI."""

    def test_concluir_primeiro_avanca_para_o_segundo(self, banco, capsys):
        _semear(banco)
        assert main(["ciclo", "iniciar", "ibge-teste-2027"]) == 0
        capsys.readouterr()

        assert main(["ciclo", "bloco-iniciar"]) == 0
        assert "Sessão iniciada" in capsys.readouterr().out

        # Registrar uma tentativa vinculada à sessão (R8: concluir exige evidência)
        from athenai.questions.models import Attempt, Question, StudySession
        from datetime import datetime, timezone
        engine = make_engine(banco)
        factory = make_session_factory(engine)
        with factory() as db:
            sessao = db.execute(select(StudySession)).scalar_one()
            # Adicionar uma questão para a tentativa (disciplina Matemática)
            questao = Question(
                banca="Cebraspe", ano=2027, orgao="IBGE", cargo="Analista",
                disciplina="Matemática", assunto="Porcentagem",
                enunciado="Questão de teste para R8", gabarito="A", origem="oficial",
                questao_numero=1,
            )
            db.add(questao)
            db.flush()
            db.add(Attempt(
                study_session_id=sessao.id,
                question_id=questao.id,
                resposta="A", acerto=True,
                nivel_assistencia="independente", tipo_sessao="estudo",
                data=datetime.now(timezone.utc),
            ))
            db.commit()
        engine.dispose()

        assert main(["ciclo", "bloco-encerrar", "--resultado", "concluido"]) == 0
        saida = capsys.readouterr().out
        assert "Bloco concluído" in saida
        assert "Próximo: Matemática — Porcentagem" in saida
        # lote 7: o encerramento imprime o resumo factual da sessão
        assert "Resumo da sessão:" in saida
        # R8: evidência registrada - há tentativa vinculada (texto pode ser "1 tentativa(s) vinculada(s)" ou "1 tentativa(s) vinculadas")
        assert "1 tentativa(s) vinculada" in saida

        assert main(["ciclo", "status", "--json"]) == 0
        dados = json.loads(capsys.readouterr().out)
        assert dados["ciclo"]["concluidos"] == 1
        assert dados["proximo"]["ordem"] == 2
        assert dados["sessao_em_andamento"] is None

        # o primeiro bloco permanece no histórico, com sua sessão
        engine, db = _sessao(banco)
        try:
            blocos = list(db.execute(select(StudyBlock).order_by(StudyBlock.ordem)).scalars())
            assert blocos[0].estado == "concluido"
            sessoes = list(db.scalars(select(StudySession)))
            assert len(sessoes) == 1 and sessoes[0].resultado == "concluido"
        finally:
            db.close()
            engine.dispose()

    def test_concluir_sem_evidencia_converte_em_interrompido_com_aviso(
        self, banco, capsys
    ):
        """Etapa 1 da ADR-015: sem evidência mínima, `concluido` é
        convertido em `interrompido` com aviso honesto — sem avanço."""
        _semear(banco)
        assert main(["ciclo", "iniciar", "ibge-teste-2027"]) == 0
        capsys.readouterr()
        assert main(["ciclo", "bloco-iniciar"]) == 0
        capsys.readouterr()

        # questão prática no tópico do 1º bloco + 1 tentativa (< 3)
        from athenai.questions.models import Attempt, Question, StudySession
        engine = make_engine(banco)
        factory = make_session_factory(engine)
        with factory() as db:
            sessao = db.execute(select(StudySession)).scalar_one()
            questao = Question(
                banca="Cebraspe", ano=2027, orgao="IBGE", cargo="Analista",
                disciplina="Língua Portuguesa", assunto="Interpretação de texto",
                enunciado="Questão prática do gate?", gabarito="A",
                origem="oficial", questao_numero=1,
            )
            db.add(questao)
            db.flush()
            db.add(Attempt(
                study_session_id=sessao.id,
                question_id=questao.id,
                resposta="A", acerto=True,
                nivel_assistencia="independente", tipo_sessao="estudo",
                data=datetime.now(timezone.utc),
            ))
            db.commit()
        engine.dispose()

        assert main(["ciclo", "bloco-encerrar", "--resultado", "concluido"]) == 0
        saida = capsys.readouterr().out
        assert "Sem evidência mínima para concluir" in saida
        assert "interrompido" in saida
        assert "Bloco concluído" not in saida
        # o aviso detalhado (com os números) vem na linha "Aviso:"
        assert "Aviso:" in saida and "mínimo 3" in saida

        assert main(["ciclo", "status", "--json"]) == 0
        dados = json.loads(capsys.readouterr().out)
        assert dados["ciclo"]["concluidos"] == 0
        assert dados["proximo"]["ordem"] == 1  # continua no primeiro bloco
        # o motivo honesto fica persistido no bloco interrompido
        assert "evidência mínima" in dados["sequencia"][0]["justificativa"]

    def test_interromper_nao_avanca_e_permite_retomar(self, banco, capsys):
        _semear(banco)
        assert main(["ciclo", "iniciar", "ibge-teste-2027"]) == 0
        capsys.readouterr()
        assert main(["ciclo", "bloco-iniciar"]) == 0
        capsys.readouterr()

        assert main(["ciclo", "bloco-encerrar", "--resultado", "interrompido",
                     "--motivo", "chamou", "--json"]) == 0
        dados_encerrar = json.loads(capsys.readouterr().out)
        # lote 7: JSON do encerramento traz resumo_sessao estruturado
        assert dados_encerrar["resumo_sessao"]["resultado"] == "interrompido"
        assert dados_encerrar["resumo_sessao"]["tentativas_total"] == 0
        assert "Língua Portuguesa" in dados_encerrar["resumo_sessao"]["rotulo"]
        assert main(["ciclo", "bloco-iniciar"]) == 0
        capsys.readouterr()
        assert main(["ciclo", "bloco-encerrar", "--resultado", "interrompido",
                     "--motivo", "chamou"]) == 0
        saida = capsys.readouterr().out
        assert "o ciclo continua exatamente neste bloco" in saida
        assert "Próximo: [1] Língua Portuguesa" in saida  # continua no primeiro

        # retomar funciona e não duplica a sequência
        assert main(["ciclo", "bloco-iniciar"]) == 0
        assert "Sessão iniciada" in capsys.readouterr().out
        assert main(["ciclo", "status", "--json"]) == 0
        dados = json.loads(capsys.readouterr().out)
        assert dados["sessao_em_andamento"] is not None
        assert dados["ciclo"]["concluidos"] == 0

    def test_pular_exige_justificativa(self, banco, capsys):
        _semear(banco)
        assert main(["ciclo", "iniciar", "ibge-teste-2027"]) == 0
        capsys.readouterr()

        codigo = main(["ciclo", "bloco-pular", "--motivo", ""])
        assert codigo == 2
        assert "justificativa" in capsys.readouterr().out

        codigo = main(["ciclo", "bloco-pular", "--motivo", "fora do edital"])
        assert codigo == 0
        assert "Bloco pulado" in capsys.readouterr().out


# ---------- Etapa 2 pela CLI (cenários 7 e 9) ----------


class TestEtapa2PelaCli:
    """Dificuldade e revisões pelos mesmos subcomandos do ciclo."""

    def test_dificuldade_na_sessao_aberta_e_recusada_fora_dela(self, banco, capsys):
        _semear(banco)
        assert main(["ciclo", "iniciar", "ibge-teste-2027"]) == 0
        capsys.readouterr()

        # sem sessão aberta → recusado (exit 2), nada gravado
        codigo = main(["ciclo", "dificuldade", "--motivo", "não entendi"])
        assert codigo == 2
        assert "sessão" in capsys.readouterr().out

        assert main(["ciclo", "bloco-iniciar"]) == 0
        capsys.readouterr()
        codigo = main(["ciclo", "dificuldade", "--motivo", "não entendi a fórmula"])
        assert codigo == 0
        assert "Dificuldade registrada" in capsys.readouterr().out

        engine, db = _sessao(banco)
        try:
            from athenai.questions.models import StudyDifficulty

            difs = list(db.scalars(select(StudyDifficulty)))
            assert len(difs) == 1
            assert difs[0].motivo == "não entendi a fórmula"
            # o tópico sai de `novo` — e nunca vira `consolidado`
            topico = db.execute(select(Topic)).scalars().first()
            assert topico.estado_pedagogico == "em_desenvolvimento"
        finally:
            db.close()
            engine.dispose()

    def test_dificuldade_gera_reforco_e_o_ciclo_avanca(self, banco, capsys):
        _semear(banco)
        assert main(["ciclo", "iniciar", "ibge-teste-2027"]) == 0
        capsys.readouterr()
        assert main(["ciclo", "bloco-iniciar"]) == 0
        capsys.readouterr()
        assert main(["ciclo", "dificuldade", "--motivo", "erro de conceito"]) == 0
        capsys.readouterr()

        assert main(["ciclo", "bloco-encerrar", "--resultado", "concluido"]) == 0
        saida = capsys.readouterr().out
        # avança para o bloco seguinte, não fica travado no assunto difícil
        assert "Próximo: Matemática — Porcentagem" in saida

        assert main(["ciclo", "status", "--json"]) == 0
        dados = json.loads(capsys.readouterr().out)
        tipos = [b["tipo"] for b in dados["sequencia"]]
        assert tipos.count("reforco") == 1
        assert dados["sequencia"][-1]["tipo"] == "reforco"

    def test_revisoes_vencidas_entram_na_sequencia(self, banco, capsys):
        from datetime import timedelta as _td

        from athenai.questions.models import SpacedRepetitionCard

        _semear(banco)
        assert main(["ciclo", "iniciar", "ibge-teste-2027"]) == 0
        capsys.readouterr()

        engine, db = _sessao(banco)
        try:
            db.add(SpacedRepetitionCard(
                escopo_tipo="assunto", escopo_id=1,
                escopo_chave="assunto:Matemática:Porcentagem",
                intervalo_dias=6, repeticoes=2,
                proxima_revisao=date.today() - _td(days=2),
            ))
            db.commit()
        finally:
            db.close()
            engine.dispose()

        assert main(["ciclo", "revisoes"]) == 0
        assert "1 revisão(ões)" in capsys.readouterr().out

        # idempotente: segunda chamada não duplica
        assert main(["ciclo", "revisoes"]) == 0
        assert "Nenhuma revisão vencida" in capsys.readouterr().out

        assert main(["ciclo", "status", "--json"]) == 0
        dados = json.loads(capsys.readouterr().out)
        revisoes = [b for b in dados["sequencia"] if b["tipo"] == "revisao"]
        assert len(revisoes) == 1
        assert revisoes[0]["rotulo"] == "Matemática — Porcentagem"
        # o cartão SM-2 não foi alterado pela inclusão
        engine, db = _sessao(banco)
        try:
            card = db.scalars(select(SpacedRepetitionCard)).first()
            assert card.proxima_revisao == date.today() - _td(days=2)
        finally:
            db.close()
            engine.dispose()

    def test_revisoes_sem_ciclo_ativo_e_recusado(self, banco, capsys):
        codigo = main(["ciclo", "revisoes"])
        assert codigo == 2
        assert "nenhum ciclo ativo" in capsys.readouterr().out


# ---------- Cenário 17 ----------


class TestCenario17MigracaoComDadosLegados:
    """A migração 0012 roda sobre um banco com dados de planejamento antigos."""

    @pytest.fixture()
    def legado(self, tmp_path, monkeypatch):
        """Banco no esquema anterior (0011) já populado com dados legados."""
        caminho = tmp_path / "legado.db"
        monkeypatch.setenv("ATHENAI_DB_PATH", str(caminho))
        command.upgrade(_config(caminho), "0011professor_ibge")

        engine = make_engine(caminho)
        factory = make_session_factory(engine)
        with factory() as db:
            edital = NoticeVersion(
                chave="ibge-legado", arquivo="edital.pdf", hash_sha256="ef" * 32,
                versao=1, texto_por_pagina=[], extracao_estado="conferido",
                extracao={"datas": {"prova_objetiva": {"valor": PROVA.isoformat()}}},
                identificacao="IBGE — Legado",
            )
            db.add(edital)
            db.flush()
            pos = Position(
                notice_version_id=edital.id, nome="Recenseador",
                origem="declarado e conferido", estado_revisao="confirmado",
            )
            db.add(pos)
            db.flush()
            for nome, peso, topicos in DISCIPLINAS:
                disc = Discipline(position_id=pos.id, nome=nome, peso=peso)
                db.add(disc)
                db.flush()
                for texto in topicos:
                    # legado 0011: `topic` ainda não tem `estado_pedagogico`
                    # (SQL cru — a coluna não existe nesse esquema)
                    db.execute(
                        text(
                            "INSERT INTO topic (discipline_id, texto, "
                            "criado_em, atualizado_em) "
                            "VALUES (:disc, :texto, datetime('now'), "
                            "datetime('now'))"
                        ),
                        {"disc": disc.id, "texto": texto},
                    )
            db.flush()

            # plano semanal legado (o `PreparationPlan` do GEMINI 8) — inserido
            # sem a coluna nova `bloco_atual_id`, que ainda não existe aqui
            db.execute(
                insert(PreparationPlan.__table__).values(
                    position_id=pos.id, versao_parametros="v1", estado="ativo",
                    data_inicio=HOJE, data_prova=PROVA, dias_restantes=60,
                    horas_liquidas_total=120.0, horas_estudo_novo=70.0,
                    horas_revisao=24.0, horas_simulados=12.0, horas_folga=14.0,
                    deficit_horas=False, aviso_deficit=None,
                    criado_em=datetime.now(timezone.utc),
                    atualizado_em=datetime.now(timezone.utc),
                )
            )
            plano_id = db.execute(
                select(PreparationPlan.id).where(
                    PreparationPlan.position_id == pos.id
                )
            ).scalar_one()
            db.execute(
                insert(PlanBlock.__table__).values(
                    plano_id=plano_id, semana=1, data_inicio=HOJE,
                    data_fim=HOJE + timedelta(days=6),
                    horas_por_disciplina={"Matemática": 4.0},
                    horas_revisao=2.0, horas_simulados=1.0, horas_folga=2.0,
                    prioridades=[{"disciplina": "Matemática", "prioridade": 0.9}],
                    criado_em=datetime.now(timezone.utc),
                    atualizado_em=datetime.now(timezone.utc),
                )
            )
            db.commit()
            pos_id, plano_legado = pos.id, plano_id
        engine.dispose()
        return caminho, pos_id, plano_legado

    def test_migracao_preserva_dados_e_relacoes(self, legado):
        caminho, pos_id, plano_legado = legado
        engine, db = _sessao(caminho)
        try:
            # leitura pré-migração em SQL cru: no esquema 0011 `topic` ainda
            # não tem `estado_pedagogico`, que o modelo ORM já declara
            antes = {
                "position": db.execute(select(Position)).scalars().all(),
                "discipline": db.execute(select(Discipline)).scalars().all(),
                "topic": db.execute(
                    text("SELECT id FROM topic")
                ).all(),
            }
        finally:
            db.close()
            engine.dispose()

        # 3. aplica a migração nova em cima dos dados legados
        command.upgrade(_config(caminho), "head")

        con = sqlite3.connect(str(caminho))
        try:
            tabelas = {
                linha[0]
                for linha in con.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            assert {"study_block", "study_session"} <= tabelas
            # a coluna nova existe e é nula no registro legado
            colunas = {
                linha[1] for linha in con.execute("PRAGMA table_info(preparation_plan)")
            }
            assert "bloco_atual_id" in colunas
            assert con.execute(
                "SELECT bloco_atual_id FROM preparation_plan WHERE id=?",
                (plano_legado,),
            ).fetchone() == (None,)
            # nenhuma violação de integridade referencial
            assert con.execute("PRAGMA foreign_key_check").fetchall() == []
            # nenhum registro apagado silenciosamente
            assert con.execute("SELECT COUNT(*) FROM position").fetchone()[0] == len(
                antes["position"]
            )
            assert con.execute("SELECT COUNT(*) FROM discipline").fetchone()[0] == len(
                antes["discipline"]
            )
            assert con.execute("SELECT COUNT(*) FROM topic").fetchone()[0] == len(
                antes["topic"]
            )
            assert con.execute("SELECT COUNT(*) FROM preparation_plan").fetchone()[0] == 1
            assert con.execute("SELECT COUNT(*) FROM plan_block").fetchone()[0] == 1
            horas_brutas = con.execute(
                "SELECT horas_por_disciplina FROM plan_block"
            ).fetchone()[0]
            assert json.loads(horas_brutas) == {"Matemática": 4.0}
        finally:
            con.close()

        # relações continuam válidas e o registro legado segue acessível
        engine, db = _sessao(caminho)
        try:
            plano = db.get(PreparationPlan, plano_legado)
            assert plano.estado == "ativo"
            assert plano.horas_revisao == 24.0
            assert plano.bloco_atual_id is None
            assert len(plano.blocos) == 1
            topicos = list(db.scalars(select(Topic)))
            disciplinas = {d.id for d in db.scalars(select(Discipline))}
            assert all(t.discipline_id in disciplinas for t in topicos)

            # o ciclo novo funciona em cima das disciplinas/tópicos legados
            pos = db.get(Position, pos_id)
            novo = ciclo.criar_ciclo(db, pos.id)
            db.commit()
            assert len(novo.sequencia) == 5
            assert {b.discipline_id for b in novo.sequencia} <= disciplinas
            assert all(b.discipline_id is not None for b in novo.sequencia)
        finally:
            db.close()
            engine.dispose()

    def test_planejamento_reverso_sem_regressao_apos_migracao(self, legado):
        """Os cálculos existentes continuam funcionando no banco migrado."""
        from athenai.profile.fatos import registrar_fato

        caminho, pos_id, _ = legado
        command.upgrade(_config(caminho), "head")

        engine, db = _sessao(caminho)
        try:
            pos = db.get(Position, pos_id)

            # sem horas declaradas: comportamento determinístico existente
            sem_declarar = gerar_plano_semanal(db, pos, hoje=HOJE)
            assert sem_declarar.dias_restantes > 0
            assert sem_declarar.horas_liquidas_totais == 0
            assert any("Horas semanais não declaradas" in a for a in sem_declarar.avisos)

            # com disponibilidade declarada: a distribuição completa é gerada
            registrar_fato(db, chave="tempo.semana_horas", valor=10)
            registrar_fato(db, chave="tempo.fim_semana_horas", valor=4)
            db.commit()
            semanal = gerar_plano_semanal(db, pos, hoje=HOJE)
            assert semanal.horas_liquidas_totais > 0
            assert semanal.semanas
            assert semanal.disciplinas
            assert semanal.horas_revisao > 0  # reservas continuam sendo aplicadas
        finally:
            db.close()
            engine.dispose()

    def test_downgrade_remove_somente_o_novo(self, legado):
        """`downgrade` desfaz só o que a 0012 criou — dados legados intactos."""
        caminho, _, plano_legado = legado
        command.upgrade(_config(caminho), "head")
        command.downgrade(_config(caminho), "0011professor_ibge")

        con = sqlite3.connect(str(caminho))
        try:
            tabelas = {
                linha[0]
                for linha in con.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
            assert "study_block" not in tabelas
            assert "study_session" not in tabelas
            colunas = {
                linha[1] for linha in con.execute("PRAGMA table_info(preparation_plan)")
            }
            assert "bloco_atual_id" not in colunas
            assert con.execute(
                "SELECT COUNT(*) FROM preparation_plan WHERE id=?", (plano_legado,)
            ).fetchone()[0] == 1
            assert con.execute(
                "SELECT COUNT(*) FROM plan_block"
            ).fetchone()[0] == 1
        finally:
            con.close()
