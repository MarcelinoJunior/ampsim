# Receita do PyInstaller para o AmpSim.exe (pasta com o programa e tudo o que ele precisa).
# Use tools/instalador/montar.py, que roda isto e depois o Inno Setup.
import os

from PyInstaller.utils.hooks import collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, "..", ".."))
TP = os.path.join(ROOT, "third_party")

datas = [
    (os.path.join(ROOT, "assets"), "assets"),
    (os.path.join(ROOT, "ampsim", "web", "static"), os.path.join("ampsim", "web", "static")),   # tela remota
    (os.path.join(TP, "fluidsynth"), os.path.join("third_party", "fluidsynth")),
    (os.path.join(TP, "soundfonts"), os.path.join("third_party", "soundfonts")),
    (os.path.join(TP, "nam_models"), os.path.join("third_party", "nam_models")),
    (os.path.join(TP, "LEIA-ME.txt"), "third_party"),
    (os.path.join(ROOT, "LICENSE"), "."),
    (os.path.join(ROOT, "CREDITS.md"), "."),
]
# textos do Qt em português (Fechar/Cancelar/Sim/Não… dos diálogos): ui/i18n.py
import PySide6  # noqa: E402

_QM = os.path.join(os.path.dirname(PySide6.__file__), "translations", "qtbase_pt_BR.qm")
if os.path.exists(_QM):
    datas.append((_QM, os.path.join("PySide6", "translations")))

a = Analysis(
    [os.path.join(SPECPATH, "entrada.py")],
    pathex=[ROOT],
    datas=datas,
    # websockets e segno são importados só quando a tela remota liga; o pedalboard (plugins VST3,
    # audio/vst.py) é importado dentro de um try e tem a parte nativa no módulo pedalboard_native (.pyd)
    hiddenimports=collect_submodules("ampsim") + collect_submodules("websockets") + ["segno"]
    + collect_submodules("pedalboard") + ["pedalboard_native"],
    excludes=["tkinter", "matplotlib", "pytest", "IPython", "PySide6.QtWebEngineCore",
              "PySide6.QtWebEngineWidgets", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.Qt3DCore",
              "PySide6.QtMultimedia", "PySide6.QtPdf", "PySide6.QtCharts", "PySide6.QtDataVisualization"],
    # o Numba guarda o código compilado ao lado do arquivo .py de cada função: o pacote ampsim
    # vai como código-fonte (não comprimido no .pyz) para isso funcionar
    module_collection_mode={"ampsim": "py"},
    noarchive=False,
)
# o que entra dentro do AmpSim.exe e o pacote leve não consegue trocar (biblioteca atualizada, módulo novo):
# entra na "base" da instalação, junto com os arquivos da pasta (montar.py e ampsim/light_update.py)
import hashlib  # noqa: E402

_code = hashlib.sha256()
with open(SPEC, "rb") as _f:
    _code.update(_f.read())
for _name, _path, _kind in sorted(list(a.pure) + list(a.scripts)):
    if _name != "ampsim" and not _name.startswith("ampsim."):
        _code.update(_name.encode())
        if os.path.isfile(_path):             # pacote de namespace não tem arquivo (caminho "-")
            with open(_path, "rb") as _f:
                _code.update(_f.read())
os.makedirs(DISTPATH, exist_ok=True)
with open(os.path.join(DISTPATH, "base-codigo.txt"), "w", encoding="ascii") as _f:
    _f.write(_code.hexdigest())

pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="AmpSim",
    console=False,
    icon=os.path.join(ROOT, "assets", "ampsim.ico"),
)
coll = COLLECT(exe, a.binaries, a.datas, name="AmpSim")
