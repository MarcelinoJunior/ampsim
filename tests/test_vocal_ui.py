"""Aba Vocal na janela (QA rodada 8): escolher o preset na lista da barra de cima também move o destaque do
Banco de presets (Vocal, Guitarra e Baixo), como ◀ ▶ e a tela remota."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.path.isdir("C:/Windows/Fonts"):
    os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from ampsim import storage  # noqa: E402
from ampsim.ui.preset_bank import ROLE  # noqa: E402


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


def _bank_current(win):
    it = win.bank.tree.currentItem()
    return it.data(0, ROLE) if it is not None else None


@pytest.mark.parametrize("kind", ["vocal", "guitar", "bass"])
def test_topbar_preset_combo_moves_bank_highlight(win, app, kind):
    page = win.pages[kind]
    win.tabs.setCurrentWidget(page)
    app.processEvents()
    combo = page.preset
    assert win.topbar.preset_stack.currentWidget() is combo
    i = combo.count() - 1                                    # o último ★ da lista (não o atual)
    assert combo.currentIndex() != i
    combo.setCurrentIndex(i)
    combo.activated.emit(i)                                  # o mesmo sinal de escolher com o mouse
    app.processEvents()
    app.processEvents()
    want = ("track", (kind,) + tuple(combo.itemData(i)))
    assert _bank_current(win) == want


# ---------------------------------------------------------------------------- afinação na aba Vocal
def _sing(v, midi=57.2, seconds=0.3):
    import numpy as np
    t = np.arange(int(v.fs * seconds)) / v.fs
    f = 440.0 * 2 ** ((midi - 69.0) / 12.0)
    v.render(0.2 * np.sin(2 * np.pi * f * t) + 0.1 * np.sin(4 * np.pi * f * t))


def test_tune_and_harmony_pedals_are_on_the_vocal_tab(win, app):
    from ampsim import midi_map as MM
    page = win.pages["vocal"]
    v = page.track()
    for cid in ("vocal/tune/on", "vocal/tune/key", "vocal/tune/scale", "vocal/tune/speed", "vocal/tune/amount",
                "vocal/tune/tolerance", "vocal/harmony/on", "vocal/harmony/voices", "vocal/harmony/mix",
                "vocal/harmony/width", "vocal/track/talk"):
        assert cid in page.controls_by_id, cid
        assert MM.target_info(cid), cid
    assert "vocal/track/talk" in MM.track_targets("vocal") and "vocal/tune/key" in MM.track_targets("vocal")
    assert MM.target_info("vocal/track/talk")["label"] == "Vocal › trilha › Modo fala"
    panel = page.panel_by_key["tune"]
    panel.led.click()
    assert v.values["tune"]["on"]
    panel.controls["key"].setCurrentIndex(panel.controls["key"].findText("G"))
    assert v.tune_key_text() == "G maior"
    panel.controls["scale"].setCurrentIndex(1)
    assert v.tune_key_text() == "G menor"
    page.refresh()
    assert panel.controls["key"].currentText() == "G" and panel.controls["scale"].currentText() == "Menor"


def test_tuner_on_the_pedal_shows_the_note_even_with_the_pedal_off(win, app):
    page = win.pages["vocal"]
    win.tabs.setCurrentWidget(page)
    app.processEvents()
    v = page.track()
    page.update_meters()
    assert page.tuner_view.info is None
    v.set_switch("on", True)
    v._snap_gains()
    _sing(v)
    assert not v.tune_active()
    page.update_meters()
    info = page.tuner_view.info
    assert info["note"] == "A3" and abs(info["cents"] - 20) < 5 and page.tuner_view.tuning is False
    page.tuner_view.grab()                                    # pinta sem erro, com e sem nota
    v.set_on("tune", True)
    _sing(v)
    page.update_meters()
    assert page.tuner_view.tuning and page.tuner_view.latency > 0
    page.tuner_view.grab()
    v.set_switch("on", False)
    page.update_meters()
    assert page.tuner_view.info is None
    page.tuner_view.grab()


def test_talk_button_shows_the_state_and_keeps_pedals_lit(win, app):
    page = win.pages["vocal"]
    v = page.track()
    v.set_switch("on", True)
    v.set_on("reverb", True)
    page.refresh()
    assert not page.mute_label.text()
    page.controls_by_id["vocal/track/talk"].click()
    assert v.values["track"]["talk"] and page.talk_btn.isChecked()
    assert "Modo fala" in page.mute_label.text() and v.values["reverb"]["on"]
    assert page.panel_by_key["reverb"].led.isChecked()
    v.set_switch("talk", False)                               # por fora (MIDI, celular): a tela acompanha
    page.refresh()
    assert not page.talk_btn.isChecked() and not page.mute_label.text()


def test_harmony_warns_when_no_key_is_chosen(win, app):
    page = win.pages["vocal"]
    page.refresh()
    assert "Tom" in page.harmony_note.text()
    combo = page.panel_by_key["tune"].controls["key"]
    combo.setCurrentIndex(combo.findText("D"))
    assert page.harmony_note.text() == ""


def test_changing_preset_on_the_tab_keeps_the_key(win, app):
    page = win.pages["vocal"]
    v = page.track()
    combo = page.panel_by_key["tune"].controls["key"]
    combo.setCurrentIndex(combo.findText("E"))
    key = v.values["tune"]["key"]
    page.load_preset("factory", "Afinação forte (efeito)")
    assert v.values["tune"]["on"] and v.values["tune"]["speed"] == 100 and v.values["tune"]["key"] == key
    assert combo.currentText() == "E"
    page.load_preset("factory", "Voz limpa (culto)")
    assert not v.values["tune"]["on"] and v.values["tune"]["key"] == key


def test_saved_session_brings_back_key_and_talk(win, app):
    page = win.pages["vocal"]
    v = page.track()
    v.set_param("tune", "key", 5)
    v.set_on("harmony", True)
    v.set_switch("talk", True)
    st = v.get_state()
    v.load_state({})
    assert v.values["tune"]["key"] == 0
    v.load_state(st)
    page.refresh()
    assert v.values["tune"]["key"] == 5 and v.values["harmony"]["on"] and page.talk_btn.isChecked()


def test_vocal_window_on_the_desk_has_the_new_pedals(win, app):
    page = win.pages["vocal"]
    dlg = win.open_effect("vocal")
    assert "tune" in dlg.panels and "harmony" in dlg.panels
    dlg.panels["tune"].led.click()
    assert page.track().values["tune"]["on"]
    app.processEvents()
    from ampsim.ui.fx_windows import vocal_fx_state
    assert "Autotune" in vocal_fx_state(win.engine)[0]
    dlg.close()
