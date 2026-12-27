"""Botões do pad contínuo (tons e timbres) mapeados num controlador MIDI (midi_map.py, ui/ctl_map_ui.py)."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.path.isdir("C:/Windows/Fonts"):
    os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from ampsim import midi_map as MM  # noqa: E402
from ampsim import storage  # noqa: E402
from ampsim.audio.soundfont import available  # noqa: E402
from ampsim.instruments import CONT_PAD_SOUNDS, KEY_NAMES  # noqa: E402
from ampsim.ui import ctl_map_ui as CU  # noqa: E402

needs_sf = pytest.mark.skipif(not available(), reason="sem FluidSynth/GeneralUser")


# ------------------------------------------------------------------ sem janela
@pytest.fixture()
def inst():
    from ampsim.audio.engine import AudioEngine
    return AudioEngine().instruments


def mapit(inst, tid, key, latch=False):
    inst.ctl_map[tid] = MM.make_entry(tid, key, latch=latch)


def test_every_key_and_sound_has_an_id():
    ids = MM.cont_targets()
    assert len(ids) == len(KEY_NAMES) + len(CONT_PAD_SOUNDS) == 22
    for tid in ids:
        info = MM.target_info(tid)
        assert info["group"] == "Pad contínuo" and info["kind"] == "button" and info["group"] in MM.GROUPS
        assert MM.kinds_for(tid) == MM.KINDS                    # botão, pad ou troca de programa
    assert MM.target_info("cont/key/C#")["label"] == "Pad contínuo › Tom C#"
    for bad in ("cont/key/H", "cont/key", "cont/sound/Piano", "cont/x/C", "cont/key/C/1"):
        assert MM.target_info(bad) is None


@needs_sf
@pytest.mark.parametrize("press, release", [
    (((0x90, 60, 100),), ((0x80, 60, 0),)), (((0x90, 60, 100),), ((0x90, 60, 0),)),
    (((0xB0, 60, 127),), ((0xB0, 60, 0),)), (((0xC0, 60, 0),), ()),
])
def test_mapped_button_plays_the_key_and_stops_on_the_second_press(inst, press, release):
    kind = {0x90: "note", 0xB0: "cc", 0xC0: "pc"}[press[0][0]]
    mapit(inst, "cont/key/D", [kind, 0, 60])
    played = []
    inst.key_on = lambda *a: played.append(a)

    def tap():
        for m in press + release:
            inst.handle_midi(*m)
    tap()
    assert inst.cont_key == "D"                                 # soltar o botão não para o pad
    tap()
    assert inst.cont_key is None
    assert not played                                           # a nota mapeada não toca o teclado


@needs_sf
def test_two_keys_change_without_stopping_and_other_channel_is_ignored(inst):
    mapit(inst, "cont/key/C", ["note", 0, 36])
    mapit(inst, "cont/key/A#", ["note", 0, 37])
    inst.handle_midi(0x90, 36, 100)
    inst.handle_midi(0x90, 37, 100)
    assert inst.cont_key == "A#"
    inst.key_on = lambda *a: None
    inst.handle_midi(0x91, 36, 100)
    assert inst.cont_key == "A#"


@needs_sf
def test_latching_button_counts_every_message(inst):
    mapit(inst, "cont/key/G", ["cc", 0, 80], latch=True)
    inst.handle_midi(0xB0, 80, 127)
    assert inst.cont_key == "G"
    inst.handle_midi(0xB0, 80, 0)
    assert inst.cont_key is None


@needs_sf
def test_sound_button_changes_the_sound_and_keeps_the_key(inst, monkeypatch):
    mapit(inst, "cont/sound/Pad Cristal", ["note", 0, 40])
    inst.start_cont_pad("E")
    inst.handle_midi(0x90, 40, 100)
    assert inst.cont_sound == "Pad Cristal" and inst.cont_key == "E"
    calls = []
    monkeypatch.setattr(inst, "set_cont_sound", calls.append)
    inst.handle_midi(0x90, 40, 100)                             # já é esse timbre: não corta o pad
    assert not calls


def test_mapping_survives_the_session_and_the_controller_profile(inst):
    mapit(inst, "cont/key/F#", ["note", 2, 50])
    mapit(inst, "cont/sound/Coral", ["cc", 0, 81], latch=True)
    saved = inst.get_state()
    from ampsim.audio.engine import AudioEngine
    other = AudioEngine().instruments
    other.load_state(saved)
    assert other.ctl_map["cont/key/F#"]["key"] == ["note", 2, 50]
    assert other.ctl_map["cont/sound/Coral"]["latch"] is True
    assert MM.clean_ctl_map({"cont/key/H": {"key": ["note", 0, 1]}}) == {}


# ------------------------------------------------------------------ na janela
@pytest.fixture(scope="module")
def app():
    a = QApplication.instance() or QApplication([])
    from ampsim.ui.theme import STYLE
    a.setStyleSheet(STYLE)
    return a


@pytest.fixture()
def win(app, tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "APP_DIR", tmp_path / "app")
    monkeypatch.setattr(storage, "STATE_FILE", tmp_path / "app" / "state.json")
    monkeypatch.setattr(storage, "PRESET_DIR", tmp_path / "app" / "presets")
    monkeypatch.setattr(storage, "SHARE_DIR", tmp_path / "Documentos" / "AmpSim")
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes))
    from ampsim.audio.engine import AudioEngine
    from ampsim.ui.main_window import MainWindow
    w = MainWindow(AudioEngine())
    w.resize(1536, 800)
    w.show()
    app.processEvents()
    yield w
    w.timer.stop()
    w.close()
    w.deleteLater()
    app.processEvents()


def test_all_screens_offer_the_mapping_on_the_buttons(win):
    pv = win.pad_view
    for key in KEY_NAMES:
        for b in (pv.cont_buttons[key], win.palco.cont.buttons[key]):
            assert b.property("ctrl_id") == f"cont/key/{key}"
    for name, tile in zip(CONT_PAD_SOUNDS, win.dock.cont_tiles):
        assert tile.property("ctrl_id") == pv.cont_sound_buttons[name].property("ctrl_id") == f"cont/sound/{name}"
    m = CU.menu(win, "cont/key/C")
    pv.add_cont_items(m)
    texts = [a.text() for a in m.actions()]
    assert texts[0] == "Pad contínuo › Tom C"
    assert any(t.startswith("Mapear controle físico…") for t in texts)
    assert any(t.startswith("Mapear um botão só para parar o pad…") for t in texts)
    assert "Timbre do pad contínuo" in texts and any(t.startswith("Equalizador") for t in texts)


@needs_sf
def test_mapping_marks_every_copy_of_the_button_and_the_screen_follows(win, app):
    pv, palco = win.pad_view, win.palco.cont
    assert CU.assign(win, "cont/key/D", ["note", 0, 20])
    app.processEvents()
    for b in (pv.cont_buttons["D"], palco.buttons["D"]):
        assert b.midi_tag == "N20" and "Controlador:" in b.toolTip()
        b.grab()
    assert pv.cont_buttons["C"].midi_tag == ""
    win.inst.handle_midi(0x90, 20, 100)
    app.processEvents()
    app.processEvents()
    assert win.inst.cont_key == "D" and palco.buttons["D"].property("on") is True
    win.inst.handle_midi(0x80, 20, 0)
    win.inst.handle_midi(0x90, 20, 100)
    app.processEvents()
    app.processEvents()
    assert win.inst.cont_key is None and palco.buttons["D"].property("on") is False
    CU.unmap(win, "cont/key/D")
    app.processEvents()
    assert "cont/key/D" not in win.inst.ctl_map and pv.cont_buttons["D"].midi_tag == ""


def test_mapped_pad_shows_in_the_list_and_can_be_removed_there(win, app):
    CU.assign(win, "cont/key/A", ["note", 0, 21])
    CU.assign(win, "cont/sound/Pad Halo", ["cc", 0, 85])
    rows = {r[1]: r for r in win.dock.map_rows()}
    assert rows["cont/key/A"][0] == "Pad contínuo" and rows["cont/key/A"][2] == "Tom A"
    assert rows["cont/sound/Pad Halo"][2] == "Timbre Halo"
    win.dock.remove_map("cont/key/A")
    assert "cont/key/A" not in win.inst.ctl_map


def test_one_physical_button_does_one_thing(win):
    inst = win.inst
    inst.free_map["Parar pad contínuo"] = ["note", 0, 22]
    inst.mapping["pads"][0] = [0, 22]
    CU.assign(win, "cont/key/C", ["note", 0, 22])
    assert "Parar pad contínuo" not in inst.free_map and inst.mapping["pads"][0] is None
    CU.assign(win, "cont/key/E", ["note", 0, 22])
    assert "cont/key/C" not in inst.ctl_map and inst.ctl_map["cont/key/E"]["key"] == ["note", 0, 22]
