"""Atualização leve: troca só o código, confere com o autoteste e desfaz se algo der errado."""
import hashlib
import json
import os
import sys
import zipfile

import pytest

from ampsim import light_update, updater

BASE = "abcdef123456"


def _sha(data):
    return hashlib.sha256(data).hexdigest()


@pytest.fixture
def installed(tmp_path, monkeypatch):
    """Uma pasta _internal de mentira, com dados do usuário numa pasta temporária."""
    monkeypatch.setattr("ampsim.storage.APP_DIR", tmp_path / "dados")
    root = tmp_path / "AmpSim" / "_internal"
    for rel, text in {"ampsim/__main__.py": "antigo", "ampsim/igual.py": "igual", "ampsim/velho.py": "velho",
                      "assets/ampsim.ico": "icone", "third_party/nam_models/x.nam": "captura",
                      "third_party/nam_models/antiga.nam": "antiga",
                      "third_party/soundfonts/g.sf2": "timbre", "python311.dll": "dll"}.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    (root / updater.BASE_FILE).write_text(BASE, encoding="ascii")
    return root


def package(root, tmp_path, version="2.0.0", files=None, base=BASE):
    """Pacote com o código novo (sem velho.py, com novo.py e um __main__.py diferente)."""
    files = {"ampsim/__main__.py": b"novo", "ampsim/igual.py": b"igual", "ampsim/novo.py": b"novo",
             "assets/ampsim.ico": b"icone"} if files is None else files
    path = tmp_path / f"AmpSim-Leve-{version}-{BASE}.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(light_update.MANIFEST, json.dumps(dict(version=version, base=base,
                                                           files={r: _sha(d) for r, d in files.items()})))
        for rel, data in files.items():
            zf.writestr(light_update.PAYLOAD + rel, data)
    return path


def snapshot(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


# ------------------------------------------------------------------ o que entra no pacote
def test_package_has_only_the_code_and_captures():
    for rel in ("ampsim/kernels.py", "ampsim/web/static/index.html", "assets/ampsim.ico",
                "third_party/nam_models/x.nam", "LICENSE", "CREDITS.md"):
        assert light_update.is_light(rel), rel
    for rel in ("python311.dll", "PySide6/Qt6Core.dll", "numpy/core.pyd", "third_party/soundfonts/g.sf2",
                "third_party/fluidsynth/f.dll", "base_id.txt", "ampsim/__pycache__/x.pyc", "ampsim/k.nbc"):
        assert not light_update.is_light(rel), rel


def test_base_changes_only_with_what_the_package_cannot_bring(installed):
    base = light_update.fingerprint(installed, "codigo")
    (installed / "ampsim" / "igual.py").write_text("mudou", encoding="utf-8")
    (installed / "third_party" / "nam_models" / "nova.nam").write_text("nova", encoding="utf-8")
    (installed / updater.BASE_FILE).write_text("outra", encoding="ascii")
    (installed / "base_library.zip").write_text("gerado", encoding="utf-8")
    assert light_update.fingerprint(installed, "codigo") == base
    assert light_update.fingerprint(installed, "modulo novo dentro do exe") != base
    (installed / "python311.dll").write_text("outra dll", encoding="utf-8")
    assert light_update.fingerprint(installed, "codigo") != base


def test_built_package_can_be_applied(installed, tmp_path):
    (installed / "ampsim" / "__pycache__").mkdir()
    (installed / "ampsim" / "__pycache__" / "x.pyc").write_text("cache", encoding="utf-8")
    path = light_update.build_package(installed, tmp_path / "saida", "2.0.0",
                                      extra={"ampsim/__main__.py": b"novo"})
    assert path.name == f"AmpSim-Leve-2.0.0-{BASE}.zip"
    assert updater.LIGHT_RE.fullmatch(path.name).groups() == ("2.0.0", BASE)
    with zipfile.ZipFile(path) as zf:
        names = zf.namelist()
    assert "arquivos/ampsim/igual.py" in names and "arquivos/third_party/nam_models/x.nam" in names
    assert not any("python311" in n or "soundfonts" in n or "pyc" in n or "base_id" in n for n in names)
    assert light_update.apply_package(path, installed, selftest=lambda r: "") == ""
    assert (installed / "ampsim" / "__main__.py").read_bytes() == b"novo"


# ------------------------------------------------------------------ aplicar
def test_apply_changes_only_what_is_different(installed, tmp_path):
    same = installed / "ampsim" / "igual.py"
    os.utime(same, (1_000_000, 1_000_000))
    assert light_update.apply_package(package(installed, tmp_path), installed, selftest=lambda r: "") == ""
    assert (installed / "ampsim" / "__main__.py").read_bytes() == b"novo"
    assert (installed / "ampsim" / "novo.py").read_bytes() == b"novo"
    assert not (installed / "ampsim" / "velho.py").exists()         # a versão nova não tem mais
    assert same.stat().st_mtime == 1_000_000                        # igual: o Numba não recompila
    assert not (installed / light_update.WORK_DIR).exists()


def test_apply_never_touches_libraries_or_shipped_captures(installed, tmp_path):
    before = snapshot(installed)
    assert light_update.apply_package(package(installed, tmp_path), installed, selftest=lambda r: "") == ""
    after = snapshot(installed)
    for rel in ("python311.dll", "third_party/soundfonts/g.sf2", "third_party/nam_models/antiga.nam",
                updater.BASE_FILE):
        assert after[rel] == before[rel]


def test_failed_selftest_restores_everything(installed, tmp_path):
    before = snapshot(installed)
    seen = []

    def selftest(root):
        seen.append((root / "ampsim" / "__main__.py").read_bytes())
        return "autoteste falhou"
    problem = light_update.apply_package(package(installed, tmp_path), installed, selftest=selftest)
    assert problem == "autoteste falhou"
    assert seen == [b"novo"]                                         # o autoteste rodou com a versão nova
    assert snapshot(installed) == before
    assert not (installed / "ampsim" / "novo.py").exists()


def test_restore_keeps_the_original_file_dates(installed, tmp_path):
    main = installed / "ampsim" / "__main__.py"
    os.utime(main, (1_000_000, 1_000_000))
    light_update.apply_package(package(installed, tmp_path), installed, selftest=lambda r: "ruim")
    assert main.stat().st_mtime == 1_000_000


def test_selftest_crash_also_restores(installed, tmp_path):
    before = snapshot(installed)

    def selftest(root):
        raise OSError("sem disco")
    assert "sem disco" in light_update.apply_package(package(installed, tmp_path), installed, selftest=selftest)
    assert snapshot(installed) == before


def test_new_folder_is_removed_when_restoring(installed, tmp_path):
    pkg = package(installed, tmp_path, files={"ampsim/pasta/nova/x.py": b"novo", "ampsim/__main__.py": b"antigo"})
    light_update.apply_package(pkg, installed, selftest=lambda r: "ruim")
    assert not (installed / "ampsim" / "pasta").exists()


@pytest.mark.parametrize("rel", ["../fora.py", "ampsim/../../fora.py", "python311.dll", "third_party/soundfonts/g.sf2",
                                 "C:/fora.py", "ampsim\\..\\..\\fora.py", "/fora.py"])
def test_package_cannot_write_outside_its_folders(installed, tmp_path, rel):
    before = snapshot(installed)
    pkg = package(installed, tmp_path, files={rel: b"ataque"})
    assert "não permitido" in light_update.apply_package(pkg, installed, selftest=lambda r: "")
    assert snapshot(installed) == before
    assert not (tmp_path / "AmpSim" / "fora.py").exists()


def test_package_for_other_libraries_is_refused(installed, tmp_path):
    before = snapshot(installed)
    pkg = package(installed, tmp_path, base="000000000000")
    assert "outra base" in light_update.apply_package(pkg, installed, selftest=lambda r: "")
    assert snapshot(installed) == before


def test_corrupt_package_changes_nothing(installed, tmp_path):
    before = snapshot(installed)
    bad = tmp_path / "ruim.zip"
    bad.write_bytes(b"isto nao e zip")
    assert light_update.apply_package(bad, installed, selftest=lambda r: "")
    pkg = tmp_path / "hash.zip"
    with zipfile.ZipFile(pkg, "w") as zf:                           # conteúdo diferente do manifesto
        zf.writestr(light_update.MANIFEST, json.dumps(dict(version="2", base=BASE,
                                                           files={"ampsim/__main__.py": _sha(b"outro")})))
        zf.writestr(light_update.PAYLOAD + "ampsim/__main__.py", b"novo")
    assert "não confere" in light_update.apply_package(pkg, installed, selftest=lambda r: "")
    assert snapshot(installed) == before


def test_locked_file_restores_what_already_changed(installed, tmp_path, monkeypatch):
    before = snapshot(installed)
    real, calls = os.replace, []

    def locked(src, dst):
        calls.append(str(dst))
        if str(dst).endswith("novo.py"):
            raise PermissionError("em uso")
        return real(src, dst)
    monkeypatch.setattr(os, "replace", locked)
    monkeypatch.setattr(light_update.time, "sleep", lambda s: None)
    problem = light_update.apply_package(package(installed, tmp_path), installed, selftest=lambda r: "")
    assert "em uso" in problem and sum(c.endswith("novo.py") for c in calls) == 5    # tentou de novo antes
    assert snapshot(installed) == before


# ------------------------------------------------------------------ queda de energia no meio da troca
def stop_midway(installed, tmp_path, monkeypatch, after):
    """Corta a troca depois de `after` movimentos de arquivo, como uma queda de energia."""
    real, count = os.replace, [0]

    class PowerCut(BaseException):
        pass

    def cut(src, dst):
        if str(dst).endswith(light_update.MARKER):
            return real(src, dst)
        if count[0] == after:
            raise PowerCut
        count[0] += 1
        return real(src, dst)
    with monkeypatch.context() as m:
        m.setattr(os, "replace", cut)
        with pytest.raises(PowerCut):
            light_update.apply_package(package(installed, tmp_path), installed, selftest=lambda r: "")


@pytest.mark.parametrize("after", [0, 1, 2, 3])         # a troca do pacote de teste tem 4 movimentos
def test_interrupted_swap_is_undone_at_next_start(installed, tmp_path, monkeypatch, after):
    from ampsim import single_instance
    before = snapshot(installed)
    monkeypatch.setattr(single_instance, "is_running", lambda *a, **k: False)
    stop_midway(installed, tmp_path, monkeypatch, after)
    assert (installed / light_update.WORK_DIR / light_update.MARKER).exists()
    assert light_update.recover(installed) is True
    assert snapshot(installed) == before
    assert updater.light_failed_version() == "2.0.0"
    assert light_update.recover(installed) is False                 # nada mais a desfazer


def test_recover_does_not_undo_an_update_in_progress(installed, tmp_path, monkeypatch):
    from ampsim import single_instance
    stop_midway(installed, tmp_path, monkeypatch, 2)
    monkeypatch.setattr(single_instance, "is_running", lambda *a, **k: True)
    assert light_update.recover(installed) is False
    assert (installed / light_update.WORK_DIR / light_update.MARKER).exists()


def test_recover_without_interrupted_update_does_nothing(installed):
    before = snapshot(installed)
    assert light_update.recover(installed) is False
    assert snapshot(installed) == before


# ------------------------------------------------------------------ escolher entre leve e instalador
def releases(*assets):
    return [{"name": "AmpSim 2.0.0", "tag_name": "v2.0.0", "published_at": "2026-11-01",
             "assets": [{"name": n, "size": 10, "browser_download_url": f"https://exemplo/{n}",
                         "digest": d} for n, d in assets]}]


SETUP = ("AmpSim-Setup-2.0.0.exe", "sha256:" + "a" * 64)


def checked(monkeypatch, installed, *assets, version="1.9.0"):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(updater, "_http_get", lambda url, *a, **k: json.dumps(releases(*assets)).encode())
    monkeypatch.setattr(updater, "local_version", lambda: version)
    return updater.check(installed)


def test_same_base_uses_the_light_package(monkeypatch, installed):
    info = checked(monkeypatch, installed, SETUP, (f"AmpSim-Leve-2.0.0-{BASE}.zip", "sha256:" + "b" * 64))
    assert info.available and info.light["file"] == f"AmpSim-Leve-2.0.0-{BASE}.zip"
    assert info.asset["version"] == "2.0.0"


def test_other_base_uses_the_installer(monkeypatch, installed):
    info = checked(monkeypatch, installed, SETUP, ("AmpSim-Leve-2.0.0-000000000000.zip", "sha256:" + "b" * 64))
    assert info.available and info.light is None


def test_release_without_light_package_uses_the_installer(monkeypatch, installed):
    assert checked(monkeypatch, installed, SETUP).light is None


def test_install_without_base_uses_the_installer(monkeypatch, installed):
    (installed / updater.BASE_FILE).unlink()
    info = checked(monkeypatch, installed, SETUP, (f"AmpSim-Leve-2.0.0-{BASE}.zip", "sha256:" + "b" * 64))
    assert info.available and info.light is None


def test_light_package_without_checksum_is_not_used(monkeypatch, installed):
    assert checked(monkeypatch, installed, SETUP, (f"AmpSim-Leve-2.0.0-{BASE}.zip", "")).light is None


def test_light_package_of_an_older_version_is_not_used(monkeypatch, installed):
    info = checked(monkeypatch, installed, ("AmpSim-Setup-2.0.1.exe", "sha256:" + "a" * 64),
                   (f"AmpSim-Leve-2.0.0-{BASE}.zip", "sha256:" + "b" * 64))
    assert info.version == "2.0.1" and info.light is None


def test_version_that_failed_goes_through_the_installer(monkeypatch, installed):
    updater.mark_light_failed("2.0.0")
    assets = (SETUP, (f"AmpSim-Leve-2.0.0-{BASE}.zip", "sha256:" + "b" * 64))
    assert checked(monkeypatch, installed, *assets).light is None
    updater.mark_light_failed("1.9.5")                              # falha de outra versão não conta
    assert checked(monkeypatch, installed, *assets).light is not None


# ------------------------------------------------------------------ baixar e reiniciar
@pytest.fixture
def pending(monkeypatch, tmp_path):
    monkeypatch.setitem(updater.PENDING, "light", None)
    monkeypatch.setitem(updater.PENDING, "installer", None)
    monkeypatch.setattr("tempfile.gettempdir", lambda: str(tmp_path))


def info_with_light(payload=b"pacote", setup=b"instalador"):
    return updater.UpdateInfo(
        mode="exe", available=True, remote="2.0.0", version="2.0.0",
        asset=dict(version="2.0.0", url="https://exemplo/setup", sha256=_sha(setup)),
        light=dict(version="2.0.0", file=f"AmpSim-Leve-2.0.0-{BASE}.zip", url="https://exemplo/leve",
                   sha256=_sha(payload)))


def test_light_download_restarts_through_the_package(monkeypatch, tmp_path, pending):
    monkeypatch.setattr(sys, "executable", str(tmp_path / "AmpSim.exe"))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    updater.apply(info_with_light(), tmp_path, download=lambda: b"pacote")
    assert (tmp_path / f"AmpSim-Leve-2.0.0-{BASE}.zip").read_bytes() == b"pacote"
    cmd, cwd = updater.restart_command(tmp_path)
    assert cmd[0] == sys.executable and cmd[1] == updater.APPLY_ARG
    assert cmd[2] == updater.PENDING["light"] and cmd[3] == str(os.getpid())
    assert cwd == str(tmp_path)


def test_light_download_shows_progress(monkeypatch, tmp_path, pending):
    seen = []

    def fake_get(url, timeout, limit=None, progress=None):
        assert url == "https://exemplo/leve"
        progress(6, 6)
        return b"pacote"
    monkeypatch.setattr(updater, "_http_get", fake_get)
    updater.apply(info_with_light(), tmp_path, progress=lambda d, t: seen.append((d, t)))
    assert seen == [(6, 6)]


def test_bad_light_download_falls_back_to_the_installer(monkeypatch, tmp_path, pending):
    def fake_get(url, *a, **k):
        return b"adulterado" if url.endswith("leve") else b"instalador"
    monkeypatch.setattr(updater, "_http_get", fake_get)
    updater.apply(info_with_light(), tmp_path)
    assert updater.PENDING["light"] is None and updater.PENDING["installer"].endswith("AmpSim-Setup-2.0.0.exe")
    cmd, _ = updater.restart_command(tmp_path)
    assert "/SILENT" in cmd


def test_no_network_fails_instead_of_pretending(monkeypatch, tmp_path, pending):
    def offline(url, *a, **k):
        raise OSError("sem rede")
    monkeypatch.setattr(updater, "_http_get", offline)
    with pytest.raises(OSError):
        updater.apply(info_with_light(), tmp_path)
    assert updater.PENDING["light"] is None and updater.PENDING["installer"] is None


# ------------------------------------------------------------------ AmpSim.exe --aplicar-atualizacao
def test_waits_for_the_old_ampsim_to_close():
    import subprocess
    import time
    old = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(1.5)"])
    t0 = time.time()
    light_update.wait_for_exit(old.pid)
    assert time.time() - t0 > 0.5 and old.wait(timeout=5) == 0
    t0 = time.time()
    light_update.wait_for_exit(old.pid)                             # já fechou: não fica esperando
    light_update.wait_for_exit(0)
    assert time.time() - t0 < 1


@pytest.fixture
def run_setup(monkeypatch, installed):
    from PySide6.QtWidgets import QApplication

    from ampsim import single_instance
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(light_update, "apply_package", lambda p, *a, **k: "")
    monkeypatch.setattr(light_update, "wait_for_exit", lambda pid: None)
    monkeypatch.setattr(single_instance, "is_running", lambda *a, **k: False)
    monkeypatch.setattr(single_instance, "server_name", lambda: f"AmpSim-teste-leve-{os.getpid()}")
    log = []
    monkeypatch.setattr(light_update, "reopen", lambda: log.append("abriu"))
    monkeypatch.setattr(light_update, "_set_installed_version", lambda v: log.append(f"lista {v}"))
    return log


def test_run_applies_and_reopens(monkeypatch, tmp_path, run_setup):
    pkg = tmp_path / f"AmpSim-Leve-2.0.0-{BASE}.zip"
    pkg.write_bytes(b"x")
    assert light_update.run(str(pkg)) == 0
    assert run_setup == ["lista 2.0.0", "abriu"] and not pkg.exists()
    assert updater.light_failed_version() == ""


def test_run_failure_reopens_the_old_version_and_marks_it(monkeypatch, tmp_path, run_setup):
    monkeypatch.setattr(light_update, "apply_package", lambda p, *a, **k: "autoteste falhou")
    pkg = tmp_path / f"AmpSim-Leve-2.0.0-{BASE}.zip"
    pkg.write_bytes(b"x")
    assert light_update.run(str(pkg)) == 1
    assert run_setup == ["abriu"] and updater.light_failed_version() == "2.0.0"


def test_run_leaves_it_for_later_when_another_ampsim_opened(monkeypatch, tmp_path, run_setup):
    from ampsim import single_instance
    monkeypatch.setattr(single_instance, "is_running", lambda *a, **k: True)
    monkeypatch.setattr(light_update, "apply_package", lambda *a, **k: pytest.fail("não pode trocar com ele aberto"))
    pkg = tmp_path / f"AmpSim-Leve-2.0.0-{BASE}.zip"
    pkg.write_bytes(b"x")
    assert light_update.run(str(pkg)) == 0
    assert not run_setup


def test_run_blocks_other_ampsim_while_swapping(monkeypatch, tmp_path, run_setup):
    from ampsim import single_instance
    seen = []
    monkeypatch.setattr(light_update, "apply_package",
                        lambda p, *a, **k: (seen.append(single_instance.is_running.__name__), "")[1])
    captured = []

    class Server:
        def __init__(self, on_show):
            captured.append("escutando")

        def close(self):
            captured.append("fechou")
    monkeypatch.setattr(single_instance, "InstanceServer", Server)
    monkeypatch.setattr(light_update, "reopen", lambda: captured.append("abriu"))
    pkg = tmp_path / f"AmpSim-Leve-2.0.0-{BASE}.zip"
    pkg.write_bytes(b"x")
    light_update.run(str(pkg))
    assert seen and captured == ["escutando", "fechou", "abriu"]
