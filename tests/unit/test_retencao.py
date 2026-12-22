"""Testes do interpretador de retenção v1 (retencao.py).

Cobre: classificação de pares, cálculo de taxa, limitações honestas,
preservação de falhas e exclusão de revisões curtas do denominador.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from athenai.questions.retencao import (
    INTERVALO_MINIMO_RETENCAO_DIAS,
    TentativaRetencao,
    calcular_retencao,
    classificar_par,
)

UTC = timezone.utc


def _dt(dia: int, hora: int = 12) -> datetime:
    """Data de referência: 2026-01-{dia} às {hora}:00 UTC."""
    return datetime(2026, 1, dia, hora, 0, 0, tzinfo=UTC)


def _t(
    tid: int,
    dia: int,
    acerto: bool | None,
    nivel: str = "independente",
    instrucao: bool = False,
) -> TentativaRetencao:
    return TentativaRetencao(
        id=tid,
        data=_dt(dia),
        acerto=acerto,
        nivel_assistencia=nivel,
        instrucao_intermediaria=instrucao,
    )


# ── classificar_par ──────────────────────────────────────────────


class TestClassificarPar:
    def test_nao_avaliada(self):
        par = classificar_par(_t(1, 1, None), _t(2, 5, True))
        assert par.tipo == "sem_avaliacao"

    def test_revisao_curta_abaixo_do_minimo(self):
        par = classificar_par(_t(1, 1, True), _t(2, 2, True))
        assert par.tipo == "revisao_curta"
        assert par.intervalo_dias < INTERVALO_MINIMO_RETENCAO_DIAS

    def test_reaprendizagem_sem_demonstracao_anterior(self):
        # erro → acerto, sem demonstração independente anterior
        par = classificar_par(_t(1, 1, False), _t(2, 10, True))
        assert par.tipo == "reaprendizagem"
        assert "aprendizagem" in par.justificativa

    def test_nova_oportunidade_erro_ambos(self):
        par = classificar_par(_t(1, 1, False), _t(2, 10, False))
        assert par.tipo == "nova_oportunidade"

    def test_recuperacao_demonstrada(self):
        # acerto independente → acerto independente após intervalo
        par = classificar_par(_t(1, 1, True), _t(2, 10, True))
        assert par.tipo == "recuperacao_demonstrada"
        assert par.intervalo_dias >= INTERVALO_MINIMO_RETENCAO_DIAS

    def test_falha_recuperacao(self):
        # acerto independente → erro independente após intervalo
        par = classificar_par(_t(1, 1, True), _t(2, 10, False))
        assert par.tipo == "falha_recuperacao"
        assert "negativa" in par.justificativa

    def test_assistida_nao_conta_como_demonstracao(self):
        # acerto COM DICA → acerto independente: não é recuperação
        # porque a demonstração anterior era assistida.
        par = classificar_par(
            _t(1, 1, True, nivel="pistas"),
            _t(2, 10, True),
        )
        assert par.tipo == "reaprendizagem"

    def test_instrucao_intermediaria_registrada(self):
        par = classificar_par(
            _t(1, 1, True),
            _t(2, 10, True, instrucao=True),
        )
        assert par.instrucao_intermediaria is True
        # Precedência temporal registrada; nenhuma alegação causal no par.
        assert "causal" not in par.justificativa.lower()

    def test_intervalo_negativo_tratado(self):
        # datas fora de ordem — classificador não deve quebrar
        par = classificar_par(_t(1, 10, True), _t(2, 1, True))
        assert par.intervalo_dias < 0
        assert par.tipo == "revisao_curta"  # delta < mínimo


# ── calcular_retencao ────────────────────────────────────────────


class TestCalcularRetencao:
    def test_menos_de_duas_tentativas(self):
        r = calcular_retencao(1, [_t(1, 1, True)])
        assert r.taxa_recuperacao is None
        assert r.total_pares == 0
        assert "mínimo 2" in r.limitacoes

    def test_sem_pares_elegiveis(self):
        # todas revisões curtas (intervalo < 3 dias)
        tentativas = [_t(1, 1, True), _t(2, 2, True), _t(3, 3, True)]
        r = calcular_retencao(1, tentativas)
        assert r.taxa_recuperacao is None
        assert r.pares_elegiveis == 0
        assert r.revisoes_curtas == 2

    def test_taxa_perfeita(self):
        # dois pares elegíveis, ambos recuperação demonstrada
        tentativas = [
            _t(1, 1, True),
            _t(2, 10, True),
            _t(3, 20, True),
        ]
        r = calcular_retencao(1, tentativas)
        assert r.taxa_recuperacao == 1.0
        assert r.pares_elegiveis == 2
        assert r.falhas_recuperacao == 0

    def test_taxa_com_falha(self):
        # 2 pares elegíveis: 1 sucesso + 1 falha → 0.5
        tentativas = [
            _t(1, 1, True),
            _t(2, 10, True),  # par (1→2): recuperação
            _t(3, 20, False),  # par (2→3): falha
        ]
        r = calcular_retencao(1, tentativas)
        assert r.taxa_recuperacao == 0.5
        assert r.falhas_recuperacao == 1
        assert "falha" in r.limitacoes

    def test_falha_preservada_nao_desaparece(self):
        tentativas = [
            _t(1, 1, True),
            _t(2, 10, True),
            _t(3, 20, False),
        ]
        r = calcular_retencao(1, tentativas)
        falhas = [p for p in r.pares if p.tipo == "falha_recuperacao"]
        assert len(falhas) == 1
        assert falhas[0].attempt_posterior_id == 3

    def test_revisao_curta_fora_do_denominador(self):
        # par (1→2) é revisão curta, par (2→3) é elegível
        tentativas = [
            _t(1, 1, True),
            _t(2, 2, True),  # revisão curta (1 dia)
            _t(3, 15, True),  # elegível (13 dias)
        ]
        r = calcular_retencao(1, tentativas)
        assert r.revisoes_curtas == 1
        assert r.pares_elegiveis == 1  # só o par (2→3)
        assert r.taxa_recuperacao == 1.0

    def test_reaprendizagem_fora_do_denominador(self):
        # erro → acerto após intervalo = reaprendizagem, não retenção
        tentativas = [
            _t(1, 1, False),
            _t(2, 10, True),
        ]
        r = calcular_retencao(1, tentativas)
        assert r.taxa_recuperacao is None
        assert r.reaprendizagens == 1
        assert r.pares_elegiveis == 0

    def test_amostra_pequena_alerta(self):
        # apenas 1 par elegível → alerta de amostra pequena
        tentativas = [_t(1, 1, True), _t(2, 10, True)]
        r = calcular_retencao(1, tentativas)
        assert r.taxa_recuperacao == 1.0
        assert "amostra pequena" in r.limitacoes

    def test_ordem_cronologica_garantida(self):
        # tentativas fora de ordem — função deve ordenar
        tentativas = [
            _t(3, 20, True),
            _t(1, 1, True),
            _t(2, 10, True),
        ]
        r = calcular_retencao(1, tentativas)
        assert r.total_pares == 2
        # pares devem estar em ordem cronológica
        assert r.pares[0].data_anterior < r.pares[1].data_anterior

    def test_tudo_reaprendizagem_sem_taxa(self):
        # sequência: erro → acerto → erro → acerto
        # par (1→2): reaprendizagem (sem demo anterior); demo passa a ser 2
        # par (2→3): falha_recuperação (demo 2 + erro) → ELEGÍVEL
        # par (3→4): recuperação em relação à DEMO 2 (a falha não apaga a
        # demonstração) → ELEGÍVEL
        # Resultado: 2 elegíveis, 1 falha → taxa = 0.5
        tentativas = [
            _t(1, 1, False),
            _t(2, 10, True),
            _t(3, 20, False),
            _t(4, 30, True),
        ]
        r = calcular_retencao(1, tentativas)
        assert r.pares_elegiveis == 2
        assert r.falhas_recuperacao == 1
        assert r.taxa_recuperacao == 0.5
        assert r.reaprendizagens == 1
        assert r.pares[2].attempt_anterior_id == 2
        assert r.pares[2].tipo == "recuperacao_demonstrada"

    def test_acerto_assistido_posterior_nao_e_falha(self):
        par = classificar_par(
            _t(1, 1, True),
            _t(2, 10, True, nivel="pistas"),
        )
        assert par.tipo == "tentativa_assistida"

    def test_pulou_no_meio_nao_apaga_demonstracao(self):
        tentativas = [
            _t(1, 1, True),
            _t(2, 10, None),
            _t(3, 20, True),
        ]
        r = calcular_retencao(1, tentativas)
        assert r.pares[0].tipo == "sem_avaliacao"
        assert r.pares[1].tipo == "recuperacao_demonstrada"
        assert r.pares[1].attempt_anterior_id == 1
        assert r.taxa_recuperacao == 1.0

    def test_instrucao_intermediaria_nao_inventada_como_causa(self):
        tentativas = [
            _t(1, 1, True),
            _t(2, 10, True, instrucao=True),
        ]
        r = calcular_retencao(1, tentativas)
        assert r.taxa_recuperacao == 1.0
        assert r.pares_com_instrucao_intermediaria == 1
        assert "causal" in r.limitacoes

    def test_fronteira_exata_de_tres_dias_e_elegivel(self):
        par = classificar_par(_t(1, 1, True), _t(2, 4, True))
        assert par.tipo == "recuperacao_demonstrada"
