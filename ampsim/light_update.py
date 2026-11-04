"""Atualização leve: troca só o código e as capturas, sem rodar o instalador inteiro.

O AmpSim instalado guarda o próprio código em arquivos soltos (_internal\\ampsim) e quase nada do resto muda
entre versões. Cada instalação traz a "base" (base_id.txt): uma impressão digital de tudo que o pacote leve
NÃO traz (AmpSim.exe, bibliotecas, Qt, timbres) e dos módulos que o PyInstaller colocou dentro do .exe. O
pacote leve só vale para a mesma base; se uma versão nova muda bibliotecas ou passa a importar um módulo que
não veio no .exe, a base muda e o computador usa o instalador completo.

Ao reiniciar, AmpSim.exe --aplicar-atualizacao espera o AmpSim fechar e troca só os arquivos diferentes (os
iguais mantêm a data, então o Numba não recompila o que não mudou). Depois roda o autoteste: se falhar, tudo
volta como estava e a próxima tentativa usa o instalador completo. Se a energia cair no meio, a próxima
abertura desfaz a troca (em-andamento.json).
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path, PurePosixPath

from . import updater

LIGHT_DIRS = ("ampsim/", "assets/", "third_party/nam_models/")      # relativo a _internal
LIGHT_FILES = ("third_party/LEIA-ME.txt", "LICENSE", "CREDITS.md")
REMOVABLE = "ampsim/"                 # só aqui some o que a versão nova não tem
SKIP_SUFFIXES = (".pyc", ".nbi", ".nbc")
DERIVED = ("base_library.zip", updater.BASE_FILE)    # gerados na montagem, a partir do que já entra na conta
WORK_DIR = "_atualizacao"
NEW_DIR = "nova"
OLD_DIR = "antiga"
MARKER = "em-andamento.json"
MANIFEST = "manifesto.json"
PAYLOAD = "arquivos/"
SELFTEST_TIMEOUT = 600
UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\{6B1C2E4A-8F3D-4A57-9C1E-3A5D7F9B2C41}_is1"


def is_light(rel):
    """Este arquivo (caminho com / a partir de _internal) vem no pacote leve?"""
    if "__pycache__" in rel.split("/") or rel.endswith(SKIP_SUFFIXES):
        return False
    return rel in LIGHT_FILES or rel.startswith(LIGHT_DIRS)


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def _walk(root):
    root = Path(root)
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())


def fingerprint(root, code_hash):
    """A "base": muda quando muda qualquer coisa que o pacote leve não consegue trazer."""
    h = hashlib.sha256(code_hash.encode())
    for rel in _walk(root):
        if not is_light(rel) and rel not in DERIVED and not rel.startswith(WORK_DIR + "/"):
            h.update(f"{rel}:{_sha(Path(root) / rel)}\n".encode())
    return h.hexdigest()[:12]


def build_package(root, out_dir, version, extra=None):
    """Monta o pacote leve a partir da pasta _internal. `extra` troca ou acrescenta arquivos (testes). -> caminho"""
    root, out_dir = Path(root), Path(out_dir)
    base = updater.installed_base(root)
    if not base:
        raise RuntimeError(f"sem {updater.BASE_FILE} em {root}")
    files = {rel: (root / rel).read_bytes() for rel in _walk(root) if is_light(rel)}
    files.update(extra or {})
    manifest = dict(version=version, base=base, files={r: hashlib.sha256(d).hexdigest() for r, d in files.items()})
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{updater.LIGHT_PREFIX}{version}-{base}.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        zf.writestr(MANIFEST, json.dumps(manifest, indent=1))
        for rel, data in files.items():
            zf.writestr(PAYLOAD + rel, data)
    return path


def _refusal(manifest, root):
    """Por que este pacote não serve para esta instalação ("" = serve)."""
    if manifest.get("base") != updater.installed_base(root):
        return "o pacote é de outra base (bibliotecas diferentes)"
    for rel in manifest.get("files", {}):
        parts = PurePosixPath(rel).parts
        if ".." in parts or "\\" in rel or ":" in rel or rel.startswith("/") or not is_light(rel):
            return f"caminho não permitido no pacote: {rel}"
    return "" if manifest.get("files") else "pacote vazio"


def _extract(zf, manifest, dest):
    for rel, sha in manifest["files"].items():
        data = zf.read(PAYLOAD + rel)
        if hashlib.sha256(data).hexdigest() != sha:
            raise ValueError(f"arquivo do pacote não confere: {rel}")
        path = dest / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def _plan(manifest, root):
    files = manifest["files"]
    changed, added = [], []
    for rel, sha in files.items():
        path = root / rel
        if not path.exists():
            added.append(rel)
        elif _sha(path) != sha:
            changed.append(rel)
    removed = [rel for rel in _walk(root / REMOVABLE) if is_light(REMOVABLE + rel) and REMOVABLE + rel not in files]
    return dict(version=manifest.get("version", ""), changed=changed, added=added,
                removed=[REMOVABLE + rel for rel in removed])


def _move(src, dst):
    """Antivírus e indexador seguram arquivos novos por instantes: tenta de novo antes de desistir."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    for wait in (0.1, 0.3, 1.0, 2.0):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            time.sleep(wait)
    os.replace(src, dst)


def _swap(plan, work, root):
    new, old = work / NEW_DIR, work / OLD_DIR
    for rel in plan["changed"] + plan["removed"]:
        _move(root / rel, old / rel)
    for rel in plan["changed"] + plan["added"]:
        _move(new / rel, root / rel)


def _remove_empty_parents(root, rels):
    for rel in rels:
        parent = (root / rel).parent
        while parent != root:
            try:
                parent.rmdir()
            except OSError:
                break
            parent = parent.parent


def rollback(root=updater.ROOT):
    """Deixa tudo como antes da troca. Pode repetir: o marcador só some quando terminar."""
    root = Path(root)
    work = root / WORK_DIR
    marker = work / MARKER
    if marker.exists():
        plan = json.loads(marker.read_text(encoding="utf-8"))
        for rel in plan["added"]:
            (root / rel).unlink(missing_ok=True)
        for rel in plan["changed"] + plan["removed"]:
            if (work / OLD_DIR / rel).exists():        # sem cópia = a troca não chegou neste arquivo
                _move(work / OLD_DIR / rel, root / rel)
        _remove_empty_parents(root, plan["added"])
        marker.unlink()
    shutil.rmtree(work, ignore_errors=True)


def _child_env():
    # o AmpSim aberto a partir daqui é um programa novo, não um filho do PyInstaller deste processo
    return dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")


def run_selftest(root):
    """Roda o autoteste da versão nova (também já compila o áudio). -> "" ou o que deu errado."""
    report = Path(root).parent / "instalacao.txt"
    try:
        r = subprocess.run([sys.executable, "--selftest", str(report)], cwd=str(Path(sys.executable).parent),
                           env=_child_env(), timeout=SELFTEST_TIMEOUT, creationflags=updater.NO_WINDOW,
                           stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return "o autoteste não terminou"
    if r.returncode == 0:
        return ""
    try:
        return "autoteste falhou: " + report.read_text(encoding="utf-8")[-400:]
    except OSError:
        return f"autoteste falhou (código {r.returncode})"


def apply_package(path, root=updater.ROOT, selftest=None):
    """Troca os arquivos e confere. -> "" se deu certo; senão, o motivo (e tudo fica como estava)."""
    root = Path(root)
    work = root / WORK_DIR
    shutil.rmtree(work, ignore_errors=True)
    try:
        with zipfile.ZipFile(path) as zf:
            manifest = json.loads(zf.read(MANIFEST))
            problem = _refusal(manifest, root)
            if not problem:
                _extract(zf, manifest, work / NEW_DIR)
        if not problem:
            plan = _plan(manifest, root)
            tmp = work / (MARKER + ".novo")
            tmp.write_text(json.dumps(plan), encoding="utf-8")
            os.replace(tmp, work / MARKER)
            _swap(plan, work, root)
            problem = (selftest or run_selftest)(root)
    except Exception as exc:  # noqa: BLE001 - pacote, disco ou permissão: desfaz e usa o instalador
        problem = f"{type(exc).__name__}: {exc}"
    if problem:
        rollback(root)
        return problem
    (work / MARKER).unlink()                 # a partir daqui a troca está feita: nada mais a desfazer
    shutil.rmtree(work, ignore_errors=True)
    return ""


def recover(root=updater.ROOT):
    """A troca foi interrompida (queda de energia)? Desfaz. -> True se desfez: abra o programa de novo."""
    root = Path(root)
    marker = root / WORK_DIR / MARKER
    if not marker.exists():
        return False
    from .single_instance import is_running

    if is_running():                         # outro processo está aplicando agora
        return False
    try:
        version = json.loads(marker.read_text(encoding="utf-8")).get("version", "")
        rollback(root)
    except (OSError, ValueError, KeyError) as exc:
        updater.log(f"atualização leve: não foi possível desfazer a troca interrompida ({exc})")
        return False
    updater.mark_light_failed(version)
    updater.log(f"atualização leve: troca para {version} interrompida, versão anterior restaurada")
    return True


def wait_for_exit(pid, timeout_s=30):
    """Espera o AmpSim antigo terminar de fechar (a sessão já foi salva; só falta o processo sair)."""
    if not pid or sys.platform != "win32":
        return
    import ctypes
    k32 = ctypes.WinDLL("kernel32")
    k32.OpenProcess.restype = ctypes.c_void_p
    k32.WaitForSingleObject.argtypes = (ctypes.c_void_p, ctypes.c_ulong)
    k32.CloseHandle.argtypes = (ctypes.c_void_p,)
    handle = k32.OpenProcess(0x00100000, False, pid)      # SYNCHRONIZE
    if handle:
        k32.WaitForSingleObject(handle, timeout_s * 1000)
        k32.CloseHandle(handle)


def reopen():
    if not os.environ.get("AMPSIM_NAO_ABRIR"):
        subprocess.Popen([sys.executable], cwd=str(Path(sys.executable).parent), env=_child_env(),
                         creationflags=0x00000008, close_fds=True)     # DETACHED_PROCESS


def _set_installed_version(version):
    """Mantém certo o número da versão na lista de aplicativos do Windows."""
    if not getattr(sys, "frozen", False) or sys.platform != "win32":
        return
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, "DisplayVersion", 0, winreg.REG_SZ, version)
            winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, f"AmpSim {version}")
    except OSError as exc:
        updater.log(f"atualização leve: lista de aplicativos não atualizada ({exc})")


def _package_version(path):
    m = updater.LIGHT_RE.fullmatch(Path(path).name)
    return m.group(1) if m else ""


def run(path, pid=0):
    """AmpSim.exe --aplicar-atualizacao <pacote> <processo antigo>. -> código de saída."""
    version = _package_version(path)
    updater.log(f"atualização leve: aplicando {version}")      # também carrega o que log() usa, antes da troca
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QProgressDialog

    from .single_instance import InstanceServer, is_running
    wait_for_exit(pid)
    if is_running():
        updater.log("atualização leve: outro AmpSim foi aberto, fica para a próxima vez")
        return 0
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName("AmpSim")
    # enquanto troca, um clique no atalho não abre o AmpSim pela metade: encontra este "AmpSim aberto"
    server = InstanceServer(lambda: None)
    bar = QProgressDialog("Atualizando o AmpSim…\nO programa abre sozinho quando terminar.", None, 0, 0)
    bar.setWindowTitle("Atualização do AmpSim")
    bar.setWindowFlag(Qt.WindowStaysOnTopHint)
    bar.setMinimumDuration(0)
    bar.show()
    result = {}

    def work():
        try:
            result["problem"] = apply_package(path)
        except Exception as exc:  # noqa: BLE001 - até o desfazer falhou: a próxima abertura tenta de novo
            result["problem"] = f"{type(exc).__name__}: {exc}"
    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    while thread.is_alive():
        app.processEvents()
        time.sleep(0.05)
    bar.close()
    problem = result.get("problem", "")
    if problem:
        updater.mark_light_failed(version)
        updater.log(f"atualização leve: {version} não aplicada, próxima tentativa pelo instalador ({problem})")
    else:
        _set_installed_version(version)
        updater.log(f"atualização leve: {version} aplicada")
    try:
        os.unlink(path)
    except OSError:
        pass
    server.close()                           # o AmpSim novo não pode achar este ainda aberto
    reopen()
    return 1 if problem else 0
