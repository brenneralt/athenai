"""Revisão humana lado a lado do edital (GEMINI 9.2).

Fluxo:
1. Extração do modelo → estado "extraido" + `extracao` (bruto, nunca alterado).
2. Revisor vê campo-a-campo: valor do modelo + trecho original + página.
3. Para cada campo crítico, o revisor CONFIRMA (origem vira "declarado e conferido")
   ou CORRIGE (entra em `correcoes` overlay, origem "declarado e conferido").
4. Ao finalizar: `extracao_estado` = "conferido", materializa `position`/`requirement`
   a partir do merge `extracao` + `correcoes`.

Regras (9.2):
- Extração bruta do modelo NUNCA é sobrescrita (evidência, 4.4).
- `correcoes` é overlay {caminho_json: valor_corrigido} — só o necessário.
- Valores confirmados/corrigidos têm origem "declarado e conferido".
- Sem "conferido", nada alimenta elegibilidade nem ranking.
"""

from __future__ import annotations

import json
import re
from copy import deepcopy
from datetime import date
from pathlib import Path
from typing import Any

from athenai.contests.analisador import ExtracaoEdital
from athenai.contests.models import Discipline, NoticeVersion, Position, Requirement, Topic
from athenai.core.audit import registrar_auditoria
from athenai.core.database import Session

# Campos do Apêndice B que são "críticos" e exigem revisão humana
# Notação: caminho JSON pontuado a partir da raiz do ExtracaoEdital
CAMPOS_CRITICOS = [
    # edital
    "edital.orgao",
    "edital.numero",
    "edital.ano",
    "edital.banca",
    "edital.url_origem",
    "edital.data_publicacao",
    # cargo (lista — usa índice)
    "cargo[].nome",
    "cargo[].escolaridade_exigida",
    "cargo[].formacao_especifica",
    "cargo[].requisitos_adicionais",
    "cargo[].remuneracao",
    "cargo[].jornada",
    "cargo[].localidade",
    "cargo[].vagas_ampla",
    "cargo[].vagas_pcd",
    "cargo[].vagas_outras_reservas",
    "cargo[].cadastro_reserva",
    "cargo[].disciplinas[].nome",
    "cargo[].disciplinas[].quantidade_questoes",
    "cargo[].disciplinas[].peso",
    "cargo[].disciplinas[].conteudo_programatico",
    # datas
    "datas.inscricao_inicio",
    "datas.inscricao_fim",
    "datas.taxa",
    "datas.prova_objetiva",
    "datas.outras_etapas",
    # etapas
    "etapas[].tipo",
    "etapas[].carater",
    "etapas[].criterio_de_aprovacao",
    "etapas[].pontuacao_minima",
    # criterios
    "criterios.classificacao",
    "criterios.desempate",
]

# Estados de um campo crítico na revisão humana (overlay `revisoes`, ADR-006)
ESTADO_PENDENTE = "pendente"
ESTADO_CONFIRMADO = "confirmado"
ESTADO_CORRIGIDO = "corrigido"


class RevisaoIncompleta(Exception):
    """Finalização bloqueada: ainda há campo crítico pendente de revisão."""

    def __init__(self, pendentes: int, total: int):
        super().__init__(
            f"revisão incompleta: {pendentes} de {total} campo(s) crítico(s) "
            "pendente(s) — confirme ou corrija antes de finalizar"
        )
        self.pendentes = pendentes
        self.total = total


def _get_valor(extracao: dict, caminho: str, *, indice: int | None = None) -> Any:
    """Lê valor em caminho JSON pontuado (ex.: 'cargo[0].nome.valor')."""
    partes = caminho.replace("[", ".").replace("]", "").split(".")
    obj: Any = extracao
    for i, p in enumerate(partes):
        if p == "":
            continue
        if isinstance(obj, list):
            if p.isdigit():
                idx = int(p)
            elif indice is not None:
                idx = indice
            else:
                raise ValueError(f"caminho de lista sem índice: {caminho}")
            if idx >= len(obj):
                return None
            obj = obj[idx]
        elif isinstance(obj, dict):
            obj = obj.get(p)
        else:
            return None
        if obj is None:
            return None
    return obj


def _set_valor(extracao: dict, caminho: str, valor: Any, *, indice: int | None = None) -> None:
    """Escreve valor em caminho JSON pontuado (para correcoes)."""
    partes = caminho.replace("[", ".").replace("]", "").split(".")
    obj: Any = extracao
    for i, p in enumerate(partes[:-1]):
        if p == "":
            continue
        if isinstance(obj, list):
            if p.isdigit():
                idx = int(p)
            elif indice is not None:
                idx = indice
            else:
                raise ValueError(f"caminho de lista sem índice: {caminho}")
            obj = obj[idx]
        elif isinstance(obj, dict):
            obj = obj.setdefault(p, {})
        else:
            return
    ultima = partes[-1]
    if isinstance(obj, list):
        if ultima.isdigit():
            idx = int(ultima)
        elif indice is not None:
            idx = indice
        else:
            raise ValueError(f"caminho de lista sem índice: {caminho}")
        obj[idx] = valor
    elif isinstance(obj, dict):
        obj[ultima] = valor


def iterar_campos_criticos(extracao: ExtracaoEdital) -> list[dict]:
    """Gera lista de campos críticos com valor, página, trecho e confiança do modelo."""
    dados = extracao.model_dump(mode="json")
    resultado = []

    for template in CAMPOS_CRITICOS:
        if "[]" in template:
            # campo de lista — itera índices existentes
            base = template.split("[]")[0].rstrip(".")
            lista = _get_valor(dados, base)
            if not isinstance(lista, list):
                continue
            for idx, item in enumerate(lista):
                if not isinstance(item, dict):
                    continue
                sub_template = template.split("[]", 1)[1].lstrip(".")
                # sub_template ex.: "nome" ou "disciplinas[].nome" ou "requisitos_adicionais"
                if "[]" in sub_template:
                    # sub_template tem outra lista: ex. "disciplinas[].conteudo_programatico"
                    sub_base = sub_template.split("[]")[0].rstrip(".")
                    sub_lista = item.get(sub_base, [])
                    for sub_idx, sub_item in enumerate(sub_lista):
                        if not isinstance(sub_item, dict):
                            continue
                        campo_final = sub_template.split("[]", 1)[1].lstrip(".")
                        # verifica se campo_final é lista de Campo (ex.: conteudo_programatico)
                        valor_final = sub_item.get(campo_final)
                        if isinstance(valor_final, list) and valor_final and isinstance(valor_final[0], dict) and "valor" in valor_final[0]:
                            for final_idx, final_item in enumerate(valor_final):
                                if isinstance(final_item, dict):
                                    resultado.append(
                                        _info_campo(dados, f"{base}[{idx}].{sub_base}[{sub_idx}].{campo_final}[{final_idx}]")
                                    )
                        else:
                            resultado.append(
                                _info_campo(dados, f"{base}[{idx}].{sub_base}[{sub_idx}].{campo_final}")
                            )
                else:
                    # verifica se o sub_campo é uma lista de Campo (ex.: requisitos_adicionais, conteudo_programatico)
                    valor_sub = item.get(sub_template)
                    if isinstance(valor_sub, list) and valor_sub and isinstance(valor_sub[0], dict) and "valor" in valor_sub[0]:
                        # é lista de Campo — itera cada item
                        for sub_idx, sub_item in enumerate(valor_sub):
                            if isinstance(sub_item, dict):
                                resultado.append(
                                    _info_campo(dados, f"{base}[{idx}].{sub_template}[{sub_idx}]")
                                )
                    else:
                        resultado.append(
                            _info_campo(dados, f"{base}[{idx}].{sub_template}")
                        )
        else:
            # template sem [] — pode ser Campo simples ou lista de Campo (ex.: datas.outras_etapas)
            valor_obj = _get_valor(dados, template)
            if isinstance(valor_obj, list) and valor_obj and isinstance(valor_obj[0], dict) and "valor" in valor_obj[0]:
                # é lista de Campo — itera cada item
                for sub_idx, sub_item in enumerate(valor_obj):
                    if isinstance(sub_item, dict):
                        resultado.append(
                            _info_campo(dados, f"{template}[{sub_idx}]")
                        )
            else:
                resultado.append(_info_campo(dados, template))
    return resultado


def _info_campo(dados: dict, caminho: str) -> dict:
    valor_obj = _get_valor(dados, caminho)
    # Lista vazia = campo ausente (ex.: conteudo_programatico vazio)
    if valor_obj is None or (isinstance(valor_obj, list) and len(valor_obj) == 0):
        return {
            "caminho": caminho,
            "valor_modelo": None,
            "pagina": None,
            "trecho_original": None,
            "confianca": None,
        }
    return {
        "caminho": caminho,
        "valor_modelo": valor_obj.get("valor"),
        "pagina": valor_obj.get("pagina"),
        "trecho_original": valor_obj.get("trecho_original"),
        "confianca": valor_obj.get("confianca"),
    }


def aplicar_correcao(
    edital: NoticeVersion, caminho: str, valor_corrigido: Any
) -> NoticeVersion:
    """Registra uma correção no overlay `correcoes` (não altera `extracao`).

    A revisão do campo passa a contar como `corrigido` em `revisoes`.
    """
    # Reatribui os overlays em vez de mutar o dict antigo: o SQLAlchemy só
    # detecta mudança de JSON quando o atributo é trocado — mutação no lugar
    # ficaria visível na sessão mas nunca seria gravada.
    correcoes = dict(edital.correcoes or {})
    correcoes[caminho] = valor_corrigido
    edital.correcoes = correcoes

    revisoes = dict(edital.revisoes or {})
    revisoes[caminho] = ESTADO_CORRIGIDO
    edital.revisoes = revisoes
    return edital


def confirmar_campo(edital: NoticeVersion, caminho: str) -> NoticeVersion:
    """Marca campo como confirmado (valor do modelo vira 'declarado e conferido').

    A confirmação fica em `revisoes` para a interface mostrar o progresso e a
    materialização exigir a revisão completa (ADR-006). Correção anterior
    permanece: `corrigido` vence `confirmado`.
    """
    revisoes = dict(edital.revisoes or {})
    if revisoes.get(caminho) != ESTADO_CORRIGIDO:
        revisoes[caminho] = ESTADO_CONFIRMADO
        edital.revisoes = revisoes  # reatribuição: SQLAlchemy grava o JSON
    return edital


def estado_campo(edital: NoticeVersion, caminho: str) -> str:
    """Estado de um campo crítico: 'corrigido' | 'confirmado' | 'pendente'."""
    revisoes = edital.revisoes or {}
    estado = revisoes.get(caminho)
    return estado if estado in (ESTADO_CONFIRMADO, ESTADO_CORRIGIDO) else ESTADO_PENDENTE


class ErroCorrecao(Exception):
    """Correção recusada (valor incompatível com o tipo original)."""


def normalizar_correcao(valor_modelo: Any, valor_novo: Any) -> Any:
    """Converte a correção para o tipo do valor original — só quando dá para converter.

    Regra em código (4.3), nunca no modelo:
    - original numérico: texto numérico vira número; texto que não converte
      é recusado (não vira "40" string dentro de um campo inteiro);
    - original lista: JSON entre `[` `]` é interpretado; texto com quebras de
      linha vira lista de itens (é como a interface mostra);
    - original texto ou ausente: mantém o texto digitado, sem adivinhar tipo.
    """
    if not isinstance(valor_novo, str):
        return valor_novo

    texto = valor_novo.strip()
    if isinstance(valor_modelo, bool):
        baixo = texto.lower()
        if baixo in ("true", "false"):
            return baixo == "true"
        return texto
    if isinstance(valor_modelo, (int, float)):
        try:
            return float(texto) if isinstance(valor_modelo, float) else int(texto)
        except ValueError as erro:
            raise ErroCorrecao(
                f"valor numérico esperado para este campo, recebido: {texto!r}"
            ) from erro
    if isinstance(valor_modelo, list):
        if texto[:1] in "[{":
            try:
                carregado = json.loads(texto)
            except ValueError as erro:
                raise ErroCorrecao(
                    f"lista inválida em JSON: {texto[:60]!r}"
                ) from erro
            if not isinstance(carregado, list):
                raise ErroCorrecao("esperava uma lista JSON")
            return carregado
        return [linha.strip() for linha in texto.splitlines() if linha.strip()]
    return valor_novo.strip() if valor_novo.strip() else valor_novo


def progresso_revisao(
    edital: NoticeVersion, extracao: ExtracaoEdital | dict | None = None
) -> tuple[int, int]:
    """(resolvidos, total) dos campos críticos — contagem real, nunca estimativa."""
    if extracao is None:
        bruto = edital.extracao
        if not bruto:
            return 0, 0
        extracao = ExtracaoEdital.model_validate(bruto)
    elif not isinstance(extracao, ExtracaoEdital):
        extracao = ExtracaoEdital.model_validate(extracao)

    campos = iterar_campos_criticos(extracao)
    resolvidos = sum(
        1 for campo in campos if estado_campo(edital, campo["caminho"]) != ESTADO_PENDENTE
    )
    return resolvidos, len(campos)


def obter_valor_final(extracao: dict, correcoes: dict | None, caminho: str) -> Any:
    """Resolve valor final: correção prevalece sobre modelo.

    O overlay de correções pode armazenar a chave com ou sem sufixo ".valor"
    (compatibilidade com materialização de Requirements/Topics).
    """
    if correcoes:
        if caminho in correcoes:
            return correcoes[caminho]
        if f"{caminho}.valor" in correcoes:
            return correcoes[f"{caminho}.valor"]
    obj = _get_valor(extracao, caminho)
    if obj is None:
        return None
    if isinstance(obj, dict):
        return obj.get("valor")
    # Lista (ex.: itens já expandidos) ou escalar: o valor É o objeto.
    return obj


def _exigir_sem_historico(db: Session, posicao: Position) -> None:
    """Impede rematerialização que apagaria histórico de estudo da posição.

    A rematerialização deleta `Position`/`Discipline` para reconstruí-las da
    extração. Com plano, bloco, sessão, dificuldade ou tentativa ligados,
    o cascade destruiria evidência histórica. A recusa é explícita e
    orienta a arquivar o plano antes — não há deleção silenciosa.
    """
    from sqlalchemy import func, select

    from athenai.questions.models import (
        Attempt,
        PreparationPlan,
        StudyBlock,
        StudyDifficulty,
        StudySession,
    )

    planos = list(
        db.execute(
            select(PreparationPlan.id).where(
                PreparationPlan.position_id == posicao.id
            )
        ).scalars()
    )
    if planos:
        blocos = list(
            db.execute(
                select(func.count(StudyBlock.id)).where(
                    StudyBlock.plano_id.in_(planos)
                )
            ).scalars()
        )
        sessoes = list(
            db.execute(
                select(func.count(StudySession.id)).where(
                    StudySession.block_id.in_(
                        select(StudyBlock.id).where(StudyBlock.plano_id.in_(planos))
                    )
                )
            ).scalars()
        )
        if any(blocos) or any(sessoes):
            raise ValueError(
                "materializar_positions: a posição "
                f"'{posicao.nome}' tem plano/ciclo com histórico "
                f"({sum(blocos)} bloco(s), {sum(sessoes)} sessão(ões)); "
                "arquive o plano antes de rematerializar o edital"
            )
    dificuldades = db.execute(
        select(func.count(StudyDifficulty.id))
        .join(StudyBlock, StudyDifficulty.block_id == StudyBlock.id)
        .join(PreparationPlan, StudyBlock.plano_id == PreparationPlan.id)
        .where(PreparationPlan.position_id == posicao.id)
    ).scalar()
    if dificuldades or 0:
        raise ValueError(
            "materializar_positions: a posição "
            f"'{posicao.nome}' tem histórico de tentativas/dificuldades; "
            "rematerialização recusada para preservar evidências"
        )


def materializar_positions(db: Session, edital: NoticeVersion) -> list[Position]:
    """Cria/atualiza Position a partir de extracao + correcoes (estado 'conferido')."""
    if edital.extracao_estado != "conferido":
        raise ValueError("materializar_positions: edital deve estar em estado 'conferido'")

    extracao = edital.extracao or {}
    correcoes = edital.correcoes or {}

    # Apaga positions antigas desta versão (retificação = nova versão, não sobrescreve)
    # MAS nunca apaga silenciosamente posição com histórico de estudo ligado:
    # o cascade levaria plano → blocos → sessões → dificuldades registradas.
    for p in list(edital.posicoes):
        _exigir_sem_historico(db, p)
        db.delete(p)

    cargos = extracao.get("cargo", [])
    if not cargos:
        return []

    criados: list[Position] = []
    for idx, cargo in enumerate(cargos):
        nome = obter_valor_final(extracao, correcoes, f"cargo[{idx}].nome")
        if not nome:
            continue

        # Verifica se houve correção em algum campo do cargo
        cargo_corrigido = False
        for k in correcoes:
            if k.startswith(f"cargo[{idx}]."):
                cargo_corrigido = True
                break

        pos = Position(
            notice_version_id=edital.id,
            nome=nome,
            escolaridade_exigida=obter_valor_final(extracao, correcoes, f"cargo[{idx}].escolaridade_exigida"),
            formacao_especifica=obter_valor_final(extracao, correcoes, f"cargo[{idx}].formacao_especifica"),
            remuneracao=obter_valor_final(extracao, correcoes, f"cargo[{idx}].remuneracao"),
            jornada=obter_valor_final(extracao, correcoes, f"cargo[{idx}].jornada"),
            localidade=obter_valor_final(extracao, correcoes, f"cargo[{idx}].localidade"),
            vagas_ampla=obter_valor_final(extracao, correcoes, f"cargo[{idx}].vagas_ampla"),
            vagas_pcd=obter_valor_final(extracao, correcoes, f"cargo[{idx}].vagas_pcd"),
            vagas_outras_reservas=obter_valor_final(extracao, correcoes, f"cargo[{idx}].vagas_outras_reservas"),
            cadastro_reserva=obter_valor_final(extracao, correcoes, f"cargo[{idx}].cadastro_reserva"),
            origem="declarado e conferido",
            estado_revisao="corrigido" if cargo_corrigido else "confirmado",
        )
        db.add(pos)
        db.flush()
        criados.append(pos)

        # Requirements do cargo
        _materializar_requirements_cargo(db, pos, extracao, correcoes, idx)

        # Disciplinas e tópicos do cargo
        _materializar_disciplinas_cargo(db, pos, extracao, correcoes, idx)

    return criados


_MARCADOR_PROGRAMA_RE = re.compile(
    r"(?:^|(?<=\.\s))(IX|X{1,3}|VI{1,3}|IV|V|I{1,3})\s*[-–—]\s+"
)


def _dividir_itens_programa(texto: str) -> list[str]:
    """Divide um bloco de programa em tópicos pelos itens numerados (I-, II-, …).

    A extração nem sempre separa o conteúdo programático em itens: às
    vezes vem o programa inteiro como um único campo. Com 3+ marcadores
    romanos em sequência, cada segmento vira um tópico (sem o marcador);
    sem marcadores suficientes, o texto permanece um tópico só — nunca
    se inventa divisão onde o edital não numerou.
    """
    if not texto:
        return []
    marcas = list(_MARCADOR_PROGRAMA_RE.finditer(texto))
    if len(marcas) < 3:
        return [texto]
    partes: list[str] = []
    for i, marca in enumerate(marcas):
        inicio = marca.end()
        fim = marcas[i + 1].start() if i + 1 < len(marcas) else len(texto)
        trecho = texto[inicio:fim].strip().rstrip(".").strip()
        if trecho:
            partes.append(trecho)
    return partes if len(partes) >= 3 else [texto]


def _materializar_disciplinas_cargo(
    db: Session,
    pos: Position,
    extracao: dict,
    correcoes: dict,
    idx_cargo: int,
) -> None:
    """Materializa disciplinas e tópicos do conteúdo programático.

    Apaga disciplinas antigas desta posição e recria a partir da extração + correções.
    """
    from sqlalchemy import func, select

    from athenai.questions.models import StudyBlock, StudyDifficulty

    # Apaga disciplinas antigas desta posição; se houver histórico ligado
    # (bloco/sessão/dificuldade por tópico), a cascata apagaria evidências.
    for d in list(pos.disciplinas):
        topicos_ids = [t.id for t in d.topicos]
        historico = False
        if topicos_ids:
            blocos = db.execute(
                select(func.count(StudyBlock.id)).where(
                    StudyBlock.topico_id.in_(topicos_ids)
                )
            ).scalar()
            difs = db.execute(
                select(func.count(StudyDifficulty.id)).where(
                    StudyDifficulty.topico_id.in_(topicos_ids)
                )
            ).scalar()
            historico = bool(blocos or difs)
        if historico:
            raise ValueError(
                "materializar_positions: a disciplina "
                f"'{d.nome}' tem histórico de estudo (bloco/dificuldade "
                "por tópico); rematerialização recusada para preservar "
                "evidências — arquive o plano antes"
            )
        db.delete(d)

    disciplinas = extracao.get("cargo", [{}])[idx_cargo].get("disciplinas", [])
    for i, disc in enumerate(disciplinas):
        base = f"cargo[{idx_cargo}].disciplinas[{i}]"
        nome_disc = obter_valor_final(extracao, correcoes, f"{base}.nome")
        if not nome_disc:
            continue

        qtd_questoes = obter_valor_final(extracao, correcoes, f"{base}.quantidade_questoes")
        peso = obter_valor_final(extracao, correcoes, f"{base}.peso")

        disciplina = Discipline(
            position_id=pos.id,
            nome=nome_disc,
            quantidade_questoes=qtd_questoes,
            peso=peso,
        )
        db.add(disciplina)
        db.flush()

        # Tópicos do conteúdo programático
        conteudos = disc.get("conteudo_programatico", [])
        for j, item in enumerate(conteudos):
            if isinstance(item, dict) and item.get("valor"):
                caminho_base = f"cargo[{idx_cargo}].disciplinas[{i}].conteudo_programatico[{j}]"
                correcao_encontrada = None
                for k, v in correcoes.items():
                    if k == caminho_base or k == caminho_base + ".valor":
                        correcao_encontrada = v
                        break
                texto = correcao_encontrada if correcao_encontrada else item.get("valor")
                pagina = item.get("pagina")
                if texto:
                    # Programa inteiro num campo só (extração em bloco)
                    # vira um tópico por item numerado — ver
                    # `_dividir_itens_programa`.
                    for parte in _dividir_itens_programa(texto):
                        db.add(
                            Topic(
                                discipline_id=disciplina.id,
                                texto=parte,
                                pagina=pagina,
                            )
                        )


def _materializar_requirements_cargo(
    db: Session,
    pos: Position,
    extracao: dict,
    correcoes: dict,
    idx_cargo: int,
) -> None:
    # requisitos_adicionais (lista de Campo com valor, pagina, confiança)
    reqs_ad = extracao.get("cargo", [{}])[idx_cargo].get("requisitos_adicionais", [])
    for i, item in enumerate(reqs_ad):
        if isinstance(item, dict) and item.get("valor"):
            # Verificar se correcao existente prevalece
            # O caminho no overlay é cargo[idx].requisitos_adicionais[i] (sem .valor)
            caminho_base = f"cargo[{idx_cargo}].requisitos_adicionais[{i}]"
            # Se houver correcao para o valor, usar; senão usar valor do modelo
            correcao_encontrada = None
            for k, v in correcoes.items():
                # O overlay pode ter o caminho completo com .valor ou sem
                if k == caminho_base or k == caminho_base + ".valor":
                    correcao_encontrada = v
                    break
            texto = correcao_encontrada if correcao_encontrada else item.get("valor")
            pagina = item.get("pagina")
            secao = "requisitos_adicionais"
            if texto:
                # Determina se foi corrigido ou apenas confirmado (sem correção)
                foi_corrigido = correcao_encontrada is not None
                db.add(
                    Requirement(
                        position_id=pos.id,
                        texto=texto,
                        categoria="requisito",
                        pagina=pagina,
                        secao=secao,
                        confianca=item.get("confianca"),
                        origem="declarado e conferido",
                        estado_revisao="corrigido" if foi_corrigido else "confirmado",
                    )
                )

    # disciplinas -> conteudo_programatico (lista de Campo dentro de cada disciplina)
    disciplinas = extracao.get("cargo", [{}])[idx_cargo].get("disciplinas", [])
    for i, disc in enumerate(disciplinas):
        conteudos = disc.get("conteudo_programatico", [])
        for j, item in enumerate(conteudos):
            if isinstance(item, dict) and item.get("valor"):
                # Verificar se correcao existente prevalece
                # O caminho no overlay é cargo[idx].disciplinas[i].conteudo_programatico[j] (sem .valor)
                caminho_base = f"cargo[{idx_cargo}].disciplinas[{i}].conteudo_programatico[{j}]"
                correcao_encontrada = None
                for k, v in correcoes.items():
                    # O overlay pode ter o caminho completo com .valor ou sem
                    if k == caminho_base or k == caminho_base + ".valor":
                        correcao_encontrada = v
                        break
                texto = correcao_encontrada if correcao_encontrada else item.get("valor")
                pagina = item.get("pagina")
                if texto:
                    # Determina se foi corrigido ou apenas confirmado (sem correção)
                    foi_corrigido = correcao_encontrada is not None
                    db.add(
                        Requirement(
                            position_id=pos.id,
                            texto=texto,
                            categoria="conteudo_programatico",
                            pagina=pagina,
                            secao=f"disciplina:{disc.get('nome', {}).get('valor', f'#{i}')}",
                            confianca=item.get("confianca"),
                            origem="declarado e conferido",
                            estado_revisao="corrigido" if foi_corrigido else "confirmado",
                        )
                    )

    # etapas e criterios são do edital geral — poderiam ser requirements globais
    # (opcional: criar position "global" ou tabela separada — por ora só cargo)


def finalizar_revisao(db: Session, edital: NoticeVersion) -> NoticeVersion:
    """Finaliza a revisão: estado -> 'conferido', materializa Position/Requirement.

    Só finaliza com TODOS os campos críticos revisados (GEMINI 9.2: revisão
    humana obrigatória antes de alimentar elegibilidade e ranking). O estado
    bruto do modelo nunca é alterado.
    """
    if edital.extracao_estado != "extraido":
        raise ValueError(f"finalizar_revisao: estado atual '{edital.extracao_estado}' não é 'extraido'")

    resolvidos, total = progresso_revisao(edital)
    if resolvidos < total:
        raise RevisaoIncompleta(total - resolvidos, total)

    edital.extracao_estado = "conferido"
    materializar_positions(db, edital)

    registrar_auditoria(
        db,
        ator="humano",
        acao="edital_conferido",
        entrada={
            "chave": edital.chave,
            "versao": edital.versao,
            "correcoes_count": len(edital.correcoes or {}),
        },
        reversivel=False,  # conferido é marco irreversível (9.2)
    )
    return edital


# ---------- Interface CLI interativa (para `athenai edital revisar`) ----------

def mostrar_lado_a_lado(extracao: ExtracaoEdital) -> list[dict]:
    """Retorna lista pronta para exibição: caminho, valor_modelo, página, trecho, confiança."""
    return iterar_campos_criticos(extracao)


def prompt_confirmar_correcao(campo: dict) -> tuple[bool, Any]:
    """Interface padrão: mostra campo e pergunta (y=confirmar, n=corrigir, Enter=pular).
    
    Retorna (confirmou, valor_corrigido_se_n).
    Implementação real usa input() injetável; aqui só a lógica.
    """
    # Esta função é chamada pelo CLI com input/output injetáveis
    raise NotImplementedError("Use o CLI que injeta input/output")