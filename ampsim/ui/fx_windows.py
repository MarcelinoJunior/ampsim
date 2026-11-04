"""Janelas dos botões FX da mesa (aba Faders / Pads e subjanela Faders).

Cada uma é não modal e única (MainWindow.open_effect guarda uma por tipo) e mexe nos MESMOS dados das
outras partes da tela (nada de estado duplicado):
 - OutputCompWindow  "Compressor da saída" (FX embaixo do Comp.): caráter do compressor
   (AudioEngine.comp_settings, dsp/outcomp.py), medidores de entrada/redução/saída e presets.
 - LayerFxWindow     "Efeitos — Layer N" (FX ao lado do M de L1–L4): Rotação, Drive e Delay da camada
   (Instruments.layer_fx[N-1]) e a cadeia de plugins da camada (FxChainPanel).
 - KeysFxWindow      "Delay", "Drive", "Reverb" (FX embaixo dos faders): Delay e Drive valem para a camada
   selecionada no painel Instrumento / Layer (a mesma regra do fader e dos knobs); o Reverb vale para
   todas as camadas das teclas (FluidSynth: quantidade, tamanho, abafar, largura, chorus e shimmer).
 - VocalFxWindow     "Vocal — efeitos" (FX ao lado do M da Vocal): os pedais da aba Vocal (os mesmos
   EffectPanel, ligados à mesma trilha) e a cadeia de plugins da Vocal.

Sincronia: o que muda aqui chama o refresh da parte principal (painel Instrumento / Layer, aba Vocal,
faders); o que muda lá (ou pelo controlador/tela remota) aparece aqui pela conferência a cada 0,3 s (sync).
"""
import math

from PySide6.QtCore import QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea,
    QSlider, QVBoxLayout, QWidget,
)

from ..dsp import outcomp
from ..dsp.keysfx import DELAY_TONE_RANGE, DRIVE_TONE_OPEN, DRIVE_TONE_RANGE, ROT_MULTS, rotation_hz
from ..dsp.params import Param
from .deskfader import level_from_gr
from .theme import C
from .widgets import Meter, ToggleSwitch

SYNC_MS = 300
GR_COLOR = "#f2994a"                 # o laranja do medidor do Comp. na mesa
ROT_HZ = Param("rot_hz", "Velocidade", 0.3, 10.0, 0.8, "Hz", log=True)
ROT_MIX = Param("rot_mix", "Intensidade", 0, 100, 100, "%", step=1.0)
DRIVE = Param("drive", "Quantidade", 0, 100, 30, "%", step=1.0)
DRIVE_TONE = Param("drive_tone", "Tom", DRIVE_TONE_RANGE[0], DRIVE_TONE_RANGE[1], DRIVE_TONE_OPEN, "Hz", log=True)
DELAY_MS = Param("delay_ms", "Tempo", 60, 2000, 380, "ms", log=True, step=1.0)
DELAY_FB = Param("delay_fb", "Repetições", 0, 100, 30, "%", step=1.0)
DELAY_MIX = Param("delay_mix", "Mix", 0, 100, 25, "%", step=1.0)
DELAY_TONE = Param("delay_tone", "Tom", DELAY_TONE_RANGE[0], DELAY_TONE_RANGE[1], 4500, "Hz", log=True)
REVERB_PARAMS = (
    Param("reverb", "Quantidade", 0, 100, 87, "%", step=1.0),
    Param("rv_size", "Tamanho", 0, 100, 50, "%", step=1.0),
    Param("rv_damp", "Abafar agudos", 0, 100, 20, "%", step=1.0),
    Param("rv_width", "Largura", 0, 100, 80, "%", step=1.0),
    Param("chorus", "Chorus", 0, 100, 31, "%", step=1.0),
    Param("shimmer", "Shimmer", 0, 100, 65, "%", step=1.0),
)
REVERB_TIPS = {
    "reverb": "Quanto de reverb nas teclas (o mesmo do fader Reverb e do knob “Reverb”).",
    "rv_size": "Tamanho da sala: maior = cauda mais longa.",
    "rv_damp": "Abafa os agudos da cauda: mais = reverb mais escuro e macio, menos = mais brilhante.",
    "rv_width": "Abertura do reverb nos dois lados (estéreo).",
    "chorus": "Chorus das teclas (o mesmo do knob “Chorus”).",
    "shimmer": "Brilho celestial (oitava acima) somado ao reverb (o mesmo do knob “Shimmer”).",
}
VOCAL_KEYS = ("tune", "harmony", "hpf", "gate", "comp", "eq", "deess", "double", "delay", "reverb")
VOCAL_SHORT = {"tune": "Autotune", "harmony": "Harmonia", "hpf": "Filtro", "gate": "Gate", "comp": "Comp", "eq": "EQ", "deess": "De-esser",
               "double": "Dobra", "delay": "Delay", "reverb": "Reverb"}


def playing_layers(inst):
    """Camadas que existem e tocam agora: a L1 sempre, a L2 só com o 2º timbre ligado (Dois juntos ou
    Dividido) e a L3/L4 só se existirem e estiverem ligadas. Escolher uma delas nunca muda o som."""
    return [n for n, sound, on in inst.layer_sounds() if n == 1 or (on and sound)]


def _fmt(p, v):
    if p.unit == "Hz":
        return f"{v / 1000:.1f} kHz" if v >= 1000 else f"{v:.1f} Hz" if v < 10 else f"{v:.0f} Hz"
    if p.unit == ":1":
        return f"{v:.1f}:1"
    if p.unit == "ms":
        return f"{v / 1000:.2f} s" if v >= 1000 else f"{v:.0f} ms"
    if p.unit == "dB":
        return f"{v:+.0f} dB" if p.lo < 0 <= p.hi and p.key != "threshold" else f"{v:.0f} dB"
    return f"{v:.0f}{p.unit}"


class ParamRow(QWidget):
    """Rótulo + barra + valor de um Param (linear ou log). valueChanged(valor) só quando a pessoa mexe."""

    valueChanged = Signal(float)
    STEPS = 1000

    def __init__(self, p, tip="", fmt=None, parent=None, label_w=104):
        super().__init__(parent)
        self.p = p
        self.fmt = fmt or (lambda v: _fmt(p, v))
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        self.label = QLabel(p.label)
        self.label.setFixedWidth(label_w)
        lay.addWidget(self.label)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, self.STEPS)
        self.slider.setFocusPolicy(Qt.NoFocus)
        self.slider.setMinimumWidth(150)
        self.slider.valueChanged.connect(self._moved)
        lay.addWidget(self.slider, 1)
        self.text = QLabel("")
        self.text.setObjectName("small")
        self.text.setFixedWidth(62)
        self.text.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        lay.addWidget(self.text)
        if tip:
            self.label.setToolTip(tip)
            self.slider.setToolTip(tip)
        self._quiet = False
        self._value = p.default
        self.setValue(p.default)

    def _to_pos(self, v):
        p = self.p
        v = min(max(float(v), p.lo), p.hi)
        t = math.log(v / p.lo) / math.log(p.hi / p.lo) if p.log and p.lo > 0 else (v - p.lo) / (p.hi - p.lo)
        return round(t * self.STEPS)

    def _from_pos(self, pos):
        p = self.p
        t = pos / self.STEPS
        v = p.lo * (p.hi / p.lo) ** t if p.log and p.lo > 0 else p.lo + (p.hi - p.lo) * t
        if p.step:
            v = round(v / p.step) * p.step
        return min(max(v, p.lo), p.hi)

    def _moved(self, pos):
        v = self._from_pos(pos)
        self._value = v
        self.text.setText(self.fmt(v))
        if not self._quiet:
            self.valueChanged.emit(v)

    def value(self):
        return self._value

    def setValue(self, v):
        """Mostra `v` sem avisar (não mexe enquanto a pessoa arrasta)."""
        if self.slider.isSliderDown():
            return
        self._quiet = True
        try:
            self._value = min(max(float(v), self.p.lo), self.p.hi)
            self.slider.setValue(self._to_pos(v))
            self.text.setText(self.fmt(self._value))
        finally:
            self._quiet = False

    def set_text(self, text):
        self.text.setText(text)


class _GrBar(QWidget):
    """Barra horizontal da redução do compressor (laranja, até GR_MAX_DB, a mesma escala do fader Comp.),
    com o número em dB."""

    def __init__(self, tip="", height=16, width=160):
        super().__init__()
        self.setFixedHeight(height)
        self.setMinimumWidth(width)
        self.setToolTip(tip)
        self.shown = 0.0

    def push(self, db):
        self.shown = max(float(db), self.shown - 0.6)      # sobe na hora, cai ~18 dB/s (dá para ler)
        self.update()

    def paintEvent(self, _):
        qp = QPainter(self)
        w, h = self.width(), self.height()
        qp.fillRect(0, 0, w, h, QColor("#08101b"))
        t = level_from_gr(self.shown)
        qp.fillRect(1, 2, int((w - 2) * t), h - 4, QColor(GR_COLOR))
        f = QFont(self.font())
        f.setPointSizeF(7.5)
        qp.setFont(f)
        qp.setPen(QColor(C["text"]))
        qp.drawText(QRectF(0, 0, w - 4, h), Qt.AlignRight | Qt.AlignVCenter,
                    f"−{self.shown:.1f} dB" if self.shown >= 0.1 else "0 dB")


def _title(text):
    t = QLabel(text)
    t.setObjectName("section")
    return t


def _note(text="", color=None):
    t = QLabel(text)
    t.setObjectName("small")
    t.setWordWrap(True)
    t.setStyleSheet(f"color: {color or C['dim']};")
    return t


def _card():
    f = QFrame()
    f.setObjectName("card")
    lay = QVBoxLayout(f)
    lay.setContentsMargins(10, 8, 10, 8)
    lay.setSpacing(5)
    return f, lay


class _EffectWindow(QDialog):
    """Base: janela não modal que confere a cada 0,3 s se os dados mudaram por fora (sync)."""

    def __init__(self, win, title):
        super().__init__(win)
        self.win = win
        self.engine = win.engine
        self.inst = win.inst
        self.controls_by_id = {}           # id de mapeamento MIDI -> controle (ponto verde, ctl_map_ui)
        self._sig = None
        self.setWindowTitle(title)
        self.setModal(False)
        self.timer = QTimer(self)
        self.timer.setInterval(SYNC_MS)
        self.timer.timeout.connect(self._poll)
        self.timer.start()

    def _register(self, w, tid):
        from .ctl_map_ui import install, tag_widget
        install(w, tid)
        self.controls_by_id[tid] = w
        tag_widget(w, self.inst.ctl_map.get(tid))

    def signature(self):
        return None

    def _poll(self):
        if self.isVisible():
            sig = self.signature()
            if sig != self._sig:
                self.sync()

    def sync(self):
        """Mostra os valores atuais (de onde quer que tenham mudado)."""
        self._sig = self.signature()

    def showEvent(self, e):
        super().showEvent(e)
        self.sync()

    def _after_change(self):
        """Algo mudou aqui: faders da mesa e botões FX acompanham."""
        self._sig = self.signature()
        dock = getattr(self.win, "dock", None)
        if dock is not None:
            dock.refresh_levels()


# ====================================================================== compressor da saída
class OutputCompWindow(_EffectWindow):
    """Janela "Compressor da saída" (botão FX embaixo do Comp.)."""

    def __init__(self, win):
        super().__init__(win, "Compressor da saída")
        self.resize(500, 480)
        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        lay.addWidget(_note("O fader Comp. da mesa é QUANTO comprimir: 0 = desligado (o som não muda), "
                            "100 = o máximo ajustado aqui. Ele age em tudo o que sai, antes do Master (o "
                            "volume do Master não muda o quanto ele comprime) e antes do limitador."))
        card, cl = _card()
        head = QHBoxLayout()
        head.addWidget(_title("Agora"))
        head.addStretch(1)
        self.amount_lab = QLabel("")
        self.amount_lab.setObjectName("small")
        head.addWidget(self.amount_lab)
        cl.addLayout(head)
        g = QGridLayout()
        g.setHorizontalSpacing(8)
        g.setVerticalSpacing(5)
        self.m_in, self.m_out = Meter(horizontal=True), Meter(horizontal=True)
        for m in (self.m_in, self.m_out):
            m.setFixedSize(260, 8)
        self.gr = _GrBar("Quanto o compressor está abaixando agora (sem contar a compensação)")
        self.gr.setFixedWidth(260)
        for r, (text, w, tip) in enumerate((
                ("Entrada", self.m_in, "Tudo o que sai do AmpSim, antes do compressor e do Master"),
                ("Redução", self.gr, "Quanto o compressor está abaixando (o laranja do fader Comp.)"),
                ("Saída", self.m_out, "O que vai para as caixas (depois do Master e do limitador)"))):
            lab = QLabel(text)
            lab.setToolTip(tip)
            g.addWidget(lab, r, 0)
            g.addWidget(w, r, 1, Qt.AlignLeft | Qt.AlignVCenter)
        g.setColumnStretch(2, 1)
        cl.addLayout(g)
        lay.addWidget(card)

        card, cl = _card()
        head = QHBoxLayout()
        head.addWidget(_title("Caráter"))
        head.addStretch(1)
        self.preset_buttons = {}
        for name in outcomp.PRESETS:
            b = QPushButton(name)
            b.setCheckable(True)
            b.setFocusPolicy(Qt.NoFocus)
            b.setObjectName("seg")
            b.clicked.connect(lambda _=False, n=name: self.load_preset(n))
            self.preset_buttons[name] = b
            head.addWidget(b)
        cl.addLayout(head)
        self.rows = {}
        for p in outcomp.PARAMS:
            if p.key == "makeup":
                continue
            r = ParamRow(p, outcomp.TIPS.get(p.key, ""))
            r.valueChanged.connect(lambda v, k=p.key: self.set(k, v))
            self._register(r.slider, f"out/comp/{p.key}")
            self.rows[p.key] = r
            cl.addWidget(r)
        mrow = QHBoxLayout()
        self.auto = QCheckBox("Compensação automática")
        self.auto.setFocusPolicy(Qt.NoFocus)
        self.auto.setToolTip("Devolve boa parte do volume que o compressor tira: o som não fica mais baixo ao "
                             "comprimir (desligada: use o ganho manual abaixo)")
        self.auto.clicked.connect(lambda on: self.set("auto", bool(on)))
        self._register(self.auto, "out/comp/auto")
        mrow.addWidget(self.auto)
        mrow.addStretch(1)
        cl.addLayout(mrow)
        p = outcomp.PARAM_BY_KEY["makeup"]
        r = ParamRow(p, outcomp.TIPS["makeup"])
        r.valueChanged.connect(lambda v: self.set("makeup", v))
        self._register(r.slider, "out/comp/makeup")
        self.rows["makeup"] = r
        cl.addWidget(r)
        lay.addWidget(card)
        bottom = QHBoxLayout()
        self.preset_lab = _note("")
        bottom.addWidget(self.preset_lab, 1)
        self.reset_btn = QPushButton("Restaurar padrão")
        self.reset_btn.setFocusPolicy(Qt.NoFocus)
        self.reset_btn.setToolTip("Volta ao caráter padrão (“Segurar o pedal”)")
        self.reset_btn.clicked.connect(lambda *_: self.load_preset(None))
        bottom.addWidget(self.reset_btn)
        lay.addLayout(bottom)
        lay.addWidget(_note("Fica na sessão (como o fader Comp.): presets, cenas e músicas não mudam estes ajustes. "
                            "Botão direito num ajuste: mapear um knob do controlador."))
        lay.addStretch(1)
        self.meter_timer = QTimer(self)
        self.meter_timer.setInterval(33)
        self.meter_timer.timeout.connect(self.update_meters)
        self.meter_timer.start()
        self.sync()

    def signature(self):
        return (tuple(sorted(self.engine.comp_settings.items())), self.inst.levels.get("comp", 0))

    def set(self, key, value):
        self.engine.set_comp_settings({key: value})
        self.sync()
        self._after_change()

    def load_preset(self, name):
        self.engine.set_comp_settings(outcomp.PRESETS.get(name) or outcomp.DEFAULTS)
        self.sync()
        self._after_change()

    def sync(self):
        s = self.engine.comp_settings
        for k, r in self.rows.items():
            r.setValue(s[k])
        self.auto.setChecked(bool(s["auto"]))
        self.rows["makeup"].setEnabled(not s["auto"])
        name = outcomp.preset_name(s)
        for n, b in self.preset_buttons.items():
            b.setChecked(n == name)
        self.preset_lab.setText(f"Preset: {name}" if name else "Ajuste personalizado")
        amt = self.inst.levels.get("comp", 0)
        self.amount_lab.setText(f"Fader Comp.: {amt}%" if amt else "Fader Comp.: desligado (0)")
        self.amount_lab.setStyleSheet(f"color: {C['dim'] if not amt else GR_COLOR};")
        super().sync()

    def update_meters(self):
        if not self.isVisible():
            return
        pin, gr, pout = self.engine.read_comp_meter()
        self.m_in.push(pin)
        self.gr.push(gr)
        self.m_out.push(pout)


# ====================================================================== efeitos das teclas
class _LayerFx(QWidget):
    """Controles de Rotação, Drive ou Delay de uma camada. get_n() -> camada 1-4 editada agora."""

    def __init__(self, owner, kind, get_n):
        super().__init__()
        self.owner = owner
        self.inst = owner.inst
        self.kind = kind
        self.get_n = get_n
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(5)
        head = QHBoxLayout()
        self.switch = ToggleSwitch()
        self.switch.clicked.connect(lambda *_: self.set(kind + "_on", self.switch.isChecked()))
        head.addWidget(self.switch)
        head.addWidget(_title({"rot": "Rotação (Leslie)", "drive": "Drive", "delay": "Delay"}[kind]))
        head.addStretch(1)
        self.rows = {}
        if kind == "rot":
            self.switch.setToolTip("Liga/desliga a rotação desta camada")
            self.speed = QComboBox()
            self.speed.addItems(("Lenta", "Rápida"))
            self.speed.setFocusPolicy(Qt.NoFocus)
            self.speed.setToolTip("Lenta/Rápida como num Leslie (acelera e freia aos poucos)")
            self.speed.activated.connect(lambda i: self.set("rot_fast", i == 1))
            head.addWidget(self.speed)
            self.sync_box = QCheckBox("BPM")
            self.sync_box.setFocusPolicy(Qt.NoFocus)
            self.sync_box.setToolTip("A rotação acompanha o BPM da música (voltas por tempo)")
            self.sync_box.clicked.connect(lambda on: self.set("rot_sync", bool(on)))
            head.addWidget(self.sync_box)
            lay.addLayout(head)
            self._row(ROT_MIX, "rot_mix", "Quanto do som passa pela rotação")
            r = ParamRow(ROT_HZ, "Velocidade do modo escolhido (Lenta ou Rápida)")
            r.valueChanged.connect(self._rate)
            self.rows["rate"] = r
            lay.addWidget(r)
            self.mult_row = QWidget()                 # no BPM: voltas por tempo no lugar dos Hz
            ml = QHBoxLayout(self.mult_row)
            ml.setContentsMargins(0, 0, 0, 0)
            ml.setSpacing(8)
            lab = QLabel("Velocidade")
            lab.setFixedWidth(104)
            ml.addWidget(lab)
            self.mult = QComboBox()
            self.mult.addItems([f"{m:g} volta(s) por tempo" for m in ROT_MULTS])
            self.mult.setFocusPolicy(Qt.NoFocus)
            self.mult.setToolTip("Seguindo o BPM: quantas voltas a corneta dá a cada tempo da música "
                                 "(no modo escolhido, Lenta ou Rápida)")
            self.mult.activated.connect(self._mult)
            ml.addWidget(self.mult, 1)
            self.mult_hz = QLabel("")
            self.mult_hz.setObjectName("small")
            self.mult_hz.setFixedWidth(62)
            self.mult_hz.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            ml.addWidget(self.mult_hz)
            lay.addWidget(self.mult_row)
        elif kind == "drive":
            self.switch.setToolTip("Liga/desliga o drive desta camada")
            lay.addLayout(head)
            self._row(DRIVE, "drive", "Quanto o som satura")
            self._row(DRIVE_TONE, "drive_tone", "Corta os agudos da saturação (no máximo: aberto, sem corte)",
                      fmt=lambda v: "aberto" if v >= DRIVE_TONE_OPEN else _fmt(DRIVE_TONE, v))
        else:
            from ..instruments import DELAY_DIVS
            self.switch.setToolTip("Liga/desliga o delay desta camada")
            self.div = QComboBox()
            self.div.addItems(DELAY_DIVS)
            self.div.setFocusPolicy(Qt.NoFocus)
            self.div.setToolTip("Tempo livre (ms) ou seguindo o BPM da música")
            self.div.activated.connect(lambda i: self.set("delay_div", i))
            head.addWidget(self.div)
            self.ping = QCheckBox("Ping-pong")
            self.ping.setFocusPolicy(Qt.NoFocus)
            self.ping.setToolTip("As repetições alternam entre a esquerda e a direita")
            self.ping.clicked.connect(lambda on: self.set("delay_ping", bool(on)))
            head.addWidget(self.ping)
            lay.addLayout(head)
            self._row(DELAY_MS, "delay_ms", "Tempo entre as repetições (com “ms (livre)”)")
            self._row(DELAY_FB, "delay_fb", "Quantas vezes repete (mais = cauda mais longa)")
            self._row(DELAY_MIX, "delay_mix", "Volume das repetições")
            self._row(DELAY_TONE, "delay_tone", "Brilho das repetições (menos = repetições mais escuras)")
        self.refresh()

    def _row(self, p, key, tip, fmt=None):
        r = ParamRow(p, tip, fmt)
        r.valueChanged.connect(lambda v, k=key: self.set(k, v))
        self.rows[key] = r
        self.layout().addWidget(r)

    def fx(self):
        return self.inst.layer_fx[self.get_n() - 1]

    def set(self, key, value):
        fx = self.fx()
        if isinstance(value, float) and key not in ("drive_tone", "delay_tone"):
            value = int(round(value))
        fx[key] = value
        # mexer num ajuste liga o efeito (como o fader/knob); o mix/quantidade em 0 desliga
        on_key = {"rot_mix": "rot_on", "rot_fast": "rot_on", "drive": "drive_on", "delay_mix": "delay_on",
                  "delay_div": "delay_on"}.get(key)
        if on_key is not None:
            fx[on_key] = True if key in ("rot_fast", "delay_div") else value > 0
        if key == "delay_ms":
            fx["delay_div"] = 0                  # escolheu um tempo: tempo livre
        self.inst.apply_fx()
        self.owner.changed()
        self.refresh()

    RESET_KEYS = {"rot": ("rot_mix", "rot_sync", "rot_slow_hz", "rot_fast_hz", "rot_slow_mult", "rot_fast_mult"),
                  "drive": ("drive", "drive_tone"),
                  "delay": ("delay_ms", "delay_div", "delay_fb", "delay_mix", "delay_ping", "delay_tone")}

    def reset(self):
        """Ajustes deste efeito de volta ao padrão (liga/desliga e Lenta/Rápida continuam como estão)."""
        from ..instruments import DEFAULT_FX
        fx = self.fx()
        for k in self.RESET_KEYS[self.kind]:
            fx[k] = DEFAULT_FX[k]
        self.inst.apply_fx()
        self.owner.changed()
        self.refresh()

    def _mult(self, i):
        fx = self.fx()
        fx["rot_fast_mult" if fx["rot_fast"] else "rot_slow_mult"] = ROT_MULTS[i]
        fx["rot_on"] = True
        self.inst.apply_fx()
        self.owner.changed()
        self.refresh()

    def _rate(self, v):
        fx = self.fx()
        if fx["rot_sync"]:              # no BPM a velocidade é a das voltas por tempo (self.mult)
            return
        fx["rot_fast_hz" if fx["rot_fast"] else "rot_slow_hz"] = round(v, 2)
        fx["rot_on"] = True
        self.inst.apply_fx()
        self.owner.changed()
        self.refresh()

    def refresh(self):
        fx = self.fx()
        k = self.kind
        self.switch.setChecked(bool(fx[k + "_on"]))
        if k == "rot":
            self.speed.setCurrentIndex(1 if fx["rot_fast"] else 0)
            self.sync_box.setChecked(bool(fx["rot_sync"]))
            self.rows["rot_mix"].setValue(fx["rot_mix"])
            r = self.rows["rate"]
            sync = bool(fx["rot_sync"])
            r.setVisible(not sync)
            self.mult_row.setVisible(sync)
            if sync:
                m = fx["rot_fast_mult" if fx["rot_fast"] else "rot_slow_mult"]
                self.mult.setCurrentIndex(min(range(len(ROT_MULTS)), key=lambda q: abs(ROT_MULTS[q] - m)))
                self.mult_hz.setText(f"{rotation_hz(fx, self.inst.bpm):.2f} Hz")
            else:
                r.setValue(fx["rot_fast_hz" if fx["rot_fast"] else "rot_slow_hz"])
        elif k == "drive":
            self.rows["drive"].setValue(fx["drive"])
            self.rows["drive_tone"].setValue(fx.get("drive_tone", DRIVE_TONE_OPEN))
        else:
            from ..instruments import DELAY_DIVS
            div = int(fx.get("delay_div", 0))
            self.div.setCurrentIndex(max(0, min(div, len(DELAY_DIVS) - 1)))
            self.ping.setChecked(bool(fx.get("delay_ping", True)))
            for key in ("delay_fb", "delay_mix"):
                self.rows[key].setValue(fx[key])
            self.rows["delay_tone"].setValue(fx.get("delay_tone", 4500))
            r = self.rows["delay_ms"]
            if div:
                beats = {1: 1.0, 2: 0.5, 3: 0.75, 4: 0.25, 5: 1.0 / 3.0}.get(div, 1.0)
                ms = 60000.0 / max(self.inst.bpm, 30) * beats
                r.setValue(ms)
                r.set_text(f"{ms:.0f} ms")
                r.setToolTip(f"Seguindo o BPM ({self.inst.bpm}): {DELAY_DIVS[div]} = {ms:.0f} ms. "
                             "Mexer no tempo volta para “ms (livre)”.")
            else:
                r.setValue(fx["delay_ms"])
                r.setToolTip("")


class LayerFxWindow(_EffectWindow):
    """Janela "Efeitos — Layer N": Rotação, Drive e Delay da camada + os plugins dela."""

    def __init__(self, win, n):
        super().__init__(win, f"Efeitos — Layer {n}")
        self.n = n
        self.resize(560, 660)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 8, 8, 8)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 0, 4, 0)
        lay.setSpacing(8)
        self.head = _note("")
        lay.addWidget(self.head)
        self.amp_note = _note("", C["yellow"])
        lay.addWidget(self.amp_note)
        self.sections = []
        for kind in ("rot", "drive", "delay"):
            card, cl = _card()
            sec = _LayerFx(self, kind, lambda: self.n)
            cl.addWidget(sec)
            self.sections.append(sec)
            lay.addWidget(card)
        card, cl = _card()
        cl.addWidget(_title("Plugins (VST3) da camada"))
        from .plugin_slot import FxChainPanel
        inst = self.inst
        self.plugins = FxChainPanel(lambda: inst.layer_chain(self.n), on_downloads=lambda: win.open_packs(),
                                    parent=card, note_fn=lambda: win.layer_fx_note(self.n),
                                    intro=f"Plugins só da camada {n}, em série (até 4), depois de Rotação/"
                                          "Drive/Delay. O painel de cada plugin (⚙) abre numa janela própria.",
                                    chain_id=f"L{n}")
        self.plugins.setMinimumHeight(200)
        cl.addWidget(self.plugins)
        lay.addWidget(card, 1)
        scroll.setWidget(body)
        outer.addWidget(scroll)
        self.sync()

    def signature(self):
        inst = self.inst
        names = inst.layer_sounds()
        return (tuple(sorted(inst.layer_fx[self.n - 1].items())), inst.bpm, tuple(names),
                self.engine.tracks["pads"].values["track"].get("use_amp", False))

    def changed(self):
        """Um controle daqui mudou a camada: o painel Instrumento / Layer e os faders acompanham."""
        pv = getattr(self.win, "pad_view", None)
        if pv is not None:
            pv.refresh_values()
        self._after_change()

    def sync(self):
        inst = self.inst
        names = {n: (s, on) for n, s, on in inst.layer_sounds()}
        exists = self.n <= inst.layer_count()
        sound, on = names.get(self.n, ("", False))
        if not exists:
            txt = f"A Layer {self.n} não existe agora (adicione no painel Instrumento / Layer, +)."
        else:
            txt = f"Layer {self.n}: {sound or '—'}" + ("" if on else " (desligada)") + \
                  ". Os mesmos efeitos do painel Instrumento / Layer."
        self.head.setText(txt)
        for sec in self.sections:
            sec.setEnabled(exists)
            sec.refresh()
        pads = self.engine.tracks["pads"].values["track"]
        amp = pads.get("use_amp", False) and pads.get("on", True)
        self.amp_note.setText("“Amp e efeitos” está ligado nas teclas: Rotação/Drive/Delay da camada ficam de "
                              "fora (as teclas vão pelo amplificador)." if amp else "")
        self.amp_note.setVisible(bool(amp))
        self.plugins.bind()
        super().sync()


class KeysFxWindow(_EffectWindow):
    """Janela do botão FX embaixo dos faders Delay, Drive e Reverb."""

    TITLES = {"delay": "Delay", "drive": "Drive", "reverb": "Reverb das teclas"}

    def __init__(self, win, kind):
        super().__init__(win, self.TITLES[kind])
        self.kind = kind
        lay = QVBoxLayout(self)
        lay.setSpacing(8)
        self.where = _note("")
        lay.addWidget(self.where)
        card, cl = _card()
        self.rows = {}
        if kind == "reverb":
            cl.addWidget(_title("Reverb (todas as camadas das teclas)"))
            for p in REVERB_PARAMS:
                r = ParamRow(p, REVERB_TIPS[p.key])
                r.valueChanged.connect(lambda v, k=p.key: self.set_reverb(k, v))
                self.rows[p.key] = r
                cl.addWidget(r)
            self.section = None
            self.reset_btn = QPushButton("Restaurar padrão")
            self.reset_btn.setToolTip("Tamanho, abafar e largura voltam ao padrão (o reverb de antes). Quantidade, "
                                      "chorus e shimmer ficam como estão.")
            self.reset_btn.clicked.connect(lambda *_: self.reset())
        else:
            seg = QHBoxLayout()
            seg.setSpacing(3)
            seg.addWidget(QLabel("Camada:"))
            self.layer_buttons = []
            for i in range(1, 5):
                b = QPushButton(f"L{i}")
                b.setObjectName("seg")
                b.setCheckable(True)
                b.setFocusPolicy(Qt.NoFocus)
                b.setToolTip(f"Ajustar a Layer {i} (muda a camada selecionada no painel Instrumento / Layer, "
                             "como os botões L1–L4 de lá)")
                b.clicked.connect(lambda _=False, i=i: self.select_layer(i))
                self.layer_buttons.append(b)
                seg.addWidget(b)
            seg.addStretch(1)
            self.all_btn = QPushButton("Efeitos da camada…")
            self.all_btn.setToolTip("Abre “Efeitos — Layer N”: Rotação, Drive, Delay e os plugins desta camada")
            self.all_btn.setFocusPolicy(Qt.NoFocus)
            self.all_btn.clicked.connect(lambda *_: self.win.open_effect("layer", self.layer()))
            seg.addWidget(self.all_btn)
            cl.addLayout(seg)
            self.section = _LayerFx(self, kind, self.layer)
            cl.addWidget(self.section)
            self.reset_btn = QPushButton("Restaurar padrão")
            self.reset_btn.setToolTip("Os ajustes do " + self.TITLES[kind] + " desta camada voltam ao padrão "
                                      "(o liga/desliga fica como está)")
            self.reset_btn.clicked.connect(lambda *_: self.section.reset())
        self.reset_btn.setFocusPolicy(Qt.NoFocus)
        brow = QHBoxLayout()
        brow.addStretch(1)
        brow.addWidget(self.reset_btn)
        cl.addLayout(brow)
        lay.addWidget(card)
        lay.addStretch(1)
        self.sync()
        self.resize(520, self.sizeHint().height() + 10)       # do tamanho do conteúdo

    def layer(self):
        """Camada que o Delay/Drive editam: a selecionada (a mesma do fader e dos knobs)."""
        return self.inst.fx_layer + 1

    def select_layer(self, i):
        """Passa a ajustar a camada i (só uma das que tocam): troca a camada selecionada do painel
        Instrumento / Layer sem nunca mudar o som (não liga a L2 nem troca o modo das teclas)."""
        inst = self.inst
        if i not in playing_layers(inst):
            return
        pv = getattr(self.win, "pad_view", None)
        if pv is not None:
            pv.layer = i
            pv.refresh()                        # o painel mostra a camada (e põe fx_layer nela)
        inst.fx_layer = i - 1
        self.sync()
        self._after_change()

    def reset(self):
        """Reverb: tamanho, abafar e largura de volta ao padrão."""
        from ..instruments import REVERB_DEFAULTS
        self.inst.set_reverb_char(**REVERB_DEFAULTS)
        self.changed()

    def signature(self):
        inst = self.inst
        if self.kind == "reverb":
            lv = inst.levels
            return tuple(lv.get(p.key) for p in REVERB_PARAMS)
        return (inst.fx_layer, tuple(sorted(inst.fx.items())), inst.bpm, inst.layer_count(),
                tuple(inst.layer_sounds()))

    def changed(self):
        pv = getattr(self.win, "pad_view", None)
        if pv is not None:
            pv.refresh_values()
        self._after_change()

    def set_reverb(self, key, v):
        inst = self.inst
        if key in ("rv_size", "rv_damp", "rv_width"):
            inst.set_reverb_char(**{key: v})
        else:
            func = {"reverb": "Reverb", "chorus": "Chorus", "shimmer": "Shimmer"}[key]
            from .funcs import set_func
            set_func(self.engine, func, v)
        self.changed()

    def sync(self):
        inst = self.inst
        if self.kind == "reverb":
            from .funcs import func_value
            for key, r in self.rows.items():
                if key == "reverb":
                    r.setValue(func_value(self.engine, "Reverb"))
                elif key == "chorus":
                    r.setValue(func_value(self.engine, "Chorus"))
                elif key == "shimmer":
                    r.setValue(inst.levels["shimmer"])
                else:
                    r.setValue(inst.levels[key])
            n = inst.layer_count()
            self.where.setText(f"Vale para todas as camadas das teclas (L1–L{n}), como o fader Reverb. O pad "
                               "contínuo (Pads → EQ e ambiente) e os pads de bateria (Sala bateria) têm reverb "
                               "próprio. Os ajustes vão junto com o timbre (presets e cenas).")
        else:
            n = self.layer()
            names = {k: s for k, s, _ in inst.layer_sounds()}
            playing = playing_layers(inst)
            name = {"delay": "O Delay", "drive": "O Drive"}[self.kind]
            self.where.setText(f"{name} é de cada camada. Aqui (e no fader {self.TITLES[self.kind]} e nos knobs) "
                               f"você ajusta a camada selecionada no painel Instrumento / Layer: Layer {n} — "
                               f"{names.get(n) or '—'}" + ("." if n in playing else " (não está tocando agora)."))
            for i, b in enumerate(self.layer_buttons, start=1):
                b.setVisible(i in playing)
                b.setChecked(i == n)
            self.all_btn.setText(f"Efeitos da Layer {n}…")
            self.section.refresh()
        super().sync()


# ====================================================================== vocal
class VocalFxWindow(_EffectWindow):
    """Janela "Vocal — efeitos": os pedais da aba Vocal (os mesmos dados) e os plugins da Vocal."""

    def __init__(self, win):
        super().__init__(win, "Vocal — efeitos")
        from ..dsp.vocal import VOCAL_EFFECT_BY_KEY
        from .panels import EffectPanel
        from .theme import ACCENT
        from .vocal_page import ctrl_id
        self.resize(600, 560)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 8, 8, 8)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body = QWidget()
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 0, 4, 0)
        lay.setSpacing(6)
        self.head = _note("")
        lay.addWidget(self.head)
        grid = QGridLayout()
        grid.setHorizontalSpacing(4)
        grid.setVerticalSpacing(4)
        self.panels = {}
        for i, key in enumerate(VOCAL_KEYS):
            panel = EffectPanel(VOCAL_EFFECT_BY_KEY[key], ACCENT, self)
            self.panels[key] = panel
            self._register(panel.led, ctrl_id(key, "on"))
            panel.led.toggled.connect(lambda *_: self.changed())
            for pk, w in panel.controls.items():
                self._register(w, ctrl_id(key, pk))
                sig = w.currentIndexChanged if isinstance(w, QComboBox) else w.valueChanged
                sig.connect(lambda *_: self.changed())
            grid.addWidget(panel, i, 0)         # uma coluna: cabe em 600 px (rola para baixo)
        lay.addLayout(grid)
        # redução do compressor e do de-esser (os mesmos números da aba Vocal)
        self.comp_gr = _GrBar("Quanto o compressor está abaixando os picos da voz agora", 14, 84)
        self.comp_gr.setFixedWidth(84)
        self.panels["comp"].layout().itemAt(0).layout().addWidget(self.comp_gr)
        self.deess_gr = _GrBar("Quanto o de-esser está abaixando os agudos do “S” agora", 14, 84)
        self.deess_gr.setFixedWidth(84)
        self.panels["deess"].layout().itemAt(0).layout().addWidget(self.deess_gr)
        self.panels["delay"].controls["sync"].currentIndexChanged.connect(lambda *_: self._sync_delay_time())
        card, cl = _card()
        cl.addWidget(_title("Plugins (VST3) da Vocal"))
        from .plugin_slot import FxChainPanel
        self.plugins = FxChainPanel(lambda: self.track().fx_chain, on_downloads=lambda: win.open_packs(),
                                    parent=card, intro="Plugins da voz, em série (até 4), no ponto escolhido em "
                                                       "“Os plugins entram” na aba Vocal.", chain_id="vocal")
        self.plugins.setMinimumHeight(170)
        cl.addWidget(self.plugins)
        lay.addWidget(card, 1)
        scroll.setWidget(body)
        outer.addWidget(scroll)
        self._page_timer = QTimer(self)               # a aba Vocal acompanha (no máximo ~15x/s)
        self._page_timer.setSingleShot(True)
        self._page_timer.setInterval(60)
        self._page_timer.timeout.connect(self._refresh_page)
        self.meter_timer = QTimer(self)
        self.meter_timer.setInterval(33)
        self.meter_timer.timeout.connect(self.update_meters)
        self.meter_timer.start()
        self.sync()

    def track(self):
        return self.engine.tracks["vocal"]

    def update_meters(self):
        """Redução do compressor e do de-esser (lidas pela aba Vocal a cada ciclo: VocalPage.last_dyn)."""
        if not self.isVisible():
            return
        page = getattr(self.win, "pages", {}).get("vocal")
        gr, ds = getattr(page, "last_dyn", (0.0, 0.0))
        self.comp_gr.push(gr)
        self.deess_gr.push(ds)

    def _sync_delay_time(self):
        """Delay seguindo o BPM: o Tempo fica apagado (como na aba Vocal)."""
        dl = self.panels["delay"]
        free = dl.controls["sync"].currentIndex() == 0
        dl.controls["time"].setEnabled(free)
        dl.controls["time"].setToolTip("Tempo do delay em ms" if free else
                                       f"Seguindo o BPM do app: {self.track().delay_ms():.0f} ms agora")

    def signature(self):
        v = self.track().values
        return tuple((k, tuple(sorted(v[k].items()))) for k in VOCAL_KEYS) + \
            ((bool(v["track"].get("on")), bool(v["track"].get("mute"))),)

    def changed(self):
        """Um pedal daqui mudou: a aba Vocal acompanha (os dados são os mesmos da trilha)."""
        self._sig = self.signature()
        if not self._page_timer.isActive():
            self._page_timer.start()
        dock = getattr(self.win, "dock", None)
        if dock is not None:
            dock.sync_fx_buttons()

    def _refresh_page(self):
        page = getattr(self.win, "pages", {}).get("vocal")
        if page is not None:
            page.refresh()

    def sync(self):
        for p in self.panels.values():
            p.refresh()
        self._sync_delay_time()
        tv = self.track().values["track"]
        if not tv.get("on"):
            txt = "Microfone desligado: ligue na aba Vocal. "
        elif tv.get("mute"):
            txt = "Voz no MUDO. "
        else:
            txt = ""
        self.head.setText(txt + "Os mesmos pedais da aba Vocal (LED = liga/desliga). Botão direito num knob: "
                                "mapear um controle físico.")
        self.plugins.bind()
        super().sync()


# ====================================================================== estado dos botões FX da mesa
def layer_fx_state(inst, n):
    """(texto, estado) do botão FX da camada n: verde com Rotação/Drive/Delay ou plugin ligado."""
    if n > inst.layer_count():
        return f"Layer {n}: adicione a camada no painel Instrumento / Layer (+)", "off"
    if n not in playing_layers(inst):
        why = "ligue o 2º timbre (Dois juntos ou Dividido)" if n == 2 else "a camada está desligada"
        return (f"Layer {n} não está tocando ({why}): os efeitos dela não soam agora\n"
                "Clique para ajustar Rotação, Drive, Delay e plugins desta camada"), "off"
    fx = inst.layer_fx[n - 1]
    on = [name for key, mix, name in (("rot_on", "rot_mix", "Rotação"), ("drive_on", "drive", "Drive"),
                                      ("delay_on", "delay_mix", "Delay")) if fx[key] and fx[mix] > 0]
    chain = inst.layer_chain(n)
    ptxt, st = chain.summary() if chain is not None else ("Nenhum plugin", "off")
    if st == "off" and on:
        st = "on"
    txt = (f"Efeitos da Layer {n}: " + (", ".join(on) if on else "nenhum ligado") + f"\nPlugins: {ptxt}"
           + "\nClique para ajustar Rotação, Drive, Delay e plugins desta camada")
    return txt, st


def keys_fx_state(inst, kind):
    if kind == "reverb":
        v = inst.levels["reverb"]
        return (f"Reverb das teclas: {round(v / 1.27)}% · tamanho {inst.levels['rv_size']}%\n"
                "Clique para ajustar tamanho, brilho, largura, chorus e shimmer"), "on" if v > 0 else "off"
    fx = inst.fx
    n = inst.fx_layer + 1
    playing = n in playing_layers(inst)
    if kind == "delay":
        on = playing and fx["delay_on"] and fx["delay_mix"] > 0
        txt = f"Delay da Layer {n}: " + (f"ligado, mix {fx['delay_mix']}%" if on else "desligado")
    else:
        on = playing and fx["drive_on"] and fx["drive"] > 0
        txt = f"Drive da Layer {n}: " + (f"ligado, {fx['drive']}%" if on else "desligado")
    return txt + "\nClique para ajustar (vale para a camada selecionada)", "on" if on else "off"


def comp_fx_state(engine):
    amt = engine.instruments.levels.get("comp", 0)
    name = outcomp.preset_name(engine.comp_settings) or "personalizado"
    return (f"Compressor da saída: {amt}% · caráter {name}\nClique para ajustar limiar, razão, ataque, "
            "release e compensação"), "on" if amt > 0 else "off"


def vocal_fx_state(engine):
    t = engine.tracks["vocal"]
    on = [VOCAL_SHORT[k] for k in VOCAL_KEYS if t.values[k].get("on")]
    chain = t.fx_chain
    ptxt, st = chain.summary() if chain is not None else ("Nenhum plugin", "off")
    if st == "off" and on:
        st = "on"
    return ("Vocal: " + (", ".join(on) if on else "nenhum pedal ligado") + f"\nPlugins: {ptxt}"
            + "\nClique para ajustar os pedais e os plugins da Vocal"), st
