"""Módulo de bloqueio (Blocker) — 3 camadas de execução inspiradas no open-turkey.

Camadas:
1. HostsBlocker    → /etc/hosts (DNS local)
2. ProcessBlocker  → Mata processos por nome (psutil)
3. BrowserPolicyBlocker → Políticas enterprise Chrome/Firefox

Uso:
    blocker = FocusBlocker(perfil)
    blocker.aplicar()   # Ativa todas as camadas
    blocker.remover()   # Remove todas as camadas (restaura estado original)
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

try:
    import psutil
except ImportError:  # pragma: no cover - dependência opcional mas esperada
    psutil = None  # type: ignore

from athenai.focus.models import FocusProfile


# =============================================================================
# Utilitários e Exceções
# =============================================================================


class BlockerError(Exception):
    """Erro base do blocker."""
    pass


class RequerRootError(BlockerError):
    """Operação requer privilégios de root/sudo."""
    pass


class DependenciaFaltandoError(BlockerError):
    """Dependência de sistema não encontrada."""
    pass


def _executar_como_root(args: list[str], input_data: Optional[str] = None) -> subprocess.CompletedProcess:
    """Executa comando com pkexec/sudo, pedindo senha se necessário."""
    # Tenta pkexec primeiro (mais comum em desktops Linux modernos)
    for wrapper in (["pkexec"], ["sudo", "-n"], ["sudo"]):
        try:
            result = subprocess.run(
                [*wrapper, *args],
                capture_output=True,
                text=True,
                input=input_data,
                timeout=30,
            )
            if result.returncode == 0:
                return result
            # Se falhou por permissão, tenta próximo wrapper
            if "permission denied" in result.stderr.lower() or "not authorized" in result.stderr.lower():
                continue
            # Outro erro - retorna mesmo assim
            return result
        except FileNotFoundError:
            continue
        except subprocess.TimeoutExpired:
            raise BlockerError(f"Timeout executando: {' '.join(args)}")

    raise RequerRootError(
        f"Falha ao executar como root: {' '.join(args)}. "
        "Configure sudo sem senha para estes comandos ou use pkexec."
    )


def _verificar_root() -> bool:
    """Verifica se já somos root."""
    return os.geteuid() == 0


# =============================================================================
# Camada 1: HostsBlocker — /etc/hosts
# =============================================================================

HOSTS_MARKER_INICIO = "# >>> ATHENAI-FOCO INICIO >>>"
HOSTS_MARKER_FIM = "# <<< ATHENAI-FOCO FIM <<<"
HOSTS_PATH = Path("/etc/hosts")
HOSTS_BACKUP_PATH = Path("/var/lib/athenai/focus/hosts.backup")


@dataclass
class HostsBlocker:
    """Gerencia entradas em /etc/hosts para bloquear domínios via DNS local."""

    dominios: list[str]
    _backup_feito: bool = field(default=False, init=False)

    def __post_init__(self):
        # Filtra domínios válidos e normaliza
        self.dominios = sorted(set(d.strip().lower() for d in self.dominios if d.strip()))
        # Remove duplicatas de www vs non-www
        self._normalizar_dominios()

    def _normalizar_dominios(self) -> None:
        """Adiciona ambas versões www e non-www para cada domínio."""
        expandidos = set()
        for d in self.dominios:
            expandidos.add(d)
            if d.startswith("www."):
                expandidos.add(d[4:])
            else:
                expandidos.add(f"www.{d}")
        self.dominios = sorted(expandidos)

    def _ler_hosts_atual(self) -> str:
        try:
            return HOSTS_PATH.read_text(encoding="utf-8")
        except FileNotFoundError:
            return ""
        except PermissionError:
            raise RequerRootError(f"Sem permissão para ler {HOSTS_PATH}")

    def _escrever_hosts(self, conteudo: str) -> None:
        # Garante diretório de backup
        HOSTS_BACKUP_PATH.parent.mkdir(parents=True, exist_ok=True)

        if not self._backup_feito:
            # Faz backup uma única vez
            try:
                shutil.copy2(HOSTS_PATH, HOSTS_BACKUP_PATH)
                self._backup_feito = True
            except PermissionError:
                raise RequerRootError(f"Sem permissão para backup de {HOSTS_PATH}")

        # Escreve via tee com sudo
        result = _executar_como_root(["tee", str(HOSTS_PATH)], input_data=conteudo)
        if result.returncode != 0:
            raise BlockerError(f"Falha ao escrever {HOSTS_PATH}: {result.stderr}")

    def _gerar_bloco_novo(self) -> str:
        linhas = [HOSTS_MARKER_INICIO]
        for dominio in self.dominios:
            linhas.append(f"0.0.0.0 {dominio}")
        linhas.append(HOSTS_MARKER_FIM)
        return "\n".join(linhas) + "\n"

    def _remover_bloco_athenai(self, conteudo: str) -> str:
        """Remove qualquer bloco anterior do AthenAI do conteúdo."""
        linhas = conteudo.splitlines()
        resultado = []
        dentro = False
        for linha in linhas:
            if HOSTS_MARKER_INICIO in linha:
                dentro = True
                continue
            if HOSTS_MARKER_FIM in linha:
                dentro = False
                continue
            if not dentro:
                resultado.append(linha)
        return "\n".join(resultado).rstrip() + "\n"

    def aplicar(self) -> None:
        """Adiciona domínios ao /etc/hosts apontando para 0.0.0.0."""
        if not self.dominios:
            return

        conteudo_atual = self._ler_hosts_atual()
        # Remove bloco antigo se existir
        conteudo_limpo = self._remover_bloco_athenai(conteudo_atual)
        # Adiciona novo bloco
        novo_conteudo = conteudo_limpo.rstrip() + "\n\n" + self._gerar_bloco_novo()
        self._escrever_hosts(novo_conteudo)

    def remover(self) -> None:
        """Remove apenas o bloco do AthenAI, mantendo o resto do /etc/hosts."""
        conteudo_atual = self._ler_hosts_atual()
        if HOSTS_MARKER_INICIO not in conteudo_atual:
            return  # Nada a fazer
        conteudo_limpo = self._remover_bloco_athenai(conteudo_atual)
        self._escrever_hosts(conteudo_limpo)

    def restaurar_backup(self) -> None:
        """Restaura o backup original do /etc/hosts (se existir)."""
        if HOSTS_BACKUP_PATH.exists():
            _executar_como_root(["cp", str(HOSTS_BACKUP_PATH), str(HOSTS_PATH)])


# =============================================================================
# Camada 2: ProcessBlocker — Mata processos por nome
# =============================================================================

# Processos críticos que NUNCA devem ser mortos (proteção de segurança)
PROCESSOS_PROTEGIDOS = {
    "systemd", "init", "kernel", "kthreadd", "ssh", "sshd",
    "dbus", "networkmanager", "polkitd", "systemd-logind",
    "gnome-shell", "kwin", "plasmashell", "xorg", "wayland",
    "pipewire", "pulseaudio", "udisksd", "upowerd",
    "thermald", "irqbalance", "cron", "rsyslog",
    "python", "python3",  # Evita matar o próprio AthenAI
}


@dataclass
class ProcessBlocker:
    """Monitora e mata processos cujos nomes correspondem à lista de bloqueio."""

    nomes_processos: list[str]
    _pids_mortos: list[int] = field(default_factory=list, init=False)

    def __post_init__(self):
        if psutil is None:
            raise DependenciaFaltandoError("psutil não instalado. Execute: pip install psutil")

        self.nomes_processos = sorted(set(
            n.strip().lower() for n in self.nomes_processos if n.strip()
        ))

    def _deve_matar(self, proc_info: dict) -> bool:
        """Verifica se o processo deve ser morto (não está protegido)."""
        nome = proc_info.get("name", "").lower()
        cmdline = " ".join(proc_info.get("cmdline", [])).lower()

        # Verifica proteção
        if any(p in nome for p in PROCESSOS_PROTEGIDOS):
            return False
        if any(p in cmdline for p in PROCESSOS_PROTEGIDOS):
            return False

        # Verifica match com nomes bloqueados
        for bloqueado in self.nomes_processos:
            if bloqueado in nome or bloqueado in cmdline:
                return True
        return False

    def listar_processos_bloqueados(self) -> list[dict]:
        """Lista processos que correspondem aos nomes bloqueados (sem matar)."""
        if psutil is None:
            return []

        encontrados = []
        for proc in psutil.process_iter(["pid", "name", "cmdline", "username"]):
            try:
                info = proc.info
                if info and self._deve_matar(info):
                    encontrados.append({
                        "pid": info["pid"],
                        "nome": info["name"],
                        "cmdline": info.get("cmdline", []),
                        "usuario": info.get("username"),
                    })
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        return encontrados

    def matar_processos(self) -> list[int]:
        """Mata todos os processos correspondentes. Retorna lista de PIDs mortos."""
        if psutil is None:
            return []

        mortos = []
        for proc in psutil.process_iter(["pid", "name", "cmdline"]):
            try:
                info = proc.info
                if info and self._deve_matar(info):
                    pid = info["pid"]
                    p = psutil.Process(pid)
                    p.terminate()
                    # Aguarda um pouco
                    try:
                        p.wait(timeout=3)
                    except psutil.TimeoutExpired:
                        p.kill()  # Force kill se não respondeu ao terminate
                    mortos.append(pid)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        self._pids_mortos.extend(mortos)
        return mortos

    def verificar_e_matar(self) -> list[int]:
        """Verifica e mata processos bloqueados (para uso no daemon)."""
        return self.matar_processos()


# =============================================================================
# Camada 3: BrowserPolicyBlocker — Políticas Enterprise
# =============================================================================

CHROME_POLICY_DIR = Path("/etc/opt/chrome/policies/managed")
CHROME_POLICY_FILE = CHROME_POLICY_DIR / "athenai-focus.json"

FIREFOX_POLICY_DIR = Path("/etc/firefox/policies")
FIREFOX_POLICY_FILE = FIREFOX_POLICY_DIR / "athenai-focus.json"

# Backup dos arquivos originais (se existiam)
CHROME_BACKUP = Path("/var/lib/athenai/focus/chrome-policy.backup.json")
FIREFOX_BACKUP = Path("/var/lib/athenai/focus/firefox-policy.backup.json")


@dataclass
class BrowserPolicyBlocker:
    """Gerencia políticas enterprise do Chrome e Firefox para bloquear URLs."""

    dominios: list[str]
    bloquear_chrome: bool = True
    bloquear_firefox: bool = True

    def __post_init__(self):
        self.dominios = sorted(set(d.strip().lower() for d in self.dominios if d.strip()))

    def _gerar_politica_chrome(self) -> dict:
        """Gera política JSON para Chrome/Chromium."""
        # Converte domínios para padrões de URL blocking
        url_blocklist = []
        for d in self.dominios:
            url_blocklist.append(f"*://{d}/*")
            url_blocklist.append(f"*://www.{d}/*")
            if not d.startswith("www."):
                url_blocklist.append(f"*://{d}/*")

        return {
            "URLBlocklist": url_blocklist,
            "IncognitoModeAvailability": 1,  # Desabilita incógnito (opcional)
            "ExtensionInstallBlocklist": ["*"],  # Bloqueia instalação de extensões (opcional)
        }

    def _gerar_politica_firefox(self) -> dict:
        """Gera política JSON para Firefox."""
        # Firefox usa formato diferente: WebsiteFilter
        blocked_sites = []
        for d in self.dominios:
            blocked_sites.append(d)
            if not d.startswith("www."):
                blocked_sites.append(f"www.{d}")

        return {
            "policies": {
                "WebsiteFilter": {
                    "Block": blocked_sites,
                    "Exceptions": []  # Poderia adicionar whitelist aqui
                },
                "DisablePrivateBrowsing": True,
                "ExtensionSettings": {
                    "*": {
                        "blocked_install_message": "Bloqueado pelo AthenAI Focus"
                    }
                }
            }
        }

    def _escrever_arquivo_como_root(self, path: Path, conteudo: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        json_str = json.dumps(conteudo, indent=2, ensure_ascii=False)
        result = _executar_como_root(["tee", str(path)], input_data=json_str)
        if result.returncode != 0:
            raise BlockerError(f"Falha ao escrever {path}: {result.stderr}")

    def _fazer_backup_se_existe(self, path: Path, backup_path: Path) -> None:
        if path.exists() and not backup_path.exists():
            backup_path.parent.mkdir(parents=True, exist_ok=True)
            _executar_como_root(["cp", str(path), str(backup_path)])

    def _remover_arquivo(self, path: Path) -> None:
        if path.exists():
            _executar_como_root(["rm", "-f", str(path)])

    def _restaurar_backup(self, path: Path, backup_path: Path) -> None:
        if backup_path.exists():
            _executar_como_root(["cp", str(backup_path), str(path)])
        else:
            self._remover_arquivo(path)

    def aplicar(self) -> None:
        """Aplica políticas de navegador."""
        if not self.dominios:
            return

        if self.bloquear_chrome:
            self._fazer_backup_se_existe(CHROME_POLICY_FILE, CHROME_BACKUP)
            self._escrever_arquivo_como_root(CHROME_POLICY_FILE, self._gerar_politica_chrome())

        if self.bloquear_firefox:
            self._fazer_backup_se_existe(FIREFOX_POLICY_FILE, FIREFOX_BACKUP)
            self._escrever_arquivo_como_root(FIREFOX_POLICY_FILE, self._gerar_politica_firefox())

    def remover(self) -> None:
        """Remove políticas do AthenAI, restaurando backups se existirem."""
        if self.bloquear_chrome:
            self._restaurar_backup(CHROME_POLICY_FILE, CHROME_BACKUP)
        if self.bloquear_firefox:
            self._restaurar_backup(FIREFOX_POLICY_FILE, FIREFOX_BACKUP)


# =============================================================================
# Orquestrador Principal: FocusBlocker
# =============================================================================


@dataclass
class FocusBlocker:
    """Orquestra as 3 camadas de bloqueio a partir de um FocusProfile."""

    perfil: FocusProfile
    _hosts: Optional[HostsBlocker] = field(default=None, init=False)
    _processos: Optional[ProcessBlocker] = field(default=None, init=False)
    _navegadores: Optional[BrowserPolicyBlocker] = field(default=None, init=False)
    _aplicado: bool = field(default=False, init=False)

    def __post_init__(self):
        self._hosts = HostsBlocker(self.perfil.dominios)
        self._processos = ProcessBlocker(self.perfil.processos)
        self._navegadores = BrowserPolicyBlocker(
            dominios=self.perfil.dominios,
            bloquear_chrome=self.perfil.bloquear_chrome,
            bloquear_firefox=self.perfil.bloquear_firefox,
        )

    def aplicar(self) -> dict[str, any]:
        """Aplica todas as camadas de bloqueio. Retorna status de cada uma."""
        if self._aplicado:
            return {"status": "ja_aplicado"}

        resultados = {}

        # 1. Hosts
        try:
            self._hosts.aplicar()
            resultados["hosts"] = {"ok": True, "dominios": len(self.perfil.dominios)}
        except RequerRootError as e:
            resultados["hosts"] = {"ok": False, "erro": "requer_root", "msg": str(e)}
        except Exception as e:
            resultados["hosts"] = {"ok": False, "erro": "erro_interno", "msg": str(e)}

        # 2. Processos (mata os que já estão rodando)
        try:
            mortos = self._processos.matar_processos()
            resultados["processos"] = {"ok": True, "pids_mortos": mortos, "count": len(mortos)}
        except DependenciaFaltandoError as e:
            resultados["processos"] = {"ok": False, "erro": "dependencia", "msg": str(e)}
        except Exception as e:
            resultados["processos"] = {"ok": False, "erro": "erro_interno", "msg": str(e)}

        # 3. Navegadores
        try:
            self._navegadores.aplicar()
            resultados["navegadores"] = {"ok": True, "chrome": self.perfil.bloquear_chrome, "firefox": self.perfil.bloquear_firefox}
        except RequerRootError as e:
            resultados["navegadores"] = {"ok": False, "erro": "requer_root", "msg": str(e)}
        except Exception as e:
            resultados["navegadores"] = {"ok": False, "erro": "erro_interno", "msg": str(e)}

        self._aplicado = True
        return resultados

    def remover(self) -> dict[str, any]:
        """Remove todas as camadas de bloqueio (restaura estado)."""
        if not self._aplicado:
            return {"status": "nao_aplicado"}

        resultados = {}

        # 1. Hosts
        try:
            self._hosts.remover()
            resultados["hosts"] = {"ok": True}
        except Exception as e:
            resultados["hosts"] = {"ok": False, "msg": str(e)}

        # 2. Processos (não "desmata" - apenas para de monitorar)
        resultados["processos"] = {"ok": True, "nota": "processos_mortos_nao_sao_restaurados"}

        # 3. Navegadores
        try:
            self._navegadores.remover()
            resultados["navegadores"] = {"ok": True}
        except Exception as e:
            resultados["navegadores"] = {"ok": False, "msg": str(e)}

        self._aplicado = False
        return resultados

    def verificar_e_reaplicar(self) -> dict[str, any]:
        """Verifica se as camadas ainda estão ativas e reaplica se necessário (para daemon)."""
        resultados = {}

        # Hosts: verifica se marcadores existem
        try:
            conteudo = HOSTS_PATH.read_text(encoding="utf-8")
            if HOSTS_MARKER_INICIO not in conteudo:
                self._hosts.aplicar()
                resultados["hosts"] = {"reaplicado": True}
            else:
                resultados["hosts"] = {"ok": True}
        except Exception as e:
            resultados["hosts"] = {"erro": str(e)}

        # Processos: mata novos que apareceram
        try:
            mortos = self._processos.verificar_e_matar()
            resultados["processos"] = {"verificado": True, "novos_mortos": len(mortos)}
        except Exception as e:
            resultados["processos"] = {"erro": str(e)}

        # Navegadores: verifica se arquivos existem
        try:
            chrome_ok = CHROME_POLICY_FILE.exists() if self.perfil.bloquear_chrome else True
            firefox_ok = FIREFOX_POLICY_FILE.exists() if self.perfil.bloquear_firefox else True
            if not chrome_ok or not firefox_ok:
                self._navegadores.aplicar()
                resultados["navegadores"] = {"reaplicado": True}
            else:
                resultados["navegadores"] = {"ok": True}
        except Exception as e:
            resultados["navegadores"] = {"erro": str(e)}

        return resultados

    def status(self) -> dict[str, any]:
        """Retorna status atual de cada camada."""
        return {
            "perfil": self.perfil.nome,
            "dominios": len(self.perfil.dominios),
            "processos": len(self.perfil.processos),
            "hosts_ativo": HOSTS_MARKER_INICIO in HOSTS_PATH.read_text(encoding="utf-8") if HOSTS_PATH.exists() else False,
            "chrome_policy_ativo": CHROME_POLICY_FILE.exists(),
            "firefox_policy_ativo": FIREFOX_POLICY_FILE.exists(),
            "aplicado": self._aplicado,
        }