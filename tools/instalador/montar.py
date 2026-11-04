"""Monta o instalador do AmpSim: PyInstaller (pasta AmpSim com o .exe) + Inno Setup (AmpSim-Setup-<versão>.exe)
e o pacote da atualização leve (AmpSim-Leve-<versão>-<base>.zip).

    python tools/instalador/montar.py                 (monta em %TEMP%\\ampsim-build)
    python tools/instalador/montar.py --testar        (monta, instala em silêncio numa pasta de teste, confere
                                                        o autoteste, o piano baixado e a atualização leve,
                                                        desinstala)
    python tools/instalador/montar.py --so-inno       (reaproveita a pasta do PyInstaller já montada)

Precisa: pip install pyinstaller e o Inno Setup 6 (ISCC.exe).
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT))


def version():
    from ampsim.version import CHANNEL, VERSION
    return VERSION + (f"-{CHANNEL}" if CHANNEL else "")


def iscc():
    for base in (os.environ.get("LOCALAPPDATA", ""), os.environ.get("ProgramFiles(x86)", ""),
                 os.environ.get("ProgramFiles", "")):
        for sub in ("Programs/Inno Setup 6/ISCC.exe", "Inno Setup 6/ISCC.exe"):
            p = Path(base) / sub
            if p.exists():
                return p
    found = shutil.which("ISCC")
    if found:
        return Path(found)
    raise SystemExit("Inno Setup 6 (ISCC.exe) não encontrado: instale de https://jrsoftware.org/isdl.php")


def build(out, skip_pyinstaller=False):
    dist = out / "dist"
    if not (skip_pyinstaller and (dist / "AmpSim" / "AmpSim.exe").exists()):
        shutil.rmtree(dist / "AmpSim", ignore_errors=True)
        subprocess.run([sys.executable, "-m", "PyInstaller", "--noconfirm", "--distpath", str(dist),
                        "--workpath", str(out / "work"), str(HERE / "ampsim.spec")], check=True)
        shutil.rmtree(out / "work", ignore_errors=True)              # 50 MB que não servem mais
    from ampsim import light_update, updater
    internal = dist / "AmpSim" / "_internal"
    base = light_update.fingerprint(internal, (dist / "base-codigo.txt").read_text(encoding="ascii").strip())
    (internal / updater.BASE_FILE).write_text(base, encoding="ascii")
    for old in out.glob(updater.LIGHT_PREFIX + "*"):
        old.unlink()
    light = light_update.build_package(internal, out, version())
    print(f"Pacote leve: {light} ({light.stat().st_size / 1e6:.0f} MB)")
    iss = out / "ampsim.iss"
    iss.write_text((HERE / "ampsim.iss").read_text(encoding="utf-8"), encoding="utf-8-sig")   # Inno: UTF-8 com BOM
    ver = version()
    subprocess.run([str(iscc()), f"/DAmpVer={ver}", f"/DAmpDist={dist / 'AmpSim'}", f"/DAmpRaiz={ROOT}",
                    f"/DAmpSaida={out}", str(iss)], check=True)
    setup = out / f"AmpSim-Setup-{ver}.exe"
    print(f"Instalador: {setup} ({setup.stat().st_size / 1e6:.0f} MB)")
    return setup


def boot_entry():
    """A entrada que confere a atualização ao ligar o computador ("" = não existe)."""
    import winreg

    from ampsim.updater import RUN_KEY, RUN_VALUE
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return winreg.QueryValueEx(key, RUN_VALUE)[0]
    except OSError:
        return ""


def installed_version_listed():
    """O número da versão na lista de aplicativos do Windows."""
    import winreg

    from ampsim.light_update import UNINSTALL_KEY
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, UNINSTALL_KEY) as key:
            return winreg.QueryValueEx(key, "DisplayVersion")[0]
    except OSError:
        return ""


def test_light_update(target, out):
    """Aplica pacotes leves de verdade na instalação de teste: um bom, um quebrado e uma troca interrompida.
    Outro nome de usuário e outra pasta de dados: não enxerga nem mexe no AmpSim aberto de verdade."""
    from ampsim import light_update, updater
    internal, exe = target / "_internal", target / "AmpSim.exe"
    work = out / "teste-leve"
    shutil.rmtree(work, ignore_errors=True)
    data = work / "dados"
    env = dict(os.environ, APPDATA=str(data), USERNAME="ampsim-teste-leve", QT_QPA_PLATFORM="offscreen",
               AMPSIM_NAO_ABRIR="1", PYINSTALLER_RESET_ENVIRONMENT="1")
    version_py = internal / "ampsim" / "version.py"
    source = version_py.read_text(encoding="utf-8")

    def bumped(ver):
        return re.sub(r'VERSION = "[^"]+"', f'VERSION = "{ver}"', source).encode("utf-8")

    def apply_pkg(pkg):
        t0 = time.time()
        r = subprocess.run([str(exe), updater.APPLY_ARG, str(pkg)], env=env, timeout=1200)
        return r.returncode, time.time() - t0

    ok = True

    def check(name, passed):
        nonlocal ok
        print(f"  {name}: {'ok' if passed else 'FALHOU'}")
        ok = ok and passed

    # 1) pacote bom: troca o que mudou, acrescenta, remove sobra e não toca nos iguais
    kernels = internal / "ampsim" / "dsp" / "kernels.py"
    stamp = kernels.stat().st_mtime_ns
    good = light_update.build_package(internal, work / "boa", "99.0.0", extra={
        "ampsim/version.py": bumped("99.0.0"), "ampsim/_novo_leve.py": b"# novo\n"})
    stale = internal / "ampsim" / "_sobra_antiga.py"      # só na instalação: o pacote não tem
    stale.write_text("# sobra\n", encoding="utf-8")
    print(f"pacote leve bom ({good.stat().st_size / 1e6:.0f} MB):")
    code, secs = apply_pkg(good)
    print(f"  aplicado: código {code} em {secs:.0f} s")
    check("saiu sem erro", code == 0)
    check("versão nova", 'VERSION = "99.0.0"' in version_py.read_text(encoding="utf-8"))
    check("arquivo novo", (internal / "ampsim" / "_novo_leve.py").exists())
    check("sobra removida", not stale.exists())
    check("arquivo igual não foi tocado", kernels.stat().st_mtime_ns == stamp)
    check("pasta de trabalho apagada", not (internal / light_update.WORK_DIR).exists())
    check("pacote apagado", not good.exists())
    check("autoteste ok", "RESULTADO: OK" in (target / "instalacao.txt").read_text(encoding="utf-8"))
    check("lista de aplicativos", installed_version_listed() == "99.0.0")

    # 2) pacote quebrado: o autoteste falha e tudo volta
    engine = internal / "ampsim" / "audio" / "engine.py"
    engine_sha = hashlib.sha256(engine.read_bytes()).hexdigest()
    bad = light_update.build_package(internal, work / "ruim", "99.0.1", extra={
        "ampsim/version.py": bumped("99.0.1"), "ampsim/_so_na_ruim.py": b"# novo\n",
        "ampsim/audio/engine.py": b'raise RuntimeError("versao quebrada de teste")\n'})
    print("pacote leve quebrado:")
    code, secs = apply_pkg(bad)
    print(f"  aplicado: código {code} em {secs:.0f} s")
    check("avisou o erro", code == 1)
    check("versão continua a anterior", 'VERSION = "99.0.0"' in version_py.read_text(encoding="utf-8"))
    check("código restaurado", hashlib.sha256(engine.read_bytes()).hexdigest() == engine_sha)
    check("arquivo da quebrada removido", not (internal / "ampsim" / "_so_na_ruim.py").exists())
    check("pasta de trabalho apagada", not (internal / light_update.WORK_DIR).exists())
    failed = data / "AmpSim" / updater.LIGHT_FAILED_FILE
    check("próxima vez pelo instalador", failed.exists() and failed.read_text(encoding="utf-8") == "99.0.1")
    check("lista de aplicativos", installed_version_listed() == "99.0.0")

    # 3) troca interrompida (queda de energia): a próxima abertura desfaz
    print("troca interrompida:")
    leftover = internal / "ampsim" / "_parcial.py"
    leftover.write_text("# meio da troca\n", encoding="utf-8")
    marker = internal / light_update.WORK_DIR / light_update.MARKER
    marker.parent.mkdir()
    marker.write_text(json.dumps(dict(version="99.0.2", changed=[], removed=[], added=["ampsim/_parcial.py"])),
                      encoding="utf-8")
    (data / "AmpSim" / "state.json").write_text('{"ui": {"auto_update": false}}', encoding="utf-8")
    subprocess.run([str(exe), "--verificar-atualizacao"], env=env, timeout=120)
    check("arquivo da troca removido", not leftover.exists())
    check("marcador apagado", not marker.exists())
    check("próxima vez pelo instalador", failed.read_text(encoding="utf-8") == "99.0.2")
    # desfeita a troca, o programa recomeça em outro processo: espera ele fechar (a opção está desligada)
    end = time.time() + 60
    while time.time() < end:
        try:
            with open(exe, "r+b"):
                break
        except PermissionError:
            time.sleep(1)
    check("processo recomeçado fechou", time.time() < end)
    shutil.rmtree(work, ignore_errors=True)
    print("TESTE DA ATUALIZAÇÃO LEVE:", "OK" if ok else "FALHOU")
    return ok


def test_install(setup, out):
    """Instala em silêncio (baixando o piano Upright), confere a atualização leve e desinstala."""
    target = out / "teste-instalacao"
    shutil.rmtree(target, ignore_errors=True)
    t0 = time.time()
    r = subprocess.run([str(setup), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", f"/DIR={target}",
                        "/TASKS=pianos\\upright", "/NOABRIR=1", f"/LOG={out / 'instalacao.log'}"], timeout=1800)
    print(f"instalação: código {r.returncode} em {time.time() - t0:.0f} s")
    ok = r.returncode == 0
    report = target / "instalacao.txt"
    text = report.read_text(encoding="utf-8") if report.exists() else "(sem autoteste)"
    print("autoteste no fim da instalação:\n" + text)
    ok = ok and "RESULTADO: OK" in text
    pack = target / "_timbres" / "piano-upright.zip"
    if pack.exists():
        sha = hashlib.sha256(pack.read_bytes()).hexdigest()
        print("piano baixado pelo instalador:", pack.name, "ok" if sha.startswith("dc44e338") else "SHA ERRADO")
        ok = ok and sha.startswith("dc44e338")
    else:
        print("piano NÃO foi baixado")
        ok = False
    entry = boot_entry()
    print("entrada ao ligar o computador:", entry or "NÃO EXISTE")
    ok = ok and str(target) in entry and "--verificar-atualizacao" in entry
    ok = test_light_update(target, out) and ok
    unins = target / "unins000.exe"
    if unins.exists():
        # o desinstalador do Inno roda uma cópia de si mesmo e volta na hora: espera ela terminar
        subprocess.run([str(unins), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"], timeout=600)
        end = time.time() + 120
        while (target / "AmpSim.exe").exists() and time.time() < end:
            time.sleep(1)
    print("desinstalado:", not (target / "AmpSim.exe").exists())
    end = time.time() + 30
    while boot_entry() and time.time() < end:
        time.sleep(1)
    print("entrada removida ao desinstalar:", not boot_entry())
    ok = ok and not boot_entry()
    print("sobrou na pasta:", [p.relative_to(target).as_posix() for p in target.rglob("*") if p.is_file()][:20])
    shutil.rmtree(target, ignore_errors=True)
    print("TESTE DO INSTALADOR:", "OK" if ok else "FALHOU")
    return ok


def main():
    out = Path(os.environ.get("AMPSIM_BUILD") or Path(tempfile.gettempdir()) / "ampsim-build")
    out.mkdir(parents=True, exist_ok=True)
    setup = build(out, skip_pyinstaller="--so-inno" in sys.argv)
    if "--testar" in sys.argv:
        return 0 if test_install(setup, out) else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
