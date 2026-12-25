"""Testes da avaliação multidimensional (avaliacao.py).

Cobre: cada dimensão calculada independentemente, limiares honestos,
limitações declaradas, ausência de nota única.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from athenai.questions.avaliacao import (
    MIN_TENTATIVAS_INDEPENDENTES,
    EvidenciaCompreensao,
    TentativaAvaliacao,
    avaliar_competencia,
    avaliar_compreensao,
    avaliar_contexto,
    avaliar_desempenho,
    avaliar_processo,
    avaliar_retencao,
    avaliar_transferencia,
)

UTC = timezone.utc


def _dt(dia: int) -> datetime:
    return datetime(2026, 1, dia, 12, 0, 0, tzinfo=UTC)


def _t(
    tid: int,
    dia: int,
    acerto: bool | None,
    nivel: str = "independente",
    qid: int | None = None,
    tipo_t: int | None = None,
    repetida: bool = False,
    instrucao: bool = False,
) -> TentativaAvaliacao:
    return TentativaAvaliacao(
        id=tid,
        question_id=qid or tid,
        data=_dt(dia),
        acerto=acerto,
        nivel_assistencia=nivel,
        tipo_transferencia=tipo_t,
        repetida=repetida,
        instrucao_intermediaria=instrucao,
    )


# ── desempenho ───────────────────────────────────────────────────


class TestDesempenho:
    def test_abaixo_do_limiar_nao_avaliada(self):
        tentativas = [_t(1, 1, True), _t(2, 5, True)]
        r = avaliar_desempenho(tentativas)
        assert r.valor is None
        assert r.interpretacao == "nao_avaliada"
        assert r.amostra == 2

    def test_no_limiar_calcula(self):
        tentativas = [_t(1, 1, True), _t(2, 5, True), _t(3, 10, False)]
        r = avaliar_desempenho(tentativas)
        assert r.valor is not None
        assert abs(r.valor - 2 / 3) < 0.01
        assert r.amostra == MIN_TENTATIVAS_INDEPENDENTES

    def test_assistidas_nao_contam(self):
        tentativas = [
            _t(1, 1, True),
            _t(2, 5, True, nivel="pistas"),
            _t(3, 10, True, nivel="explicacao"),
            _t(4, 15, True),
        ]
        r = avaliar_desempenho(tentativas)
        assert r.amostra == 2  # só independentes

    def test_nao_avaliadas_excluidas(self):
        tentativas = [
            _t(1, 1, True),
            _t(2, 5, None),  # pulou
            _t(3, 10, True),
            _t(4, 15, True),
        ]
        r = avaliar_desempenho(tentativas)
        assert r.amostra == 3  # exclui None

    def test_acertos_e_erros_rastreados(self):
        tentativas = [_t(1, 1, True), _t(2, 5, False), _t(3, 10, True)]
        r = avaliar_desempenho(tentativas)
        assert 1 in r.evidencia_suporte
        assert 3 in r.evidencia_suporte
        assert 2 in r.evidencia_contraria

    def test_limpeza_declarada(self):
        tentativas = [_t(1, 1, True)]
        r = avaliar_desempenho(tentativas)
        assert "mínimo" in r.limitacoes


# ── retenção ─────────────────────────────────────────────────────


class TestRetencao:
    def test_sem_tentativas(self):
        r = avaliar_retencao(1, [])
        assert r.valor is None
        assert r.interpretacao == "nao_avaliada"

    def test_delega_ao_interpretador(self):
        # cenário: acerto → acerto após 10 dias = recuperação
        tentativas = [_t(1, 1, True), _t(2, 12, True)]
        r = avaliar_retencao(1, tentativas)
        assert r.valor == 1.0
        assert r.interpretacao == "evidencia_consistente"

    def test_sem_pares_elegiveis(self):
        # revisão curta apenas
        tentativas = [_t(1, 1, True), _t(2, 2, True)]
        r = avaliar_retencao(1, tentativas)
        assert r.valor is None
        assert r.interpretacao == "nao_avaliada"


# ── transferência ────────────────────────────────────────────────


class TestTransferencia:
    def test_sem_classificacao(self):
        tentativas = [_t(1, 1, True), _t(2, 5, True)]
        r = avaliar_transferencia(tentativas)
        assert r.valor is None
        assert "classificada" in r.limitacoes

    def test_repetidas_excluidas(self):
        tentativas = [
            _t(1, 1, True, tipo_t=1),
            _t(2, 5, True, tipo_t=1, repetida=True),  # T0 não conta
        ]
        r = avaliar_transferencia(tentativas)
        assert r.amostra == 1

    def test_contagem_por_tipo(self):
        tentativas = [
            _t(1, 1, True, tipo_t=1),
            _t(2, 5, True, tipo_t=2),
            _t(3, 10, True, tipo_t=3),
        ]
        r = avaliar_transferencia(tentativas)
        assert r.amostra == 3
        assert r.valor == 1.0  # 3/3 acertos
        assert "T1=1" in r.limitacoes
        assert "T2=1" in r.limitacoes
        assert "T3=1" in r.limitacoes

    def test_tipos_diversos_melhor_interpretacao(self):
        # 3 tipos diferentes → consistente
        tentativas = [
            _t(1, 1, True, tipo_t=1),
            _t(2, 5, True, tipo_t=2),
            _t(3, 10, True, tipo_t=3),
        ]
        r = avaliar_transferencia(tentativas)
        assert r.interpretacao == "evidencia_consistente"

    def test_peso_nao_calibrado_declarado(self):
        tentativas = [_t(1, 1, True, tipo_t=3)]
        r = avaliar_transferencia(tentativas)
        assert "pesos não calibrados" in r.limitacoes

    def test_erros_entram_no_denominador(self):
        tentativas = [
            _t(1, 1, True, tipo_t=1),
            _t(2, 5, False, tipo_t=2),
            _t(3, 10, False, tipo_t=3),
        ]
        r = avaliar_transferencia(tentativas)
        assert r.valor is not None
        assert abs(r.valor - 1 / 3) < 0.01
        assert r.amostra == 3
        assert r.evidencia_contraria == [2, 3]

    def test_tipo_invalido_ignorado_e_declarado(self):
        tentativas = [
            _t(1, 1, True, tipo_t=1),
            _t(2, 5, True, tipo_t=9),
        ]
        r = avaliar_transferencia(tentativas)
        assert r.valor == 1.0
        assert r.amostra == 1
        assert "inválido" in r.limitacoes

    def test_assistida_nao_demonstra_transferencia(self):
        tentativas = [_t(1, 1, True, nivel="pistas", tipo_t=3)]
        r = avaliar_transferencia(tentativas)
        assert r.valor is None
        assert r.amostra == 0

    def test_desempenho_repetida_nao_infla(self):
        tentativas = [
            _t(1, 1, True, qid=7, repetida=True),
            _t(2, 5, True, qid=7, repetida=True),
            _t(3, 10, True, qid=7),
            _t(4, 15, True, qid=7),
        ]
        r = avaliar_desempenho(tentativas)
        assert r.amostra == 1
        assert r.valor is None

    def test_contexto_zero_nao_conta_como_demonstrada(self):
        r = avaliar_contexto({1: 0}, 3)
        assert r.valor == 0.0
        assert r.amostra == 0


# ── compreensão ──────────────────────────────────────────────────


class TestCompreensao:
    def test_sem_evidencias(self):
        r = avaliar_compreensao([])
        assert r.valor is None
        assert r.interpretacao == "nao_avaliada"
        assert "requer" in r.limitacoes

    def test_evidencias_nao_validadas(self):
        evidencias = [
            EvidenciaCompreensao(attempt_id=1, tipo="explicacao_raciocinio", validada=False),
        ]
        r = avaliar_compreensao(evidencias)
        assert r.valor is None
        assert "decoradas" in r.limitacoes

    def test_evidencias_validadas(self):
        evidencias = [
            EvidenciaCompreensao(attempt_id=1, tipo="explicacao_raciocinio", validada=True),
            EvidenciaCompreensao(attempt_id=2, tipo="aplicacao_pratica", validada=True),
        ]
        r = avaliar_compreensao(evidencias)
        assert r.valor == 1.0
        assert r.interpretacao == "evidencia_consistente"

    def test_mista(self):
        evidencias = [
            EvidenciaCompreensao(attempt_id=1, tipo="explicacao_raciocinio", validada=True),
            EvidenciaCompreensao(attempt_id=2, tipo="autoavaliacao", validada=False),
        ]
        r = avaliar_compreensao(evidencias)
        assert r.valor == 0.5
        assert r.interpretacao == "evidencia_limitada"


# ── processo ─────────────────────────────────────────────────────


class TestProcesso:
    def test_sem_tentativas(self):
        r = avaliar_processo([])
        assert r.valor is None
        assert r.interpretacao == "nao_avaliada"

    def test_independentes_bom_processo(self):
        tentativas = [_t(i, i * 5, True) for i in range(1, 6)]
        r = avaliar_processo(tentativas)
        assert r.valor == 1.0  # 0% assistidas
        assert r.interpretacao == "evidencia_consistente"

    def test_muito_assistida(self):
        tentativas = [
            _t(1, 1, True, nivel="pistas"),
            _t(2, 5, True, nivel="explicacao"),
            _t(3, 10, True, nivel="demonstracao"),
            _t(4, 15, True),
        ]
        r = avaliar_processo(tentativas)
        assert r.valor is not None
        assert r.valor < 1.0
        assert r.interpretacao == "dificuldade_recorrente"

    def test_padroes_de_erro(self):
        tentativas = [
            _t(1, 1, False),
            _t(2, 5, False),
            _t(3, 10, True),
        ]
        causas = {1: "interpretacao", 2: "interpretacao"}
        r = avaliar_processo(tentativas, causas_erro=causas)
        assert "interpretacao(2)" in r.limitacoes


# ── contexto ─────────────────────────────────────────────────────


class TestContexto:
    def test_sem_jornadas(self):
        r = avaliar_contexto({}, 0)
        assert r.valor is None
        assert r.interpretacao == "nao_avaliada"

    def test_todas_jornadas(self):
        r = avaliar_contexto({1: 5, 2: 3}, 2)
        assert r.valor == 1.0
        assert r.interpretacao == "evidencia_consistente"

    def test_parcial(self):
        r = avaliar_contexto({1: 5}, 3)
        assert abs(r.valor - 1 / 3) < 0.01
        assert r.interpretacao == "evidencia_limitada"


# ── avaliação completa ───────────────────────────────────────────


class TestAvaliacaoCompleta:
    def test_todas_dimensoes_presentes(self):
        r = avaliar_competencia(1, [_t(1, 1, True)])
        dimensoes = [d.dimensao for d in r.dimensoes]
        assert "desempenho" in dimensoes
        assert "retencao" in dimensoes
        assert "transferencia" in dimensoes
        assert "compreensao" in dimensoes
        assert "processo" in dimensoes
        assert "contexto" in dimensoes

    def test_dimensoes_independentes(self):
        # cenário: bom desempenho mas sem retenção (só 1 tentativa)
        r = avaliar_competencia(1, [_t(1, 1, True)])
        d = r.obter_dimensao("desempenho")
        ret = r.obter_dimensao("retencao")
        assert d is not None and d.valor is None  # < 3 independentes
        assert ret is not None and ret.valor is None  # sem pares

    def test_sem_nota_unica(self):
        # ResultadoAvaliacao NÃO tem campo "dominio" ou "nota"
        r = avaliar_competencia(1, [_t(1, 1, True)])
        assert not hasattr(r, "dominio")
        assert not hasattr(r, "nota")
        assert not hasattr(r, "score")

    def test_obter_dimensao_especifica(self):
        r = avaliar_competencia(1, [_t(1, 1, True)])
        d = r.obter_dimensao("desempenho")
        assert d is not None
        assert d.dimensao == "desempenho"

    def test_obter_dimensao_inexistente(self):
        r = avaliar_competencia(1, [])
        assert r.obter_dimensao("inexistente") is None

    def test_cenario_maria_frases(self):
        """Cenário Maria: 6 tentativas ao longo de ~2 meses."""
        base = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)
        tentativas = [
            TentativaAvaliacao(
                id=1,
                question_id=1,
                data=base + timedelta(days=0),
                acerto=False,
                nivel_assistencia="independente",
            ),
            TentativaAvaliacao(
                id=2,
                question_id=2,
                data=base + timedelta(days=2),
                acerto=True,
                nivel_assistencia="independente",
            ),
            TentativaAvaliacao(
                id=3,
                question_id=2,
                data=base + timedelta(days=9),
                acerto=False,
                nivel_assistencia="pistas",
            ),
            TentativaAvaliacao(
                id=4,
                question_id=3,
                data=base + timedelta(days=18),
                acerto=True,
                nivel_assistencia="independente",
            ),
            TentativaAvaliacao(
                id=5,
                question_id=4,
                data=base + timedelta(days=29),
                acerto=True,
                nivel_assistencia="independente",
            ),
            TentativaAvaliacao(
                id=6,
                question_id=5,
                data=base + timedelta(days=44),
                acerto=True,
                nivel_assistencia="independente",
            ),
        ]
        r = avaliar_competencia(1, tentativas)

        # Desempenho: 4 independentes (ids 1,2,4,5,6 = 5 indep.,
        # mas id=1 é erro; ids 2,4,5,6 = 4 acertos independentes
        # + id=1 erro independente → 5 independentes, 4 acertos
        d = r.obter_dimensao("desempenho")
        assert d is not None
        assert d.amostra == 5  # 5 tentativas independentes
        assert d.valor is not None
        assert abs(d.valor - 4 / 5) < 0.01  # 4/5 = 0.8

        # Retenção: pares elegíveis limitados
        ret = r.obter_dimensao("retencao")
        assert ret is not None

        # Transferência: sem classificação T0-T3 → None
        t = r.obter_dimensao("transferencia")
        assert t is not None
        assert t.valor is None

        # Compreensão: sem evidências → None
        c = r.obter_dimensao("compreensao")
        assert c is not None
        assert c.valor is None
