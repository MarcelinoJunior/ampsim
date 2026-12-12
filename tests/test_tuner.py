"""Afinador (dsp/tuner.py e ui/tuner_window.py): a leitura, o motor, o silêncio enquanto afina e a janela."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.path.isdir("C:/Windows/Fonts"):
    os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")

import numpy as np  # noqa: E402
import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from ampsim import midi_map as MM  # noqa: E402
from ampsim import storage  # noqa: E402
from ampsim.dsp import tuner as T  # noqa: E402
from ampsim.dsp import layout as Ly  # noqa: E402


def cents(a, b):
    return 1200.0 * np.log2(a / b)


def corda(f, fs, dur=T.ANALYSIS_S, fund=1.0, inh=0.0002, noise=1e-3, level=0.2, seed=1, start=0.1):
    """Corda sintética: harmônicos que caem mais rápido que a fundamental e saem um pouco agudos, e ruído de cabo."""
    rng = np.random.default_rng(seed)
    t = start + np.arange(int(fs * dur)) / fs
    y = np.zeros_like(t)
    for k in range(1, 16):
        fk = k * f * np.sqrt(1 + inh * k * k)
        if fk > fs * 0.45:
            break
        y += (fund if k == 1 else 1.0 / k) * np.exp(-t * (1.0 + 0.5 * k)) * np.sin(2 * np.pi * fk * t + rng.uniform(0, 6))
    y *= level / np.abs(y).max()
    return y + noise * rng.standard_normal(len(t))


# ------------------------------------------------------------------ a leitura
@pytest.mark.parametrize("fs", [44100, 48000, 96000])
@pytest.mark.parametrize("instrument", ["Guitarra", "Violão", "Baixo 4 cordas", "Baixo 5 cordas", "Ukulele"])
def test_every_string_reads_within_a_cent_or_so(instrument, fs):
    strings = T.strings_of(instrument)
    lo, hi = T.search_range(strings)
    for midi in strings:
        for detune in (-30.0, -6.0, 0.0, 4.5, 25.0):
            f = T.hz_of(midi) * 2 ** (detune / 1200)
            assert abs(cents(T.detect(corda(f, fs), fs, lo, hi), f)) < 1.5, (midi, detune)


@pytest.mark.parametrize("midi", [23, 28, 33, 40, 45])
def test_weak_fundamental_is_not_read_an_octave_up(midi):
    """Fundamental bem abaixo do 2º harmônico: comum em captador perto da ponte e em caixa pequena."""
    f = T.hz_of(midi)
    assert abs(cents(T.detect(corda(f, 48000, fund=0.25), 48000, *T.search_range((midi,))), f)) < 2.0


def test_thick_string_reads_its_fundamental_not_the_sharp_harmonics():
    f = T.hz_of(23)
    assert abs(cents(T.detect(corda(f, 48000, inh=0.001), 48000, *T.search_range((23,))), f)) < 2.0


def test_chromatic_covers_the_whole_range():
    for midi in (24, 36, 48, 60, 72, 84, 88):
        f = T.hz_of(midi)
        assert abs(cents(T.detect(corda(f, 48000), 48000), f)) < 2.0, midi


def test_no_note_in_silence_noise_or_a_little_hum():
    rng = np.random.default_rng(3)
    n = int(T.ANALYSIS_S * 48000)
    assert T.detect(np.zeros(n), 48000) == 0.0
    assert T.detect(1e-5 * rng.standard_normal(n), 48000) == 0.0
    assert T.detect(0.05 * rng.standard_normal(n), 48000) == 0.0
    hum = 0.0005 * np.sin(2 * np.pi * 60 * np.arange(n) / 48000)        # zumbido abaixo do portão (-62 dBFS)
    assert T.detect(hum, 48000, *T.search_range(T.strings_of("Guitarra"))) == 0.0


def test_short_input_is_no_note_not_a_crash():
    assert T.detect(np.zeros(10), 48000) == 0.0
    assert T.detect(0.2 * np.sin(np.arange(300) * 0.1), 48000) == 0.0


def test_reference_a4_moves_the_reading():
    r = T.TunerReader()
    midi, live = r.push(442.0, 442, 0.0)
    assert live and abs(midi - 69.0) < 1e-9
    r = T.TunerReader()
    midi, _ = r.push(442.0, 440, 0.0)
    assert abs((midi - 69.0) * 100 - cents(442.0, 440.0)) < 1e-6


def test_reader_ignores_an_isolated_wrong_reading_and_holds_the_last_one():
    r = T.TunerReader()
    for k in range(4):
        r.push(82.41, 440, k * 0.04)
    midi, _ = r.push(164.82, 440, 0.2)                  # um salto de oitava isolado
    assert abs(midi - 40.0) < 0.05
    midi, live = r.push(0.0, 440, 0.3)                  # a corda parou
    assert not live and abs(midi - 40.0) < 0.05
    assert r.push(0.0, 440, 0.3 + T.HOLD_S + 0.2) == (None, False)


def test_next_string_takes_over_quickly():
    r = T.TunerReader()
    for k in range(5):
        r.push(T.hz_of(40), 440, k * 0.04)
    for k in range(3):
        midi, _ = r.push(T.hz_of(45), 440, 0.2 + k * 0.04)
    assert abs(midi - 45.0) < 0.05                      # 3 leituras: 120 ms


# ------------------------------------------------------------------ instrumentos e cordas
def test_instruments_and_tunings():
    assert [T.note_name(n) for n in T.strings_of("Guitarra")] == ["E2", "A2", "D3", "G3", "B3", "E4"]
    assert T.strings_of("Violão") == T.strings_of("Guitarra")
    assert [T.note_name(n) for n in T.strings_of("Baixo 4 cordas")] == ["E1", "A1", "D2", "G2"]
    assert [T.note_name(n) for n in T.strings_of("Baixo 5 cordas")] == ["B0", "E1", "A1", "D2", "G2"]
    assert [T.note_name(n) for n in T.strings_of("Ukulele")] == ["G4", "C4", "E4", "A4"]
    assert T.strings_of("Cromático") == ()
    assert [T.note_name(n) for n in T.strings_of("Guitarra", T.TUNINGS[1])] == ["D#2", "G#2", "C#3", "F#3", "A#3", "D#4"]
    assert T.strings_of("Guitarra", T.TUNINGS[2])[0] == 38
    assert T.strings_of("Guitarra", T.TUNINGS[3]) == (38, 45, 50, 55, 59, 64)
    assert T.TUNINGS[3] not in T.tunings_for("Ukulele") and T.tunings_for("Cromático") == T.TUNINGS[:1]


def test_reading_picks_the_string_and_says_what_to_do():
    strings = T.strings_of("Guitarra")
    r = T.reading(44.8, strings)
    assert r["note"] == "A2" and r["string"] == 1 and abs(r["cents"] + 20) < 1e-6
    assert T.advice(r["cents"]) == "Apertar"
    assert T.advice(20.0) == "Afrouxar" and T.advice(2.9) == "Afinado" and T.advice(-3.0) == "Afinado"
    r = T.reading(38.0, strings, locked=2)              # corda bem frouxa, travada na 4ª (D3)
    assert r["note"] == "D3" and r["cents"] == -1200.0 and r["played"] == "D2"
    assert T.reading(None, strings) is None
    r = T.reading(69.2, ())                             # cromático: a nota mais perto
    assert r["note"] == "A4" and r["string"] is None and abs(r["cents"] - 20) < 1e-6
    r = T.reading(69.1, T.strings_of("Ukulele"))        # o A do ukulele é a 4ª, mesmo fora da ordem de altura
    assert r["string"] == 3


def test_saved_settings_are_cleaned():
    d = T.clean_state({"instrumento": {"guitar": "Ukulele", "bass": "Banjo", "x": "Guitarra"}, "afinacao": "???",
                       "a4": 999, "mudo": "sim"})
    assert d["instrumento"] == {"guitar": "Ukulele", "bass": "Baixo 4 cordas", "vocal": "Violão"}
    assert d["afinacao"] == T.TUNINGS[0] and d["a4"] == 440 and d["mudo"] is True
    assert T.clean_state(None)["instrumento"]["bass"] == "Baixo 4 cordas"
    assert T.clean_state({"a4": True})["a4"] == 440 and T.clean_state({"a4": 432, "mudo": False})["a4"] == 432
    assert T.clean_state({"mudo": False})["mudo"] is False


# ------------------------------------------------------------------ o motor
@pytest.fixture()
def engine():
    from ampsim.audio.engine import AudioEngine
    return AudioEngine()


def _feed(e, f, blocks, ch=0, n=256, on_out=None):
    out = np.zeros((n, 2), np.float32)
    ind = np.zeros((n, 4), np.float32)
    pos = getattr(e, "_test_pos", 0)
    for _ in range(blocks):
        ind[:, ch] = 0.3 * np.sin(2 * np.pi * f * (pos + np.arange(n)) / e.fs)
        pos += n
        e._render(ind, out, n)
        if on_out is not None:
            on_out(out.copy())
    e._test_pos = pos


def test_ring_only_while_the_tuner_is_open_and_with_the_track_off_too(engine):
    e = engine
    _feed(e, 110.0, 4)
    assert e.tuner_pos == 0 and not e.tuner_ring.any()
    e.tuner_track = "guitar"
    e.tracks["guitar"].set_param("track", "on", False)  # afina com a trilha desligada
    _feed(e, 110.0, 60)
    assert abs(T.detect(e.tuner_read(int(T.ANALYSIS_S * e.fs)), e.fs) - 110.0) < 0.1
    e.tuner_track = None
    pos = e.tuner_pos
    _feed(e, 110.0, 4)
    assert e.tuner_pos == pos


def test_tuner_reads_the_channel_of_its_track(engine):
    e = engine
    e.tuner_track = "bass"
    _feed(e, 110.0, 60, ch=e.input_channel["guitar"])
    assert not e.tuner_ring.any()
    _feed(e, 55.0, 60, ch=e.input_channel["bass"])
    assert abs(T.detect(e.tuner_read(int(T.ANALYSIS_S * e.fs)), e.fs) - 55.0) < 0.1


def test_channel_that_does_not_exist_does_not_crash(engine):
    e = engine
    e.input_channel["guitar"] = 30
    e.tuner_track = "guitar"
    _feed(e, 110.0, 4)
    assert e.tuner_pos == 0


def test_tuner_read_wraps_around_the_ring(engine):
    e = engine
    n = len(e.tuner_ring)
    e.tuner_ring[:] = np.arange(n)
    e.tuner_pos = 3
    assert list(e.tuner_read(6)) == [n - 3, n - 2, n - 1, 0, 1, 2]
    e.tuner_pos = 10
    assert list(e.tuner_read(4)) == [6, 7, 8, 9]


@pytest.mark.parametrize("track", ["guitar", "vocal"])
def test_silence_while_tuning_has_no_click_and_changes_no_setting(engine, track):
    e = engine
    t = e.tracks[track]
    if track == "vocal":
        t.set_switch("on", True)
    before = dict(t.values["track"])
    ch = e.input_channel[track]
    blocks = []
    _feed(e, 220.0, 40, ch=ch)
    _feed(e, 220.0, 20, ch=ch, on_out=blocks.append)
    t.set_tuner_mute(True)
    _feed(e, 220.0, 30, ch=ch, on_out=blocks.append)
    after_mute = np.concatenate(blocks)[-256:]
    t.set_tuner_mute(False)
    _feed(e, 220.0, 30, ch=ch, on_out=blocks.append)
    x = np.concatenate(blocks)[:, 0]
    level = np.abs(x[:20 * 256]).max()
    assert level > 0.01
    assert np.abs(after_mute).max() < level * 0.002      # silêncio de verdade
    assert np.abs(np.diff(x)).max() < np.abs(np.diff(x[:20 * 256])).max() * 1.3      # sem degrau na rampa
    assert np.abs(x[-256:]).max() > level * 0.5          # o som voltou
    assert t.values["track"] == before and "tuner_mute" not in t.get_state()["values"]["track"]


def test_mute_of_the_track_keeps_effects_running_and_comes_back(engine):
    e = engine
    t = e.tracks["guitar"]
    blocks = []
    _feed(e, 220.0, 20)
    _feed(e, 220.0, 10, on_out=blocks.append)
    level = np.abs(np.concatenate(blocks)).max()
    t.set_param("track", "mute", True)
    assert t.values["track"]["mute"] is True and t.get_state()["values"]["track"]["mute"] is True
    blocks.clear()
    _feed(e, 220.0, 30, on_out=blocks.append)
    assert np.abs(np.concatenate(blocks)[-256:]).max() < level * 0.002
    t.meters()
    _feed(e, 220.0, 2)
    assert t.meters()[0] > 0.1                           # a entrada continua medindo
    t.set_param("track", "mute", False)
    blocks.clear()
    _feed(e, 220.0, 30, on_out=blocks.append)
    assert np.abs(np.concatenate(blocks)[-256:]).max() > level * 0.5


def test_volume_knob_has_no_step_anymore(engine):
    e = engine
    t = e.tracks["guitar"]
    blocks = []
    _feed(e, 220.0, 30, on_out=blocks.append)
    steady = np.abs(np.diff(np.concatenate(blocks)[:, 0])).max()
    blocks.clear()
    t.set_param("track", "volume", -30.0)
    _feed(e, 220.0, 30, on_out=blocks.append)
    x = np.concatenate(blocks)[:, 0]
    assert np.abs(np.diff(x)).max() <= steady * 1.05
    assert np.abs(x[-256:]).max() < np.abs(x[:64]).max() * 0.1


def test_old_session_without_mute_loads(engine):
    t = engine.tracks["guitar"]
    state = t.get_state()
    del state["values"]["track"]["mute"]
    t.load_state(state)
    assert t.values["track"]["mute"] is False and t.D[Ly.T_VOL] > 0


# ------------------------------------------------------------------ a janela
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


def _play(win, f, ticks=8):
    """Põe a corda no anel e deixa a janela ler, como se o áudio estivesse ligado."""
    e = win.engine
    x = 0.2 * np.sin(2 * np.pi * f * np.arange(len(e.tuner_ring)) / e.fs)
    e.tuner_ring[:] = x
    e.tuner_pos = 0
    t = win.tuner
    t._problem = lambda: ""
    for _ in range(ticks):
        t.tick()


@pytest.mark.parametrize("track, instrument, strings", [
    ("guitar", "Guitarra", 6), ("bass", "Baixo 4 cordas", 4), ("vocal", "Violão", 6),
])
def test_button_of_the_track_opens_on_its_input(win, app, track, instrument, strings):
    page = win.pages[track]
    win.tabs.setCurrentWidget(page)
    page.tuner_btn.click()
    app.processEvents()
    t = win.tuner
    assert t.isVisible() and t.track_name == track and win.engine.tuner_track == track
    assert page.tuner_btn.isChecked() and t.inst_combo.currentText() == instrument
    assert len(t.string_btns) == strings and win.engine.tracks[track].tuner_mute
    if track == "vocal":
        assert "desligado" in page.mute_label.text()     # microfone desligado já não soa: esse é o aviso
        win.engine.tracks[track].set_switch("on", True)
        page._update_mute_label()
    assert "Afinando" in page.mute_label.text()
    page.tuner_btn.click()                               # o mesmo botão fecha
    app.processEvents()
    assert not t.isVisible() and win.engine.tuner_track is None and not page.tuner_btn.isChecked()
    assert not win.engine.tracks[track].tuner_mute and "Afinando" not in page.mute_label.text()


def test_reading_shows_note_string_and_advice(win, app):
    win.open_tuner("bass")
    app.processEvents()
    t = win.tuner
    _play(win, T.hz_of(33) * 2 ** (-20 / 1200))         # A1, 20 cents abaixo
    assert t.last["note"] == "A1" and t.last["string"] == 1 and abs(t.last["cents"] + 20) < 1.5 and t.live
    assert t.remote_text().startswith("A1 -") and t.remote_text().endswith("apertar")
    assert t.string_btns[1].styleSheet() and not t.string_btns[0].styleSheet()      # a corda que soa acende
    t.grab()
    _play(win, T.hz_of(33))
    assert abs(t.last["cents"]) < T.GOOD_CENTS and C_GREEN in t.string_btns[1].styleSheet()
    t.grab()
    t._string_clicked(3)                                 # trava na 1ª (G2): corda muito frouxa
    _play(win, T.hz_of(33))
    assert t.last["note"] == "G2" and t.string_btns[3].isChecked() and t.last["cents"] < -50
    t.grab()
    t._string_clicked(3)
    _play(win, T.hz_of(33))
    assert t.locked is None and t.last["note"] == "A1"


C_GREEN = __import__("ampsim.ui.theme", fromlist=["C"]).C["green"]


def test_says_what_is_missing_instead_of_reading_nothing(win, app):
    win.open_tuner("guitar")
    app.processEvents()
    t = win.tuner
    t.tick()
    assert t.status.text() == "Ligue o áudio" and t.last is None
    t.gauge.grab()


def test_choosing_another_input_gives_the_first_track_its_sound_back(win, app):
    win.open_tuner("guitar")
    app.processEvents()
    t = win.tuner
    e = win.engine
    assert e.tracks["guitar"].tuner_mute
    t.input_combo.setCurrentIndex(t.input_combo.findData("bass"))
    t.input_combo.activated.emit(t.input_combo.currentIndex())
    app.processEvents()
    assert e.tuner_track == "bass" and e.tracks["bass"].tuner_mute and not e.tracks["guitar"].tuner_mute
    assert t.inst_combo.currentText() == "Baixo 4 cordas" and win.pages["bass"].tuner_btn.isChecked()
    assert not win.pages["guitar"].tuner_btn.isChecked()


def test_switch_keeps_the_sound_on_if_the_musician_wants(win, app):
    win.open_tuner("guitar")
    app.processEvents()
    t = win.tuner
    t.mute_sw.setChecked(False)
    t.tick()
    assert not win.engine.tracks["guitar"].tuner_mute
    t.mute_sw.setChecked(True)
    assert win.engine.tracks["guitar"].tuner_mute


def test_instrument_tuning_and_a4_change_the_strings_and_go_to_the_session(win, app):
    win.open_tuner("guitar")
    app.processEvents()
    t = win.tuner
    t.inst_combo.setCurrentText("Ukulele")
    t._instrument_changed()
    assert len(t.string_btns) == 4 and t.tuning_combo.findText(T.TUNINGS[3]) < 0
    assert t.string_btns[0].text().endswith("G4")
    t.inst_combo.setCurrentText("Cromático")
    t._instrument_changed()
    assert not t.string_btns and not t.tuning_combo.isEnabled()
    _play(win, 261.63)
    assert t.last["note"] == "C4" and t.last["string"] is None
    t.inst_combo.setCurrentText("Guitarra")
    t._instrument_changed()
    t.tuning_combo.setCurrentText(T.TUNINGS[1])
    t._tuning_changed()
    assert t.string_btns[0].text().endswith("D#2")
    t.a4.setValue(442)
    t.mute_sw.setChecked(False)
    win.save_state()
    saved = storage.load_state()["ui"]["afinador"]
    assert saved["a4"] == 442 and saved["mudo"] is False and saved["afinacao"] == T.TUNINGS[1]
    assert saved["instrumento"]["guitar"] == "Guitarra"
    t2 = type(t)(win, "guitar", saved)
    assert t2.a4.value() == 442 and t2.tuning_combo.currentText() == T.TUNINGS[1] and not t2.mute_sw.isChecked()
    t2.deleteLater()


def test_each_input_remembers_its_instrument(win, app):
    win.open_tuner("vocal")
    app.processEvents()
    t = win.tuner
    t.inst_combo.setCurrentText("Ukulele")
    t._instrument_changed()
    t.set_track("guitar")
    assert t.inst_combo.currentText() == "Guitarra"
    t.set_track("vocal")
    assert t.inst_combo.currentText() == "Ukulele"


def test_esc_closes_and_gives_the_sound_back(win, app):
    win.open_tuner("guitar")
    app.processEvents()
    win.tuner.reject()
    app.processEvents()
    assert not win.tuner.isVisible() and not win.engine.tracks["guitar"].tuner_mute


def test_closing_the_program_with_the_tuner_open(win, app):
    win.open_tuner("guitar")
    app.processEvents()
    win.close()
    assert win.engine.tuner_track is None and not win.engine.tracks["guitar"].tuner_mute
    assert storage.load_state()["tracks"]["guitar"]["values"]["track"]["mute"] is False


def test_tools_menu_opens_on_the_open_tab(win, app):
    win.tabs.setCurrentWidget(win.pages["bass"])
    app.processEvents()
    next(a for a in win.tools_menu.actions() if a.text() == "Afinador…").trigger()
    app.processEvents()
    assert win.tuner.track_name == "bass"
    win.tuner.close()
    win.tabs.setCurrentWidget(win.pages["pads"])
    app.processEvents()
    next(a for a in win.tools_menu.actions() if a.text() == "Afinador…").trigger()
    app.processEvents()
    assert win.tuner.track_name == "guitar"


# ------------------------------------------------------------------ controlador
@pytest.mark.parametrize("track", ["guitar", "bass", "vocal"])
def test_tuner_and_mute_can_go_on_a_pedal(win, app, track):
    for key, name in (("tuner", "Afinador"), ("mute", "Mudo")):
        tid = f"{track}/track/{key}"
        info = MM.target_info(tid)
        assert info["kind"] == "switch" and name in info["label"]
        assert tid in MM.track_targets(track) and tid in win.pages[track].controls_by_id
    ctl = win.inst.ctl
    assert ctl.apply(f"{track}/track/tuner", None, "note", 127)
    app.processEvents()
    assert win.tuner_open_on(track) and win.pages[track].tuner_btn.isChecked()
    assert ctl.apply(f"{track}/track/tuner", None, "note", 127)
    app.processEvents()
    assert not win.tuner_open_on(track)
    ctl.apply(f"{track}/track/mute", None, "note", 127)
    assert win.engine.tracks[track].values["track"]["mute"] is True
    from ampsim.ui import ctl_map_ui
    ctl_map_ui.sync_widgets(win, [f"{track}/track/mute"])
    assert win.pages[track].mute_btn.isChecked() and win.pages[track].mute_btn.text() == "MUDO"


def test_mapped_tuner_survives_the_session_cleanup():
    d = {"guitar/track/tuner": {"key": ["note", 0, 60], "label": "x"}, "bass/track/mute": {"key": ["cc", 0, 20]},
         "guitar/track/talk": {"key": ["cc", 0, 21]}}
    out = MM.clean_ctl_map(d)
    assert "guitar/track/tuner" in out and "bass/track/mute" in out
    assert "guitar/track/talk" not in out                # só a Vocal tem modo fala


def test_buttons_work_before_the_window_exists(win, app):
    assert win.tuner is None
    win.sync_tuner_buttons()
    assert not win.tuner_open_on("guitar")
