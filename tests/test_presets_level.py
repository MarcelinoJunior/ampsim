"""Presets de guitarra e baixo: volume igual entre eles, nada estoura, e o canal Gate/Ganho/Compressor da trilha."""
import os

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.path.isdir("C:/Windows/Fonts"):
    os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")

from PySide6.QtWidgets import QApplication  # noqa: E402

from ampsim import storage  # noqa: E402
from ampsim.audio.engine import AudioEngine  # noqa: E402
from ampsim.dsp.nam import CAPTURE_TRIM_DB, list_captures  # noqa: E402
from ampsim.dsp.params import AMP_MODELS, EFFECT_BY_KEY  # noqa: E402
from ampsim.dsp.track import TrackDSP  # noqa: E402
from ampsim.presets import FACTORY, LEVEL_TARGET_DB  # noqa: E402

FS = 48000
BLOCK = 256
needs_captures = pytest.mark.skipif(not list_captures(), reason="capturas não baixadas (tools/baixar_extras.py)")


def pluck(kind):
    """A palhetada usada para calibrar os presets: acorde (ou nota de baixo) com pico de um captador comum."""
    t = np.arange(int(FS * 3.0)) / FS
    x = np.zeros_like(t)
    notes = (82.4, 123.5, 164.8, 207.7, 246.9, 329.6) if kind == "guitar" else (41.2, 82.4)
    step = 0.03 if kind == "guitar" else 1.2
    for i, f in enumerate(notes):
        tt = np.clip(t - i * step, 0, None)
        on = (t >= i * step)
        for h in range(1, 12):
            if f * h < 8000:
                x += on * np.sin(2 * np.pi * f * h * tt) * np.exp(-tt * (1.2 + 0.5 * h)) / h ** 1.1
    x *= (0.25 if kind == "guitar" else 0.3) / np.abs(x).max()
    return x.astype(np.float32).reshape(-1, 1)


def render(kind, values):
    src = pluck(kind)
    t = TrackDSP(FS)
    t.values["track"]["on"] = True
    st = {"values": dict(values), "ir_path": None}
    st["values"]["track"] = dict(t.values["track"])
    t.load_state(st)
    assert t.nam_error is None
    mix = np.zeros((BLOCK, 2))
    out = []
    for i in range(0, len(src) - BLOCK, BLOCK):
        mix[:] = 0.0
        AudioEngine._run_track(t, src[i:i + BLOCK], 0, BLOCK, mix)
        out.append(mix.copy())
    return np.concatenate(out)[int(0.2 * FS):]


def names(kind):
    return [n for n in FACTORY[kind] if not n.startswith("DI")]


@needs_captures
@pytest.mark.parametrize("kind", ["guitar", "bass"])
def test_all_presets_have_the_same_volume_and_do_not_clip(kind):
    bad = []
    for name in names(kind):
        y = render(kind, FACTORY[kind][name]["values"])
        assert np.isfinite(y).all(), name
        rms = 20 * np.log10(np.sqrt(np.mean(y ** 2)))
        peak = 20 * np.log10(np.abs(y).max())
        if abs(rms - LEVEL_TARGET_DB[kind]) > 3.0 or peak > -1.0:
            bad.append((name, round(rms, 1), round(peak, 1)))
    assert not bad, bad


def test_presets_use_things_that_exist():
    n_amps = len(AMP_MODELS)
    for kind in ("guitar", "bass"):
        for name, preset in FACTORY[kind].items():
            for eff, vals in preset["values"].items():
                assert eff in EFFECT_BY_KEY, (name, eff)
                keys = {p.key for p in EFFECT_BY_KEY[eff].params} | {"on", "file", "path", "state"}
                assert set(vals) <= keys, (name, eff, set(vals) - keys)
                for p in EFFECT_BY_KEY[eff].params:
                    if p.key in vals and not isinstance(vals[p.key], str):
                        assert p.lo <= vals[p.key] <= p.hi, (name, eff, p.key, vals[p.key])
            amp = preset["values"].get("amp", {})
            assert amp.get("model", 0) < n_amps


def test_enough_famous_sounds():
    assert len(names("guitar")) >= 35 and len(names("bass")) >= 14
    prefixes = {n.split(" · ")[0] for n in names("guitar") if " · " in n}
    assert {"Worship", "Limpo", "Blues", "Crunch", "Rock", "Lead", "Metal"} <= prefixes


@needs_captures
def test_every_capture_of_the_list_exists_and_has_a_level():
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
    import baixar_extras
    caps = list_captures()
    for name in baixar_extras.CAPTURES.values():
        short = name[:-4]
        assert short in caps and short in CAPTURE_TRIM_DB
    for preset in FACTORY["guitar"].values():
        f = preset["values"].get("nam", {}).get("file")
        if f:
            assert f in caps, f


# ------------------------------------------------------------------ canal Gate / Ganho / Compressor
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


@pytest.mark.parametrize("name", ["guitar", "bass"])
def test_channel_moves_the_same_settings_as_the_pedals(win, app, name):
    page = win.track_pages[name]
    win.tabs.setCurrentWidget(page)
    app.processEvents()
    ch = page.channel
    t = page.track()
    assert ch.isVisible()
    panels = {p.eff.key: p for p in page.panels}
    # canal -> motor e pedal
    ch.knobs[("gate", "threshold")].setValue(-40.0, emit=True)
    assert t.values["gate"]["threshold"] == -40.0
    assert panels["gate"].controls["threshold"].value() == -40.0
    ch.knobs[("comp", "threshold")].setValue(-30.0, emit=True)
    ch.knobs[("comp", "makeup")].setValue(6.0, emit=True)
    assert t.values["comp"]["threshold"] == -30.0 and t.values["comp"]["makeup"] == 6.0
    assert panels["comp"].controls["makeup"].value() == 6.0
    ch.leds["comp"].click()
    on = bool(t.values["comp"]["on"])
    assert panels["comp"].led.isChecked() == on == ch.leds["comp"].isChecked()
    # pedal -> canal
    panels["gate"].controls["threshold"].setValue(-55.0, emit=True)
    ch.sync()
    assert ch.knobs[("gate", "threshold")].value() == -55.0
    t.set_on("gate", not t.values["gate"]["on"])
    ch.sync()
    assert ch.leds["gate"].isChecked() == bool(t.values["gate"]["on"])
    # motor (controlador, preset) -> canal, pelo ciclo da tela
    t.set_param("gate", "threshold", -47.0)
    page.update_meters()
    assert ch.knobs[("gate", "threshold")].value() == -47.0


def test_channel_gain_follows_amp_or_capture(win, app):
    page = win.track_pages["guitar"]
    win.tabs.setCurrentWidget(page)
    app.processEvents()
    ch, t = page.channel, page.track()
    t.set_on("nam", False)
    t.set_on("amp", True)
    ch.sync()
    amp, nam = ch.knobs[("amp", "gain")], ch.knobs[("nam", "input")]
    assert amp.isVisible() and not nam.isVisible()
    amp.setValue(8.0, emit=True)
    assert t.values["amp"]["gain"] == 8.0 and page.rig.knobs["gain"].value() == 8.0
    t.values["nam"]["file"] = "x"
    t.set_on("nam", True)
    ch.sync()
    assert nam.isVisible() and not amp.isVisible()
    t.set_on("nam", False)
    t.values["nam"]["file"] = ""
    t.set_on("amp", False)
    ch.sync()
    assert not amp.isEnabled()                        # DI: não há ganho de amp para mexer
    t.set_on("amp", True)


def test_side_panel_fits_with_the_bottom_bar_open_and_the_mute_warning(win, app):
    """Em 1536x800, com a barra de baixo aberta e o aviso "trilha muda" na tela, a janela não cresce."""
    page = win.track_pages["guitar"]
    win.tabs.setCurrentWidget(page)
    win.dock.show_tab(1)
    page.track().set_param("track", "volume", -60.0)
    page._update_mute_label()
    app.processEvents()
    assert page.mute_label.isVisible()
    assert (win.width(), win.height()) == (1536, 800)
    page.track().set_param("track", "volume", 0.0)
    page._update_mute_label()


def test_channel_can_be_mapped_to_the_controller(win, app):
    ch = win.track_pages["guitar"].channel
    assert ch.knobs[("gate", "threshold")].property("ctrl_id") == "guitar/gate/threshold"
    assert ch.leds["comp"].property("ctrl_id") == "guitar/comp/on"
    assert win.track_pages["pads"].channel is None


@needs_captures
def test_choosing_a_capture_sets_its_level(win, app):
    page = win.track_pages["guitar"]
    rig = page.rig
    name = "Fender Twin Reverb (limpo)"
    i = next(k for k in range(rig.selector.count()) if name in rig.selector.itemText(k))
    rig.selector.setCurrentIndex(i)
    rig._selected(i)
    assert page.track().values["nam"]["file"] == name
    assert page.track().values["nam"]["output"] == min(24.0, CAPTURE_TRIM_DB[name])
    assert rig.nam_knobs["output"].value() == page.track().values["nam"]["output"]
