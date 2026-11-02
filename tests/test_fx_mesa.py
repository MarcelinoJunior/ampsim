"""Botões FX da mesa (aba Faders / Pads e subjanela Faders) e as janelas que eles abrem (ui/fx_windows.py):
Compressor da saída, Efeitos — Layer N, Delay / Drive / Reverb das teclas e Vocal — efeitos."""
import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from ampsim import storage  # noqa: E402
from ampsim.audio.soundfont import available  # noqa: E402
from ampsim.dsp import outcomp  # noqa: E402

needs_sf = pytest.mark.skipif(not available(), reason="timbres (FluidSynth) não instalados")
C_GREEN = "#2fd67b"


@pytest.fixture(scope="module")
def app():
    a = QApplication.instance() or QApplication([])
    from ampsim.ui.theme import STYLE
    a.setStyleSheet(STYLE)
    return a


@pytest.fixture()
def dirs(tmp_path, monkeypatch):
    monkeypatch.setenv("AMPSIM_NO_WEB", "1")          # só nestes testes: não liga a tela remota
    monkeypatch.setattr(storage, "APP_DIR", tmp_path / "app")
    monkeypatch.setattr(storage, "STATE_FILE", tmp_path / "app" / "state.json")
    monkeypatch.setattr(storage, "PRESET_DIR", tmp_path / "app" / "presets")
    monkeypatch.setattr(storage, "SHARE_DIR", tmp_path / "Documentos" / "AmpSim")
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes))
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *a, **k: QMessageBox.Ok))
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: pytest.fail(f"aviso inesperado: {a[2]}")))
    return tmp_path


def make(app, size=(1536, 800)):
    from ampsim.audio.engine import AudioEngine
    from ampsim.ui.main_window import MainWindow
    w = MainWindow(AudioEngine())
    w.resize(*size)
    w.show()
    app.processEvents()
    return w


def close(app, w):
    for dlg in w.effect_windows():
        dlg.timer.stop()
        dlg.close()
    w.timer.stop()
    w.close()
    w.deleteLater()
    app.processEvents()


@pytest.fixture()
def win(app, dirs):
    w = make(app)
    w.tabs.setCurrentWidget(w.pad_view)
    w.dock.show_tab(1)
    app.processEvents()
    yield w
    close(app, w)


def _green(b):
    return C_GREEN in b.styleSheet()


# ------------------------------------------------------------------ a mesa
def test_desk_rows_split_mute_and_fx(win, app):
    """L1–L4 e Vocal: a linha de baixo dividida meio a meio entre [M] e [FX]; Delay, Drive, Reverb e Comp.:
    FX na largura toda; tudo com área de toque razoável e sem mudar a altura dos faders."""
    from ampsim.ui.dock import STRIP_W
    d = win.dock
    for arg in ("Volume camada 1", "Volume camada 2", "Volume camada 3", "Volume camada 4", "vocal"):
        m, fx = d.mute_buttons[arg], d.fx_buttons[arg]
        assert m.width() >= 18 and fx.width() >= 18 and m.width() + fx.width() <= STRIP_W
        assert abs(m.width() - fx.width()) <= 2 and m.height() == fx.height() == 20
        pm, pf = m.mapTo(d, m.rect().topLeft()), fx.mapTo(d, fx.rect().topLeft())
        assert pm.y() == pf.y() and pm.x() + m.width() <= pf.x()                     # lado a lado: M | FX
    for arg in ("Reverb", "Drive", "Delay (mix)", "Compressor"):
        fx = d.fx_buttons[arg]
        assert fx.width() == STRIP_W - 2 and fx.text() == "FX" and fx.isVisible()
    for arg in ("Volume pad contínuo", "Volume bateria"):                         # sem FX: M inteiro
        assert arg not in d.fx_buttons and d.mute_buttons[arg].width() == STRIP_W - 2
    # camada que não existe: o FX fica apagado (como o fader)
    assert d.fx_buttons["Volume camada 1"].isEnabled() and not d.fx_buttons["Volume camada 4"].isEnabled()


def test_fx_buttons_open_the_right_window_once(win, app):
    from ampsim.ui import fx_windows as FW
    d = win.dock
    want = {"Volume camada 1": (FW.LayerFxWindow, "Efeitos — Layer 1"),
            "Volume camada 2": (FW.LayerFxWindow, "Efeitos — Layer 2"),
            "Reverb": (FW.KeysFxWindow, "Reverb das teclas"), "Drive": (FW.KeysFxWindow, "Drive"),
            "Delay (mix)": (FW.KeysFxWindow, "Delay"), "vocal": (FW.VocalFxWindow, "Vocal — efeitos"),
            "Compressor": (FW.OutputCompWindow, "Compressor da saída")}
    for arg, (cls, title) in want.items():
        d.fx_buttons[arg].click()
        app.processEvents()
        dlg = app.activeModalWidget()
        assert dlg is None                                     # nenhuma é modal
        dlgs = [w for w in win.effect_windows() if w.windowTitle() == title]
        assert len(dlgs) == 1 and isinstance(dlgs[0], cls) and dlgs[0].isVisible() and not dlgs[0].isModal()
    n = len(win.effect_windows())
    d.fx_buttons["Compressor"].click()                         # de novo: a mesma janela (única)
    assert len(win.effect_windows()) == n
    assert win.open_effect("comp") is win._effect_windows[("comp", None)]


def test_fx_buttons_work_from_the_floating_faders(win, app):
    d, fd = win.dock, win.panels.docks["faders"]
    win.panels.set_visible("faders", True)
    app.processEvents()
    assert d.faders_detached and fd.isFloating()
    for arg in ("Volume camada 1", "vocal", "Compressor", "Delay (mix)"):
        assert d.fx_buttons[arg].isVisible() and d.mute_buttons.get(arg, d.fx_buttons[arg]).isVisible()
    d.fx_buttons["Compressor"].click()
    d.mute_buttons["Volume camada 1"].click()
    assert win._effect_windows[("comp", None)].isVisible() and win.inst.layer_muted(1)
    fd.close()
    app.processEvents()


def test_fx_buttons_turn_green_with_the_effect(win, app):
    d, inst, e = win.dock, win.inst, win.engine
    win.pad_view.select_layer(1)
    for f in inst.layer_fx:
        f.update(rot_on=False, drive_on=False, delay_on=False)
    inst.levels["comp"] = 0
    d.refresh_levels()
    for arg in ("Volume camada 1", "Delay (mix)", "Drive", "Compressor"):
        assert not _green(d.fx_buttons[arg]), arg
    inst.layer_fx[0]["rot_on"] = True                       # um efeito próprio da camada
    d.refresh_levels()
    assert _green(d.fx_buttons["Volume camada 1"]) and not _green(d.fx_buttons["Volume camada 2"])
    assert "Rotação" in d.fx_buttons["Volume camada 1"].toolTip()
    strips = {a: s for (k, a), s, *_ in d.strips}
    strips["Delay (mix)"].setValue(40)                      # o fader liga o delay da camada selecionada
    strips["Compressor"].setValue(60)
    assert _green(d.fx_buttons["Delay (mix)"]) and _green(d.fx_buttons["Compressor"])
    assert "60%" in d.fx_buttons["Compressor"].toolTip()
    strips["Reverb"].setValue(0)
    assert not _green(d.fx_buttons["Reverb"])
    v = e.tracks["vocal"]
    for k in ("hpf", "gate", "comp", "eq", "deess", "double", "delay", "reverb"):
        v.set_on(k, False)
    d.refresh_levels()
    assert not _green(d.fx_buttons["vocal"])
    v.set_on("reverb", True)
    d.sync_fx_buttons()
    assert _green(d.fx_buttons["vocal"]) and "Reverb" in d.fx_buttons["vocal"].toolTip()


# ------------------------------------------------------------------ compressor da saída
def _slide(row, value):
    """Mexe na barra como a pessoa (o valor passa pelo sinal do QSlider)."""
    row.slider.setValue(row._to_pos(value))


def test_comp_window_reaches_engine_presets_and_meters(win, app):
    e = win.engine
    dlg = win.open_effect("comp")
    assert any("QUANTO comprimir" in lab.text() for lab in dlg.findChildren(type(dlg.preset_lab)))
    _slide(dlg.rows["threshold"], -30)
    _slide(dlg.rows["ratio"], 3.0)
    _slide(dlg.rows["attack"], 25)
    _slide(dlg.rows["release"], 800)
    _slide(dlg.rows["knee"], 4)
    s = e.comp_settings
    assert abs(s["threshold"] + 30) < 0.1 and abs(s["ratio"] - 3) < 0.05 and abs(s["attack"] - 25) < 0.5
    assert abs(s["release"] - 800) < 10 and abs(s["knee"] - 4) < 0.05
    assert e._lim[12] == s["threshold"] and e._lim[13] == s["ratio"] and e._lim[14] == s["knee"]
    assert dlg.preset_lab.text() == "Ajuste personalizado"
    assert not dlg.rows["makeup"].isEnabled()
    dlg.auto.click()                                           # compensação manual
    assert e.comp_settings["auto"] is False and dlg.rows["makeup"].isEnabled()
    _slide(dlg.rows["makeup"], 6)
    assert abs(e._lim[15] - 6) < 0.05
    dlg.preset_buttons["Forte"].click()
    assert e.comp_settings == outcomp.clean(outcomp.PRESETS["Forte"]) and dlg.preset_buttons["Forte"].isChecked()
    assert dlg.preset_lab.text() == "Preset: Forte" and e._lim[15] == -1.0
    dlg.reset_btn.click()
    assert e.comp_settings == outcomp.DEFAULTS and dlg.preset_buttons["Segurar o pedal"].isChecked()
    # medidores ao vivo: entrada, redução (laranja) e saída
    e._lim[18], e._lim[19], e._lim[20] = 0.3, 10 ** (-9 / 20), 0.5
    dlg.update_meters()
    assert abs(dlg.gr.shown - 9.0) < 1e-6 and dlg.m_in.level > 0 and dlg.m_out.level > 0
    assert e.read_comp_meter() == (0.0, 0.0, 0.0)              # a janela leu e zerou
    # o fader Comp. aparece na janela
    strips = {a: s for (k, a), s, *_ in win.dock.strips}
    strips["Compressor"].setValue(80)
    dlg._poll()
    assert "80%" in dlg.amount_lab.text()


def test_comp_settings_stay_in_the_session_not_in_presets(win, app, dirs):
    e = win.engine
    e.set_comp_settings(outcomp.PRESETS["Suave"])
    win.save_state()
    st = json.loads(storage.STATE_FILE.read_text(encoding="utf-8"))
    assert st["output_comp"]["threshold"] == -30.0
    scene = win.scene_state()
    assert "output_comp" not in json.dumps(scene)              # cenas/músicas não levam
    e.set_comp_settings(outcomp.PRESETS["Forte"])
    win.apply_scene(scene)
    assert e.comp_settings["threshold"] == -44.0               # e não mudam
    w2 = make(app)
    try:
        assert w2.engine.comp_settings == outcomp.clean(outcomp.PRESETS["Suave"])
        assert w2.engine._lim[12] == -30.0
    finally:
        close(app, w2)
    st["output_comp"] = {"threshold": "x", "ratio": 99}        # sessão estragada: o que vale fica
    storage.STATE_FILE.write_text(json.dumps(st), encoding="utf-8")
    w3 = make(app)
    try:
        assert w3.engine.comp_settings["threshold"] == -38.0 and w3.engine.comp_settings["ratio"] == 20.0
    finally:
        close(app, w3)


def test_comp_window_controls_are_midi_mappable(win, app):
    from ampsim.ui import ctl_map_ui
    dlg = win.open_effect("comp")
    w = dlg.rows["threshold"].slider
    assert w.property("ctrl_id") == "out/comp/threshold"
    m = ctl_map_ui.menu(win, "out/comp/threshold", w)
    assert m is not None and "Limiar" in m.actions()[0].text()
    assert ctl_map_ui.assign(win, "out/comp/threshold", ["cc", 0, 22], ask=False)
    assert "CC" in w.toolTip() or "Controlador" in w.toolTip()
    win.inst.ctl.wake = None
    win.inst.ctl.post("out/comp/threshold", win.inst.ctl_map["out/comp/threshold"], "cc", 0)
    assert win.engine.comp_settings["threshold"] == -50.0
    dlg._poll()
    assert dlg.rows["threshold"].value() == -50.0             # a janela acompanha o controlador
    rows = win.dock.map_rows()
    assert any(g == "Saída" and t == "out/comp/threshold" for g, t, *_ in rows)


# ------------------------------------------------------------------ camadas
def test_layer_window_syncs_with_instrument_panel(win, app):
    inst, pv = win.inst, win.pad_view
    pv.select_layer(1)
    dlg = win.open_effect("layer", 1)
    rot, drive, delay = dlg.sections
    drive.switch.click()
    assert inst.layer_fx[0]["drive_on"] and pv.fx_switch["Drive liga/desliga"].isChecked()
    _slide(drive.rows["drive"], 70)
    assert inst.layer_fx[0]["drive"] == 70 and pv.drive.value() == 70
    _slide(drive.rows["drive_tone"], 3000)
    assert abs(inst.layer_fx[0]["drive_tone"] - 3000) < 40 and win.engine.keys_fx[0].KP[12] > 0
    _slide(delay.rows["delay_mix"], 40)
    assert inst.layer_fx[0]["delay_on"] and inst.layer_fx[0]["delay_mix"] == 40
    delay.div.setCurrentIndex(2)
    delay.div.activated.emit(2)
    assert inst.layer_fx[0]["delay_div"] == 2 and pv.delay_div.currentIndex() == 2
    assert not delay.rows["delay_ms"].isEnabled() or "ms" in delay.rows["delay_ms"].text.text()   # segue o BPM
    _slide(delay.rows["delay_ms"], 500)                      # escolher um tempo volta para ms (livre)
    assert inst.layer_fx[0]["delay_div"] == 0 and abs(inst.layer_fx[0]["delay_ms"] - 500) <= 3
    # o painel mexe: a janela acompanha
    pv.fx_switch["Rotação liga/desliga"].click()
    assert rot.switch.isChecked() == inst.layer_fx[0]["rot_on"]
    pv.rot_speed.setCurrentIndex(1)
    pv.rot_speed.activated.emit(1)
    assert rot.speed.currentIndex() == 1
    rot.sync_box.click()                                       # no BPM: voltas por tempo
    from ampsim.dsp.keysfx import ROT_MULTS
    assert inst.layer_fx[0]["rot_sync"] and pv.rot_sync.isChecked()
    assert rot.mult_row.isVisibleTo(dlg) and not rot.rows["rate"].isVisibleTo(dlg)
    rot.mult.setCurrentIndex(5)
    rot.mult.activated.emit(5)
    assert inst.layer_fx[0]["rot_fast_mult"] == ROT_MULTS[5] and pv.rot_rate_lab.text() == f"{ROT_MULTS[5]:g}×"
    # a janela da Layer 2 mexe na camada 2 sem trocar a selecionada
    dlg2 = win.open_effect("layer", 2)
    dlg2.sections[1].switch.click()
    assert inst.layer_fx[1]["drive_on"] and inst.fx_layer == 0
    assert "Layer 2" in dlg2.head.text()
    # a camada 2 do painel mostra o que a janela fez
    pv.select_layer(2)
    assert pv.fx_switch["Drive liga/desliga"].isChecked()


def test_layer_window_has_the_layer_plugins(win, app):
    from ampsim.ui.plugin_slot import FxChainPanel
    dlg = win.open_effect("layer", 1)
    assert isinstance(dlg.plugins, FxChainPanel) and dlg.plugins.chain_id == "L1"
    assert dlg.plugins.get_chain() is win.inst.layer_chain(1)
    dlg.plugins.add_btn.click()
    assert len(win.inst.layer_chain(1).slots) == 1 and len(dlg.plugins.rows) == 1
    win.inst.layer_chain(1).clear()
    dlg.plugins.bind()
    assert dlg.plugins.rows == []


# ------------------------------------------------------------------ Delay / Drive / Reverb das teclas
def test_delay_and_drive_windows_follow_the_selected_layer(win, app):
    from ampsim.dsp.keysfx import K_DL_DAMP, K_DL_MIX
    inst, pv, e = win.inst, win.pad_view, win.engine
    pv.select_layer(1)
    dly = win.open_effect("delay")
    assert "Layer 1" in dly.where.text() and dly.layer_buttons[0].isChecked()
    _slide(dly.section.rows["delay_mix"], 35)
    assert inst.layer_fx[0]["delay_mix"] == 35 and inst.layer_fx[0]["delay_on"]
    assert abs(e.keys_fx[0].KP[K_DL_MIX] - 0.35) < 1e-9
    strips = {a: s for (k, a), s, *_ in win.dock.strips}
    assert strips["Delay (mix)"].value() == 35                  # o fader da mesa acompanha
    damp0 = e.keys_fx[0].KP[K_DL_DAMP]
    _slide(dly.section.rows["delay_tone"], 2000)
    assert e.keys_fx[0].KP[K_DL_DAMP] < damp0
    dly.layer_buttons[1].click()                                # L2: muda a camada selecionada
    assert inst.fx_layer == 1 and pv.layer == 2 and "Layer 2" in dly.where.text()
    _slide(dly.section.rows["delay_fb"], 60)
    assert inst.layer_fx[1]["delay_fb"] == 60 and inst.layer_fx[0]["delay_fb"] != 60
    drv = win.open_effect("drive")
    assert "Layer 2" in drv.where.text()
    drv.section.switch.click()
    assert inst.layer_fx[1]["drive_on"]
    pv.select_layer(1)                                          # o painel troca: as janelas acompanham
    assert "Layer 1" in drv.where.text() and drv.layer_buttons[0].isChecked()


def test_reverb_window_reaches_the_engine(win, app):
    inst = win.inst
    dlg = win.open_effect("reverb")
    assert "todas as camadas" in dlg.where.text()
    _slide(dlg.rows["reverb"], 40)
    assert inst.levels["reverb"] == round(40 * 1.27)
    strips = {a: s for (k, a), s, *_ in win.dock.strips}
    assert strips["Reverb"].value() == 40
    for key, v in (("rv_size", 85), ("rv_damp", 60), ("rv_width", 30)):
        _slide(dlg.rows[key], v)
        assert inst.levels[key] == v
    _slide(dlg.rows["shimmer"], 20)
    _slide(dlg.rows["chorus"], 50)
    assert inst.levels["shimmer"] == 20 and inst.levels["chorus"] == round(50 * 1.27)
    if inst.sf is not None:
        assert inst.sf.get_reverb(0)[0] == pytest.approx(0.85, abs=1e-6)
    strips["Reverb"].setValue(70)                               # o fader mexe: a janela acompanha
    dlg._poll()
    assert dlg.rows["reverb"].value() == 70


# ------------------------------------------------------------------ Vocal
def test_vocal_window_syncs_with_the_vocal_tab(win, app):
    from ampsim.ui.vocal_page import ctrl_id
    page, v = win.pages["vocal"], win.engine.tracks["vocal"]
    dlg = win.open_effect("vocal")
    was = bool(v.values["comp"]["on"])
    dlg.panels["comp"].led.click()
    assert v.values["comp"]["on"] is not was
    dlg._refresh_page()
    assert page.panel_by_key["comp"].led.isChecked() is not was
    dlg.panels["reverb"].controls["mix"].setValue(44.0, emit=True)
    assert v.values["reverb"]["mix"] == 44.0
    # a aba mexe: a janela acompanha
    page.panel_by_key["delay"].controls["feedback"].setValue(61.0, emit=True)
    page.refresh()
    assert dlg.panels["delay"].controls["feedback"].value() == 61.0
    v.set_on("gate", not v.values["gate"]["on"])                # (ex.: pela tela remota)
    dlg._poll()
    assert dlg.panels["gate"].led.isChecked() == v.values["gate"]["on"]
    # mesmos ids de mapeamento MIDI da aba
    assert dlg.panels["comp"].controls["amount"].property("ctrl_id") == ctrl_id("comp", "amount")
    assert dlg.plugins.chain_id == "vocal" and dlg.plugins.get_chain() is v.fx_chain


def test_desk_and_phone_comp_vu_light_up_with_the_real_reduction(win, app, monkeypatch):
    """Comp. em 100 com um pad segurado no pedal (-25 dBFS): o laranja do Comp. na mesa e o VU do Compressor
    da tela remota (Remote.meter, o mesmo valor) acendem com >= 6 dB, qualquer que seja o Master."""
    import numpy as np
    from ampsim.dsp.kernels import write_output_lim
    from test_outcomp import pedal
    e = win.engine
    strips = {a: s for (k, a), s, *_ in win.dock.strips}
    strips["Compressor"].setValue(100)
    win.set_master_pct(30)
    assert e.instruments.levels["comp"] == 100
    sent = []
    monkeypatch.setattr(win.remote, "meter", lambda peak, gr: sent.append(gr))
    sig = pedal(-25.0, 2.0)
    out = np.zeros((256, 2), np.float32)
    e._lim[3] = e.instruments.levels["comp"] / 100.0           # o que o callback faz a cada bloco
    for i in range(0, len(sig), 256):
        mix = np.stack([sig[i:i + 256]] * 2, axis=1)
        write_output_lim(mix, len(mix), out, 0, e.master, e._lim)
    win._tick()
    assert sent and sent[-1] >= 6.0
    from ampsim.ui.deskfader import GR_MAX_DB
    assert strips["Compressor"].level >= 6.0 / GR_MAX_DB - 1e-9


# ------------------------------------------------------------------ correções (QA r10)
def test_delay_drive_windows_never_change_the_sound(win, app):
    """Timbre de um som só: a L2 não aparece nas janelas Delay/Drive e pedir a L2 não liga o 2º timbre
    (antes entrava o "Pad Quente" na L2 e o timbre virava personalizado)."""
    inst, pv = win.inst, win.pad_view
    win.load_from_bank("ready", "Órgão Gospel (rotação)")
    keys, ready = dict(inst.keys), inst.ready
    for kind in ("delay", "drive"):
        dlg = win.open_effect(kind)
        assert [b.isVisibleTo(dlg) for b in dlg.layer_buttons] == [True, False, False, False]
        dlg.select_layer(2)
        dlg.layer_buttons[1].click()
        assert inst.keys == keys and inst.ready == ready and inst.fx_layer == 0 and pv.layer == 1
    # com a L2 tocando ela aparece e escolher não muda nada no som
    win.load_from_bank("ready", "Rhodes + Pad")
    keys, ready = dict(inst.keys), inst.ready
    dlg = win.open_effect("delay")
    dlg._poll()
    assert [b.isVisibleTo(dlg) for b in dlg.layer_buttons] == [True, True, False, False]
    dlg.layer_buttons[1].click()
    assert inst.fx_layer == 1 and pv.layer == 2 and inst.keys == keys and inst.ready == ready
    # L3 desligada não aparece
    n = inst.add_layer()
    inst.set_extra_layer(n, on=False)
    dlg._poll()
    assert not dlg.layer_buttons[2].isVisibleTo(dlg)


def test_layer_fx_button_green_only_when_the_layer_plays(win, app):
    inst, d = win.inst, win.dock
    win.load_from_bank("ready", "Órgão Gospel (rotação)")
    inst.layer_fx[1].update(rot_on=True, delay_on=True)
    d.refresh_levels()
    assert not _green(d.fx_buttons["Volume camada 2"]) and "não está tocando" in d.fx_buttons["Volume camada 2"].toolTip()
    win.load_from_bank("ready", "Rhodes + Pad")
    inst.layer_fx[1].update(rot_on=True)
    d.refresh_levels()
    assert _green(d.fx_buttons["Volume camada 2"])


def test_reverb_character_follows_the_sound(win, app, dirs):
    """Tamanho/abafar/largura vão com o timbre: timbre pronto, preset, cena ou música sem a chave (1.5.0)
    voltam ao padrão (o reverb de antes); "Restaurar padrão" na janela também."""
    from ampsim.instruments import REVERB_DEFAULTS
    inst = win.inst
    inst.set_reverb_char(rv_size=90, rv_damp=70, rv_width=10)
    win.load_from_bank("ready", "Rhodes + Pad")
    assert {k: inst.levels[k] for k in REVERB_DEFAULTS} == REVERB_DEFAULTS
    # preset do usuário salvo com outro reverb: volta com ele
    inst.set_reverb_char(rv_size=85)
    storage.save_user_preset("teclas", "Grande", inst.get_state())
    old = inst.get_state()
    for k in REVERB_DEFAULTS:
        old["levels"].pop(k)                                   # preset da 1.5.0
    storage.save_user_preset("teclas", "Antigo", old)
    win.load_from_bank("keys_user", "Antigo")
    assert inst.levels["rv_size"] == 50
    win.load_from_bank("keys_user", "Grande")
    assert inst.levels["rv_size"] == 85
    # cena/música da 1.5.0 (sem a chave): o reverb de antes
    scene = win.scene_state()
    for k in REVERB_DEFAULTS:
        scene["instruments"]["levels"].pop(k)
    from ampsim import sharing
    win.apply_scene(sharing.sanitize_scene(scene, inst.get_state()))
    assert inst.levels["rv_size"] == 50
    if inst.sf is not None:
        assert inst.sf.get_reverb(0)[0] == pytest.approx(0.5, abs=1e-6)
    # Restaurar padrão na janela
    dlg = win.open_effect("reverb")
    _slide(dlg.rows["rv_size"], 77)
    _slide(dlg.rows["reverb"], 30)
    dlg.reset_btn.click()
    assert inst.levels["rv_size"] == 50 and dlg.rows["rv_size"].value() == 50
    assert inst.levels["reverb"] == round(30 * 1.27)           # a quantidade fica


def test_delay_and_drive_windows_restore_defaults(win, app):
    from ampsim.instruments import DEFAULT_FX
    inst = win.inst
    win.pad_view.select_layer(1)
    dly = win.open_effect("delay")
    _slide(dly.section.rows["delay_fb"], 80)
    _slide(dly.section.rows["delay_tone"], 2000)
    _slide(dly.section.rows["delay_mix"], 40)                  # liga o delay
    dly.reset_btn.click()
    fx = inst.layer_fx[0]
    assert fx["delay_fb"] == DEFAULT_FX["delay_fb"] and fx["delay_tone"] == DEFAULT_FX["delay_tone"]
    assert fx["delay_on"] and fx["delay_mix"] == DEFAULT_FX["delay_mix"]     # o liga/desliga fica
    drv = win.open_effect("drive")
    _slide(drv.section.rows["drive_tone"], 2000)
    drv.reset_btn.click()
    assert fx["drive_tone"] == DEFAULT_FX["drive_tone"] and fx["drive"] == DEFAULT_FX["drive"]


def test_gr_scale_is_30_db_on_desk_window_and_phone(win, app):
    from ampsim.ui.deskfader import GR_MAX_DB, level_from_gr
    assert GR_MAX_DB == 30.0 and level_from_gr(15.0) == 0.5 and level_from_gr(29.0) < 1.0
    dlg = win.open_effect("comp")
    dlg.gr.push(25.0)
    img = dlg.gr.grab().toImage()
    from PySide6.QtGui import QColor
    lit = [x for x in range(img.width()) if QColor(img.pixel(x, img.height() // 2)).name() == "#f2994a"]
    assert lit and abs(max(lit) / img.width() - 25.0 / 30.0) < 0.05


def test_vocal_window_is_compact_with_meters_and_bpm_delay(win, app):
    page, v = win.pages["vocal"], win.engine.tracks["vocal"]
    dlg = win.open_effect("vocal")
    app.processEvents()
    assert dlg.width() <= 600 and dlg.height() <= 560
    v.set_on("delay", True)
    v.set_param("delay", "sync", 1.0)                           # segue o BPM
    dlg._poll()
    assert not dlg.panels["delay"].controls["time"].isEnabled()
    v.set_param("delay", "sync", 0.0)
    dlg._poll()
    assert dlg.panels["delay"].controls["time"].isEnabled()
    page.last_dyn = (9.0, 4.0)
    dlg.update_meters()
    assert dlg.comp_gr.shown == 9.0 and dlg.deess_gr.shown == 4.0
