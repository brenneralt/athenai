"""Correção pós-resposta do fluxo guiado (validação de uso real 13/12/2026).

O fluxo "tentativa → correção → próximo passo" estava quebrado: a saída de
`athenai questoes responder` era só "ACERTO ✓/ERRO ✗" — sem gabarito, sem
fonte, sem causa e sem revisão; e a mensagem "análise de erro pendente"
contradizia o banco (o placeholder inferido já é criado por
`registrar_tentativa`).
"""

from pathlib import Path
from types import SimpleNamespace

import pytest

from athenai.cli import cmd_questoes_revisao, cmd_questoes_responder
from athenai.core.config import Settings
from athenai.core.database import Base, make_engine, make_session_factory
from athenai.questions.models import Question

import athenai.core.models  # noqa: F401
import athenai.contests.models  # noqa: F401
import athenai.interview.models  # noqa: F401
import athenai.profile.models  # noqa: F401
import athenai.questions.models  # noqa: F401
import athenai.knowledge.models  # noqa: F401
import athenai.focus.models  # noqa: F401
import athenai.coordenador.models  # noqa: F401


@pytest.fixture
def fabrica():
    engine = make_engine(Settings(db_path=Path(":memory:")).db_path)
    Base.metadata.create_all(engine)
    yield make_session_factory(engine)
    engine.dispose()


@pytest.fixture
def questao_banco(fabrica):
    with fabrica() as db:
        q = Question(
            banca="Cebraspe", ano=2026, orgao="IBGE", cargo="Recenseador",
            disciplina="Raciocínio Lógico", assunto="Porcentagem",
            enunciado="Se 20% de X é 40, qual é X?", gabarito="C",
            origem="importado",
        )
        db.add(q)
        db.commit()
        return q.id


def _args_responder(question_id: int, resposta: str) -> SimpleNamespace:
    return SimpleNamespace(
        question_id=question_id,
        resposta=resposta,
        tempo=None,
        confianca=None,
        assistencia="independente",
        sessao="estudo",
    )


def _responder(fabrica, question_id: int, resposta: str) -> list[str]:
    linhas: list[str] = []
    codigo = cmd_questoes_responder(
        _args_responder(question_id, resposta),
        escrever=linhas.append,
        Sessao=fabrica,
    )
    assert codigo == 0
    return linhas


class TestCorrecaoPosResposta:
    """Depois de registrada a tentativa, o gabarito e o próximo passo aparecem."""

    def test_acerto_revela_gabarito_e_revisao(self, fabrica, questao_banco):
        linhas = _responder(fabrica, questao_banco, "C")
        texto = "\n".join(linhas)
        assert "ACERTO ✓" in texto
        assert "Gabarito: C · você respondeu C" in texto
        # cartão criado pela tentativa independente → revisão agendada
        assert "Revisão do assunto 'Porcentagem' agendada" in texto

    def test_erro_revela_gabarito_causa_e_revisao(self, fabrica, questao_banco):
        linhas = _responder(fabrica, questao_banco, "A")
        texto = "\n".join(linhas)
        assert "ERRO ✗" in texto
        assert "Gabarito: C · você respondeu A" in texto
        # a causa JÁ existe como placeholder inferido — a mensagem antiga
        # ("análise de erro pendente") contradizia o banco.
        assert "análise de erro pendente" not in texto
        assert "Causa provisória: desconhecimento (inferida" in texto
        assert "Revisão do assunto 'Porcentagem' agendada" in texto

    def test_pulei_nao_revela_gabarito_nao_cria_fato(self, fabrica, questao_banco):
        linhas = _responder(fabrica, questao_banco, "PULEI")
        texto = "\n".join(linhas)
        assert "PULEI" in texto
        assert "não cria fato" in texto
        assert "Gabarito:" not in texto

    def test_acerto_sem_cartao_avisa_honestamente(self, fabrica, questao_banco):
        # tentativa com ajuda não cria cartão de revisão (regra existente)
        linhas: list[str] = []
        codigo = cmd_questoes_responder(
            _args_responder(questao_banco, "C"),
            escrever=linhas.append,
            Sessao=fabrica,
        )
        assert codigo == 0
        # reexecuta com assistência abaixo de "independente": tentativa com
        # ajuda não cria cartão de revisão (regra existente)
        with fabrica() as db:
            q2 = Question(
                banca="Cebraspe", ano=2026, orgao="IBGE", cargo="Recenseador",
                disciplina="Língua Portuguesa", assunto="Crase",
                enunciado="Assinale com crase correta.", gabarito="A",
                origem="importado",
            )
            db.add(q2)
            db.commit()
            q2_id = q2.id
        linhas2: list[str] = []
        args = _args_responder(q2_id, "A")
        args.assistencia = "pistas"
        codigo = cmd_questoes_responder(args, escrever=linhas2.append, Sessao=fabrica)
        assert codigo == 0
        texto = "\n".join(linhas2)
        assert "Gabarito: A" in texto
        assert "Sem cartão de revisão" in texto


class TestListagemRevisao:
    """A listagem não repetia o prefixo do tipo ("assunto:assunto:...")."""

    def test_listar_usa_escopo_chave_sem_duplicar_tipo(self, fabrica, questao_banco):
        _responder(fabrica, questao_banco, "A")  # cria cartão vencido (erro → hoje)
        linhas: list[str] = []
        codigo = cmd_questoes_revisao(
            SimpleNamespace(listar=True, registrar=None, qualidade=None),
            escrever=linhas.append,
            Sessao=fabrica,
        )
        assert codigo == 0
        texto = "\n".join(linhas)
        assert "assunto:assunto:" not in texto
        assert "[assunto:Raciocínio Lógico:Porcentagem]" in texto
