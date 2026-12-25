"""E2E do Prompt 02 — os 12 cenários do espaço único `/estudar`.

Caminho real de ponta a ponta: TestClient da GUI falando com o CLI
`athenai ...` em subprocesso sobre banco TEMPORÁRIO (nunca o real),
com tentativa vinculada pela API de questões e foco com blocker
mockado (nenhum teste toca hosts/políticas reais).

Cenários (prompt 02, lote 9):
 1. Sem ciclo: Situação B honesta, sem fluxo inventado;
 2. Ciclo criado: Situação C (próximo bloco + iniciar, sem passo 5);
 3. Iniciar pela página: Situação A legível, sem IDs, com passo 5;
 4. Passo 1: Professor abre com chip/campos do contexto do bloco;
 5. Passo 2: leitura filtrada ao assunto; anulada/sem gabarito fora;
 6. Tentativas vinculadas aparecem nos erros recentes da página;
 7. Vínculo divergente é recusado; independente sem vínculo, aceito;
 8. Dificuldade registrada na página lista na sessão e no resumo;
 9. Revisão vencida aparece no passo 4 e sincroniza para a sequência;
10. Foco automático grava study_session_id da sessão aberta;
11. Interromper não avança: volta ao mesmo bloco, com resumo;
12. Retomar e concluir avança: resumo conta a 2ª sessão e o próximo
    bloco é o seguinte da sequência.
"""

from __future__ import annotations

import importlib
import json
import os
import re
import subprocess
import sys
from datetime import date, timedelta
from html import unescape
from urllib.parse import parse_qs, urlparse

import pytest

from athenai.core.database import Base, make_engine, make_session_factory
from athenai.contests.models import Discipline, NoticeVersion, Position, Topic
from athenai.questions import registrar_causa_erro, registrar_tentativa
from athenai.questions.models import Question, SpacedRepetitionCard, StudySession

# modelos registrados no metadata (create_all do banco temporário)
import athenai.core.models  # noqa: F401
import athenai.profile.models  # noqa: F401
import athenai.interview.models  # noqa: F401
import athenai.contests.models  # noqa: F401
import athenai.questions.models  # noqa: F401
import athenai.knowledge.models  # noqa: F401
import athenai.focus.models  # noqa: F401
import athenai.coordenador.models  # noqa: F401

HOJE = date.today()
DISCIPLINA = "Língua Portuguesa"
ASSUNTO = "Concordância verbal"


@pytest.fixture()
def cena(tmp_path, monkeypatch):
    """Banco temporário semeado + TestClient + CLI real via subprocesso."""
    original = os.environ.get("ATHENAI_DB_PATH")
    db_path = tmp_path / "estudar_e2e.db"
    monkeypatch.setenv("ATHENAI_DB_PATH", str(db_path))
    engine = make_engine(db_path)
    Base.metadata.create_all(engine)
    Sessao = make_session_factory(engine)

    with Sessao() as db:
        edital = NoticeVersion(
            chave="e2e-2027", arquivo="edital.pdf", hash_sha256="ef" * 32,
            versao=1, texto_por_pagina=[], extracao_estado="conferido",
            extracao={"datas": {"prova_objetiva": {
                "valor": (HOJE + timedelta(days=60)).isoformat()}}},
            identificacao="IBGE — E2E",
        )
        db.add(edital)
        db.flush()
        cargo = Position(
            notice_version_id=edital.id, nome="Recenseador",
            origem="declarado e conferido", estado_revisao="confirmado",
        )
        db.add(cargo)
        db.flush()
        disc_lp = Discipline(position_id=cargo.id, nome=DISCIPLINA, peso=5.0)
        disc_mat = Discipline(position_id=cargo.id, nome="Matemática", peso=4.0)
        db.add_all([disc_lp, disc_mat])
        db.flush()
        db.add_all([
            Topic(discipline_id=disc_lp.id, texto=ASSUNTO),
            Topic(discipline_id=disc_mat.id, texto="Porcentagem"),
        ])
        q_praticavel = Question(
            banca="Cebraspe", ano=2026, orgao="IBGE", cargo="Recenseador",
            disciplina=DISCIPLINA, assunto=ASSUNTO,
            enunciado="PRATICAVEL_001: qual frase está correta?",
            gabarito="A", origem="importado",
            alternativas={"A": "Os alunos chegaram.", "B": "Os alunos chegou."},
        )
        q_mat = Question(
            banca="Cebraspe", ano=2026, orgao="IBGE", cargo="Recenseador",
            disciplina="Matemática", assunto="Porcentagem",
            enunciado="PRATICAVEL_MAT: quanto é 10% de 200?",
            gabarito="B", origem="importado",
            alternativas={"A": "10", "B": "20"},
        )
        q_anulada = Question(
            banca="Cebraspe", ano=2026, orgao="IBGE", cargo="Recenseador",
            disciplina=DISCIPLINA, assunto=ASSUNTO,
            enunciado="ANULADA_001: questão anulada pela banca?",
            gabarito="C", anulada=True, origem="importado",
        )
        q_sem_gab = Question(
            banca="Cebraspe", ano=2026, orgao="IBGE", cargo="Recenseador",
            disciplina=DISCIPLINA, assunto=ASSUNTO,
            enunciado="SEMGAB_001: gabarito ainda não divulgado?",
            gabarito=None, origem="importado",
        )
        db.add_all([q_praticavel, q_mat, q_anulada, q_sem_gab])
        db.commit()
        ids = {
            "praticavel": q_praticavel.id,
            "matematica": q_mat.id,
            "anulada": q_anulada.id,
            "sem_gabarito": q_sem_gab.id,
        }

    import athenai.gui.main as m

    importlib.reload(m)

    from fastapi.testclient import TestClient

    def cli(*args, espera=0):
        r = subprocess.run(
            [sys.executable, "-m", "athenai.cli", *args],
            capture_output=True, text=True, env={**os.environ},
        )
        assert r.returncode == espera, (args, r.returncode, r.stdout, r.stderr)
        return r

    def criar_ciclo():
        cli("ciclo", "iniciar", "e2e-2027", "--duracao", "45")

    def estado():
        return json.loads(cli("ciclo", "status", "--json").stdout)

    def sessao_aberta():
        with Sessao() as db:
            return db.query(StudySession).filter_by(
                estado="em_andamento").one()

    yield {
        "cliente": TestClient(m.app),
        "cli": cli,
        "criar_ciclo": criar_ciclo,
        "estado": estado,
        "sessao_aberta": sessao_aberta,
        "Sessao": Sessao,
        "ids": ids,
    }

    if original is None:
        os.environ.pop("ATHENAI_DB_PATH", None)
    else:
        os.environ["ATHENAI_DB_PATH"] = original
    importlib.reload(m)


def _links(html, padrao):
    return [unescape(u) for u in re.findall(padrao, html)]


# ===== Cenários 1–3: as três situações de ponta a ponta =====


def test_cenario01_sem_ciclo_honesto(cena):
    html = cena["cliente"].get("/estudar").text
    assert "Nenhum ciclo de estudos ativo" in html
    assert 'href="/ciclo"' in html
    assert "Fluxo da sessão" not in html
    assert "Iniciar sessão" not in html


def test_cenario02_ciclo_sem_sessao_mostra_proximo(cena):
    cena["criar_ciclo"]()
    html = cena["cliente"].get("/estudar").text
    assert "Próximo bloco" in html
    assert DISCIPLINA in html and ASSUNTO in html
    assert "Iniciar sessão" in html
    assert "5. Encerrar" not in html
    assert "block_id" not in html and "session_id" not in html


def test_cenario03_iniciar_pela_pagina_abre_sessao(cena):
    cena["criar_ciclo"]()
    html = cena["cliente"].post("/estudar/sessao/iniciar").text
    assert "Sessão em andamento" in html
    assert ASSUNTO in html
    assert "5. Encerrar" in html
    assert "Iniciar sessão" not in html
    assert "block_id" not in html and "session_id" not in html
    assert cena["estado"]()["sessao_em_andamento"] is not None


# ===== Cenários 4–5: contexto dos passos 1 e 2 =====


def test_cenario04_professor_recebe_contexto_do_bloco(cena):
    cena["criar_ciclo"]()
    cena["cliente"].post("/estudar/sessao/iniciar")
    html = cena["cliente"].get("/estudar").text
    links = _links(html, r'href="(/professor\?[^"]+)"')
    assert len(links) == 1
    consulta = parse_qs(urlparse(links[0]).query)
    assert consulta["disciplina"] == [DISCIPLINA]
    assert consulta["assunto"] == [ASSUNTO]

    pagina = cena["cliente"].get(links[0]).text
    assert "Contexto da conversa" in pagina
    assert f"<strong>{DISCIPLINA}</strong>" in pagina
    assert f"<strong>{ASSUNTO}</strong>" in pagina
    assert f'value="{ASSUNTO}"' in pagina


def test_cenario05_questoes_do_assunto_so_praticaveis(cena):
    cena["criar_ciclo"]()
    cena["cliente"].post("/estudar/sessao/iniciar")
    html = cena["cliente"].get("/estudar").text
    links = _links(html, r'href="(/questoes\?[^"]+)"')
    assert len(links) == 2  # passos 2 e 3

    pagina = cena["cliente"].get(links[0]).text
    assert "Filtro ativo" in pagina
    assert "PRATICAVEL_001" in pagina
    assert "ANULADA_001" not in pagina
    assert "SEMGAB_001" not in pagina


# ===== Cenários 6–8: prática vinculada, vínculo e dificuldade =====


def test_cenario06_tentativas_vinculadas_aparecem_nos_erros(cena):
    cena["criar_ciclo"]()
    cena["cliente"].post("/estudar/sessao/iniciar")
    sessao = cena["sessao_aberta"]()
    with cena["Sessao"]() as db:
        registrar_tentativa(db, cena["ids"]["praticavel"], "A",
                            study_session_id=sessao.id)
        errada = registrar_tentativa(db, cena["ids"]["praticavel"], "B",
                                     study_session_id=sessao.id)
        registrar_causa_erro(db, errada.id, "desconhecimento",
                             origem_causa="confirmada")
        db.commit()

    html = cena["cliente"].get("/estudar").text
    assert "Erros recentes neste assunto" in html
    assert "desconhecimento" in html
    assert "PRATICAVEL_001" in html or "qual frase está correta" in html


def test_cenario07_vinculo_divergente_recusado_independente_aceito(cena):
    from athenai.questions.tentativas import ErroVinculoSessao

    cena["criar_ciclo"]()
    cena["cliente"].post("/estudar/sessao/iniciar")
    sessao = cena["sessao_aberta"]()
    with cena["Sessao"]() as db:
        # questão de OUTRO assunto (Matemática) na sessão de LP: recusa
        with pytest.raises(ErroVinculoSessao):
            registrar_tentativa(db, cena["ids"]["matematica"], "B",
                                study_session_id=sessao.id)
        db.rollback()
        # sem vínculo, a mesma resposta é aceita como estudo independente
        t = registrar_tentativa(db, cena["ids"]["matematica"], "B")
        db.commit()
        assert t.study_session_id is None


def test_cenario08_dificuldade_registrada_lista_na_sessao(cena):
    cena["criar_ciclo"]()
    cena["cliente"].post("/estudar/sessao/iniciar")
    html = cena["cliente"].post(
        "/estudar/dificuldade", data={"motivo": "não sei o sujeito composto"}
    ).text
    assert "não sei o sujeito composto" in html
    assert "Dificuldades registradas nesta sessão" in html

    estado = cena["estado"]()
    difs = estado["sessao_em_andamento"]["dificuldades"]
    assert [d["motivo"] for d in difs] == ["não sei o sujeito composto"]


# ===== Cenário 9: revisões vencidas =====


def test_cenario09_revisao_vencida_aparece_e_sincroniza(cena):
    cena["criar_ciclo"]()
    with cena["Sessao"]() as db:
        db.add(SpacedRepetitionCard(
            escopo_tipo="assunto", escopo_id=777,
            escopo_chave=f"assunto:{DISCIPLINA}:{ASSUNTO}",
            proxima_revisao=HOJE - timedelta(days=1),
        ))
        db.commit()

    html = cena["cliente"].get("/estudar").text
    assert "revisão(ões) vencida(s)" in html

    html2 = cena["cliente"].post("/estudar/revisoes").text
    assert "incluída" in html2 or "incluídas" in html2
    sequencia = cena["estado"]()["sequencia"]
    assert any(b["tipo"] == "revisao" for b in sequencia)


# ===== Cenário 10: foco automático vinculado =====


def test_cenario10_foco_automatico_guarda_sessao_de_estudo(cena, monkeypatch):
    from athenai.focus import blocker as mod_blocker
    from athenai.focus.cli import _obter_config
    from athenai.focus.integracao import ativar_foco_no_bloco
    from athenai.focus.models import FocusProfile, FocusSession

    cena["criar_ciclo"]()
    cena["cliente"].post("/estudar/sessao/iniciar")
    sessao = cena["sessao_aberta"]()

    with cena["Sessao"]() as db:
        perfil = FocusProfile(
            nome="E2E", descricao="teste", dominios=["youtube.com"],
            processos=[], bloquear_chrome=True, bloquear_firefox=True,
        )
        db.add(perfil)
        db.flush()
        cfg = _obter_config(db)
        cfg.perfil_padrao_id = perfil.id
        cfg.foco_automatico_no_ciclo = True
        db.commit()

    class _FakeBlocker:
        def __init__(self, *a, **kw):
            pass

        def aplicar(self):
            return {"hosts": {"ok": True}, "processos": {"ok": True},
                    "navegadores": {"ok": True}}

    monkeypatch.setattr(mod_blocker, "FocusBlocker", _FakeBlocker)

    with cena["Sessao"]() as db:
        resumo = ativar_foco_no_bloco(db, sessao.block_id)
        db.commit()
        assert resumo["ativado"] is True
        foco = db.query(FocusSession).one()
        assert foco.study_session_id == sessao.id
        assert foco.study_block_id == sessao.block_id


# ===== Cenários 11–13: interromper (não avança), concluir (avança) e
# gate de evidência da ADR-015 (conclusão convertida em interrupção) =====


def test_cenario11_interromper_nao_avanca_e_resume(cena):
    cena["criar_ciclo"]()
    antes = cena["estado"]()["proximo"]
    cena["cliente"].post("/estudar/sessao/iniciar")

    html = cena["cliente"].post(
        "/estudar/sessao/encerrar",
        data={"resultado": "interrompido", "motivo": "pausa"},
    ).text
    assert "Resumo da sessão encerrada" in html
    assert "interrompido" in html

    depois = cena["estado"]()
    assert depois["sessao_em_andamento"] is None
    assert depois["proximo"]["id"] == antes["id"]  # mesmo bloco, sem avançar


def test_cenario12_retomar_e_concluir_avanca_com_resumo(cena):
    cena["criar_ciclo"]()
    cliente = cena["cliente"]
    cliente.post("/estudar/sessao/iniciar")
    cliente.post("/estudar/sessao/encerrar",
                 data={"resultado": "interrompido", "motivo": "pausa"})
    antes = cena["estado"]()["proximo"]

    cliente.post("/estudar/sessao/iniciar")
    sessao2 = cena["sessao_aberta"]()
    with cena["Sessao"]() as db:
        # Etapa 1 da ADR-015: concluir exige >= 3 tentativas independentes
        # no tópico — a retomada pratica o suficiente para concluir.
        for _ in range(3):
            registrar_tentativa(db, cena["ids"]["praticavel"], "A",
                                study_session_id=sessao2.id)
        db.commit()

    html = cliente.post("/estudar/sessao/encerrar",
                        data={"resultado": "concluido"}).text
    assert "Resumo da sessão encerrada" in html
    assert "3 tentativa(s) vinculada(s)" in html
    assert "3 acerto(s)" in html

    depois = cena["estado"]()
    assert depois["ciclo"]["concluidos"] == 1
    assert depois["proximo"]["id"] != antes["id"]  # avançou na sequência
    assert "block_id" not in html and "session_id" not in html


def test_cenario13_concluir_sem_evidencia_vira_interrompido_com_aviso(cena):
    """Etapa 1 da ADR-015: conclusão sem evidência mínima é convertida em
    interrupção com aviso honesto — não avança em silêncio."""
    cena["criar_ciclo"]()
    cliente = cena["cliente"]
    antes = cena["estado"]()["proximo"]["id"]

    cliente.post("/estudar/sessao/iniciar")
    sessao = cena["sessao_aberta"]()
    with cena["Sessao"]() as db:
        # 1 tentativa independente (< 3) no tópico com questões praticáveis
        registrar_tentativa(db, cena["ids"]["praticavel"], "A",
                            study_session_id=sessao.id)
        db.commit()

    html = cliente.post("/estudar/sessao/encerrar",
                        data={"resultado": "concluido"}).text
    # mensagem da ação + aviso detalhado com os números (chip de alerta)
    assert "Sem evidência mínima para concluir" in html
    assert "interrompido" in html
    assert "evidência mínima" in html and "mínimo 3" in html

    depois = cena["estado"]()
    assert depois["ciclo"]["concluidos"] == 0
    assert depois["sessao_em_andamento"] is None
    assert depois["proximo"]["id"] == antes  # ciclo no mesmo bloco
