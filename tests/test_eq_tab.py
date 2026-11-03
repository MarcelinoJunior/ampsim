"""Aba Equalizador (EQ de pista + RTA, dsp/channeleq.py e ui/eq_tab.py) e o reset/segurança do mapeamento MIDI."""
import json
import os

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.path.isdir("C:/Windows/Fonts"):
    os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")

from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from ampsim import sharing, storage  # noqa: E402
from ampsim.audio.engine import AudioEngine  # noqa: E402
from ampsim.audio.soundfont import available  # noqa: E402
from ampsim.dsp.channeleq import DEFAULT_CH_EQ, PEAKS, ChannelEQ, clean_ch_eq  # noqa: E402
from ampsim.dsp.params import EQ_FREQS  # noqa: E402
from ampsim.instruments import BUTTONS  # noqa: E402

needs_sf = pytest.mark.skipif(not available(), reason="timbres não baixados (tools/baixar_extras.py)")
FS = 48000
EQ_TAB = 4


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


@pytest.fixture()
def engine():
    return AudioEngine()


def sine(f, n=FS):
    t = np.arange(n) / FS
    x = np.sin(2 * np.pi * f * t) * 0.25
    return np.stack([x, x], axis=1)


def run(eq, x, block=256):
    x = x.copy()
    for i in range(0, len(x), block):
        b = x[i:i + block]
        eq.process(b, len(b))
    return x


def rms_db(x):
    return 20 * np.log10(np.sqrt(np.mean(x[len(x) // 2:] ** 2)) + 1e-12)


# ------------------------------------------------------------------ DSP
def test_flat_or_off_eq_is_inactive():
    eq = ChannelEQ(FS)
    assert not eq.active                      # padrão: desligado
    eq.configure(dict(DEFAULT_CH_EQ, on=True))
    assert not eq.active                      # ligado, mas plano: não gasta CPU
    eq.configure(dict(DEFAULT_CH_EQ, on=True, low=3.0))
    assert eq.active
    eq.configure(dict(DEFAULT_CH_EQ, on=False, low=3.0))
    assert not eq.active


@pytest.mark.parametrize("settings, f, want", [
    (dict(mid=9.0, mid_f=1000.0, mid_q=1.0), 1000.0, 9.0),
    (dict(mid=-9.0, mid_f=2000.0, mid_q=1.0), 2000.0, -9.0),
    (dict(low=6.0, low_f=220.0), 50.0, 6.0),
    (dict(high=-6.0, high_f=4500.0), 15000.0, -6.0),
    (dict(p1=6.0, p1_f=200.0), 200.0, 6.0),
    (dict(p6=-6.0, p6_f=8000.0, p6_q=2.0), 8000.0, -6.0),
])
def test_measured_gain_matches_the_curve(settings, f, want):
    eq = ChannelEQ(FS)
    eq.configure(dict(DEFAULT_CH_EQ, on=True, **settings))
    x = sine(f)
    measured = rms_db(run(eq, x)) - rms_db(x)
    assert abs(measured - want) < 0.5
    assert abs(float(eq.response(np.array([f]))[0]) - measured) < 0.5


def test_cuts_remove_what_they_should():
    eq = ChannelEQ(FS)
    eq.configure(dict(DEFAULT_CH_EQ, on=True, lowcut=400.0, highcut=3000.0))
    assert rms_db(run(eq, sine(60.0))) - rms_db(sine(60.0)) < -30
    eq.Z[:] = 0.0
    assert rms_db(run(eq, sine(15000.0))) - rms_db(sine(15000.0)) < -25
    eq.Z[:] = 0.0
    assert abs(rms_db(run(eq, sine(1100.0))) - rms_db(sine(1100.0))) < 1.0


def test_stereo_stays_independent_and_nan_recovers():
    eq = ChannelEQ(FS)
    eq.configure(dict(DEFAULT_CH_EQ, on=True, mid=6.0))
    x = sine(900.0, 4096)
    x[:, 1] = 0.0
    y = run(eq, x)
    assert np.abs(y[:, 1]).max() == 0.0 and np.abs(y[:, 0]).max() > 0.25
    bad = sine(900.0, 256)
    bad[10, 0] = np.nan
    eq.process(bad, 256)
    y = run(eq, sine(900.0, 2048))
    assert np.isfinite(y[1024:]).all()


def test_every_band_acts_and_they_add_up():
    eq = ChannelEQ(FS)
    v = dict(DEFAULT_CH_EQ, on=True, low=4.0, high=-4.0, **{k: 3.0 for k, _ in PEAKS})
    eq.configure(v)
    assert eq.active
    resp = eq.response(np.array([70.0, 150.0, 300.0, 700.0, 1500.0, 3000.0, 6000.0, 16000.0]))
    assert resp[1:7].min() > 2.0 and resp[0] > 1.0 and resp[7] < -2.0
    for k, _ in PEAKS:                                # cada banda sozinha liga o EQ
        one = ChannelEQ(FS)
        one.configure(dict(DEFAULT_CH_EQ, on=True, **{k: 3.0}))
        assert one.active


def test_eq_saved_by_160_keeps_its_sound():
    """A 1.6.0 tinha as prateleiras fixas em 220 Hz e 4,5 kHz; o EQ salvo não muda de som ao abrir."""
    old = {"lowcut": 20.0, "low": 3.0, "mid_f": 900.0, "mid": 2.0, "mid_q": 0.8, "high": -2.0,
           "highcut": 20000.0, "on": True}
    v = clean_ch_eq(old)
    assert v["low_f"] == 220.0 and v["high_f"] == 4500.0 and v["mid_f"] == 900.0 and v["mid"] == 2.0
    assert clean_ch_eq({})["low_f"] == DEFAULT_CH_EQ["low_f"]


def test_clean_rejects_junk_from_files():
    v = clean_ch_eq({"low": 99, "mid": "x", "on": 1, "lowcut": float("nan"), "evil": 3, "highcut": 5000})
    assert v["low"] == 15.0 and v["mid"] == 0.0 and v["on"] is False
    assert v["lowcut"] == DEFAULT_CH_EQ["lowcut"] and v["highcut"] == 5000.0 and "evil" not in v
    assert clean_ch_eq("lixo") == DEFAULT_CH_EQ


# ------------------------------------------------------------------ motor
def render(engine, blocks=200, frames=256):
    out = np.zeros((frames, 2), np.float32)
    got = []
    for _ in range(blocks):
        engine.instruments.tick(frames / FS)
        engine._render(None, out, frames)
        got.append(out[:, :2].copy())
    return np.concatenate(got)


@needs_sf
def test_master_eq_changes_the_output(engine):
    inst = engine.instruments
    inst.set_ready("Piano + Pad (culto)")
    inst.key_on(60, 110)
    render(engine, 30)
    base = rms_db(render(engine, 60))
    inst.set_channel_eq("master", on=True, highcut=1000.0, lowcut=800.0)
    assert engine.master_eq.active
    assert rms_db(render(engine, 60)) < base - 3
    inst.key_off(60)


@needs_sf
@pytest.mark.parametrize("use_amp", [False, True])
def test_layer_eq_changes_only_that_layer(engine, use_amp):
    inst = engine.instruments
    inst.set_ready("Piano + Pad (culto)")
    t = engine.tracks["pads"]
    t.set_param("track", "use_amp", use_amp)
    t.set_param("track", "on", True)
    inst.key_on(60, 110)
    render(engine, 30)
    base = rms_db(render(engine, 60))
    inst.set_channel_eq(0, on=True, lowcut=800.0, highcut=1000.0)
    inst.set_channel_eq(1, on=True, lowcut=800.0, highcut=1000.0)
    assert rms_db(render(engine, 60)) < base - 3
    inst.key_off(60)


@needs_sf
@pytest.mark.parametrize("target, start", [("L1", "key"), ("master", "key"), ("pad", "pad")])
def test_rta_sees_the_chosen_track_before_and_after_the_eq(engine, target, start):
    inst = engine.instruments
    inst.set_ready("Piano + Pad (culto)")
    if start == "key":
        inst.key_on(60, 110)
    else:
        inst.start_cont_pad("D")
    if target == "pad":
        inst.set_pad_eq(on=True, highcut=1000.0)
    else:
        inst.set_channel_eq(0 if target == "L1" else "master", on=True, highcut=1000.0, lowcut=800.0)
    engine.rta_track = target
    render(engine, 120)
    a = np.sqrt(np.mean(engine.rta_in ** 2))
    b = np.sqrt(np.mean(engine.rta_out ** 2))
    assert a > 1e-4 and b > 0.0 and b < a
    engine.rta_clear()
    assert not engine.rta_in.any() and not engine.rta_out.any()
    inst.all_off()


def test_eq_stays_after_sample_rate_change(engine):
    inst = engine.instruments
    inst.set_channel_eq("master", on=True, low=4.0)
    inst.set_channel_eq(2, on=True, mid=-3.0)
    engine._rebuild(44100)
    assert engine.master_eq.fs == 44100 and engine.master_eq.active
    assert engine.layer_eq[2].active and not engine.layer_eq[0].active
    engine._rebuild(48000)


# ------------------------------------------------------------------ o que vai em presets e na sessão
def test_layer_eq_goes_with_the_sound_master_eq_stays_in_the_session(engine):
    inst = engine.instruments
    inst.set_channel_eq(0, on=True, low=5.0)
    inst.set_channel_eq("master", on=True, high=-2.0)
    st = inst.get_state()
    snd = sharing.sound_state(st)
    assert snd["layer_eq"][0]["low"] == 5.0 and "master_eq" not in snd
    st = json.loads(json.dumps(st))
    other = AudioEngine().instruments
    other.load_state(st)
    assert other.layer_eq[0]["low"] == 5.0 and other.master_eq["high"] == -2.0
    assert other.engine.layer_eq[0].active and other.engine.master_eq.active
    # preset da mesma forma de um arquivo de fora
    clean = sharing.sanitize_instruments(snd, other.get_state())
    assert clean["layer_eq"][0]["low"] == 5.0


def test_old_preset_without_the_key_clears_layers_and_keeps_the_master(engine):
    inst = engine.instruments
    inst.set_channel_eq(0, on=True, low=5.0)
    inst.set_channel_eq("master", on=True, low=2.0)
    st = sharing.sound_state(inst.get_state())
    del st["layer_eq"]
    inst.load_state(st)
    assert inst.layer_eq[0] == DEFAULT_CH_EQ and not engine.layer_eq[0].active
    assert inst.master_eq["low"] == 2.0 and engine.master_eq.active


def test_ready_sound_clears_layer_eq_and_keeps_master(engine):
    inst = engine.instruments
    inst.set_channel_eq(0, on=True, low=5.0)
    inst.set_channel_eq("master", on=True, low=2.0)
    inst.set_ready("Piano + Pad (culto)")
    assert inst.layer_eq[0] == DEFAULT_CH_EQ and not engine.layer_eq[0].active
    assert engine.master_eq.active


def test_removing_a_layer_moves_the_eq_of_the_next_one(engine):
    inst = engine.instruments
    inst.add_layer("Coral")
    inst.add_layer("Sinos")
    inst.set_channel_eq(3, on=True, mid=4.0)
    inst.remove_layer(3)
    assert inst.layer_eq[2]["mid"] == 4.0 and inst.layer_eq[3] == DEFAULT_CH_EQ
    assert engine.layer_eq[2].active and not engine.layer_eq[3].active


# ------------------------------------------------------------------ a aba
def panel(win, app):
    win.dock.show_tab(EQ_TAB)
    app.processEvents()
    return win.dock.eq_panel


def test_tab_lists_inputs_and_outputs(win, app):
    p = panel(win, app)
    ids = [p.combo.itemData(i) for i in range(p.combo.count())]
    assert ids[:4] == [None, "guitar", "bass", "vocal"]
    assert ids[4] is None and "L1" in ids and "L2" in ids and "L3" not in ids
    assert ids[-2:] == ["pad", "master"]
    win.inst.add_layer("Coral")
    win.refresh_sounds()
    app.processEvents()
    assert p.combo.findData("L3") >= 0
    i = p.combo.findData(None)
    assert not p.combo.model().item(i).isEnabled()    # títulos não são escolhas


def test_guitar_uses_the_pedal_of_the_track(win, app):
    p = panel(win, app)
    p.select("guitar")
    t = win.engine.tracks["guitar"]
    assert not t.values["eq"]["on"] and p.graph.bands == list(EQ_FREQS) and not p.graph.handles
    p._band_moved(3, 6.0)
    assert t.values["eq"]["on"] and t.values["eq"]["b3"] == 6.0      # mexeu: ligou
    assert p.on.isChecked() and p.graph.gains[3] == 6.0
    assert abs(float(np.max(p.graph.curve)) - 6.0) < 1.5
    t.set_param("eq", "b3", -4.0)                     # mudou no pedal: a aba acompanha
    p._tick()
    assert p.graph.gains[3] == -4.0
    p.reset()
    assert t.values["eq"]["b3"] == 0.0


@pytest.mark.parametrize("tid, get", [
    ("L1", lambda w: w.inst.layer_eq[0]), ("L2", lambda w: w.inst.layer_eq[1]),
    ("master", lambda w: w.inst.master_eq), ("pad", lambda w: w.inst.pad_eq),
])
def test_points_move_the_eq_of_the_chosen_track(win, app, tid, get):
    p = panel(win, app)
    p.select(tid)
    assert len(p.graph.handles) == (5 if tid == "pad" else 10) and not p.graph.bands
    p.on.setChecked(False)
    p._handle_moved({"mid": 6.0, "mid_f": 1000.0})
    assert get(win)["mid"] == 6.0 and get(win)["on"] is True and p.on.isChecked()
    assert abs(float(np.max(p.graph.curve)) - 6.0) < 1.0
    p.on.setChecked(False)
    assert get(win)["on"] is False and not p.graph.curve.any()
    p.reset()
    assert get(win)["mid"] == 0.0


def test_vocal_points_and_curve_without_turning_the_mic_on(win, app):
    p = panel(win, app)
    p.select("vocal")
    v = win.engine.tracks["vocal"]
    assert not v.running
    p._handle_moved({"presence": 6.0})
    assert v.values["eq"]["presence"] == 6.0 and v.values["eq"]["on"]
    assert abs(float(np.max(p.graph.curve)) - 6.0) < 1.5
    assert not v.running                              # EQ nunca liga o microfone


def test_rta_claim_follows_the_tab(win, app, monkeypatch):
    monkeypatch.setattr(win.pages["guitar"].analyzer, "isVisible", lambda: True)
    p = panel(win, app)
    eng = win.engine
    p.select("master")
    p._tick()
    assert eng.rta_track == "master" and eng.rta_claim == "master"
    p.select("guitar")
    p._tick()
    assert eng.rta_track == "guitar" and eng.rta_claim == "guitar"
    p.select("master")
    p._tick()
    # o analisador da aba Guitarra não toma os anéis enquanto a aba Equalizador está aberta
    win.tabs.setCurrentWidget(win.pages["guitar"])
    win.dock.show_tab(EQ_TAB)
    app.processEvents()
    p._tick()
    win.pages["guitar"].analyzer._tick()
    assert eng.rta_track == "master"
    win.dock.show_tab(0)
    app.processEvents()
    assert eng.rta_claim is None and eng.rta_track is None
    win.pages["guitar"].analyzer._tick()
    assert eng.rta_track == "guitar"
    p.show_out.setChecked(True)


def test_spectrum_finds_a_tone_fast_and_without_stairs():
    from ampsim.audio.engine import RTA_N
    from ampsim.ui.analyzer import Spectrum
    s = Spectrum(FS)
    t = np.arange(RTA_N) / FS
    ring = np.zeros(RTA_N)
    assert s.update(ring, 0).max() < -60              # silêncio
    # um tom agudo que começou há só 40 ms já aparece inteiro (a FFT curta responde na hora)
    n = int(0.04 * FS)
    ring[-n:] = 0.5 * np.sin(2 * np.pi * 3000 * t[:n])
    lv = s.update(ring, 0).copy()
    assert abs(s.freqs[int(np.argmax(lv))] - 3000) < 300
    assert lv.max() > -30
    # desce em ritmo constante, e a linha de pico fica para trás
    ring[:] = 0.0
    time_step = s.update(ring, 0).copy()
    assert time_step.max() <= lv.max() and s.peak.max() >= time_step.max()
    # graves: curva sem degraus (raias vizinhas não ficam com o mesmo valor por várias bandas)
    s = Spectrum(FS)
    rng = np.random.default_rng(3)
    lv = s.update(rng.standard_normal(RTA_N) * 0.1, 0)
    low = lv[s.freqs < 100]
    assert np.mean(np.diff(low) == 0.0) < 0.05
    # o ruído branco sobe com a inclinação (+3 dB por oitava): agudos acima dos graves na tela
    assert lv[s.freqs > 8000].mean() > lv[s.freqs < 100].mean() + 5


def test_hover_readout_and_point_info(win, app):
    from PySide6.QtCore import QPointF
    p = panel(win, app)
    p.select("master")
    g = p.graph
    infos = []
    g.pointInfo.connect(infos.append)
    r = g._area()
    c = g._handle_pos(g.handles[4], r)                # banda 3 (a antiga "Médios")
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QMouseEvent
    ev = QMouseEvent(QEvent.MouseMove, QPointF(c), QPointF(c), Qt.NoButton, Qt.NoButton, Qt.NoModifier)
    g.mouseMoveEvent(ev)
    assert infos and infos[-1].startswith("Banda 3") and "700 Hz" in infos[-1] and "Q" in infos[-1]
    assert p.hint.text() == infos[-1]
    assert not g.grab().isNull()                      # desenha a leitura sem erro
    g.leaveEvent(QEvent(QEvent.Leave))
    assert p.hint.text() == p.tip and g._hover is None


def test_rta_draws_when_audio_is_on(win, app):
    p = panel(win, app)
    eng = win.engine
    eng.stream = object()
    try:
        eng.rta_in[:] = np.sin(np.arange(len(eng.rta_in)) * 0.1) * 0.2
        eng.rta_out[:] = eng.rta_in
        p.show_in.setChecked(True)
        p._tick()
        assert p.graph.rta_out is not None and p.graph.rta_in is not None
        p.graph.grab()                                # desenha sem erro
        p.show_out.setChecked(False)
        p.show_in.setChecked(False)
        p._tick()
        assert p.graph.rta_out is None and p.graph.rta_in is None and eng.rta_track is None
    finally:
        eng.stream = None
        p.show_out.setChecked(True)


def test_graph_grows_with_the_bottom_bar(win, app):
    p = panel(win, app)
    small = p.graph.height()
    assert small >= 80
    win.dock.setMinimumHeight(360)
    win.resizeDocks([win.panels.docks["barra"]], [360], __import__("PySide6.QtCore").QtCore.Qt.Vertical)
    app.processEvents()
    assert p.graph.height() > small + 30
    win.dock._fit_height()


def test_every_target_paints_at_the_small_size(win, app):
    p = panel(win, app)
    for i in range(p.combo.count()):
        tid = p.combo.itemData(i)
        if tid:
            p.select(tid)
            app.processEvents()
            assert not p.grab().isNull()
    sb = win.dock.stack.currentWidget().horizontalScrollBar()
    assert not sb.isVisible()                         # o cabeçalho cabe na barra


def test_tab_choice_comes_back_with_the_session(win, app):
    p = panel(win, app)
    p.select("L2")
    p.show_in.setChecked(True)
    st = p.get_state()
    p.select("master")
    p.show_in.setChecked(False)
    p.load_state(json.loads(json.dumps(st)))
    assert p.target_id == "L2" and p.show_in.isChecked()
    p.load_state({"target": "L9"})                    # camada que não existe mais
    assert p.target_id == "L2"
    p.load_state("lixo")
    win.inst.add_layer("Coral")
    win.refresh_sounds()
    p.select("L3")
    win.inst.remove_layer(3)
    win.refresh_sounds()
    app.processEvents()
    assert p.target_id == "master"                    # a camada saiu: volta para o Master
    p.show_in.setChecked(False)


# ------------------------------------------------------------------ MIDI: a tecla F3 que troca timbre
F3 = 53
NOTE_ON = 0x90


def sounds(inst):
    return inst.ready, inst.keys["sound1"]


def test_key_learned_as_button_changes_the_sound_and_does_not_play(engine):
    """A causa do "F3 troca o timbre": a tecla virou o botão PLAY/STOP no assistente. Reproduz o sintoma."""
    inst = engine.instruments
    played = []
    inst.key_on = lambda n, v: played.append(n)
    inst.handle_midi(NOTE_ON, F3, 90)
    assert played == [F3]                             # controlador limpo: F3 é só uma tecla
    assert inst.describe_midi("note", 0, F3, 90).endswith("tecla F3")
    inst.mapping["buttons"][1] = ["note", 0, F3]      # STOP = "Próximo timbre" (o padrão)
    before = sounds(inst)
    played.clear()
    inst.handle_midi(NOTE_ON, F3, 90)
    assert sounds(inst) != before and not played
    assert "botão STOP (Próximo timbre)" in inst.describe_midi("note", 0, F3, 90)
    # o monitor também diz ao soltar a tecla, na mesma ordem de handle_midi
    assert "botão STOP" in inst.describe_midi("note", 0, F3, 0)


def test_new_controller_has_no_key_bound(engine):
    inst = engine.instruments
    m = inst.default_mapping("SMK-25 MIDI")
    assert m["buttons"] == [None] * len(BUTTONS)
    assert not any(p == [0, F3] for p in m["pads"] + m["pads_b"])


def test_wizard_does_not_take_a_key_pressed_by_accident(engine):
    inst = engine.instruments
    inst.start_learning(("buttons",))
    inst.handle_midi(NOTE_ON, F3, 90)                 # encostou na tecla F3
    assert inst.mapping["buttons"][0] is None and inst.learn_steps[0] == ("buttons", 0)
    assert "F3 parece uma tecla" in inst.learning_prompt()
    inst.handle_midi(0xB0, 20, 127)                   # agora o botão de verdade (por CC)
    assert inst.mapping["buttons"][0] == ["cc", 0, 20] and inst.learn_steps[0] == ("buttons", 1)
    assert "parece" not in inst.learning_prompt()
    inst.handle_midi(NOTE_ON, 98, 127)                # botão que manda nota com força fixa: vale de primeira
    assert inst.mapping["buttons"][1] == ["note", 0, 98]
    inst.handle_midi(NOTE_ON, 90, 100)                # botão com outra força: vale no segundo toque
    assert inst.mapping["buttons"][2] is None
    inst.handle_midi(NOTE_ON, 90, 100)
    assert inst.mapping["buttons"][2] == ["note", 0, 90]
    inst.stop_learning()
    assert inst.learning_prompt() == ""


def test_map_list_shows_buttons_and_can_remove_a_key(win, app):
    win.dock.show_tab(2)
    win.inst.mapping["buttons"][0] = ["note", 0, F3]
    rows = win.dock.map_rows()
    row = next(r for r in rows if r[1] == "btn:0")
    assert "PLAY" in row[2] and row[3] == ["note", 0, F3]
    win.dock.remove_map("btn:0")
    assert win.inst.mapping["buttons"][0] is None


# ------------------------------------------------------------------ MIDI: resetar
def map_everything(inst):
    inst.mapping["buttons"][0] = ["note", 0, F3]
    inst.mapping["knobs"][1] = [0, 21]
    inst.mapping["pads"][0] = [3, 70]
    inst.free_map["Reverb"] = ["cc", 0, 74]
    inst.ctl_map["guitar/delay/mix"] = {"key": ["cc", 0, 75], "label": "Delay"}
    inst.button_latch[2] = True
    inst.button_funcs[0] = "Tap tempo (BPM)"
    inst.knob_funcs[1] = "Reverb"


def test_reset_clears_this_controller_only(engine):
    inst = engine.instruments
    inst.use_midi_device("SMK-25 MIDI")
    map_everything(inst)
    inst.use_midi_device("Outro teclado")
    inst.mapping["knobs"][0] = [0, 30]
    inst.use_midi_device("SMK-25 MIDI")
    assert inst.mapping["buttons"][0] == ["note", 0, F3]
    inst.start_learning()
    inst.reset_midi_map()
    assert not inst.learn_steps
    assert inst.mapping == inst.default_mapping("SMK-25 MIDI")
    assert inst.free_map == {} and inst.ctl_map == {} and not any(inst.button_latch)
    assert inst.button_funcs[0] == "Tap tempo (BPM)" and inst.knob_funcs[1] == "Reverb"
    # F3 volta a ser tecla, e o reset vale depois de trocar de controlador e voltar
    played = []
    inst.key_on = lambda n, v: played.append(n)
    inst.handle_midi(NOTE_ON, F3, 90)
    assert played == [F3]
    inst.use_midi_device("Outro teclado")
    assert inst.mapping["knobs"][0] == [0, 30]        # o outro controlador não mudou
    inst.use_midi_device("SMK-25 MIDI")
    assert inst.mapping["buttons"][0] is None and inst.free_map == {}


def test_reset_keeps_psr_keys_free(engine):
    inst = engine.instruments
    inst.use_midi_device("2- Digital Keyboard-1 PSR-E473")
    inst.mapping["buttons"][0] = ["note", 0, F3]
    inst.reset_midi_map()
    assert inst.mapping == inst.default_mapping(inst.midi_device)


@pytest.mark.parametrize("answer, learning", [("map", True), ("only", False)])
def test_reset_button(win, app, monkeypatch, answer, learning):
    inst = win.inst
    map_everything(inst)
    win.dock.show_tab(2)
    monkeypatch.setattr(win.dock, "_reset_question", lambda name: answer)
    win.dock.reset_map_btn.click()
    app.processEvents()
    assert inst.mapping["buttons"][0] is None and inst.free_map == {} and inst.ctl_map == {}
    assert bool(inst.learn_steps) is learning
    assert "apagado" in win.dock.midi_log[-1]
    inst.stop_learning()


def test_reset_button_cancel_changes_nothing(win, app, monkeypatch):
    inst = win.inst
    map_everything(inst)
    monkeypatch.setattr(win.dock, "_reset_question", lambda name: None)
    win.dock.reset_map_btn.click()
    assert inst.mapping["buttons"][0] == ["note", 0, F3] and inst.free_map


def test_reset_is_saved_with_the_session(win, app, monkeypatch):
    inst = win.inst
    map_everything(inst)
    monkeypatch.setattr(win.dock, "_reset_question", lambda name: "only")
    win.dock.ask_reset_midi_map()
    win.save_state()
    st = json.loads(storage.STATE_FILE.read_text(encoding="utf-8"))
    assert st["instruments"]["mapping"]["buttons"] == [None] * len(BUTTONS)
    assert st["instruments"]["free_map"] == {}
