"""Aba Palco (ui/palco_page.py) e o que ela precisa no motor: canais Pad contínuo e Pads com EQ/plugins/medidores,
entradas da placa (uma só, "1+2"), teclas do controlador no tom do pad contínuo e a ajuda de interfaces baratas."""
import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.path.isdir("C:/Windows/Fonts"):
    os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")

import numpy as np  # noqa: E402
import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from ampsim import storage  # noqa: E402
from ampsim.audio.engine import INPUT_SUM, AudioEngine  # noqa: E402
from ampsim.audio.soundfont import available  # noqa: E402

needs_sf = pytest.mark.skipif(not available(), reason="timbres (FluidSynth) não instalados")


@pytest.fixture(scope="module")
def app():
    a = QApplication.instance() or QApplication([])
    from ampsim.ui.theme import STYLE
    a.setStyleSheet(STYLE)
    return a


@pytest.fixture()
def dirs(tmp_path, monkeypatch):
    monkeypatch.setenv("AMPSIM_NO_WEB", "1")
    monkeypatch.setattr(storage, "APP_DIR", tmp_path / "app")
    monkeypatch.setattr(storage, "STATE_FILE", tmp_path / "app" / "state.json")
    monkeypatch.setattr(storage, "PRESET_DIR", tmp_path / "app" / "presets")
    monkeypatch.setattr(storage, "SHARE_DIR", tmp_path / "Documentos" / "AmpSim")
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.No))
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *a, **k: QMessageBox.Ok))
    monkeypatch.setattr(QMessageBox, "warning", staticmethod(lambda *a, **k: pytest.fail(f"aviso inesperado: {a[2]}")))
    return tmp_path


def make(app, size=(1536, 864)):
    from ampsim.ui.main_window import MainWindow
    w = MainWindow(AudioEngine())
    w.resize(*size)
    w.show()
    app.processEvents()
    return w


def close(app, w):
    for d in list(w.__dict__.get("_bus_windows", {}).values()) + w.effect_windows():
        d.close()
    w.timer.stop()
    w.close()
    w.deleteLater()
    app.processEvents()


@pytest.fixture()
def win(app, dirs):
    w = make(app)
    w.tabs.setCurrentWidget(w.palco)
    app.processEvents()
    yield w
    close(app, w)


def _render(e, blocks, indata=None, n=256):
    out = np.zeros((n, 2), dtype=np.float32)
    for _ in range(blocks):
        e._render(indata, out, n)
    return out


# ------------------------------------------------------------------ motor: canais Pad contínuo e Pads
@needs_sf
def test_pads_go_through_their_own_channel():
    """A bateria passa pelo canal Pads (medidor de entrada e saída) antes de somar na mixagem."""
    e = AudioEngine()
    e.read_bus_meters()
    e.instruments.pad_hit(0, 110)
    _render(e, 20)
    m = e.read_bus_meters()
    assert m["drums"][0] > 0.05 and m["drums"][1] > 0.05
    assert e.read_bus_meters()["drums"] == (0.0, 0.0)           # leu, zerou


@needs_sf
def test_continuous_pad_has_its_own_channel():
    e = AudioEngine()
    e.read_bus_meters()
    e.instruments.start_cont_pad("C")
    for _ in range(200):                                          # o pad entra com fade (o relógio da janela)
        e.instruments.tick(256 / e.fs)
        _render(e, 1)
    pin, pout = e.read_bus_meters()["pad"]
    assert pin > 1e-3 and pout > 1e-3


@needs_sf
def test_pads_eq_changes_the_pads_only():
    """EQ do canal Pads: cortar tudo acima de 200 Hz derruba o nível da bateria; o resto não muda."""
    def level(cut):
        e = AudioEngine()
        if cut:
            e.instruments.set_channel_eq("drums", on=True, highcut=200.0)
        e.instruments.pad_hit(2, 120)                             # caixa: muito agudo
        e.read_bus_meters()
        _render(e, 16)
        return e.read_bus_meters()["drums"][1]
    plain, cut = level(False), level(True)
    assert cut < plain * 0.7


def test_bus_chains_and_pads_eq_stay_in_the_session():
    e = AudioEngine()
    inst = e.instruments
    inst.set_channel_eq("drums", on=True, low=4.0)
    inst.keys_mode = "pad"
    st = inst.get_state()
    assert st["drums_eq"]["low"] == 4.0 and st["keys_mode"] == "pad"
    assert set(st["bus_chains"]) == {"pad", "drums"}
    st = json.loads(json.dumps(st))
    e2 = AudioEngine()
    e2.instruments.load_state(st)
    assert e2.instruments.drums_eq["low"] == 4.0
    assert e2.instruments.drums_eq["on"] and e2.drums_eq.active
    assert e2.instruments.keys_mode == "pad"
    # presets/cenas não levam a mesa (canais da saída ficam só na sessão)
    from ampsim.sharing import sound_state
    snd = sound_state(st)
    assert "bus_chains" not in snd and "drums_eq" not in snd and "keys_mode" not in snd


def test_midi_map_finds_bus_chains():
    from ampsim.midi_map import ControlMap
    e = AudioEngine()
    cm = ControlMap(e)
    assert cm.chain("bus_pad") is e.bus_chains["pad"] and cm.chain("bus_drums") is e.bus_chains["drums"]


# ------------------------------------------------------------------ entradas da placa
def test_one_input_interface_feeds_every_track():
    """Guitar Link (uma entrada): o baixo, que é o canal 2 de fábrica, ouve a entrada 1."""
    e = AudioEngine()
    e.tracks["bass"].set_param("track", "on", True)
    e.n_in = 1
    assert e.input_channel["bass"] == 1
    assert e.effective_channel("bass") == ("entrada 1 (a placa tem uma só)", True)
    src = (np.sin(np.arange(256) / 6.0) * 0.3).astype(np.float32).reshape(-1, 1)
    e.tracks["bass"].meters()
    for _ in range(8):
        _render(e, 1, src)
    pin, pout = e.tracks["bass"].meters()
    assert pin > 0.2 and pout > 0.0
    assert e.read_input_meters()[0] == pytest.approx(0.3, abs=0.02)


def test_sum_of_inputs_1_and_2():
    """Mesinha com o pan no meio: "1+2" lê a média das duas entradas."""
    e = AudioEngine()
    e.input_channel["bass"] = INPUT_SUM
    e.n_in = 2
    assert e.effective_channel("bass") == ("entradas 1+2", True)
    ind = np.zeros((256, 2), dtype=np.float32)
    ind[:, 0] = 0.4
    src, ch = e._source("bass", ind, 2, 256)
    assert ch == 0 and np.allclose(src[:256, 0], 0.2)
    e.n_in = 3
    e.input_channel["vocal"] = 5
    assert e.effective_channel("vocal") == ("entrada 6 não existe nesta placa", False)
    assert e._source("vocal", np.zeros((256, 3), np.float32), 3, 256) == (None, -1)


# ------------------------------------------------------------------ teclas do controlador
@needs_sf
def test_controller_keys_choose_the_pad_tone():
    e = AudioEngine()
    inst = e.instruments
    inst.keys_mode = "pad"
    inst.handle_midi(0x90, 62, 100)                    # Ré (qualquer oitava)
    assert inst.cont_key == "D"
    inst.handle_midi(0x90, 50, 100)                    # Ré de novo: para
    assert inst.cont_key is None
    inst.handle_midi(0x90, 64, 100)
    assert inst.cont_key == "E"
    inst.keys_mode = "off"
    inst.handle_midi(0x90, 67, 100)
    assert inst.cont_key == "E"                        # nada muda


# ------------------------------------------------------------------ a aba
def test_palco_tab_is_the_fifth_and_follows_the_instrument(win, app):
    from ampsim.ui.main_window import PAGE_ORDER
    p = win.palco
    assert PAGE_ORDER[-1] == "palco" and win.tabs.currentWidget() is p
    assert win.topbar.nav[-1].text().strip() == "Palco"
    assert win.current_page() == "palco" and win.current_kind() == p.instrument == "bass"
    assert win.bank.page == "bass"
    p.set_instrument("guitar")
    assert win.current_kind() == "guitar" and win.bank.page == "guitar"
    src = win.pages["guitar"].preset
    assert [p.preset.itemText(i) for i in range(p.preset.count())] == [src.itemText(i) for i in range(src.count())]
    win.preset_step(1)                                 # ‹ › da barra de cima: preset da guitarra
    assert p.preset.currentIndex() == src.currentIndex() == 1
    p.preset.activated.emit(2)
    assert src.currentIndex() == 2


def test_palco_shortcut_f5(win):
    assert win.shortcuts.keys.get("tab_palco") == "F5"
    win.tabs.setCurrentIndex(0)
    win.shortcut_action("tab_palco")
    assert win.tabs.currentWidget() is win.palco


def test_pedals_and_amp_knobs_change_the_track(win, app):
    p = win.palco
    t = win.engine.tracks["bass"]
    b = p.pedals["chorus"]
    was = bool(t.values["chorus"]["on"])
    b.click()
    assert t.values["chorus"]["on"] == (not was)
    p.knobs["gain"].setValue(8.0, emit=True)
    assert t.values["amp"]["gain"] == pytest.approx(8.0)
    p.enabled.setChecked(False)
    assert not t.values["track"]["on"]
    p.enabled.setChecked(True)
    assert t.values["track"]["on"]


def _two_inputs(win):
    """Interface de duas entradas (mesinha tipo Q-12) sem abrir o áudio."""
    tl = win.palco.tracks
    tl.hardware_inputs = lambda: 2
    tl.refresh()
    return tl


def test_one_track_per_interface_input_then_pad_and_pads(win, app):
    """Como no REAPER: as entradas da interface em cima, depois Pad contínuo e Pads, e o Master no fim."""
    tl = win.palco.tracks
    assert list(tl.rows) == ["in0", "pad", "drums"]            # sem áudio aberto: uma entrada
    tl = _two_inputs(win)
    assert list(tl.rows) == ["in0", "in1", "pad", "drums"]
    assert [r.number.text() for r in tl.rows.values()] == ["1", "2", "3", "4"]
    tl.hardware_inputs = lambda: 1
    tl.refresh()
    assert list(tl.rows) == ["in0", "pad", "drums"]


def test_choosing_what_is_plugged_in_each_input(win, app):
    e = win.engine
    tl = _two_inputs(win)
    tl.set_role(0, "bass")
    assert e.input_channel["bass"] == 0 and e.tracks["bass"].values["track"]["on"]
    assert tl.role_of(0) == "bass" and win.palco.instrument == "bass"
    assert tl.rows["in0"].role.currentData() == "bass"
    tl.set_role(1, "vocal")
    assert e.input_channel["vocal"] == 1 and e.tracks["vocal"].on
    tl.set_role(0, "guitar")                                   # trocou o instrumento da entrada 1
    assert tl.role_of(0) == "guitar" and not e.tracks["bass"].values["track"]["on"]
    assert win.palco.instrument == "guitar"
    tl.set_role(1, None)                                       # nada plugado na entrada 2
    assert not e.tracks["vocal"].on and tl.role_of(1) is None
    assert not tl.rows["in1"].vol.isEnabled()


def test_one_input_interface_keeps_one_instrument_on(win, app):
    """Guitar Link: duas trilhas ligadas na mesma entrada somariam o mesmo som; escolher uma desliga a outra."""
    e = win.engine
    tl = win.palco.tracks
    tl.hardware_inputs = lambda: 1
    tl.refresh()
    tl.set_role(0, "guitar")
    tl.set_role(0, "bass")
    assert e.tracks["bass"].values["track"]["on"] and not e.tracks["guitar"].values["track"]["on"]


def test_tracks_volume_pan_mute_and_fx(win, app):
    """Volume, pan, M e FX de cada trilha mexem nos mesmos dados das outras abas."""
    e, inst = win.engine, win.inst
    tl = _two_inputs(win)
    tl.set_role(0, "bass")
    r = tl.rows["in0"]
    r.vol.setValue(0)
    assert e.tracks["bass"].values["track"]["volume"] == pytest.approx(-60.0, abs=0.5)
    r.pan.setValue(-50)
    assert e.tracks["bass"].values["track"]["pan"] == -50
    r.mute.click()
    assert e.tracks["bass"].values["track"]["mute"] and r.value.text() == "MUDO"
    r.mute.click()
    assert not e.tracks["bass"].values["track"]["mute"]
    tl.rows["drums"].vol.setValue(50)
    from ampsim.ui.funcs import FUNC_RANGES, func_value
    _, lo, hi, _ = FUNC_RANGES["Volume bateria"]
    assert func_value(e, "Volume bateria") == pytest.approx(lo + (hi - lo) * 0.5, abs=(hi - lo) * 0.02)
    tl.rows["pad"].mute.click()
    assert "Volume pad contínuo" in inst.mutes
    tl.rows["pad"].mute.click()
    assert "Volume pad contínuo" not in inst.mutes
    win.palco.comp.amount.setValue(60)                         # quanto comprimir: na caixa do compressor
    assert inst.levels["comp"] == 60 and "60%" in tl.master.sub.text()
    tl.rows["drums"].fx.click()
    dlg = win.__dict__["_bus_windows"]["drums"]
    assert dlg.isVisible() and dlg.eq.target.which == "drums"
    assert dlg.plugins.get_chain() is e.bus_chains["drums"]
    tl.rows["pad"].fx.click()
    assert win.__dict__["_bus_windows"]["pad"].eq.target_id == "pad"
    assert r.fx.get_chain() is e.tracks["bass"].fx_chain


def test_solo_mutes_the_others_and_gives_them_back(win, app):
    e, inst = win.engine, win.inst
    tl = _two_inputs(win)
    tl.set_role(0, "bass")
    tl.set_role(1, "vocal")
    tl.rows["drums"].mute.click()                      # mudo da pessoa: continua depois do solo
    tl.rows["in0"].solo.click()
    assert not e.tracks["bass"].values["track"]["mute"]
    assert e.tracks["vocal"].values["track"]["mute"] and "Volume pad contínuo" in inst.mutes
    assert "Volume bateria" in inst.mutes
    assert tl.rows["in1"].value.text() != "MUDO"        # mudo do solo não parece mudo da pessoa
    tl.rows["pad"].solo.click()                        # dois em solo
    assert "Volume pad contínuo" not in inst.mutes
    tl.rows["in0"].solo.click()
    tl.rows["pad"].solo.click()                        # sem solo: só volta o que o solo mutou
    assert not e.tracks["vocal"].values["track"]["mute"] and "Volume pad contínuo" not in inst.mutes
    assert "Volume bateria" in inst.mutes
    tl.rows["in1"].solo.click()
    tl.clear_solo()                                    # ao fechar o AmpSim: nada mudo por solo fica gravado
    assert not e.tracks["bass"].values["track"]["mute"] and not tl.solo


def test_meters_lanes_and_compressor_presets(win, app):
    from ampsim.dsp import outcomp
    p = win.palco
    tl = _two_inputs(win)
    tl.set_role(0, "bass")
    win.track_pages["bass"].last_meters = (0.4, 0.5)
    p.update_meters({"master": 0.5, "comp_gr": 6.0}, {"pad": (0.3, 0.2), "drums": (0.6, 1.0)}, [0.3, 1.0],
                    (0.5, 6.0, 0.4))
    row = tl.rows["drums"]
    assert row.meters.m_in.level > 0.5 and row.meters.clip and row.lane.hist[-1] == pytest.approx(1.0)
    assert not tl.rows["pad"].meters.clip
    b = tl.rows["in0"]
    assert b.meters.m_in.level > 0.5 and b.lane.hist[-1] > 0.8     # entrada da placa e saída do baixo
    assert tl.rows["in1"].meters.clip                                # nada plugado: mostra a entrada 2 (no máximo)
    assert tl.master.meters.m_out.level > 0.5 and tl.master.lane.hist[-1] > 0.8
    assert len([i for i in p.inputs.items if i[1].isVisible()]) == 2
    forte = next(x for x in p.comp.presets.buttons() if x.property("preset") == "Forte")
    forte.click()
    assert outcomp.preset_name(win.engine.comp_settings) == "Forte" and forte.isChecked()


def test_keys_mode_combo(win):
    p = win.palco
    i = p.keys_mode.findData("pad")
    p.keys_mode.setCurrentIndex(i)
    p.keys_mode.activated.emit(i)
    assert win.inst.keys_mode == "pad"


@needs_sf
def test_continuous_pad_box_and_pads_box(win, app):
    p = win.palco
    p.cont.buttons["G"].pressed.emit()
    app.processEvents()
    assert win.inst.cont_key == "G"
    win.refresh_sounds()
    assert p.cont.buttons["G"].property("on") is True
    p.cont.buttons["G"].pressed.emit()
    assert win.inst.cont_key is None
    p.cont.sound.activated.emit(p.cont.sound.findData("Pad Cristal"))
    assert win.inst.cont_sound == "Pad Cristal"
    assert len(p.drums.tiles) == 8 and p.drums.tiles[0].text().startswith("1\n")


def test_palco_state_is_saved(app, dirs):
    w = make(app)
    w.palco.set_instrument("guitar")
    w.tabs.setCurrentWidget(w.palco)
    w.save_state()
    close(app, w)
    st = json.loads(storage.STATE_FILE.read_text(encoding="utf-8"))
    assert st["ui"]["palco"]["instrument"] == "guitar" and st["tab"] == 4
    w = make(app)
    try:
        assert w.palco.instrument == "guitar" and w.tabs.currentWidget() is w.palco
    finally:
        close(app, w)


def test_interface_helper_sets_channel_and_noise(win):
    from ampsim.ui.palco_page import InterfaceDialog
    e = win.engine
    dlg = InterfaceDialog(win, "bass")
    for b in dlg.kind.buttons():
        if b.property("key") == "mixer":
            b.setChecked(True)
    dlg.channel.setCurrentIndex(dlg.channel.findData(INPUT_SUM))
    dlg.apply()
    t = e.tracks["bass"]
    assert e.input_channel["bass"] == INPUT_SUM and t.values["gate"]["on"] and t.values["track"]["on"]
    for b in dlg.kind.buttons():
        if b.property("key") == "link":
            b.setChecked(True)
    assert dlg.channel.currentData() == 0 and not dlg.channel.isEnabled()
    dlg.apply()
    assert e.input_channel["bass"] == 0
    dlg.close()


def test_input_sum_is_kept_in_the_session(app, dirs):
    w = make(app)
    w.engine.input_channel["bass"] = INPUT_SUM
    w.save_state()
    close(app, w)
    w = make(app)
    try:
        assert w.engine.input_channel["bass"] == INPUT_SUM
    finally:
        close(app, w)


def test_palco_fits_1366(app, dirs):
    from PySide6.QtWidgets import QScrollArea
    w = make(app, (1366, 728))
    try:
        w.tabs.setCurrentWidget(w.palco)
        for _ in range(5):
            app.processEvents()
        sa = w.palco.findChild(QScrollArea)
        assert w.width() == 1366
        assert not sa.horizontalScrollBar().isVisible() and not sa.verticalScrollBar().isVisible()
    finally:
        close(app, w)


def test_many_inputs_scroll_only_the_track_list(app, dirs):
    """ASIO4ALL junta as entradas de todas as placas (chega a 8): só a lista de trilhas rola, a aba continua cabendo."""
    from PySide6.QtWidgets import QScrollArea
    w = make(app, (1366, 728))
    try:
        w.tabs.setCurrentWidget(w.palco)
        tl = w.palco.tracks
        tl.hardware_inputs = lambda: 8
        tl.refresh()
        for _ in range(5):
            app.processEvents()
        assert list(tl.rows)[:8] == [f"in{i}" for i in range(8)]
        page = w.palco.findChild(QScrollArea)
        assert page is not w.palco.tracks_scroll
        assert not page.horizontalScrollBar().isVisible() and not page.verticalScrollBar().isVisible()
        inner = w.palco.tracks_scroll
        assert inner.verticalScrollBar().isVisible() and not inner.horizontalScrollBar().isVisible()
        assert w.width() == 1366
    finally:
        close(app, w)
