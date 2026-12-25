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
import shlex
import shutil
import subprocess
import sys
import tempfile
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


# Binários que hospedam o agente de autenticação polkit (o que mostra o
# diálogo de senha do pkexec). Nomes por DE: GNOME/Cinnamon usam o agente
# gnome, MATE o mate, KDE o kde, LXDE/LXQt o lxpolkit; o GNOME também
# hospeda o agente dentro do gnome-shell.
_AGENTES_POLKIT = (
    "polkitd",
    "polkit-gnome-authentication-agent",
    "polkit-mate-authentication-agent",
    "polkit-kde-authentication-agent",
    "lxpolkit",
    "ukui-polkit",
    "deepin-polkit",
    "gnome-shell",
)


def _tem_agente_polkit() -> bool:
    """Detecta agente de autenticação polkit em execução.

    Sem agente, `pkexec` não tem como pedir senha e espera até o timeout
    (120 s) sem diálogo algum — na validação de uso real 13/12/2026 isso
    congelava a GUI em `bloco-encerrar` (Cinnamon sem agente rodando).
    Em caso de dúvida (não foi possível inspecionar o /proc), mantém o
    comportamento antigo (tentar pkexec).
    """
    import os

    try:
        entradas = os.listdir("/proc")
    except OSError:
        return True
    for pid in entradas:
        if not pid.isdigit():
            continue
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as arquivo:
                cmd = arquivo.read().replace(b"\0", b" ").decode("utf-8", "replace")
        except OSError:
            continue
        if any(agente in cmd for agente in _AGENTES_POLKIT):
            return True
    return False


def _executar_como_root(args: list[str], input_data: Optional[str] = None) -> subprocess.CompletedProcess:
    """Executa comando com pkexec/sudo, pedindo senha se necessário.

    Detecta falhas de permissão em múltiplos locales (PT/EN/FR/DE).
    Prefere pkexec quando DISPLAY está setado (ambiente gráfico),
    senão sudo no terminal. (Nunca `sudo -S`: o stdin carrega o payload
    — ex.: conteúdo do hosts para o `tee` — e seria lido como "senha".)
    """
    import os

    erros = []

    # Detecta se estamos em ambiente gráfico (para preferir pkexec)
    tem_display = bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))

    # Ordem de tentativas: em GUI tenta pkexec primeiro; em terminal tenta
    # sudo. Sem agente polkit rodando, pkexec só esperaria o timeout (120 s)
    # sem poder pedir senha — validação 13/12/2026 — então ele é pulado e o
    # sudo assume (no terminal pergunta a senha; em GUI sem tty falha rápido
    # com erro honesto em vez de travar).
    if tem_display and _tem_agente_polkit():
        wrappers = (
            (["pkexec"], 120),
            (["sudo", "-n"], 10),
            (["sudo"], 60),
        )
    elif tem_display:
        wrappers = (
            (["sudo", "-n"], 10),
            (["sudo"], 60),
        )
    else:
        wrappers = (
            (["sudo", "-n"], 10),
            (["sudo"], 60),
            (["pkexec"], 120),
        )

    # Mensagens de erro de permissão em múltiplos locales
    MSG_PERMISSAO = {
        "uma senha é necessária",
        "senha incorreta",
        "não autorizado",
        "permission denied",
        "not authorized",
        "authentication failure",
        "authentification échouée",
        "passwort erforderlich",
        "falsches passwort",
        "nicht autorisiert",
    }

    def _eh_erro_permissao(stderr: str) -> bool:
        stderr_lower = stderr.lower()
        return any(msg in stderr_lower for msg in MSG_PERMISSAO)

    for wrapper, timeout in wrappers:
        try:
            result = subprocess.run(
                [*wrapper, *args],
                capture_output=True,
                text=True,
                input=input_data,
                timeout=timeout,
            )
            if result.returncode == 0:
                return result
            erros.append(f"{wrapper[0]}: rc={result.returncode} {result.stderr.strip()[:200]}")
            # Se falhou por permissão, tenta próximo wrapper
            if _eh_erro_permissao(result.stderr):
                continue
            # Outro erro - retorna mesmo assim
            return result
        except FileNotFoundError:
            continue
        except subprocess.TimeoutExpired:
            erros.append(f"{wrapper[0]}: timeout ({timeout}s) — provavelmente aguardando senha")
            continue

    # Se chegou aqui, todas as tentativas falharam por permissão
    raise RequerRootError(
        f"Falha ao executar como root: {' '.join(args)}. Detalhes: {'; '.join(erros)}. "
        "Rode em um terminal com sudo disponível (senha em cache) ou use pkexec. "
        "Se estiver em interface gráfica, pkexec deve funcionar sem senha no terminal."
    )


def _delimitador_heredoc(conteudo: str) -> str:
    """Delimitador de heredoc que não colide com nenhuma linha do conteúdo."""
    linhas = set(conteudo.splitlines())
    delim = "ATHENAI_FOCO_EOF"
    i = 0
    while delim in linhas:
        i += 1
        delim = f"ATHENAI_FOCO_EOF_{i}"
    return delim


def _fragmento_escrita(destino: Path, conteudo: str, nome: str | None = None) -> str:
    """Trecho shell: `mkdir -p` + grava `conteudo` em `destino` via heredoc.

    Com `nome`, emite marcador ``ATHENAI_OK_<nome>``/``ATHENAI_FALHA_<nome>``
    no stdout para o chamador saber quais camadas tiveram sucesso — é o
    que permite agrupar hosts+navegadores num único pedido de senha.
    """
    if not conteudo.endswith("\n"):
        conteudo += "\n"
    delim = _delimitador_heredoc(conteudo)
    sufixo = f" && echo ATHENAI_OK_{nome} || echo ATHENAI_FALHA_{nome}" if nome else ""
    return (
        f"mkdir -p -- {shlex.quote(str(destino.parent))} 2>/dev/null\n"
        f"cat > {shlex.quote(str(destino))} <<'{delim}'{sufixo}\n"
        f"{conteudo}{delim}\n"
    )


def _fragmento_backup(destino: Path, backup: Path) -> str:
    """Trecho shell: copia `destino`→`backup` se origem existe e backup não."""
    q_destino = shlex.quote(str(destino))
    q_backup = shlex.quote(str(backup))
    return f"{{ [ -f {q_destino} ] && [ ! -f {q_backup} ]; }} && cp -- {q_destino} {q_backup} 2>/dev/null || true\n"


def _executar_script_root(script: str) -> subprocess.CompletedProcess:
    """Executa um script shell inteiro como root em UM pedido de senha.

    O script vai para um arquivo temporário executado por `/bin/sh`;
    o stdin fica livre (o payload viaja no heredoc, não no pipe).
    """
    fd, nome_tmp = tempfile.mkstemp(prefix="athenai-foco-", suffix=".sh")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as arq:
            arq.write(script)
        os.chmod(nome_tmp, 0o644)
        return _executar_como_root(["/bin/sh", nome_tmp])
    finally:
        try:
            os.unlink(nome_tmp)
        except OSError:
            pass


def _interpretar_marcadores(saida: str) -> set[str]:
    """Nomes das camadas com marcador ATHENAI_OK_<nome> na saída do script."""
    ok: set[str] = set()
    for linha in saida.splitlines():
        linha = linha.strip()
        if linha.startswith("ATHENAI_OK_"):
            ok.add(linha[len("ATHENAI_OK_"):])
    return ok


def _verificar_root() -> bool:
    """Verifica se já somos root."""
    return os.geteuid() == 0


# =============================================================================
# Camada 1: HostsBlocker — /etc/hosts
# =============================================================================

HOSTS_MARKER_INICIO = "# >>> ATHENAI-FOCO INICIO >>>"
HOSTS_MARKER_FIM = "# <<< ATHENAI-FOCO FIM <<<"
HOSTS_PATH = Path("/etc/hosts")


def _backup_dir() -> Path:
    """Diretório de backups: /var/lib/athenai/focus se escrevível, senão ~/.local/state."""
    preferido = Path("/var/lib/athenai/focus")
    try:
        preferido.mkdir(parents=True, exist_ok=True)
        # Testa escrita real (mkdir pode engolir permissão em alguns sistemas)
        teste = preferido / ".teste"
        teste.touch()
        teste.unlink()
        return preferido
    except (PermissionError, OSError):
        alternativo = Path.home() / ".local/state/athenai/focus"
        alternativo.mkdir(parents=True, exist_ok=True)
        return alternativo


HOSTS_BACKUP_PATH = _backup_dir() / "hosts.backup"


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
        """Adiciona ambas versões www e non-www para cada domínio, tratando URLs corretamente."""
        expandidos = set()
        for d in self.dominios:
            # Trata URLs: extrai apenas o domínio (ex: "https://www.youtube.com/" -> "youtube.com")
            if "://" in d:
                # Remove protocolo e caminho, mantendo apenas o domínio
                partes = d.split("://")
                if len(partes) > 1:
                    dominio_parcial = partes[1].split("/")[0]
                    expandidos.add(dominio_parcial)
                    if dominio_parcial.startswith("www."):
                        expandidos.add(dominio_parcial[4:])
                    else:
                        expandidos.add(f"www.{dominio_parcial}")
            else:
                # Domínio simples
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

    def _fazer_backup(self) -> None:
        """Backup do hosts original como usuário comum (leitura liberada).

        Cópia única: se o backup já existe, é o hosts pré-foco e
        não deve ser sobrescrito por um hosts já com o bloco AthenAI.
        """
        HOSTS_BACKUP_PATH.parent.mkdir(parents=True, exist_ok=True)
        if self._backup_feito or HOSTS_BACKUP_PATH.exists():
            return
        try:
            shutil.copy2(HOSTS_PATH, HOSTS_BACKUP_PATH)
            self._backup_feito = True
        except PermissionError:
            raise RequerRootError(f"Sem permissão para backup de {HOSTS_PATH}")
        except FileNotFoundError:
            pass

    def _escrever_hosts(self, conteudo: str) -> None:
        self._fazer_backup()
        result = _executar_script_root(_fragmento_escrita(HOSTS_PATH, conteudo))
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

    def _calcular_aplicar(self) -> str | None:
        """Novo conteúdo do hosts com o bloco atual, ou None sem domínios."""
        if not self.dominios:
            return None
        conteudo_limpo = self._remover_bloco_athenai(self._ler_hosts_atual())
        return conteudo_limpo.rstrip() + "\n\n" + self._gerar_bloco_novo()

    def _calcular_remover(self) -> str | None:
        """Hosts sem o bloco AthenAI, ou None se não há bloco."""
        conteudo_atual = self._ler_hosts_atual()
        if HOSTS_MARKER_INICIO not in conteudo_atual:
            return None
        return self._remover_bloco_athenai(conteudo_atual)

    def script_aplicar(self) -> str | None:
        """Fragmento shell (marcador `hosts`) para rodar junto às outras camadas."""
        conteudo = self._calcular_aplicar()
        if conteudo is None:
            return None
        self._fazer_backup()
        return _fragmento_escrita(HOSTS_PATH, conteudo, nome="hosts")

    def script_remover(self) -> str | None:
        """Fragmento shell de remoção (None = nada a fazer)."""
        conteudo = self._calcular_remover()
        if conteudo is None:
            return None
        return _fragmento_escrita(HOSTS_PATH, conteudo, nome="hosts")

    def aplicar(self) -> None:
        """Adiciona domínios ao /etc/hosts apontando para 0.0.0.0."""
        conteudo = self._calcular_aplicar()
        if conteudo is not None:
            self._escrever_hosts(conteudo)

    def remover(self) -> None:
        """Remove apenas o bloco do AthenAI, mantendo o resto do /etc/hosts."""
        conteudo = self._calcular_remover()
        if conteudo is not None:
            self._escrever_hosts(conteudo)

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
        nome = (proc_info.get("name") or "").lower()
        cmdline_list = proc_info.get("cmdline") or []
        cmdline = " ".join(cmdline_list).lower() if cmdline_list else ""

        # Verifica proteção
        if any(p in nome for p in PROCESSOS_PROTEGIDOS):
            return False
        if cmdline and any(p in cmdline for p in PROCESSOS_PROTEGIDOS):
            return False

        # Verifica match com nomes bloqueados
        for bloqueado in self.nomes_processos:
            if bloqueado in nome or (cmdline and bloqueado in cmdline):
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
FIREFOX_POLICY_FILE = FIREFOX_POLICY_DIR / "policies.json"  # Firefox lê APENAS policies.json
#: Arquivo que versões antigas escreviam por engano (o Firefox o ignora).
#: Material nosso esquecido na pasta — a remoção do foco limpa o legado.
FIREFOX_LEGACY_POLICY_FILE = FIREFOX_POLICY_DIR / "athenai-focus.json"

#: Assinatura da nossa chave DNSOverHTTPS (para a limpeza cirúrgica saber
#: que foi o AthenAI que desligou o DoH — e religar removendo a chave).
DNS_OVER_HTTPS_NOSSO = {"Enabled": False, "Locked": True}

# Backup dos arquivos originais (se existiam)
CHROME_BACKUP = _backup_dir() / "chrome-policy.backup.json"
FIREFOX_BACKUP = _backup_dir() / "firefox-policies.backup.json"  # backup do policies.json inteiro


@dataclass
class BrowserPolicyBlocker:
    """Gerencia políticas enterprise do Chrome e Firefox para bloquear URLs."""

    dominios: list[str]
    bloquear_chrome: bool = True
    bloquear_firefox: bool = True
    whitelist: list[str] = field(default_factory=list)

    def __post_init__(self):
        self.dominios = sorted(set(d.strip().lower() for d in self.dominios if d.strip()))
        self.whitelist = sorted(set(w.strip().lower() for w in self.whitelist if w.strip()))
        self._normalizar_dominios()

    def _normalizar_dominios(self) -> None:
        """Normaliza domínios tratando URLs corretamente."""
        dominios_normalizados = []
        for d in self.dominios:
            if "://" in d:
                # URL completa: extrai domínio
                partes = d.split("://")
                if len(partes) > 1:
                    dominio_parcial = partes[1].split("/")[0]
                    dominios_normalizados.append(dominio_parcial)
                else:
                    dominios_normalizados.append(d)
            else:
                dominios_normalizados.append(d)
        self.dominios = sorted(set(dominios_normalizados))

    def _gerar_politica_chrome(self) -> dict:
        """Gera política JSON para Chrome/Chromium."""
        # Converte domínios para padrões de URL blocking, sempre nas duas
        # formas (pelado + www.) — simétrico ao HostsBlocker e ao Firefox.
        # (Antes, entrada "www.youtube.com" gerava só "*://www.youtube.com/*"
        # e o domínio pelado escapava da policy do Chrome.)
        url_blocklist = []
        for d in self.dominios:
            base = d[4:] if d.startswith("www.") else d
            url_blocklist.append(f"*://{base}/*")
            url_blocklist.append(f"*://www.{base}/*")

        # Remove duplicatas preservando ordem
        url_blocklist = list(dict.fromkeys(url_blocklist))

        return {
            "URLBlocklist": url_blocklist,
            # Sem isto, o Secure DNS (DoH) do Chrome resolve pelo provedor
            # DoH ignorando /etc/hosts — a camada hosts vira inútil no
            # navegador (YouTube voltava com F5 mesmo bloqueado no hosts).
            "DnsOverHttpsMode": "off",
            "IncognitoModeAvailability": 1,  # Desabilita incógnito (opcional)
            "ExtensionInstallBlocklist": ["*"],  # Bloqueia instalação de extensões (opcional)
        }

    def _gerar_politica_firefox(self, whitelist: list[str] | None = None) -> dict:
        """Gera política JSON para Firefox (merge com existente).

        Firefox lê APENAS /etc/firefox/policies/policies.json.
        Fazemos merge preservando outras políticas existentes.
        """
        # Default: usa a whitelist da própria instância
        if whitelist is None:
            whitelist = self.whitelist
        blocked_sites = []
        for d in self.dominios:
            blocked_sites.append(d)
            if not d.startswith("www."):
                blocked_sites.append(f"www.{d}")
            else:
                # Se já tem www., adiciona também a versão non-www
                blocked_sites.append(d[4:])

        # Remove whitelist dos bloqueados
        if whitelist:
            whitelist_set = set(w.strip().lower() for w in whitelist if w.strip())
            blocked_sites = [s for s in blocked_sites if s not in whitelist_set]

        # Remove duplicatas preservando ordem
        blocked_sites = list(dict.fromkeys(blocked_sites))

        return {
            "policies": {
                # Sem isto, o TRR/DoH do Firefox (rollout ativo) resolve via
                # Cloudflare ignorando /etc/hosts — o hosts bloqueia na
                # primeira tentativa e o site volta no F5.
                "DNSOverHTTPS": {
                    "Enabled": False,
                    "Locked": True,
                },
                "WebsiteFilter": {
                    "Block": blocked_sites,
                    "Exceptions": whitelist if whitelist else []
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
        json_str = json.dumps(conteudo, indent=2, ensure_ascii=False)
        # mkdir + escrita num só pedido root (antes eram dois: mkdir e tee)
        result = _executar_script_root(_fragmento_escrita(path, json_str))
        if result.returncode != 0:
            raise BlockerError(f"Falha ao escrever {path} (requer root): {result.stderr}")

    def _ler_politica_existente(self, path: Path) -> dict | None:
        """Lê política existente (para merge no Firefox)."""
        try:
            if path.exists():
                return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            pass
        return None

    def _merge_politica_firefox(self, nova: dict, existente: dict | None) -> dict:
        """Merge da nova política Firefox com a existente, preservando outras chaves."""
        if not existente:
            return nova
        # Deep merge simples: preserva chaves de policies que não são WebsiteFilter
        merged = json.loads(json.dumps(existente))  # copy
        if "policies" not in merged:
            merged["policies"] = {}
        # Atualiza apenas WebsiteFilter, DisablePrivateBrowsing, ExtensionSettings
        merged["policies"].update(nova.get("policies", {}))
        return merged

    def _fazer_backup_se_existe(self, path: Path, backup_path: Path, navegador: str = "") -> None:
        if (
            path.exists()
            and not backup_path.exists()
            and not (navegador and self._parece_politica_athenai(path, navegador))
        ):
            backup_path.parent.mkdir(parents=True, exist_ok=True)
            try:
                # Destino é legível e o backup mora no diretório do usuário:
                # cópia comum dispensa root (e um pedido de senha a menos).
                shutil.copy2(path, backup_path)
                return
            except OSError:
                pass
            result = _executar_como_root(["cp", str(path), str(backup_path)])
            if result.returncode != 0:
                raise BlockerError(f"Falha no backup de {path}: {result.stderr}")

    def _remover_arquivo(self, path: Path) -> None:
        if path.exists():
            _executar_como_root(["rm", "-f", str(path)])

    def _restaurar_backup(self, path: Path, backup_path: Path) -> None:
        if backup_path.exists():
            _executar_como_root(["cp", str(backup_path), str(path)])
        else:
            self._remover_arquivo(path)

    def aplicar(self) -> dict[str, any]:
        """Aplica políticas de navegador. Retorna status por navegador."""
        if not self.dominios:
            return {"chrome": {"ok": True, "msg": "sem dominios"}, "firefox": {"ok": True, "msg": "sem dominios"}}

        resultados = {}

        if self.bloquear_chrome:
            try:
                self._fazer_backup_se_existe(CHROME_POLICY_FILE, CHROME_BACKUP, "chrome")
                self._escrever_arquivo_como_root(CHROME_POLICY_FILE, self._gerar_politica_chrome())
                resultados["chrome"] = {"ok": True, "arquivo": str(CHROME_POLICY_FILE), "precisa_reiniciar": True}
            except Exception as e:
                resultados["chrome"] = {"ok": False, "erro": str(e)}

        if self.bloquear_firefox:
            try:
                # Firefox: merge com política existente
                existente = self._ler_politica_existente(FIREFOX_POLICY_FILE)
                if existente:
                    self._fazer_backup_se_existe(FIREFOX_POLICY_FILE, FIREFOX_BACKUP, "firefox")
                nova = self._gerar_politica_firefox(self.whitelist)
                merged = self._merge_politica_firefox(nova, existente)
                self._escrever_arquivo_como_root(FIREFOX_POLICY_FILE, merged)
                resultados["firefox"] = {"ok": True, "arquivo": str(FIREFOX_POLICY_FILE), "precisa_reiniciar": True}
            except Exception as e:
                resultados["firefox"] = {"ok": False, "erro": str(e)}

        return resultados

    def _parece_politica_athenai(self, path: Path, navegador: str) -> bool:
        """True se o JSON em `path` já é política gerada pelo AthenAI.

        Evita dois erros simétricos: (a) fazer backup de um arquivo que
        já é nosso (a "restauração" recolocaria o bloqueio ao desativar)
        e (b) restaurar um backup assim capturado.
        """
        try:
            dados = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return False
        if navegador == "chrome":
            return "URLBlocklist" in dados and "ExtensionInstallBlocklist" in dados
        # firefox: WebsiteFilter bloqueando exatamente os nossos domínios,
        # ou a nossa mensagem característica em ExtensionSettings
        policies = dados.get("policies") or {}
        ext = (policies.get("ExtensionSettings") or {}).get("*") or {}
        if ext.get("blocked_install_message") == "Bloqueado pelo AthenAI Focus":
            return True
        wf = policies.get("WebsiteFilter") or {}
        bloqueados = {str(d).lower() for d in (wf.get("Block") or [])}
        nossos = set()
        for d in self.dominios:
            # Simétrico: entrada com www. também conta o pelado (senão a
            # limpeza deixava "youtube.com" órfão no policies.json).
            base = d.lower()[4:] if d.lower().startswith("www.") else d.lower()
            nossos.add(base)
            nossos.add(f"www.{base}")
        return bool(nossos) and nossos.issubset(bloqueados)

    def _limpar_politica_firefox(self) -> dict | None:
        """policies.json atual sem as chaves do AthenAI (None se não existe)."""
        dados = self._ler_politica_existente(FIREFOX_POLICY_FILE)
        if dados is None:
            return None
        limpo = json.loads(json.dumps(dados))
        policies = limpo.get("policies") or {}
        # Nosso desligamento do DoH sai junto (senão o foco "desativado"
        # deixaria o navegador sem DNS-sobre-HTTPS para sempre).
        if policies.get("DNSOverHTTPS") == DNS_OVER_HTTPS_NOSSO:
            policies.pop("DNSOverHTTPS", None)
        # Idem para o DisablePrivateBrowsing que nós ligamos (anti-bypass
        # durante o foco) — sem isto, a janela privada nunca mais abre.
        if policies.get("DisablePrivateBrowsing") is True:
            policies.pop("DisablePrivateBrowsing", None)
        wf = policies.get("WebsiteFilter") or {}
        block = [d for d in (wf.get("Block") or [])]
        nossos = set()
        for d in self.dominios:
            base = d.lower()[4:] if d.lower().startswith("www.") else d.lower()
            nossos.add(base)
            nossos.add(f"www.{base}")
        block = [d for d in block if str(d).lower() not in nossos]
        if block:
            wf["Block"] = block
            policies["WebsiteFilter"] = wf
        else:
            policies.pop("WebsiteFilter", None)
        ext = policies.get("ExtensionSettings") or {}
        if isinstance(ext, dict) and ext.get("*", {}).get("blocked_install_message") == "Bloqueado pelo AthenAI Focus":
            ext.pop("*", None)
            if ext:
                policies["ExtensionSettings"] = ext
            else:
                policies.pop("ExtensionSettings", None)
        limpo["policies"] = policies
        return limpo

    def scripts_aplicar(self) -> dict[str, str]:
        """Fragmentos shell por navegador (para UM pedido root no orquestrador)."""
        fragmentos: dict[str, str] = {}
        if not self.dominios:
            return fragmentos

        if self.bloquear_chrome:
            frag = ""
            if (
                CHROME_POLICY_FILE.exists()
                and not CHROME_BACKUP.exists()
                and not self._parece_politica_athenai(CHROME_POLICY_FILE, "chrome")
            ):
                CHROME_BACKUP.parent.mkdir(parents=True, exist_ok=True)
                frag += _fragmento_backup(CHROME_POLICY_FILE, CHROME_BACKUP)
            frag += _fragmento_escrita(
                CHROME_POLICY_FILE,
                json.dumps(self._gerar_politica_chrome(), indent=2, ensure_ascii=False),
                nome="chrome",
            )
            fragmentos["chrome"] = frag

        if self.bloquear_firefox:
            frag = ""
            existente = self._ler_politica_existente(FIREFOX_POLICY_FILE)
            if (
                existente
                and not FIREFOX_BACKUP.exists()
                and not self._parece_politica_athenai(FIREFOX_POLICY_FILE, "firefox")
            ):
                FIREFOX_BACKUP.parent.mkdir(parents=True, exist_ok=True)
                frag += _fragmento_backup(FIREFOX_POLICY_FILE, FIREFOX_BACKUP)
            merged = self._merge_politica_firefox(
                self._gerar_politica_firefox(self.whitelist), existente
            )
            frag += _fragmento_escrita(
                FIREFOX_POLICY_FILE,
                json.dumps(merged, indent=2, ensure_ascii=False),
                nome="firefox",
            )
            fragmentos["firefox"] = frag

        return fragmentos

    def scripts_remover(self) -> dict[str, str]:
        """Fragmentos shell de remoção/restauração por navegador.

        Chrome: o arquivo é exclusivamente nosso (`athenai-focus.json`) —
        remove, a menos que exista backup legítimo (pré-AthenAI).
        Firefox: restaura o backup pré-AthenAI se houver; senão limpa
        cirurgicamente as nossas chaves do `policies.json` atual.
        """
        fragmentos: dict[str, str] = {}

        if self.bloquear_chrome:
            q_destino = shlex.quote(str(CHROME_POLICY_FILE))
            if CHROME_BACKUP.exists() and not self._parece_politica_athenai(CHROME_BACKUP, "chrome"):
                q_backup = shlex.quote(str(CHROME_BACKUP))
                frag = f"cp -- {q_backup} {q_destino}"
            else:
                frag = f"rm -f -- {q_destino}"
            fragmentos["chrome"] = (
                frag + " && echo ATHENAI_OK_chrome || echo ATHENAI_FALHA_chrome\n"
            )

        if self.bloquear_firefox:
            if FIREFOX_BACKUP.exists() and not self._parece_politica_athenai(FIREFOX_BACKUP, "firefox"):
                q_destino = shlex.quote(str(FIREFOX_POLICY_FILE))
                q_backup = shlex.quote(str(FIREFOX_BACKUP))
                fragmentos["firefox"] = (
                    f"cp -- {q_backup} {q_destino}"
                    " && echo ATHENAI_OK_firefox || echo ATHENAI_FALHA_firefox\n"
                )
            else:
                limpo = self._limpar_politica_firefox()
                if limpo is not None:
                    fragmentos["firefox"] = _fragmento_escrita(
                        FIREFOX_POLICY_FILE,
                        json.dumps(limpo, indent=2, ensure_ascii=False),
                        nome="firefox",
                    )

            # Legado: versões antigas escreviam `athenai-focus.json` nesta
            # pasta (arquivo ignorado pelo Firefox, mas é material nosso).
            if FIREFOX_LEGACY_POLICY_FILE.exists() and self._parece_politica_athenai(
                FIREFOX_LEGACY_POLICY_FILE, "firefox"
            ):
                q_legado = shlex.quote(str(FIREFOX_LEGACY_POLICY_FILE))
                frag_legado = f"rm -f -- {q_legado}\n"
                if "firefox" in fragmentos:
                    fragmentos["firefox"] += frag_legado
                else:
                    fragmentos["firefox"] = frag_legado + "echo ATHENAI_OK_firefox\n"

        return fragmentos

    def remover(self) -> dict[str, any]:
        """Remove políticas do AthenAI, restaurando backups se existirem."""
        fragmentos = self.scripts_remover()
        if not fragmentos:
            return {}
        try:
            resultado = _executar_script_root("".join(fragmentos.values()))
        except RequerRootError as e:
            return {nome: {"ok": False, "erro": str(e)} for nome in fragmentos}
        ok = _interpretar_marcadores(resultado.stdout)
        return {
            nome: (
                {"ok": True, "precisa_reiniciar": True}
                if nome in ok
                else {"ok": False, "erro": resultado.stderr.strip() or "falha ao remover política"}
            )
            for nome in fragmentos
        }


# =============================================================================
# Orquestrador Principal: FocusBlocker
# =============================================================================


@dataclass
class FocusBlocker:
    """Orquestra as 3 camadas de bloqueio a partir de um FocusProfile."""

    perfil: FocusProfile
    whitelist: list[str] = field(default_factory=list)
    _hosts: Optional[HostsBlocker] = field(default=None, init=False)
    _processos: Optional[ProcessBlocker] = field(default=None, init=False)
    _navegadores: Optional[BrowserPolicyBlocker] = field(default=None, init=False)
    _aplicado: bool = field(default=False, init=False)

    def __post_init__(self):
        self._hosts = HostsBlocker(self.perfil.dominios)
        # ProcessBlocker exige psutil: sem a dependência, a camada fica
        # indisponível (reportada como tal) em vez de derrubar a ativação.
        try:
            self._processos = ProcessBlocker(self.perfil.processos)
        except DependenciaFaltandoError:
            self._processos = None
        self._navegadores = BrowserPolicyBlocker(
            dominios=self.perfil.dominios,
            bloquear_chrome=self.perfil.bloquear_chrome,
            bloquear_firefox=self.perfil.bloquear_firefox,
            whitelist=self.whitelist,
        )

    def _executar_fragmentos(
        self, fragmentos: list[tuple[str, str]]
    ) -> tuple[set[str], RequerRootError | None, subprocess.CompletedProcess | None]:
        """Roda os fragmentos root das camadas num ÚNICO pedido de senha.

        Retorna (camadas_ok, erro_root, resultado). Cada fragmento emite
        seu marcador ATHENAI_OK_<nome> somente se a escrita sucedeu.
        """
        script = "".join(f if f.endswith("\n") else f + "\n" for _, f in fragmentos)
        try:
            resultado = _executar_script_root(script)
        except RequerRootError as e:
            return set(), e, None
        return _interpretar_marcadores(resultado.stdout), None, resultado

    @staticmethod
    def _erro_camada(
        nome: str, exc: RequerRootError | None, resultado: subprocess.CompletedProcess | None
    ) -> dict[str, any]:
        if exc is not None:
            return {"ok": False, "erro": "requer_root", "msg": str(exc), "precisa_reiniciar": False}
        msg = (resultado.stderr.strip() if resultado else "") or f"falha ao aplicar {nome}"
        return {"ok": False, "erro": "erro_interno", "msg": msg, "precisa_reiniciar": False}

    def aplicar(self) -> dict[str, any]:
        """Aplica todas as camadas de bloqueio. Retorna status detalhado de cada uma.

        Hosts e políticas são escritos num único script root (um pedido
        de senha por ativação); processos não precisam de root.
        """
        if self._aplicado:
            return {"status": "ja_aplicado"}

        resultados: dict[str, any] = {}

        # 1. Processos (sem root: mata os que já estão rodando)
        try:
            if self._processos is None:
                raise DependenciaFaltandoError(
                    "psutil não instalado — camada de processos indisponível"
                )
            mortos = self._processos.matar_processos()
            resultados["processos"] = {"ok": True, "pids_mortos": mortos, "count": len(mortos), "precisa_reiniciar": False}
        except DependenciaFaltandoError as e:
            resultados["processos"] = {"ok": False, "erro": "dependencia", "msg": str(e), "precisa_reiniciar": False}
        except Exception as e:
            resultados["processos"] = {"ok": False, "erro": "erro_interno", "msg": str(e), "precisa_reiniciar": False}

        # 2+3. Hosts + navegadores: fragmentos num só script root
        fragmentos: list[tuple[str, str]] = []
        try:
            frag_hosts = self._hosts.script_aplicar()
        except Exception as e:  # ex.: backup sem permissão de leitura
            frag_hosts = None
            resultados["hosts"] = {"ok": False, "erro": "erro_interno", "msg": str(e), "precisa_reiniciar": False}
        if frag_hosts:
            fragmentos.append(("hosts", frag_hosts))
        frag_nav = self._navegadores.scripts_aplicar()
        for nome in ("chrome", "firefox"):
            if nome in frag_nav:
                fragmentos.append((nome, frag_nav[nome]))

        if fragmentos:
            ok, exc, resultado = self._executar_fragmentos(fragmentos)
            if frag_hosts:
                resultados["hosts"] = (
                    {"ok": True, "dominios": len(self.perfil.dominios), "precisa_reiniciar": False}
                    if "hosts" in ok
                    else self._erro_camada("hosts", exc, resultado)
                )
        if "hosts" not in resultados:
            resultados["hosts"] = {"ok": True, "dominios": len(self.perfil.dominios), "precisa_reiniciar": False}

        if not self.perfil.dominios:
            detalhes = {
                "chrome": {"ok": True, "msg": "sem dominios"},
                "firefox": {"ok": True, "msg": "sem dominios"},
            }
        else:
            arquivo = {"chrome": CHROME_POLICY_FILE, "firefox": FIREFOX_POLICY_FILE}
            detalhes = {}
            for nome in ("chrome", "firefox"):
                if nome not in frag_nav:
                    continue
                if nome in ok:
                    detalhes[nome] = {"ok": True, "arquivo": str(arquivo[nome]), "precisa_reiniciar": True}
                else:
                    detalhes[nome] = self._erro_camada(nome, exc, resultado)
        resultados["navegadores"] = {
            "ok": all(v.get("ok") for v in detalhes.values()) if detalhes else True,
            "detalhes": detalhes,
            "precisa_reiniciar": any(v.get("precisa_reiniciar") for v in detalhes.values() if isinstance(v, dict)),
        }

        self._aplicado = True
        return resultados

    def remover(self) -> dict[str, any]:
        """Remove todas as camadas de bloqueio (restaura estado).

        Idempotente e independente de `aplicar()`: ativar e desativar
        acontecem em processos separados (CLI/GUI), então a flag `_aplicado`
        não sobrevive entre chamadas — remover sem aplicar antes é no-op
        seguro (HostsBlocker só escreve se o marcador existe; políticas
        inexistentes não têm backup a restaurar).
        """
        resultados: dict[str, any] = {"processos": {"ok": True, "nota": "processos_mortos_nao_sao_restaurados", "precisa_reiniciar": False}}

        fragmentos: list[tuple[str, str]] = []
        try:
            frag_hosts = self._hosts.script_remover()
        except Exception as e:
            frag_hosts = None
            resultados["hosts"] = {"ok": False, "msg": str(e), "precisa_reiniciar": False}
        if frag_hosts:
            fragmentos.append(("hosts", frag_hosts))
        frag_nav = self._navegadores.scripts_remover()
        for nome in ("chrome", "firefox"):
            if nome in frag_nav:
                fragmentos.append((nome, frag_nav[nome]))

        if fragmentos:
            ok, exc, resultado = self._executar_fragmentos(fragmentos)
            if frag_hosts:
                resultados["hosts"] = (
                    {"ok": True, "precisa_reiniciar": False}
                    if "hosts" in ok
                    else {**self._erro_camada("hosts", exc, resultado)}
                )
            detalhes = {
                nome: (
                    {"ok": True, "precisa_reiniciar": True}
                    if nome in ok
                    else self._erro_camada(nome, exc, resultado)
                )
                for nome in frag_nav
            }
            resultados["navegadores"] = {
                "ok": all(v.get("ok") for v in detalhes.values()) if detalhes else True,
                "detalhes": detalhes,
                "precisa_reiniciar": any(v.get("precisa_reiniciar") for v in detalhes.values() if isinstance(v, dict)),
            }
        if "hosts" not in resultados:
            resultados["hosts"] = {"ok": True, "precisa_reiniciar": False}
        if "navegadores" not in resultados:
            resultados["navegadores"] = {"ok": True, "detalhes": {}, "precisa_reiniciar": False}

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
            if self._processos is None:
                raise DependenciaFaltandoError(
                    "psutil não instalado — camada de processos indisponível"
                )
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
            "whitelist": self.whitelist,
        }