"""Configuração do cofre Obsidian persistida no banco (Lote A, fase A4).

Registro singleton `vault_config` (id=1): caminho do cofre, sincronização
automática, intervalo e última sincronização. O banco é a fonte de verdade
para a GUI e para o worker de sincronização (fase A3, posterior).

Duas garantias desta camada (auditoria Lote A, B-rotas):

- `salvar_config` grava **só** no banco — nunca no `.env` (o `.env` continua
  sendo responsabilidade do helper `salvar_env_var`, para a chave Gemini);
- `validar_vault_path` é **não destrutiva**: analisa o caminho sem criar nem
  escrever nada nele. O teste real de escrita acontece num cofre temporário
  (ver `athenai.gui.main.config_testar`), nunca no cofre do usuário.
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from typing import Iterable

from sqlalchemy.orm import Session

from athenai.core.config import repo_root
from athenai.core.models import VaultConfig

#: Identificador fixo da linha única (constraint `ck_vault_config_singleton`).
ID_CONFIG = 1

#: Intervalo padrão de sincronização, em minutos (igual ao default da migration 0017).
INTERVALO_PADRAO_MIN = 60

#: Campos que podem ser persistidos por `salvar_config` (nada fora disso).
CAMPOS_PERMITIDOS = ("vault_path", "auto_sync", "sync_interval_minutes")


def dirs_proibidos() -> tuple[Path, ...]:
    """Diretórios onde o cofre jamais pode apontar.

    O `storage/` do projeto guarda o banco real (`athenai.db`) e os dados
    internos: exportar notas para dentro dele mistura cofre com banco e pode
    causar estrago. Caminho do usuário dentro dele é recusado na validação.
    """
    return (repo_root() / "storage",)


def obter_config(db: Session, *, criar: bool = True) -> VaultConfig | None:
    """Lê o registro singleton do cofre.

    Com `criar=True` (padrão) grava a linha id=1 na primeira vez — a migration
    0017 já insere o default em bancos migrados, mas bancos criados por
    `create_all` (testes) não têm a linha. `criar=False` é leitura pura, para
    páginas GET que não podem escrever no banco.
    """
    config = db.get(VaultConfig, ID_CONFIG)
    if config is None and criar:
        config = VaultConfig(
            id=ID_CONFIG,
            vault_path=None,
            auto_sync=False,
            sync_interval_minutes=INTERVALO_PADRAO_MIN,
        )
        db.add(config)
        db.commit()
    return config


def salvar_config(
    db: Session, *, proibidos: Iterable[Path] | None = None, **campos
) -> VaultConfig:
    """Atualiza o registro singleton e persiste; devolve a linha gravada.

    Aceita apenas `vault_path`, `auto_sync` e `sync_interval_minutes` —
    `last_sync_at` é do worker de sincronização (fase A3) e não é alterado
    aqui. `vault_path` é validado de novo nesta camada (defesa em profundidade):
    caminho vazio ou apontando para dentro do `storage/` é recusado com
    `ValueError` antes de tocar no banco. `proibidos` repassa os diretórios
    proibidos (padrão: `dirs_proibidos()`).
    """
    desconhecidos = set(campos) - set(CAMPOS_PERMITIDOS)
    if desconhecidos:
        raise ValueError(
            "campo(s) não permitido(s) na configuração do cofre: "
            + ", ".join(sorted(desconhecidos))
        )

    if "vault_path" in campos:
        proib = dirs_proibidos() if proibidos is None else proibidos
        campos["vault_path"] = str(validar_vault_path(campos["vault_path"], proibidos=proib))

    config = obter_config(db)
    assert config is not None  # obter_config(criar=True) sempre devolve a linha
    for nome, valor in campos.items():
        setattr(config, nome, valor)
    db.add(config)
    db.commit()
    return config


def validar_vault_path(
    caminho: str | None, *, proibidos: Iterable[Path] = ()
) -> Path:
    """Valida o caminho do cofre **sem escrever nada** nele; devolve normalizado.

    Regras (honestidade 4.7 + auditoria A4):
    - vazio é recusado com mensagem clara;
    - `~` é expandido e o caminho é normalizado (absoluto, sem `..`);
    - não pode apontar para dentro de nenhum diretório proibido (`storage/`,
      onde fica o banco real `athenai.db`);
    - se já existir: precisa ser diretório com permissão de escrita;
    - se não existir: o diretório pai precisa existir (ou ser criável acima
      dele) e ter permissão de escrita — nada é criado aqui, só verificado.
    """
    bruto = (caminho or "").strip()
    if not bruto:
        raise ValueError(
            "caminho do cofre vazio — informe um diretório "
            "(ex.: ~/Obsidian/MeuCofre)"
        )

    alvo = Path(bruto).expanduser()
    try:
        alvo = alvo.resolve()  # não exige existir; normaliza symlink/..
    except OSError:  # pragma: no cover - defesa
        alvo = Path(os.path.normpath(str(alvo)))

    for proibido in proibidos:
        try:
            raiz = Path(proibido).expanduser().resolve()
        except OSError:  # pragma: no cover - defesa
            continue
        if alvo == raiz or raiz in alvo.parents:
            raise ValueError(
                f"o cofre não pode ficar dentro de {raiz} — é ali que ficam o "
                "banco athenai.db e os dados internos do projeto; escolha "
                "outro diretório"
            )

    if alvo.exists():
        if not alvo.is_dir():
            raise ValueError(f"{alvo} já existe e não é um diretório")
        if not os.access(alvo, os.W_OK):
            raise ValueError(f"sem permissão de escrita em {alvo}")
        return alvo

    # Ainda não existe: o ancestor existente mais próximo precisa aceitar criação.
    ancestral = alvo.parent
    while not ancestral.exists() and ancestral != ancestral.parent:
        ancestral = ancestral.parent
    if not ancestral.is_dir():
        raise ValueError(f"não há diretório utilizável acima de {alvo}")
    if not os.access(ancestral, os.W_OK):
        raise ValueError(
            f"não é possível criar {alvo}: sem permissão de escrita em {ancestral}"
        )
    return alvo


def formatar_ultima_sync(momento: datetime | None) -> str:
    """`last_sync_at` para exibição: "nunca" quando ainda não sincronizou."""
    if momento is None:
        return "nunca"
    return momento.strftime("%d/%m/%Y %H:%M")
