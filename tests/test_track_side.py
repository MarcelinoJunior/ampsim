"""Coluna da trilha igual nas três abas (ui/track_side.py) e o Equalizador fixo embaixo ou em janela."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.path.isdir("C:/Windows/Fonts"):
    os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")

import numpy as np  # noqa: E402
import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox, QPushButton, QScrollArea  # noqa: E402

from ampsim import storage  # noqa: E402

TRACKS = ("guitar", "bass", "vocal")
EQ_TAB = 4


@pytest.fixture(scope="module")
def app():
    a = QApplication.instance() or QApplication([])
    from ampsim.ui.theme import STYLE
    a.setStyleSheet(STYLE)
    return a


@pytest.fixture()
def dirs(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "APP_DIR", tmp_path / "app")
    monkeypatch.setattr(storage, "STATE_FILE", tmp_path / "app" / "state.json")
    monkeypatch.setattr(storage, "PRESET_DIR", tmp_path / "app" / "presets")
    monkeypatch.setattr(storage, "SHARE_DIR", tmp_path / "Documentos" / "AmpSim")
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.Yes))


def _new_win(app):
    from ampsim.audio.engine import AudioEngine
    from ampsim.ui.main_window import MainWindow
    w = MainWindow(AudioEngine())
    w.resize(1536, 800)
    w.show()
    app.processEvents()
    return w


@pytest.fixture()
def win(app, dirs):
    w = _new_win(app)
    yield w
    w.timer.stop()
    w.close()
    w.deleteLater()
    app.processEvents()


def _inner(side):
    return side.findChild(QScrollArea)


def _y(w, side):
    return w.mapTo(side, w.rect().topLeft()).y()


# ------------------------------------------------------------------ a coluna
@pytest.mark.parametrize("track", TRACKS)
def test_order_is_input_processing_output(win, app, track):
    page = win.pages[track]
    win.tabs.setCurrentWidget(page)
    win.dock.set_collapsed(True)
    app.processEvents()
    s = page.side
    titles = [lab for lab in s.findChildren(QLabel) if lab.objectName() == "sidesec"]
    assert [t.text() for t in titles] == ["ENTRADA", "PROCESSAMENTO", "SAÍDA"]
    entrada, proc, saida = (_y(t, s) for t in titles)
    assert entrada < _y(page.track_knobs["input_gain"], s) < _y(page.tuner_btn, s) < proc
    assert entrada < _y(page.m_in, s) < proc
    assert proc < _y(page.channel, s) < saida
    assert saida < _y(page.track_knobs["volume"], s) and saida < _y(page.m_out, s) and saida < _y(page.mute_btn, s)
    assert saida < _y(page.track_knobs["pan"], s)


def test_same_look_in_the_three_tabs(win, app):
    sizes = []
    for track in TRACKS:
        page = win.pages[track]
        win.tabs.setCurrentWidget(page)
        app.processEvents()
        s = page.side
        buttons = [b for b in s.findChildren(QPushButton) if b.objectName() in ("sidebtn", "sidemute")]
        assert {b.height() for b in buttons} == {25}
        assert page.tuner_btn in buttons and page.mute_btn in buttons
        assert page.mute_btn.objectName() == "sidemute" and page.tuner_btn.objectName() == "sidebtn"
        assert not page.mute_btn.styleSheet() and not page.tuner_btn.styleSheet()    # todo o jeito vem do tema
        sizes.append((s.width(), page.track_knobs["volume"].size(), page.channel.knobs[("gate", "threshold")].size(),
                      page.m_in.height(), page.m_out.height(), page.fx_btn.size(), page.tuner_btn.height()))
    assert sizes[0] == sizes[1] == sizes[2]


@pytest.mark.parametrize("track", TRACKS)
def test_nothing_sticks_out_of_the_column(win, app, track):
    page = win.pages[track]
    win.tabs.setCurrentWidget(page)
    app.processEvents()
    area = _inner(page.side)
    assert area.widget().minimumSizeHint().width() <= area.viewport().width()
    assert area.widget().width() <= area.viewport().width()
    right = area.viewport().width()
    for w in (page.tuner_btn, page.mute_btn, page.channel, page.fx_btn):
        assert w.mapTo(area.widget(), w.rect().topRight()).x() < right


@pytest.mark.parametrize("track", TRACKS)
def test_column_fits_with_the_bottom_bar_open_at_1366x768(win, app, track):
    win.resize(1366, 768)
    page = win.pages[track]
    win.tabs.setCurrentWidget(page)
    win.dock.set_collapsed(False)
    app.processEvents()
    area = _inner(page.side)
    assert area.widget().minimumSizeHint().height() <= area.viewport().height() + 1


@pytest.mark.parametrize("track", ("guitar", "bass"))
def test_mute_button_of_guitar_and_bass(win, app, track):
    page = win.pages[track]
    t = win.engine.tracks[track]
    win.tabs.setCurrentWidget(page)
    app.processEvents()
    page.mute_btn.click()
    assert t.values["track"]["mute"] is True and page.mute_btn.text() == "MUDO" and "MUDO" in page.mute_label.text()
    page.mute_btn.click()
    assert t.values["track"]["mute"] is False and page.mute_btn.text() == "Mudo" and not page.mute_label.text()
    t.set_param("track", "mute", True)
    page.refresh()
    assert page.mute_btn.isChecked()


@pytest.mark.parametrize("track", ("guitar", "bass"))
def test_preset_does_not_touch_the_mute(win, app, track):
    page = win.pages[track]
    t = win.engine.tracks[track]
    t.set_param("track", "mute", True)
    page.preset_step(1)
    assert t.values["track"]["mute"] is True
    assert "mute" not in page.preset_data()["values"].get("track", {})


def test_clip_lights_on_all_three(win, app):
    for track in TRACKS:
        page = win.pages[track]
        win.tabs.setCurrentWidget(page)
        app.processEvents()
        assert page.clip.lit is False
        page.clip.push(True)
        assert page.clip.lit is True
        page.clip._until = 0.0
        page.clip.push(False)
        assert page.clip.lit is False
    from ampsim.dsp import layout as Ly
    page = win.pages["guitar"]
    win.engine.tracks["guitar"].ST[Ly.S_PEAK_IN] = 1.0
    page.update_meters()
    assert page.clip.lit is True


def test_vocal_channel_is_the_same_control_as_the_pedals(win, app):
    page = win.pages["vocal"]
    v = page.track()
    win.tabs.setCurrentWidget(page)
    app.processEvents()
    ch = page.channel
    assert set(ch.knobs) == {("gate", "threshold"), ("deess", "amount"), ("comp", "amount"), ("comp", "gain")}
    ch._changed("comp", "amount", 77.0)
    assert v.values["comp"]["amount"] == 77.0
    assert page.panel_by_key["comp"].controls["amount"].value() == 77.0        # o pedal acompanha
    page.panel_by_key["gate"]._changed("threshold", -40.0)
    ch.sync()
    assert ch.knobs[("gate", "threshold")].value() == -40.0                    # e o contrário
    ch.leds["deess"].click()
    assert v.values["deess"]["on"] == ch.leds["deess"].isChecked()
    assert page.panel_by_key["deess"].led.isChecked() == ch.leds["deess"].isChecked()
    assert ch.knobs[("comp", "gain")].property("ctrl_id") == "vocal/comp/gain"
    assert page.controls_by_id["vocal/comp/gain"] is page.panel_by_key["comp"].controls["gain"]


def test_long_plugin_position_text_does_not_widen_the_vocal_column(win, app):
    page = win.pages["vocal"]
    assert page.plug_pos.minimumSizeHint().width() < 170
    page.plug_pos.setCurrentIndex(1)
    assert page.track().values["track"]["plug_pos"] == 1.0


def test_input_label_never_grows_the_column(win, app):
    page = win.pages["guitar"]
    win.tabs.setCurrentWidget(page)
    win.dock.set_collapsed(False)
    app.processEvents()
    area = _inner(page.side)
    h = area.widget().minimumSizeHint().height()
    page.input_label.setText("Entrada: canal 12 · Um nome de placa de som muito, muito comprido mesmo (ASIO)")
    app.processEvents()
    assert area.widget().minimumSizeHint().height() == h
    assert area.widget().minimumSizeHint().width() <= area.viewport().width()
    page.grab()
    assert "muito comprido" in page.input_label.toolTip()


def test_keys_track_has_no_input_and_no_mute(win, app):
    p = win.track_pages["pads"]
    assert p.tuner_btn is None and p.mute_btn is None and "input_gain" not in p.track_knobs
    assert [t.text() for t in p.side.findChildren(QLabel) if t.objectName() == "sidesec"] == ["PROCESSAMENTO", "SAÍDA"]
    p.update_meters()
    p.refresh()


# ------------------------------------------------------------------ Equalizador: fixo ou em janela
def test_bottom_equalizer_goes_to_a_window_and_back(win, app):
    win.dock.show_tab(EQ_TAB)
    app.processEvents()
    p = win.dock.eq_panel
    assert p.isVisible() and p.float_win is None and not p.away.isVisible()
    p.float_btn.click()
    app.processEvents()
    fw = p.float_win
    assert fw is not None and fw.isVisible() and p.window() is fw and p.isVisible()
    assert p.away.isVisible() and win.action_eq_window.isChecked()
    assert fw.parent() is None                           # independente: barra de tarefas, outro monitor
    assert "Fixar" in p.float_btn.text()
    assert (win.width(), win.height()) == (1536, 800)
    win.dock.grab()
    fw.grab()
    p.float_btn.click()                                  # botão de fixar
    app.processEvents()
    assert p.float_win is None and p.window() is win and p.isVisible() and not p.away.isVisible()
    assert not win.action_eq_window.isChecked() and "janela" in p.float_btn.text()


def test_closing_the_window_docks_it_again(win, app):
    win.dock.show_tab(EQ_TAB)
    app.processEvents()
    p = win.dock.eq_panel
    p.set_window(True)
    app.processEvents()
    p.float_win.close()
    app.processEvents()
    assert p.float_win is None and p.window() is win and p.isVisible()


def test_menu_view_opens_and_docks_it(win, app):
    p = win.dock.eq_panel
    win.action_eq_window.trigger()
    app.processEvents()
    assert p.float_win is not None
    win.action_eq_window.trigger()
    app.processEvents()
    assert p.float_win is None


def test_equalizer_keeps_working_in_the_window_with_the_tab_closed(win, app):
    p = win.dock.eq_panel
    win.dock.show_tab(0)
    p.set_window(True)
    app.processEvents()
    assert p.isVisible() and p.timer.isActive()
    p._tick()
    assert win.engine.rta_claim == p.target.rta
    p._handle_moved({"mid": 5.0})
    assert win.inst.master_eq["mid"] == 5.0
    # a aba da barra de baixo não atrapalha: o aviso está lá
    win.dock.show_tab(EQ_TAB)
    app.processEvents()
    assert p.away.isVisible() and p.isVisible() and p.window() is p.float_win
    win.dock.grab()
    win.tabs.setCurrentWidget(win.pages["vocal"])
    app.processEvents()
    assert p.isVisible()


def test_pinned_option_stays_visible(win, app):
    p = win.dock.eq_panel
    p.set_window(True)
    app.processEvents()
    p.float_win.pin.setChecked(True)
    app.processEvents()
    assert p.float_win.isVisible() and p.isVisible()
    p.float_win.pin.setChecked(False)
    app.processEvents()
    assert p.float_win.isVisible()


def test_window_comes_back_in_the_next_session(app, dirs):
    w = _new_win(app)
    p = w.dock.eq_panel
    p.select("guitar")
    p.set_window(True)
    p.float_win.resize(777, 433)
    p.float_win.pin.setChecked(True)
    w.pages["bass"].analyzer.set_window(True)
    app.processEvents()
    w.timer.stop()
    w.close()                                            # a principal fecha: as janelas somem junto
    app.processEvents()
    assert p.float_win is None and w.pages["bass"].analyzer.float_win is None
    assert not [x for x in QApplication.topLevelWidgets() if x.objectName() == "floatwin" and x.isVisible()]
    w.deleteLater()
    app.processEvents()
    w2 = _new_win(app)
    for _ in range(5):
        app.processEvents()
    p2 = w2.dock.eq_panel
    assert p2.float_win is not None and p2.target_id == "guitar" and p2.float_win.pin.isChecked()
    assert p2.float_win.width() == 777 and p2.float_win.height() == 433
    assert w2.action_eq_window.isChecked()
    a = w2.pages["bass"].analyzer
    assert a.float_win is not None and a.window() is a.float_win
    assert w2.pages["guitar"].analyzer.float_win is None
    w2.timer.stop()
    w2.close()
    w2.deleteLater()
    app.processEvents()


def test_broken_saved_window_is_ignored(app, dirs):
    from ampsim.ui.analyzer import FloatWindow, open_saved_window
    from PySide6.QtWidgets import QWidget
    box = QWidget()
    fw = FloatWindow("x", box, None, geometry="não é base64 ###")
    assert fw.width() == 900
    fw.dispose()
    calls = []

    class Owner(QWidget):
        def set_window(self, *a):
            calls.append(a)
    o = Owner()
    for bad in (None, "x", {}, {"janela": "sim"}, {"janela": False}):
        open_saved_window(o, bad)
    app.processEvents()
    assert not calls


def test_last_tab_of_the_bottom_bar_comes_back(app, dirs):
    w = _new_win(app)
    w.dock.show_tab(EQ_TAB)
    app.processEvents()
    w.timer.stop()
    w.close()
    w.deleteLater()
    app.processEvents()
    w2 = _new_win(app)
    assert w2.dock.stack.currentIndex() == EQ_TAB
    w2.timer.stop()
    w2.close()
    w2.deleteLater()
    app.processEvents()


# ------------------------------------------------------------------ o analisador da trilha
def test_track_analyzer_goes_to_a_window_and_back(win, app):
    page = win.pages["guitar"]
    win.tabs.setCurrentWidget(page)
    win.dock.set_collapsed(True)
    app.processEvents()
    a = page.analyzer
    assert a.isVisible()
    a.float_btn.click()
    app.processEvents()
    assert a.float_win is not None and a.window() is a.float_win and a.float_win.parent() is None
    win.tabs.setCurrentWidget(win.pages["bass"])         # outra aba: a janela continua
    app.processEvents()
    assert a.isVisible()
    a.float_btn.click()
    app.processEvents()
    assert a.float_win is None and a.window() is win and not a.isVisible()     # voltou para a aba, que está atrás
    win.tabs.setCurrentWidget(page)
    app.processEvents()
    assert a.isVisible()


def test_docking_back_respects_the_open_bottom_bar(win, app):
    page = win.pages["guitar"]
    win.tabs.setCurrentWidget(page)
    win.dock.set_collapsed(True)
    app.processEvents()
    a = page.analyzer
    a.set_window(True)
    win.dock.set_collapsed(False)                        # barra aberta: não há espaço para o analisador na aba
    app.processEvents()
    assert a.isVisible()
    a.set_window(False)
    app.processEvents()
    assert not a.isVisible()
    scrolls = [s for s in win.findChildren(QScrollArea) if s.isVisible()
               and (s.verticalScrollBar().isVisible() or s.horizontalScrollBar().isVisible())]
    assert not scrolls


def _sine(e, freq, ch):
    n = 256
    ind = np.zeros((n, 4), np.float32)
    out = np.zeros((n, 2), np.float32)
    for b in range(40):
        ind[:, ch] = 0.3 * np.sin(2 * np.pi * freq * (b * n + np.arange(n)) / e.fs)
        e._render(ind, out, n)


def test_two_analyzers_and_the_equalizer_work_together(win, app):
    """Cada analisador de trilha tem os seus anéis: janela da Guitarra, janela do Baixo e a aba Equalizador no Master
    aparecem ao mesmo tempo, sem misturar."""
    e = win.engine
    g, b = win.pages["guitar"].analyzer, win.pages["bass"].analyzer
    g.set_window(True)
    b.set_window(True)
    p = win.dock.eq_panel
    p.set_window(True)
    p.select("master")
    app.processEvents()
    g._tick()
    b._tick()
    p._tick()
    assert e.track_taps["guitar"].on and e.track_taps["bass"].on and e.rta_track == "master"
    e.tracks["guitar"].set_param("track", "on", True)
    _sine(e, 200.0, e.input_channel["guitar"])
    gt, bt = e.track_taps["guitar"], e.track_taps["bass"]
    assert np.abs(gt.inp).max() > 0.2 and np.abs(bt.inp).max() < 1e-6       # só a guitarra tocou
    _sine(e, 80.0, e.input_channel["bass"])
    assert np.abs(bt.inp).max() > 0.2 and np.abs(bt.out).max() > 0.0
    assert np.abs(e.rta_out).max() > 0.0                 # o Master também enxergou
    e.stream = object()                                  # a tela só desenha com o áudio ligado
    try:
        g._tick()
        assert g.graph.rta_out is not None
    finally:
        e.stream = None
    g.set_window(False)
    win.tabs.setCurrentWidget(win.pages["bass"])
    app.processEvents()
    g._tick()
    assert not e.track_taps["guitar"].on                 # escondida: o motor para de guardar


def test_equalizer_on_the_guitar_track_and_its_analyzer_read_the_same_track(win, app):
    e = win.engine
    a = win.pages["guitar"].analyzer
    a.set_window(True)
    p = win.dock.eq_panel
    p.set_window(True)
    p.select("guitar")
    app.processEvents()
    a._tick()
    p._tick()
    assert e.rta_track == "guitar" and e.track_taps["guitar"].on
    _sine(e, 200.0, e.input_channel["guitar"])
    assert np.abs(e.rta_in).max() > 0.2 and np.abs(e.track_taps["guitar"].inp).max() > 0.2
