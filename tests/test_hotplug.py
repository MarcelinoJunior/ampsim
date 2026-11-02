"""Aparelho conectado com o app aberto: o AmpSim pergunta se usa a saída dele e abre o MIDI."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.path.isdir("C:/Windows/Fonts"):
    os.environ.setdefault("QT_QPA_FONTDIR", "C:/Windows/Fonts")

import pytest  # noqa: E402

from ampsim.audio.hotplug import DeviceWatcher, audio_outputs, match_output  # noqa: E402

PA_NAMES = ["Alto-falantes (Realtek(R) Audio)", "Alto-falantes (M-VAVE SMK-25 Audio Interface)",
            "CABLE Input (VB-Audio Virtual Cable)"]


def test_match_output_with_truncated_winmm_name():
    # o winmm corta em 31 letras
    assert match_output("Alto-falantes (M-VAVE SMK-25 Au", PA_NAMES) == PA_NAMES[1]
    assert match_output("CABLE Input (VB-Audio Virtual C", PA_NAMES) == PA_NAMES[2]
    assert match_output("Fone Bluetooth", PA_NAMES) is None
    assert match_output("", PA_NAMES) is None


def test_watcher_reports_only_new_devices():
    outs = [["Realtek"]]
    midis = [[]]
    w = DeviceWatcher(lambda: outs[0], lambda: midis[0])
    assert w.poll() == ([], [])                       # 1ª leitura só guarda
    assert w.poll() == ([], [])
    outs[0] = ["Realtek", "M-VAVE SMK-25"]
    midis[0] = ["SMK-25"]
    assert w.poll() == (["M-VAVE SMK-25"], ["SMK-25"])
    assert w.poll() == ([], [])                       # já conhecido: não repete
    outs[0] = ["Realtek"]                             # desconectou
    assert w.poll() == ([], [])
    outs[0] = ["Realtek", "M-VAVE SMK-25"]            # conectou de novo: avisa de novo
    assert w.poll() == (["M-VAVE SMK-25"], [])


def test_real_windows_list_is_readable():
    assert isinstance(audio_outputs(), list)


@pytest.fixture()
def win(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication

    from ampsim import storage
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(storage, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(storage, "PRESET_DIR", tmp_path / "presets")
    monkeypatch.setattr(storage, "SHARE_DIR", tmp_path / "share")
    from ampsim.audio.engine import AudioEngine
    from ampsim.ui.main_window import MainWindow
    w = MainWindow(AudioEngine())
    w.hotplug_timer.stop()
    yield w
    w.timer.stop()
    w.close()
    app.processEvents()


def _fake_devices(win, outs, midis):
    win.watcher = DeviceWatcher(lambda: outs[0], lambda: midis[0])
    win.watcher.poll()


def test_new_output_asks_and_opens_audio_setup(win, monkeypatch):
    outs, midis = [["Realtek"]], [[]]
    _fake_devices(win, outs, midis)
    asked, opened = [], []
    monkeypatch.setattr(win, "ask_use_output", lambda name: asked.append(name) or True)
    monkeypatch.setattr(win, "open_audio_dialog", lambda suggest_output=None: opened.append(suggest_output))
    outs[0] = ["Realtek", "Alto-falantes (M-VAVE SMK-25 Au"]
    win.check_new_devices()
    assert asked == ["Alto-falantes (M-VAVE SMK-25 Au"]
    assert opened == ["Alto-falantes (M-VAVE SMK-25 Au"]


def test_declined_output_is_not_asked_again(win, monkeypatch):
    outs, midis = [["Realtek"]], [[]]
    _fake_devices(win, outs, midis)
    asked = []
    monkeypatch.setattr(win, "ask_use_output", lambda name: asked.append(name) or False)
    outs[0] = ["Realtek", "M-VAVE"]
    win.check_new_devices()
    outs[0] = ["Realtek"]
    win.check_new_devices()
    outs[0] = ["Realtek", "M-VAVE"]
    win.check_new_devices()
    assert asked == ["M-VAVE"]


def test_new_midi_keyboard_opens_when_none_selected(win, monkeypatch):
    outs, midis = [[]], [[]]
    _fake_devices(win, outs, midis)

    class FakeMidi:
        name = None

        def open(self, name):
            self.name = name

        def close(self):
            self.name = None
    win.midi = FakeMidi()
    monkeypatch.setattr("ampsim.midi.winmm.list_inputs", lambda: midis[0])
    midis[0] = ["SMK-25"]
    win.check_new_devices()
    assert win.midi.name == "SMK-25"
    assert win.dock.midi_combo.currentText() == "SMK-25"


def test_audio_dialog_preselects_the_new_device(win, monkeypatch):
    from ampsim.audio import devices as dev
    from ampsim.ui.audio_dialog import AudioDialog
    real = [d for api in dev.hostapis() for d in dev.devices(api, "output")]
    if not any(api == "Windows WASAPI" for api in dev.hostapis()) or not real:
        pytest.skip("sem WASAPI neste computador")
    target = dev.devices("Windows WASAPI", "output")[-1].name
    dlg = AudioDialog(win.engine, win, suggest_output=target[:31])
    assert dlg.api.currentText() == "Windows WASAPI"
    assert dlg.out.currentText() == target
    dlg.reject()


def test_known_instruments_by_name():
    from ampsim.audio.hotplug import find_instrument_output, instrument_of
    assert instrument_of("Alto-falantes (M-VAVE SMK-25 Au") == "M-VAVE SMK-25"
    assert instrument_of("Digital Keyboard (PSR-E473)") == "Yamaha PSR-E473"
    assert instrument_of("OUT (VR-730)") == "Roland VR-730"
    assert instrument_of("Alto-falantes (Realtek(R) Audio") is None
    outs = ["Realtek", "OUT (VR-730)", "Digital Keyboard (PSR-E473)"]
    assert find_instrument_output(outs, prefer="Yamaha PSR-E473") == ("Yamaha PSR-E473", outs[2])
    assert find_instrument_output(outs) == ("Roland VR-730", outs[1])
    assert find_instrument_output(["Realtek"]) == (None, None)


def test_use_instrument_output_button(win, monkeypatch):
    import ampsim.ui.main_window as mw
    opened = []
    monkeypatch.setattr(win, "use_new_output", lambda name: opened.append(name))
    monkeypatch.setattr(mw, "audio_outputs", lambda: ["Realtek", "OUT (VR-730)", "Digital Keyboard (PSR-E473)"])
    win.inst.device = "Yamaha PSR-E473"                    # desenho na tela = PSR: prefere ele
    assert win.use_instrument_output()
    assert opened == ["Digital Keyboard (PSR-E473)"]
    from PySide6.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "information", staticmethod(lambda *a, **k: opened.append("ajuda")))
    monkeypatch.setattr(mw, "audio_outputs", lambda: ["Realtek"])
    assert not win.use_instrument_output()
    assert opened[-1] == "ajuda"
    from PySide6.QtWidgets import QPushButton
    assert any("saída do teclado" in b.text() for b in win.dock.findChildren(QPushButton))


def test_hotplug_question_names_the_instrument(win, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    shown = []
    monkeypatch.setattr(QMessageBox, "exec", lambda self: shown.append(self.text()) or 0)
    win.ask_use_output("OUT (VR-730)")
    assert "Roland VR-730" in shown[0]


class CountingMidi:
    """MIDI de mentira que conta quantas vezes foi aberto (cada abertura = conexão nova)."""

    def __init__(self, available):
        self.available = available
        self.name = None
        self.opens = 0

    def open(self, name):
        if name not in self.available[0]:
            raise RuntimeError("Dispositivo MIDI não encontrado")
        self.name = name
        self.opens += 1

    def close(self):
        self.name = None


def test_keyboard_that_vanishes_is_reopened_when_back(win, monkeypatch):
    """USB do teclado reiniciou: a conexão antiga fica muda, então o AmpSim abre de novo sozinho."""
    outs, midis = [[]], [["Digital Keyboard-1"]]
    _fake_devices(win, outs, midis)
    monkeypatch.setattr("ampsim.midi.winmm.list_inputs", lambda: midis[0])
    win.midi = CountingMidi(midis)
    win.midi.open("Digital Keyboard-1")
    midis[0] = []                                     # sumiu
    win.check_new_devices()
    assert win.midi.name is None and win._midi_lost == "Digital Keyboard-1"
    win.save_state()                                  # fechar o AmpSim agora não esquece o teclado
    import json
    from ampsim import storage
    assert json.loads(storage.STATE_FILE.read_text(encoding="utf-8"))["midi_input"] == "Digital Keyboard-1"
    win.check_new_devices()                           # ainda fora: nada
    assert win.midi.opens == 1
    midis[0] = ["Digital Keyboard-1"]                 # voltou
    win.check_new_devices()
    assert win.midi.name == "Digital Keyboard-1" and win.midi.opens == 2
    assert win._midi_lost is None
    assert "conectado (voltou)" in win.dock.midi_log[-1]


def test_audio_reconnect_also_reopens_midi(win, monkeypatch):
    """O áudio caiu e voltou (mesmo tropeço no USB): o MIDI é aberto de novo junto."""
    midis = [["Digital Keyboard-1"]]
    win.midi = CountingMidi(midis)
    win.midi.open("Digital Keyboard-1")
    e = win.engine
    win._want_audio = True
    win._reconnect_at = 0.0
    monkeypatch.setattr(type(e), "running", property(lambda self: True), raising=False)
    monkeypatch.setattr(type(e), "lost", property(lambda self: True), raising=False)
    monkeypatch.setattr(e, "stop", lambda: None)
    monkeypatch.setattr(e, "start", lambda cfg: None)
    monkeypatch.setattr("ampsim.audio.devices.refresh", lambda: None)
    monkeypatch.setattr("ampsim.audio.devices.find_device", lambda *a: object())
    win.watch_audio(10.0)
    assert win.midi.opens == 2 and win.midi.name == "Digital Keyboard-1"


def test_rescan_button_reopens_the_keyboard(win, monkeypatch):
    midis = [["Digital Keyboard-1"]]
    monkeypatch.setattr("ampsim.midi.winmm.list_inputs", lambda: midis[0])
    win.midi = CountingMidi(midis)
    win.midi.open("Digital Keyboard-1")
    win.dock.rescan.click()
    assert win.midi.opens == 2 and win.midi.name == "Digital Keyboard-1"


class BusyMidi(CountingMidi):
    """Teclado que aparece no Windows mas está em uso por outro programa (outro AmpSim aberto)."""

    busy = True

    def open(self, name):
        if self.busy:
            raise RuntimeError("midiInOpen falhou (erro 4) — o dispositivo pode estar em uso")
        super().open(name)


def _start_with(tmp_path, monkeypatch, state, inputs, midi_cls=CountingMidi):
    """Abre a janela com a sessão `state` e as entradas MIDI `inputs` (teclado de mentira)."""
    import json

    from PySide6.QtWidgets import QApplication, QMessageBox

    from ampsim import storage
    from ampsim.midi import winmm
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(storage, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(storage, "PRESET_DIR", tmp_path / "presets")
    monkeypatch.setattr(storage, "SHARE_DIR", tmp_path / "share")
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.No))
    storage.STATE_FILE.write_text(json.dumps(state), encoding="utf-8")
    midis = [list(inputs)]
    monkeypatch.setattr(winmm, "list_inputs", lambda: midis[0])
    made = []
    monkeypatch.setattr(winmm, "MidiInput", lambda cb: made.append(midi_cls(midis)) or made[-1])
    from ampsim.audio.engine import AudioEngine
    from ampsim.ui.main_window import MainWindow
    w = MainWindow(AudioEngine())
    w.hotplug_timer.stop()
    told = []
    monkeypatch.setattr(w, "notify", lambda text, ms=9000: told.append(text))
    return w, midis, told


def _close(w):
    w.timer.stop()
    w.close()


def test_session_without_keyboard_uses_the_connected_one(tmp_path, monkeypatch):
    """Sessão gravada "sem teclado" (o 2º AmpSim aberto gravava assim): ao abrir, usa o teclado conectado."""
    w, _midis, _told = _start_with(tmp_path, monkeypatch, {"midi_input": None}, ["2- Digital Keyboard-1"])
    try:
        assert w.midi.name == "2- Digital Keyboard-1"
        assert w.dock.midi_combo.currentText() == "2- Digital Keyboard-1"
        assert any("conectado (ao abrir)" in line for line in w.dock.midi_log)
    finally:
        _close(w)


def test_none_chosen_by_the_user_stays_off(tmp_path, monkeypatch):
    w, _midis, _told = _start_with(tmp_path, monkeypatch, {"midi_input": ""}, ["2- Digital Keyboard-1"])
    try:
        assert w.midi.name is None
        w.save_state()
        import json

        from ampsim import storage
        assert json.loads(storage.STATE_FILE.read_text(encoding="utf-8"))["midi_input"] == ""
    finally:
        _close(w)


def test_busy_keyboard_warns_once_and_connects_when_free(tmp_path, monkeypatch):
    """Outro programa (outro AmpSim) segura o teclado: avisa uma vez, não esquece e conecta sozinho depois."""
    w, midis, told = _start_with(tmp_path, monkeypatch, {"midi_input": "2- Digital Keyboard-1"},
                                 ["2- Digital Keyboard-1"], midi_cls=BusyMidi)
    try:
        _fake_devices(w, [[]], midis)
        assert w.midi.name is None and w._midi_lost == "2- Digital Keyboard-1"
        w.check_new_devices()
        w.check_new_devices()
        busy = [t for t in told if "em uso por outro programa" in t]
        assert len(busy) <= 1 and w.midi.opens == 0
        assert w.dock.midi_combo.currentText() == "2- Digital Keyboard-1"
        w.midi.busy = False                         # o outro fechou
        w.check_new_devices()
        assert w.midi.name == "2- Digital Keyboard-1" and w._midi_lost is None
        assert any("conectado (voltou)" in t for t in told)
    finally:
        _close(w)


def test_rescan_opens_a_keyboard_when_none_is_open(win, monkeypatch):
    """↻ sem nenhum teclado aberto: usa o da lista (antes não fazia nada)."""
    midis = [["2- Digital Keyboard-1"]]
    monkeypatch.setattr("ampsim.midi.winmm.list_inputs", lambda: midis[0])
    monkeypatch.setattr(win, "notify", lambda *a, **k: None)
    win.midi = CountingMidi(midis)
    win.dock.rescan.click()
    assert win.midi.name == "2- Digital Keyboard-1" and win.midi.opens == 1


def test_second_ampsim_only_brings_the_first_to_front():
    """Abrir o AmpSim de novo não abre outro: o que já está aberto vem para a frente."""
    import uuid

    from PySide6.QtCore import QCoreApplication
    from PySide6.QtWidgets import QApplication

    from ampsim.single_instance import InstanceServer, ask_running_to_show
    QApplication.instance() or QApplication([])
    name = f"AmpSim-teste-{uuid.uuid4().hex}"
    assert not ask_running_to_show(name, timeout_ms=200)          # nenhum aberto: este abre
    shown = []
    srv = InstanceServer(lambda: shown.append(1), name=name)
    try:
        assert srv.isListening()
        assert ask_running_to_show(name)
        for _ in range(50):
            QCoreApplication.processEvents()
            if shown:
                break
        assert shown
    finally:
        srv.close()
    assert not ask_running_to_show(name, timeout_ms=200)          # fechou: o próximo abre normalmente


def test_restart_frees_the_single_instance_lock(win, monkeypatch):
    """Reiniciar para atualizar: o AmpSim novo não pode achar este ainda aberto e fechar sozinho."""
    import ampsim.ui.main_window as mw
    closed = []

    class Srv:
        def close(self):
            closed.append(1)
    win.instance_server = Srv()
    monkeypatch.setattr(mw.subprocess, "Popen", lambda *a, **k: closed.append("popen"))
    monkeypatch.setattr(mw.QApplication, "quit", staticmethod(lambda: None))
    win.restart()
    assert closed == [1, "popen"]


def test_top_bar_shows_the_midi_keyboard_and_switches_it(win, monkeypatch):
    """Teclado MIDI à vista na barra de cima: verde com o nome, "Sem teclado MIDI" sem nenhum; o menu dele
    lista os teclados, procura de novo e mapeia."""
    midis = [["2- Digital Keyboard-1", "SMK-25"]]
    monkeypatch.setattr("ampsim.midi.winmm.list_inputs", lambda: midis[0])
    monkeypatch.setattr(win, "notify", lambda *a, **k: None)
    from PySide6.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "question", staticmethod(lambda *a, **k: QMessageBox.No))
    win.midi = CountingMidi(midis)
    b = win.topbar.midi_btn
    win._open_midi(NO_MIDI_TEXT)
    win._update_midi_btn()
    assert b.property("state") == "off" and "Sem teclado MIDI" in b.text()
    win._midi_btn_menu()
    texts = [a.text() for a in win._midi_menu.actions()]
    for want in ("2- Digital Keyboard-1", "SMK-25", NO_MIDI_TEXT, "Procurar teclados de novo",
                 "Mapear meu controlador…"):
        assert want in texts, want
    pick = next(a for a in win._midi_menu.actions() if a.text() == "2- Digital Keyboard-1")
    pick.trigger()
    assert win.midi.name == "2- Digital Keyboard-1"
    assert b.property("state") == "ok" and "Digital Keyboard" in b.text() and "Conectado" in b.toolTip()
    assert win.dock.midi_combo.currentText() == "2- Digital Keyboard-1"
    win._midi_btn_menu()
    checked = [a.text() for a in win._midi_menu.actions() if a.isChecked()]
    assert checked == ["2- Digital Keyboard-1"]


def test_top_bar_midi_shows_busy_keyboard(tmp_path, monkeypatch):
    w, _midis, _told = _start_with(tmp_path, monkeypatch, {"midi_input": "2- Digital Keyboard-1"},
                                   ["2- Digital Keyboard-1"], midi_cls=BusyMidi)
    try:
        b = w.topbar.midi_btn
        assert b.property("state") == "busy" and "Em uso" in b.text() and "conecta sozinho" in b.toolTip()
    finally:
        _close(w)


NO_MIDI_TEXT = "(nenhum)"
