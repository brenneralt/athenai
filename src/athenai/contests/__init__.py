"""Contest Intelligence: oportunidades, monitor envolvido e alertas (GEMINI 9.1).

MCP: descoberta de provas via PCI Concursos (R11, pós-freeze 20/12/2026).
"""

from athenai.contests.monitor import (
    ErroMonitor,
    Falha,
    Novidade,
    ResultadoVerificacao,
    baseline_padrao,
    carregar_monitor,
    caminho_padrao_monitor,
    formatar_alerta,
    proxima_situacao,
    tem_retificacao,
    verificar_uma_vez,
)
from athenai.contests.models import (
    FONTES_SERIAS,
    SITUACOES,
    TIPOS_FONTE,
    Opportunity,
    OpportunitySource,
    OpportunityUpdate,
)
from athenai.contests.servicos import (
    ErroOportunidade,
    buscar_por_orgao,
    cadastrar_oportunidade,
    listar_oportunidades,
    mudar_situacao,
    registrar_falha_coleta,
    registrar_fonte,
    registrar_retificacao,
)
from athenai.contests.telegram import ErroTelegram, configurado, enviar_alerta
from athenai.contests.integracao_conhecimento import (
    MaterialEstudo,
    DisciplinaComMaterial,
    PlanoComConhecimento,
    buscar_materiais_por_disciplina,
    enriquecer_plano_com_conhecimento,
    buscar_materiais_para_semana,
    gerar_plano_com_conhecimento,
    imprimir_plano_com_conhecimento,
    estatisticas_conhecimento_para_plano,
)
from athenai.contests.mcp_pci import (
    MCPClient,
    MCPPCIError,
    ProvaPCI,
    pesquisar_provas_pci,
)

__all__ = [
    "ErroMonitor",
    "ErroOportunidade",
    "ErroTelegram",
    "Falha",
    "FONTES_SERIAS",
    "MaterialEstudo",
    "DisciplinaComMaterial",
    "PlanoComConhecimento",
    "MCPClient",
    "MCPPCIError",
    "Novidade",
    "Opportunity",
    "OpportunitySource",
    "OpportunityUpdate",
    "ProvaPCI",
    "ResultadoVerificacao",
    "SITUACOES",
    "TIPOS_FONTE",
    "baseline_padrao",
    "buscar_materiais_por_disciplina",
    "buscar_materiais_para_semana",
    "buscar_por_orgao",
    "cadastrar_oportunidade",
    "carregar_monitor",
    "caminho_padrao_monitor",
    "configurado",
    "enriquecer_plano_com_conhecimento",
    "enviar_alerta",
    "estatisticas_conhecimento_para_plano",
    "formatar_alerta",
    "gerar_plano_com_conhecimento",
    "imprimir_plano_com_conhecimento",
    "listar_oportunidades",
    "mudar_situacao",
    "proxima_situacao",
    "pesquisar_provas_pci",
    "registrar_falha_coleta",
    "registrar_fonte",
    "registrar_retificacao",
    "tem_retificacao",
    "verificar_uma_vez",
]
