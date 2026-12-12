"""Janela do afinador (dsp/tuner.py): instrumento, afinação, a nota grande com o ponteiro e as cordas.

Uma janela só. Ela escolhe qual entrada ouvir e, enquanto está aberta, o motor guarda essa entrada para a análise;
fechada, não sobra nada rodando. "Sem som enquanto afina" (ligado de fábrica, como num pedal afinador) silencia só a
trilha escolhida, com rampa, e sem mexer em nenhum ajuste dela.
"""
import time

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QComboBox, QDialog, QGridLayout, QHBoxLayout, QLabel, QPushButton, QSpinBox, QVBoxLayout, QWidget,
)

from ..dsp import tuner as T
from .theme import C
from .widgets import Meter, ToggleSwitch

TICK_MS = 40
TRACK_NAMES = {"guitar": "Guitarra", "bass": "Baixo", "vocal": "Vocal"}
GAUGE_RANGE = 50.0                   # o ponteiro vai de -50 a +50 cents; mais que isso fica encostado no fim


class TunerGauge(QWidget):
    """A nota grande, a escala de -50 a +50 cents com a faixa verde no meio e o que fazer na tarraxa."""

    def __init__(self):
        super().__init__()
        self.setMinimumSize(420, 170)
        self.read = None
        self.live = False
        self.placeholder = "Toque uma corda"

    def show_reading(self, read, live, placeholder):
        self.read, self.live, self.placeholder = read, live, placeholder
        self.update()

    def paintEvent(self, _):
        qp = QPainter(self)
        qp.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        qp.fillRect(0, 0, w, h, QColor("#08101b"))
        r = self.read
        good = r is not None and abs(r["cents"]) <= T.GOOD_CENTS
        color = QColor(C["green"] if good else C["text"]) if r else QColor(C["faint"])
        if r and not self.live:
            color.setAlpha(150)                  # a corda parou: é a última leitura
        f = QFont(self.font())
        f.setPointSizeF(40.0)
        f.setBold(True)
        qp.setFont(f)
        qp.setPen(color)
        qp.drawText(QRectF(0, 2, w, 74), Qt.AlignCenter, r["note"] if r else "—")

        bar = QRectF(26, 96, w - 52, 10)
        qp.fillRect(bar, QColor(C["card"]))
        mid = bar.center().x()
        unit = bar.width() / 2 / GAUGE_RANGE
        qp.fillRect(QRectF(mid - T.GOOD_CENTS * unit, bar.top(), 2 * T.GOOD_CENTS * unit, bar.height()),
                    QColor(C["green"]).darker(170))
        f = QFont(self.font())
        f.setPointSizeF(7.5)
        qp.setFont(f)
        for c in range(-50, 51, 10):
            x = mid + c * unit
            qp.setPen(QPen(QColor(C["dim"] if c == 0 else C["border2"]), 1))
            qp.drawLine(int(x), int(bar.top() - 4), int(x), int(bar.bottom() + 4))
            if c % 25 == 0 or c in (-50, 50):
                qp.setPen(QColor(C["dim"]))
                qp.drawText(QRectF(x - 20, bar.bottom() + 4, 40, 14), Qt.AlignCenter, f"{c:+d}" if c else "0")
        if r:
            x = mid + max(-GAUGE_RANGE, min(GAUGE_RANGE, r["cents"])) * unit
            qp.setPen(QPen(color, 4))
            qp.drawLine(int(x), int(bar.top() - 8), int(x), int(bar.bottom() + 8))
        f = QFont(self.font())
        f.setPointSizeF(12.0)
        f.setBold(True)
        qp.setFont(f)
        if r:
            qp.setPen(QColor(C["green"] if good else C["accent"]))
            far = abs(r["cents"]) > GAUGE_RANGE
            text = f"{T.advice(r['cents'])}  ·  {r['cents']:+.0f} ¢"
            if far:
                text = f"{T.advice(r['cents'])} · tocando {r['played']}"
            qp.drawText(QRectF(0, h - 34, w, 30), Qt.AlignCenter, text)
        else:
            qp.setPen(QColor(C["dim"]))
            qp.drawText(QRectF(0, h - 34, w, 30), Qt.AlignCenter, self.placeholder)


class TunerWindow(QDialog):
    def __init__(self, win, track, state=None):
        super().__init__(win)
        self.win = win
        self.engine = win.engine
        self.setWindowTitle("Afinador")
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.state = T.clean_state(state)
        self.reader = T.TunerReader()
        self.track_name = None
        self.locked = None                   # corda travada pelo músico (índice)
        self.strings = ()
        self.last = None                     # última leitura, para a tela remota
        self.live = False
        self.string_btns = []

        root = QVBoxLayout(self)
        root.setSpacing(8)
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(4)
        self.input_combo = self._combo("Qual entrada da placa o afinador ouve")
        for name, text in TRACK_NAMES.items():
            self.input_combo.addItem(text, name)
        self.input_combo.activated.connect(lambda _: self.set_track(self.input_combo.currentData()))
        self.inst_combo = self._combo("O instrumento decide as cordas e as notas que o afinador procura")
        self.inst_combo.addItems(list(T.INSTRUMENTS))
        self.inst_combo.activated.connect(lambda _: self._instrument_changed())
        self.tuning_combo = self._combo("Afinação das cordas")
        self.tuning_combo.activated.connect(lambda _: self._tuning_changed())
        self.a4 = QSpinBox()
        self.a4.setRange(T.A4_MIN, T.A4_MAX)
        self.a4.setPrefix("A4 = ")
        self.a4.setSuffix(" Hz")
        self.a4.setToolTip("Referência da nota Lá. 440 Hz é o padrão; mude para acompanhar um piano acústico ou "
                           "uma gravação que está um pouco acima ou abaixo.")
        self.a4.setFocusPolicy(Qt.ClickFocus)
        self.a4.setValue(self.state["a4"])
        self.a4.valueChanged.connect(self._a4_changed)
        for col, (text, w) in enumerate((("Entrada", self.input_combo), ("Instrumento", self.inst_combo),
                                         ("Afinação", self.tuning_combo), ("Referência", self.a4))):
            lab = QLabel(text)
            lab.setObjectName("small")
            grid.addWidget(lab, 0, col)
            grid.addWidget(w, 1, col)
        root.addLayout(grid)

        self.gauge = TunerGauge()
        root.addWidget(self.gauge, 1)

        self.strings_row = QHBoxLayout()
        self.strings_row.setSpacing(4)
        root.addLayout(self.strings_row)
        self.strings_tip = QLabel("")
        self.strings_tip.setObjectName("small")
        self.strings_tip.setAlignment(Qt.AlignCenter)
        root.addWidget(self.strings_tip)

        bottom = QHBoxLayout()
        bottom.setSpacing(8)
        self.mute_sw = ToggleSwitch()
        self.mute_sw.setChecked(self.state["mudo"])
        self.mute_sw.setToolTip("Ligado: a trilha fica sem som enquanto esta janela está aberta, para afinar sem o "
                                "público ouvir.\nFechou a janela, o som volta sozinho. Nenhum ajuste da trilha muda.")
        self.mute_sw.toggled.connect(self._mute_changed)
        bottom.addWidget(self.mute_sw)
        bottom.addWidget(QLabel("Sem som enquanto afina"))
        bottom.addSpacing(10)
        lab = QLabel("Sinal")
        lab.setObjectName("small")
        bottom.addWidget(lab)
        self.meter = Meter(horizontal=True)
        self.meter.setFixedSize(120, 8)
        bottom.addWidget(self.meter)
        self.status = QLabel("")
        self.status.setObjectName("warn")
        bottom.addWidget(self.status, 1)
        close = QPushButton("Fechar")
        close.setFocusPolicy(Qt.NoFocus)
        close.clicked.connect(self.close)
        bottom.addWidget(close)
        root.addLayout(bottom)

        self.timer = QTimer(self)
        self.timer.setInterval(TICK_MS)
        self.timer.timeout.connect(self.tick)
        self.resize(560, 400)
        self.set_track(track)

    @staticmethod
    def _combo(tip):
        c = QComboBox()
        c.setFocusPolicy(Qt.NoFocus)
        c.setToolTip(tip)
        return c

    # ------------------------------------------------------------------ escolhas
    def set_track(self, name):
        """Passa a ouvir a entrada dessa trilha (a anterior volta a soar)."""
        self._release()
        self.track_name = name
        self.input_combo.setCurrentIndex(self.input_combo.findData(name))
        self.setWindowTitle(f"Afinador — {TRACK_NAMES[name]}")
        self.inst_combo.setCurrentText(self.state["instrumento"][name])
        self._fill_tunings()
        self._rebuild_strings()
        if self.isVisible():
            self._engage()
        self.win.sync_tuner_buttons()

    def _instrument_changed(self):
        self.state["instrumento"][self.track_name] = self.inst_combo.currentText()
        self._fill_tunings()
        self._rebuild_strings()

    def _fill_tunings(self):
        keep = self.state["afinacao"]
        options = T.tunings_for(self.inst_combo.currentText())
        self.tuning_combo.clear()
        self.tuning_combo.addItems(options)
        self.tuning_combo.setCurrentText(keep if keep in options else options[0])
        self.tuning_combo.setEnabled(len(options) > 1)

    def _tuning_changed(self):
        self.state["afinacao"] = self.tuning_combo.currentText()
        self._rebuild_strings()

    def _a4_changed(self, v):
        self.state["a4"] = int(v)
        self.reader.reset()

    def _mute_changed(self, on):
        self.state["mudo"] = bool(on)
        self._apply_mute()

    def _rebuild_strings(self):
        self.strings = T.strings_of(self.inst_combo.currentText(), self.tuning_combo.currentText())
        self.locked = None
        self.reader.reset()
        while self.strings_row.count():
            w = self.strings_row.takeAt(0).widget()
            if w is not None:
                w.deleteLater()
        self.string_btns = []
        n = len(self.strings)
        is_uke = self.inst_combo.currentText() == "Ukulele"
        for i, midi in enumerate(self.strings):
            label = f"{i + 1}ª" if is_uke else f"{n - i}ª"        # ukulele: conta na ordem de tocar, G C E A
            b = QPushButton(f"{label}\n{T.note_name(midi)}")
            b.setObjectName("tile")
            b.setCheckable(True)
            b.setFocusPolicy(Qt.NoFocus)
            b.setMinimumHeight(44)
            b.clicked.connect(lambda _, i=i: self._string_clicked(i))
            self.strings_row.addWidget(b, 1)
            self.string_btns.append(b)
        self.strings_tip.setText("Clique numa corda para travar nela (corda muito frouxa); clique de novo para voltar "
                                 "ao automático." if n else "Mostra a nota mais perto do que está soando.")

    def _string_clicked(self, i):
        self.locked = None if self.locked == i else i
        self._show_strings()

    def _show_strings(self):
        cur = self.last["string"] if self.last and self.live else None
        for i, b in enumerate(self.string_btns):
            b.setChecked(i == self.locked)
            good = i == cur and self.last is not None and abs(self.last["cents"]) <= T.GOOD_CENTS
            # a corda que está soando acende: de verde, se já está afinada
            sheet = (f"QPushButton#tile {{ border: 2px solid {C['green']}; color: {C['green']}; }}" if good else
                     f"QPushButton#tile {{ border: 2px solid {C['accent']}; color: white; }}" if i == cur else "")
            if b.styleSheet() != sheet:
                b.setStyleSheet(sheet)

    # ------------------------------------------------------------------ abrir, fechar, silêncio
    def _engage(self):
        self.engine.tuner_track = self.track_name
        self.engine.tuner_ring[:] = 0.0
        self.reader.reset()
        self._apply_mute()
        self.timer.start()

    def _release(self):
        """Devolve a trilha: o som volta e o motor para de guardar a entrada."""
        self.timer.stop()
        self.engine.tuner_track = None
        if self.track_name is not None:
            t = self.engine.tracks[self.track_name]
            if t.tuner_mute:
                t.set_tuner_mute(False)
            self._page_note()
        self.last = None

    def _apply_mute(self):
        t = self.engine.tracks[self.track_name]
        want = bool(self.state["mudo"]) and self.isVisible()
        if t.tuner_mute != want:
            t.set_tuner_mute(want)
            self._page_note()

    def _page_note(self):
        page = self.win.track_pages.get(self.track_name)
        if page is not None:
            page._update_mute_label()

    def showEvent(self, e):
        super().showEvent(e)
        self._engage()
        self.win.sync_tuner_buttons()

    def hideEvent(self, e):
        super().hideEvent(e)
        if not e.spontaneous():              # fechou (botão, X, Esc); minimizar a janela principal não conta
            self._release()
            self.win.sync_tuner_buttons()

    def is_open_on(self, name):
        return self.isVisible() and self.track_name == name

    # ------------------------------------------------------------------ leitura
    def _problem(self):
        """Por que não dá para afinar agora (o que a pessoa precisa fazer), ou ""."""
        e = self.engine
        if not e.running:
            return "Ligue o áudio"
        if not e.config.input_device:
            return "Escolha a entrada em ⚙ Áudio"
        where, ok = e.effective_channel(self.track_name)
        if not ok:
            return where[0].upper() + where[1:]
        return ""

    def tick(self):
        e = self.engine
        self._apply_mute()                   # o áudio religou em outra taxa: a trilha é outra
        problem = self._problem()
        if self.status.text() != problem:
            self.status.setText(problem)
        fs = e.fs
        x = e.tuner_read(int(T.ANALYSIS_S * fs))
        self.meter.push(float(abs(x[-int(0.04 * fs):]).max()))
        lo, hi = T.search_range(self.strings, self.state["a4"])
        f = T.detect(x, fs, lo, hi) if not problem else 0.0
        midi, self.live = self.reader.push(f, self.state["a4"], time.monotonic())
        self.last = T.reading(midi, self.strings, self.locked)
        self.gauge.show_reading(self.last, self.live, problem or "Toque uma corda")
        self._show_strings()

    def remote_text(self):
        """Linha curta para a tela do celular."""
        r = self.last
        if r is None:
            return "toque uma corda"
        return f"{r['note']} {r['cents']:+.0f}¢ · {T.advice(r['cents']).lower()}"

    def get_state(self):
        return dict(self.state)
