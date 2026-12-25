"""Testes unitários de materialização de disciplinas e tópicos (tarefa 6)."""

from unittest.mock import MagicMock

import pytest

from athenai.contests.revisao import materializar_positions
from athenai.contests.models import Discipline, NoticeVersion, Position, Requirement, Topic


def _make_edital_com_disciplinas() -> NoticeVersion:
    """Cria um NoticeVersion mock com extração contendo disciplinas e tópicos."""
    ev = NoticeVersion(
        id=1,
        chave="teste-01",
        arquivo="teste.pdf",
        hash_sha256="abc123",
        versao=1,
        extracao_estado="conferido",
        extracao={
            "cargo": [{
                "nome": {"valor": "Recenseador"},
                "escolaridade_exigida": {"valor": "ensino médio completo"},
                "disciplinas": [
                    {
                        "nome": {"valor": "Língua Portuguesa", "pagina": 10},
                        "quantidade_questoes": {"valor": 10},
                        "peso": {"valor": 2.0},
                        "conteudo_programatico": [
                            {"valor": "Concordância verbal", "pagina": 12},
                            {"valor": "Regência verbal", "pagina": 13},
                        ],
                    },
                    {
                        "nome": {"valor": "Matemática", "pagina": 14},
                        "quantidade_questoes": {"valor": 5},
                        "peso": {"valor": 1.0},
                        "conteudo_programatico": [
                            {"valor": "Porcentagem", "pagina": 15},
                        ],
                    },
                ],
            }],
        },
        correcoes={},
    )
    return ev


def _make_db(ev: NoticeVersion) -> MagicMock:
    """Cria um db mock."""
    db = MagicMock()
    # Simula query para buscar posições existentes (vazio na primeira vez)
    db.query.return_value.filter.return_value.all.return_value = []
    db.query.return_value.filter.return_value.first.return_value = None
    
    # Para refresh
    db.refresh = MagicMock()
    
    # Para add/flush
    added_objects = []
    def mock_add(obj):
        added_objects.append(obj)
        if hasattr(obj, 'id') and obj.id is None:
            obj.id = len(added_objects) + 100
    db.add = mock_add
    db.flush = MagicMock()
    
    # Armazena para verificação posterior
    db._added = added_objects
    return db


class TestMaterializarDisciplinas:
    def test_materializa_disciplinas_e_topicos(self):
        """Verifica se disciplinas e tópicos são materializados corretamente."""
        ev = _make_edital_com_disciplinas()
        db = _make_db(ev)

        # Executa materialização
        positions = materializar_positions(db, ev)

        assert len(positions) == 1
        pos = positions[0]
        assert pos.nome == "Recenseador"

        # Verifica se disciplinas foram adicionadas
        disciplinas_adicionadas = [o for o in db._added if isinstance(o, Discipline)]
        assert len(disciplinas_adicionadas) == 2

        # Verifica primeira disciplina
        disc1 = next(d for d in disciplinas_adicionadas if d.nome == "Língua Portuguesa")
        assert disc1.quantidade_questoes == 10
        assert disc1.peso == 2.0

        # Verifica segunda disciplina
        disc2 = next(d for d in disciplinas_adicionadas if d.nome == "Matemática")
        assert disc2.quantidade_questoes == 5
        assert disc2.peso == 1.0

        # Verifica tópicos
        topicos_adicionados = [o for o in db._added if isinstance(o, Topic)]
        assert len(topicos_adicionados) == 3

        # Tópicos de Língua Portuguesa
        topicos_lp = [t for t in topicos_adicionados if t.discipline_id == disc1.id]
        assert len(topicos_lp) == 2
        textos_lp = {t.texto for t in topicos_lp}
        assert "Concordância verbal" in textos_lp
        assert "Regência verbal" in textos_lp

        # Tópico de Matemática
        topicos_m = [t for t in topicos_adicionados if t.discipline_id == disc2.id]
        assert len(topicos_m) == 1
        assert topicos_m[0].texto == "Porcentagem"

    def test_requisitos_tambem_sao_materializados(self):
        """Verifica que requisitos continuam sendo materializados junto com disciplinas."""
        ev = NoticeVersion(
            id=1,
            chave="teste-01",
            arquivo="teste.pdf",
            hash_sha256="abc123",
            versao=1,
            extracao_estado="conferido",
            extracao={
                "cargo": [{
                    "nome": {"valor": "Recenseador"},
                    "escolaridade_exigida": {"valor": "ensino médio completo"},
                    "requisitos_adicionais": [
                        {"valor": "Ser maior de 18 anos", "pagina": 5},
                    ],
                    "disciplinas": [
                        {
                            "nome": {"valor": "Língua Portuguesa"},
                            "quantidade_questoes": {"valor": 10},
                            "peso": {"valor": 2.0},
                            "conteudo_programatico": [
                                {"valor": "Concordância verbal", "pagina": 12},
                            ],
                        },
                    ],
                }],
            },
            correcoes={},
        )
        db = _make_db(ev)

        positions = materializar_positions(db, ev)

        # Verifica requisitos
        requisitos_adicionados = [o for o in db._added if isinstance(o, Requirement)]
        assert len(requisitos_adicionados) >= 1
        req = next(r for r in requisitos_adicionados if r.categoria == "requisito")
        assert req.texto == "Ser maior de 18 anos"

        # Verifica disciplinas
        disciplinas_adicionadas = [o for o in db._added if isinstance(o, Discipline)]
        assert len(disciplinas_adicionadas) == 1

    def test_vazio_sem_disciplinas(self):
        """Edital sem disciplinas não deve falhar."""
        ev = NoticeVersion(
            id=1,
            chave="teste-01",
            arquivo="teste.pdf",
            hash_sha256="abc123",
            versao=1,
            extracao_estado="conferido",
            extracao={
                "cargo": [{
                    "nome": {"valor": "Cargo Simples"},
                    "escolaridade_exigida": {"valor": "ensino fundamental"},
                    "disciplinas": [],
                }],
            },
            correcoes={},
        )
        db = _make_db(ev)

        positions = materializar_positions(db, ev)

        assert len(positions) == 1
        # Nenhuma disciplina adicionada
        disciplinas_adicionadas = [o for o in db._added if isinstance(o, Discipline)]
        assert len(disciplinas_adicionadas) == 0

    def test_cargo_sem_nome_pulado(self):
        """Cargo sem nome deve ser pulado."""
        ev = NoticeVersion(
            id=1,
            chave="teste-01",
            arquivo="teste.pdf",
            hash_sha256="abc123",
            versao=1,
            extracao_estado="conferido",
            extracao={
                "cargo": [
                    {"nome": {"valor": ""}, "disciplinas": []},
                    {"nome": {"valor": "Cargo Válido"}, "disciplinas": []},
                ],
            },
            correcoes={},
        )
        db = _make_db(ev)

        positions = materializar_positions(db, ev)

        assert len(positions) == 1
        assert positions[0].nome == "Cargo Válido"


class TestDividirItensPrograma:
    """Fase 3.0: programa inteiro num campo só vira um tópico por item
    numerado (I-, II-, …); sem marcadores suficientes, não divide."""

    def test_divide_programa_em_bloco(self):
        from athenai.contests.revisao import _dividir_itens_programa

        texto = (
            "I - Compreensão de texto. II - Significação das palavras. "
            "III - Pontuação. Estrutura de frases. IV - Ortografia oficial. "
            "V - Classes das palavras."
        )
        partes = _dividir_itens_programa(texto)
        assert partes == [
            "Compreensão de texto",
            "Significação das palavras",
            "Pontuação. Estrutura de frases",
            "Ortografia oficial",
            "Classes das palavras",
        ]

    def test_sem_marcadores_mantem_um_topico(self):
        from athenai.contests.revisao import _dividir_itens_programa

        assert _dividir_itens_programa("Conteúdo único sem numeração") == [
            "Conteúdo único sem numeração"
        ]
        assert _dividir_itens_programa("") == []
        # menos de 3 marcadores: nunca inventa divisão
        assert _dividir_itens_programa("I - Um. II - Dois.") == ["I - Um. II - Dois."]

    def test_materializar_divide_item_unico_em_topicos(self):
        from athenai.contests.revisao import _dividir_itens_programa  # noqa: F401

        ev = _make_edital_com_disciplinas()
        ev.extracao["cargo"][0]["disciplinas"][0]["conteudo_programatico"] = [
            {
                "valor": (
                    "I - Compreensão de texto. II - Concordância verbal. "
                    "III - Regência verbal. IV - Crase."
                ),
                "pagina": 31,
            }
        ]
        db = _make_db(ev)
        materializar_positions(db, ev)

        topicos = [o for o in db._added if isinstance(o, Topic)]
        textos = [t.texto for t in topicos]
        assert "Compreensão de texto" in textos
        assert "Concordância verbal" in textos
        assert "Regência verbal" in textos
        assert "Crase" in textos
        assert not any(t.startswith("I -") for t in textos)