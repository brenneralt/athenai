"""Exceções do Model Gateway (módulo separado para evitar import circular)."""


class ErroGateway(Exception):
    """Erro base do gateway."""


class ErroProvedor(ErroGateway):
    """Falha em um provedor específico (dispara fallback para a próxima rota)."""


class ErroIndisponibilidade(ErroGateway):
    """Todas as rotas da tarefa falharam ou não estão configuradas."""


class ErroValidacao(ErroGateway):
    """A saída do modelo não atingiu o esquema esperado após nova tentativa limitada."""
