"""Serviços de trilhas de cargo (ADR-006): CRUD e associações posição-trilha.

Funções não commitam — quem chama decide a transação.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select, or_
from sqlalchemy.orm import Session, joinedload

from athenai.core.audit import registrar_auditoria
from athenai.contests.models import (
    CargoTrack,
    CargoTrackPosition,
    NoticeVersion,
    Position,
)


class ErroTrilha(Exception):
    """Entrada inválida ou operação impossível."""


def _escapar_curingas(texto: str) -> str:
    r"""Escapa `\`, `%` e `_` para casamento literal em padrões LIKE.

    Sem isso, um nome como ``100%`` viraria o padrão ``100%%`` e casaria com
    qualquer trilha que começasse por ``100`` (o mesmo vale para ``_``).
    """
    return texto.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def criar_trilha(
    db: Session,
    *,
    nome: str,
    escolaridade: str | None = None,
    arquivada: bool = False,
) -> CargoTrack:
    """Cria uma nova trilha de cargo (única por nome)."""
    nome = nome.strip()
    if not nome:
        raise ErroTrilha("Nome da trilha é obrigatório")

    # Verifica se já existe trilha com mesmo nome (case-insensitive).
    # O `%`/`_` do nome é literal; só o parcial do padrão é curinga (ESCAPE '\\').
    padrao = f"%{_escapar_curingas(nome)}%"
    existente = db.scalars(
        select(CargoTrack).where(
            or_(CargoTrack.nome == nome, CargoTrack.nome.ilike(padrao, escape="\\"))
        )
    ).first()
    if existente:
        raise ErroTrilha(
            f"Já existe trilha com nome similar: {existente.nome}"
        )

    trilha = CargoTrack(nome=nome, escolaridade=escolaridade, arquivada=arquivada)
    db.add(trilha)
    db.flush()

    registrar_auditoria(
        db,
        ator="usuario",
        acao="trilha_criada",
        entrada={"nome": trilha.nome, "escolaridade": escolaridade},
        reversivel=True,
    )
    return trilha


def listar_trilhas(db: Session, *, arquivadas: bool | str = False) -> list[CargoTrack]:
    """Lista trilhas ativas (por padrão) ou todas.

    Quando arquivadas=False: retorna apenas trilhas ativas.
    Quando arquivadas=True: retorna todas (ativas + arquivadas).
    Quando arquivadas='only': retorna apenas trilhas arquivadas.
    """
    query = db.query(CargoTrack).options(joinedload(CargoTrack.posicoes))
    if arquivadas == 'only':
        query = query.filter_by(arquivada=True)
    elif not arquivadas:
        query = query.filter_by(arquivada=False)
    # arquivadas=True sem filtro = todas (ativa + arquivada)
    return query.order_by(CargoTrack.criado_em.desc()).all()


def listar_posicoes_disponiveis(db: Session) -> list[dict[str, Any]]:
    """Posições disponíveis para associar a uma trilha (com dados do edital).

    Fonte única do quadro exibido pela interface: a GUI chega aqui pelo
    subcomando `athenai trilha posicoes --json` (regra do mesmo código).
    """
    posicoes = (
        db.query(Position)
        .join(NoticeVersion)
        .options(joinedload(Position.edital))
        .all()
    )
    resultado: list[dict[str, Any]] = []
    for pos in posicoes:
        edital = pos.edital
        resultado.append(
            {
                "id": pos.id,
                "nome": pos.nome,
                "edital": edital.chave if edital else "Desconhecido",
                "orgao": edital.identificacao if edital else None,
                "versao": edital.versao if edital else None,
                "escolaridade_exigida": pos.escolaridade_exigida,
            }
        )
    return resultado


def buscar_trilha(db: Session, nome: str) -> CargoTrack | None:
    """Busca trilha pelo nome (case-insensitive; `%`/`_` do nome são literais)."""
    return db.scalars(
        select(CargoTrack)
        .where(CargoTrack.nome.ilike(_escapar_curingas(nome), escape="\\"))
        .options(joinedload(CargoTrack.posicoes), joinedload(CargoTrack.equivalencias))
    ).first()


def excluir_trilha(db: Session, trilha: CargoTrack) -> None:
    """Exclui uma trilha e suas associações (posicoes, equivalencias)."""
    registrar_auditoria(
        db,
        ator="usuario",
        acao="trilha_excluida",
        entrada={"trilha_id": trilha.id, "nome": trilha.nome},
        reversivel=False,
    )
    db.delete(trilha)


def arquivar_trilha(db: Session, trilha: CargoTrack) -> None:
    """Arquiva uma trilha (não exclui posições associadas)."""
    trilha.arquivada = True
    registrar_auditoria(
        db,
        ator="usuario",
        acao="trilha_arquivada",
        entrada={"trilha_id": trilha.id, "nome": trilha.nome},
        reversivel=True,
    )


def editar_trilha(
    db: Session,
    trilha: CargoTrack,
    *,
    nome: str | None = None,
    escolaridade: str | None = None,
) -> CargoTrack:
    """Edita campos de uma trilha.
    
    Campos editáveis: nome, escolaridade.
    O estado 'arquivada' é controlado via arquivar_trilha/desarquivar_trilha.
    """
    alteracoes = {}
    
    if nome is not None:
        nome = nome.strip()
        if not nome:
            raise ErroTrilha("Nome da trilha é obrigatório")
        # Verifica unicidade do novo nome (exceto a própria trilha)
        from sqlalchemy import select, or_
        padrao = f"%{_escapar_curingas(nome)}%"
        existente = db.scalars(
            select(CargoTrack).where(
                CargoTrack.id != trilha.id,
                or_(CargoTrack.nome == nome, CargoTrack.nome.ilike(padrao, escape="\\"))
            )
        ).first()
        if existente:
            raise ErroTrilha(f"Já existe trilha com nome similar: {existente.nome}")
        alteracoes["nome"] = trilha.nome
        trilha.nome = nome
    
    if escolaridade is not None:
        alteracoes["escolaridade"] = trilha.escolaridade
        trilha.escolaridade = escolaridade if escolaridade.strip() else None
    
    if alteracoes:
        registrar_auditoria(
            db,
            ator="usuario",
            acao="trilha_editada",
            entrada={"trilha_id": trilha.id, "alteracoes": alteracoes},
            reversivel=True,
        )
    
    return trilha


def adicionar_posicao(
    db: Session,
    trilha: CargoTrack,
    position: Position,
    *,
    papel: str = "principal",
    estado: str = "pendente",
    observacao: str | None = None,
    origem: str = "usuario",
) -> CargoTrackPosition:
    """Associa uma posição a uma trilha."""
    from athenai.contests.models import PapelTrilha, EstadoTrilha, ORIGEM_TRILHA_USUARIO, ORIGEM_TRILHA_IA

    # Valida papel
    if papel not in PapelTrilha.__args__:
        raise ErroTrilha(f"Papel inválido: {papel} — use uma de {PapelTrilha.__args__}")

    # Valida estado
    if estado not in EstadoTrilha.__args__:
        raise ErroTrilha(f"Estado inválido: {estado} — use uma de {EstadoTrilha.__args__}")

    # Valida origem
    if origem not in (ORIGEM_TRILHA_USUARIO, ORIGEM_TRILHA_IA):
        origem = ORIGEM_TRILHA_USUARIO

    # Verifica se já existe associação
    existente = db.scalars(
        select(CargoTrackPosition)
        .where(
            CargoTrackPosition.track_id == trilha.id,
            CargoTrackPosition.position_id == position.id,
        )
    ).first()
    if existente:
        raise ErroTrilha(
            f"Posição já associada a esta trilha: {position.nome} (edital: {position.edital.chave})"
        )

    assoc = CargoTrackPosition(
        track_id=trilha.id,
        position_id=position.id,
        papel=papel,
        estado=estado,
        observacao=observacao,
        origem=origem,
    )
    db.add(assoc)
    db.flush()

    registrar_auditoria(
        db,
        ator="usuario",
        acao="posicao_adicionada_trilha",
        entrada={
            "trilha_id": trilha.id,
            "position_id": position.id,
            "papel": papel,
            "estado": estado,
        },
        reversivel=True,
    )
    return assoc


def remover_posicao(
    db: Session,
    trilha: CargoTrack,
    position_id: int,
) -> CargoTrackPosition | None:
    """Remove uma posição da trilha."""
    assoc = db.scalars(
        select(CargoTrackPosition)
        .where(
            CargoTrackPosition.track_id == trilha.id,
            CargoTrackPosition.position_id == position_id,
        )
    ).first()

    if assoc is None:
        return None

    registrar_auditoria(
        db,
        ator="usuario",
        acao="posicao_removida_trilha",
        entrada={
            "trilha_id": trilha.id,
            "position_id": position_id,
        },
        reversivel=True,
    )
    db.delete(assoc)
    return assoc


def confirmar_posicao(
    db: Session,
    assoc: CargoTrackPosition,
) -> None:
    """Confirma uma posição (de pendente para confirmado)."""
    assoc.estado = "confirmado"
    registrar_auditoria(
        db,
        ator="usuario",
        acao="posicao_confirmada",
        entrada={"cargo_track_position_id": assoc.id},
        reversivel=True,
    )


def _dados_trilha(trilha: CargoTrack) -> dict:
    """Dados para a interface (sem IDs numéricos)."""
    posicoes = []
    for pos in (trilha.posicoes or []):
        posicoes.append({
            "id": pos.id,
            "nome": pos.posicao.nome,
            "edital": pos.posicao.edital.chave,
            "versao": pos.posicao.edital.versao,
            "orgao": pos.posicao.edital.identificacao or pos.posicao.edital.chave,
            "papel": pos.papel,
            "estado": pos.estado,
            "observacao": pos.observacao,
            "origem": pos.origem,
            "data_associacao": pos.data_associacao.isoformat() if pos.data_associacao else None,
        })

    return {
        "nome": trilha.nome,
        "escolaridade": trilha.escolaridade,
        "arquivada": trilha.arquivada,
        "criado_em": trilha.criado_em.isoformat() if trilha.criado_em else None,
        "posicoes": posicoes,
        "total_posicoes": len(posicoes),
        "confirmadas": sum(1 for p in posicoes if p["estado"] == "confirmado"),
    }