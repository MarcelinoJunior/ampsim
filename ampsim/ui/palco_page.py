"""Aba Palco: o instrumento (guitarra ou baixo), o pad contínuo, os pads e a mesa numa tela só.

Pensada para quem toca guitarra/baixo e, com um controlador MIDI, dispara pads e o pad contínuo, tudo saindo
pela mesma interface USB simples (Guitar Link, mesinhas tipo Q-12):

    Instrumento   Guitarra/Baixo, liga, afinador, pedais (liga/desliga), knobs do amp e as entradas da placa
    Pad contínuo  os 12 tons, o timbre e os ajustes        Pads   os 8 pads e o conjunto de sons
    Compressor    entrada, redução e saída ao vivo, o caráter e a janela completa (FX)
    Trilhas       como no REAPER: Instrumento, Vocal, Pad contínuo e Pads, uma por linha (cor, nome, de onde vem o
                  som, M, S, FX, volume, pan, medidores de entrada e saída), e o Master com o Comp. no fim
    RTA           o Equalizador e o analisador da pista escolhida (o mesmo da barra de baixo)

Nada aqui tem estado próprio: tudo lê e muda os mesmos dados das outras abas (trilhas, Instruments, motor), então o
que muda aqui muda lá, no celular e no controlador. O preset da barra de cima é o do instrumento escolhido.
"""
import dataclasses
import math
import time
from collections import deque

import numpy as np

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QButtonGroup, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton,
    QRadioButton, QScrollArea, QSizePolicy, QSlider, QVBoxLayout, QWidget,
)

from ..audio.engine import INPUT_SUM
from ..dsp import outcomp
from ..dsp.params import EFFECT_BY_KEY, TRACK_PARAMS
from ..instruments import CONT_PAD_SOUNDS, KEY_NAMES, KEYS_MODES, PAD_COUNT, PAD_PRESETS
from .funcs import FUNC_RANGES, func_value, set_func
from .icons import icon
from .pad_piano import CONT_SHORT, FLATS, cont_key_style
from .recorder import pad_label
from .theme import ACCENT, C
from .widgets import KNOB_SIZES, Knob, MapButton, Meter, ToggleSwitch

INSTRUMENTS = (("guitar", "Guitarra"), ("bass", "Baixo"))
# pedais da trilha na linha de liga/desliga (na ordem do som), com o nome curto
PEDALS = (("denoise", "Ruído"), ("gate", "Gate"), ("comp", "Comp"), ("overdrive", "Drive"), ("amp", "Amp"),
          ("cab", "Gabinete"), ("eq", "EQ"), ("chorus", "Chorus"), ("delay", "Delay"), ("reverb", "Reverb"))
AMP_KNOBS = ("gain", "bass", "mid", "treble")
VOL_RANGE = next((p.lo, p.hi) for p in TRACK_PARAMS if p.key == "volume")
CLIP = 0.99                       # pico na entrada da placa que acende o CLIP
CLIP_HOLD_S = 1.5
MUTE_ON = (f"QPushButton {{ background: {C['red']}; border: 1px solid #ff8a96; color: white; "
           "font-weight: 800; font-size: 8pt; border-radius: 5px; padding: 0; }")
MUTE_OFF = (f"QPushButton {{ background: {C['card']}; border: 1px solid {C['border2']}; color: {C['dim']}; "
            f"font-weight: 700; font-size: 8pt; border-radius: 5px; padding: 0; }}"
            f"QPushButton:hover {{ border-color: {C['red']}; color: #ff9aa5; }}")
# volume de cada trilha que não é de entrada (funções da mesa, ui/funcs.py)
FUNC_OF = {"pad": "Volume pad contínuo", "drums": "Volume bateria", "master": "Master", "comp": "Compressor"}


def _card(title=None, tip=""):
    f = QFrame()
    f.setObjectName("card")
    lay = QVBoxLayout(f)
    lay.setContentsMargins(10, 6, 10, 8)
    lay.setSpacing(5)
    if title:
        t = QLabel(title)
        t.setObjectName("section")
        t.setToolTip(tip)
        lay.addWidget(t)
    return f, lay


def _small(text="", color=None):
    t = QLabel(text)
    t.setObjectName("small")
    if color:
        t.setStyleSheet(f"color: {color};")
    return t


def _chip(text, tip="", checkable=True):
    b = QPushButton(text)
    b.setObjectName("chip")
    b.setCheckable(checkable)
    b.setFocusPolicy(Qt.NoFocus)
    b.setFixedHeight(24)
    b.setToolTip(tip)
    return b


# ====================================================================== entradas da placa
class InputMeters(QWidget):
    """Um medidor por entrada da placa aberta (antes de tudo), com CLIP: com interface barata, o ganho certo
    é o primeiro ajuste (chave HI/LO do Guitar Link, knob GAIN da mesinha)."""

    def __init__(self):
        super().__init__()
        self.lay = QHBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(6)
        self.title = _small("Placa:")
        self.lay.addWidget(self.title)
        self.items = []                  # (rótulo, medidor, CLIP)
        self._clip_at = []
        self.empty = _small("sem entrada (⚙ Áudio)", C["faint"])
        self.lay.addWidget(self.empty)

    def _ensure(self, n):
        while len(self.items) < n:
            i = len(self.items)
            name = _small(f"{i + 1}")
            m = Meter(horizontal=True)
            m.setFixedSize(54, 8)
            clip = QLabel("CLIP")
            clip.setObjectName("small")
            clip.setFixedWidth(30)
            clip.setAlignment(Qt.AlignCenter)
            clip.setToolTip(f"Entrada {i + 1} da placa no máximo: abaixe o ganho na interface (chave HI/LO, "
                            "knob GAIN)")
            for w in (name, m, clip):
                self.lay.addWidget(w)
            self.items.append((name, m, clip))
            self._clip_at.append(-1e9)
        for i, (name, m, clip) in enumerate(self.items):
            for w in (name, m, clip):
                w.setVisible(i < n)
        self.empty.setVisible(n == 0)

    def push(self, peaks):
        self._ensure(len(peaks))
        now = time.monotonic()
        for i, p in enumerate(peaks):
            _name, m, clip = self.items[i]
            m.push(p)
            if p >= CLIP:
                self._clip_at[i] = now
            on = now - self._clip_at[i] < CLIP_HOLD_S
            if clip.property("on") != on:
                clip.setProperty("on", on)
                clip.setStyleSheet(f"background: {C['red']}; color: white; border-radius: 3px; font-weight: 800;"
                                   if on else f"color: {C['faint']};")


# ====================================================================== pad contínuo e pads
class ContPadBox(QWidget):
    """Os 12 tons do pad contínuo (o mesmo tom de novo para), o timbre e os ajustes (EQ e ambiente)."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.inst = win.inst
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        grid = QGridLayout()
        grid.setHorizontalSpacing(3)
        grid.setVerticalSpacing(4)
        self.buttons = {}
        from .ctl_map_ui import install_cont
        for k, key in enumerate(KEY_NAMES):
            sharp = "#" in key
            b = MapButton(f"{key}\n{FLATS[key]}" if sharp else key)
            b.setFixedSize(34, 30) if sharp else b.setFixedSize(34, 38)
            b.setFocusPolicy(Qt.NoFocus)
            b.setProperty("sharp", sharp)
            b.setToolTip(f"Pad contínuo em {key}" + (f" / {FLATS[key]}" if sharp else "") +
                         "\nClique de novo para parar · botão direito: mapear no controlador, timbre e EQ")
            b.pressed.connect(lambda key=key: self._key(key))
            install_cont(win, f"cont/key/{key}", b)
            self.buttons[key] = b
            natural = sum(1 for x in KEY_NAMES[:k] if "#" not in x)
            if sharp:
                grid.addWidget(b, 0, 2 * natural - 1, 1, 2, Qt.AlignHCenter)
            else:
                grid.addWidget(b, 1, 2 * natural, 1, 2, Qt.AlignHCenter)
        lay.addLayout(grid)
        row = QHBoxLayout()
        row.setSpacing(4)
        self.sound = QComboBox()
        self.sound.setFocusPolicy(Qt.NoFocus)
        for name in CONT_PAD_SOUNDS:
            self.sound.addItem(CONT_SHORT.get(name, name.replace("Pad ", "")), name)
        self.sound.setToolTip("Timbre do pad contínuo (troca com fade se um tom está tocando)")
        self.sound.activated.connect(lambda i: self._sound(self.sound.itemData(i)))
        row.addWidget(self.sound, 1)
        eq = QPushButton()
        eq.setObjectName("chip")
        eq.setIcon(icon("eq", C["text"], 15))
        eq.setFixedSize(34, 26)
        eq.setFocusPolicy(Qt.NoFocus)
        eq.setToolTip("Ajustes do pad contínuo: EQ e ambiente")
        eq.clicked.connect(lambda *_: self.win.open_pad_eq())
        row.addWidget(eq)
        lay.addLayout(row)

    def _key(self, key):
        self.inst.toggle_cont_pad(key)

    def _sound(self, name):
        self.inst.set_cont_sound(name)
        self.win.refresh_sounds()

    def refresh(self):
        inst = self.inst
        for key, b in self.buttons.items():
            on = key == inst.cont_key
            if b.property("on") != on or b.styleSheet() == "":
                b.setProperty("on", on)
                b.setStyleSheet(cont_key_style(on, b.property("sharp"), natural_pt=13))
        i = self.sound.findData(inst.cont_sound)
        if i >= 0 and i != self.sound.currentIndex():
            self.sound.setCurrentIndex(i)


class DrumPadsBox(QWidget):
    """Os 8 pads para tocar com o mouse (botão direito: trocar o som) e o conjunto de sons."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.inst = win.inst
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.preset = QComboBox()
        self.preset.setFocusPolicy(Qt.NoFocus)
        self.preset.addItems(list(PAD_PRESETS) + ["(personalizado)"])
        self.preset.setToolTip("Conjunto de sons dos 8 pads")
        self.preset.activated.connect(self._preset)
        lay.addWidget(self.preset)
        grid = QGridLayout()
        grid.setSpacing(4)
        self.tiles = []
        for i in range(PAD_COUNT):
            b = QPushButton("")
            b.setObjectName("tile")
            b.setFocusPolicy(Qt.NoFocus)
            b.setMinimumSize(58, 30)
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
            b.pressed.connect(lambda i=i: self.inst.pad_hit(i, 110))
            b.setContextMenuPolicy(Qt.CustomContextMenu)
            b.customContextMenuRequested.connect(lambda _, i=i: self.win.choose_pad_sound(i))
            self.tiles.append(b)
            grid.addWidget(b, i // 4, i % 4)
        lay.addLayout(grid, 1)

    def _preset(self, i):
        names = list(PAD_PRESETS)
        if i < len(names):
            self.inst.set_pad_preset(names[i])
        self.win.refresh_sounds()

    def refresh(self):
        inst = self.inst
        self.preset.setCurrentText(inst.pad_preset or "(personalizado)")
        for i, b in enumerate(self.tiles):
            name = pad_label(inst.pad_sounds[i])
            b.setText(f"{i + 1}\n{name if len(name) <= 13 else name[:12] + '…'}")
            b.setToolTip(f"Pad {i + 1}: {inst.pad_sounds[i]}\nClique: tocar · botão direito: trocar o som")


# ====================================================================== trilhas (como no REAPER)
# Em cima, uma trilha por entrada da interface (Guitar Link: 1; mesinha Q-12: 2…), cada uma com o instrumento que
# está plugado nela; embaixo o Pad contínuo, os Pads (bateria) e o Master. Cada trilha tem o painel à esquerda (nome,
# M, S, FX, volume, pan, medidor) e, à direita, a faixa com o som passando ao vivo (como a onda no REAPER).
ROLES = (("guitar", "Guitarra/violão"), ("bass", "Baixo"), ("vocal", "Vocal"), (None, "— nada —"))
ROLE_COLORS = {"guitar": "#e8a33d", "bass": "#4f8ff0", "vocal": "#c46ee0", None: "#4a5568"}


class _RoleCombo(QComboBox):
    """O que está plugado na entrada: com a seta ▾ à vista, para ninguém achar que o nome é só um rótulo."""

    def paintEvent(self, e):
        super().paintEvent(e)
        qp = QPainter(self)
        qp.setPen(QColor(C["dim"]))
        qp.drawText(self.rect().adjusted(0, 0, -6, 0), Qt.AlignRight | Qt.AlignVCenter, "▾")
BUS_ROWS = (("pad", "Pad contínuo", "#3fb6c9"), ("drums", "Pads (bateria)", "#e2685e"))
MAX_INPUT_ROWS = 8
ROW_H = 36
METER_W = 72
LANE_S = 8.0                      # segundos de som na faixa
LANE_FPS = 30
SOLO_ON = (f"QPushButton {{ background: {C['yellow']}; border: 1px solid #ffe08a; color: #1a1a1a; "
           "font-weight: 800; font-size: 8pt; border-radius: 5px; padding: 0; }")
SOLO_OFF = (f"QPushButton {{ background: {C['card']}; border: 1px solid {C['border2']}; color: {C['dim']}; "
            f"font-weight: 700; font-size: 8pt; border-radius: 5px; padding: 0; }}"
            f"QPushButton:hover {{ border-color: {C['yellow']}; color: {C['yellow']}; }}")


def _hslider(lo, hi, tip=""):
    s = QSlider(Qt.Horizontal)
    s.setRange(lo, hi)
    s.setFocusPolicy(Qt.NoFocus)
    s.setToolTip(tip)
    return s


def _tiny(text, tip, checkable=True, w=24):
    b = QPushButton(text)
    b.setCheckable(checkable)
    b.setFocusPolicy(Qt.NoFocus)
    b.setFixedSize(w, 22)
    b.setToolTip(tip)
    return b


def _level(peak):
    """Pico -> 0..1 em dB (-60 a 0), a mesma escala dos medidores."""
    if peak <= 1e-6:
        return 0.0
    return min(max((20 * math.log10(peak) + 60) / 60, 0.0), 1.0)


class Lane(QWidget):
    """A faixa da trilha: o som dos últimos segundos passando da direita para a esquerda, espelhado como uma onda."""

    def __init__(self, color):
        super().__init__()
        self.color = QColor(color)
        self.hist = deque([0.0] * int(LANE_S * LANE_FPS), maxlen=int(LANE_S * LANE_FPS))
        self.dim = False
        self.setMinimumWidth(70)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def push(self, peak):
        self.hist.append(_level(peak))
        if self.isVisible():
            self.update()

    def set_dim(self, on):
        if on != self.dim:
            self.dim = on
            self.update()

    def paintEvent(self, _):
        qp = QPainter(self)
        w, h = self.width(), self.height()
        qp.fillRect(0, 0, w, h, QColor("#0b1320"))
        qp.setPen(QColor("#16233a"))
        for s in range(1, int(LANE_S)):                 # uma linha por segundo
            x = int(w * s / LANE_S)
            qp.drawLine(x, 0, x, h)
        mid = h / 2
        qp.drawLine(0, int(mid), w, int(mid))
        n = len(self.hist)
        if n < 2:
            return
        c = QColor(self.color)
        if self.dim:
            c = QColor("#3a4659")
        c.setAlpha(170)
        # uma barra a cada 3 px (o pico do trecho): poucas chamadas por quadro, para a tela não tirar tempo do áudio
        cols = max(2, min(n, w // 3))
        v = np.fromiter(self.hist, dtype=float, count=n)
        v = v[n - (n // cols) * cols:].reshape(cols, -1).max(axis=1) * (mid - 2)
        bw = w / cols
        qp.setPen(Qt.NoPen)
        qp.setBrush(c)
        for i in np.nonzero(v >= 0.5)[0]:
            hh = float(v[i])
            qp.drawRect(QRectF(i * bw, mid - hh, max(1.0, bw - 1.0), 2 * hh))


class TrackMeters(QWidget):
    """Entrada (barra fina em cima) e saída (barra grossa) de uma trilha; vermelho quando a entrada chega no máximo."""

    def __init__(self, with_in=True):
        super().__init__()
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(2)
        self.m_in = None
        if with_in:
            self.m_in = Meter(horizontal=True)
            self.m_in.setFixedSize(METER_W, 5)
            self.m_in.setToolTip("Entrada da trilha (antes dos efeitos, dos plugins e do volume)")
            col.addWidget(self.m_in)
        self.m_out = Meter(horizontal=True)
        self.m_out.setFixedSize(METER_W, 9)
        self.m_out.setToolTip("Saída da trilha (o que vai para o Master)")
        col.addWidget(self.m_out)
        self.clip = False
        self._clip_at = -1e9

    def push(self, pin, pout):
        if self.m_in is not None:
            self.m_in.push(pin)
        self.m_out.push(pout)
        now = time.monotonic()
        if max(pin, pout) >= CLIP:
            self._clip_at = now
        on = now - self._clip_at < CLIP_HOLD_S
        if on != self.clip:
            self.clip = on
            self.setToolTip("CLIP: o sinal chegou no máximo (abaixe o ganho)" if on else "")
            self.setStyleSheet(f"background: {C['red']}; border-radius: 3px;" if on else "")


class TrackRow(QFrame):
    """Uma trilha, como no REAPER: cor e número | nome (ou o instrumento da entrada) | M S FX | volume | pan |
    medidor | a faixa com o som. Clique: mostra os pedais dela em cima; duplo-clique: abre a aba completa."""

    def __init__(self, tracks, rid, number, title, color, input_index=None):
        super().__init__()
        from .plugin_slot import FxButton
        self.tracks = tracks
        self.rid = rid
        self.input_index = input_index
        self.setObjectName("card")
        self.setFixedHeight(ROW_H)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 4, 0)
        lay.setSpacing(5)
        self.bar = QFrame()
        self.bar.setFixedWidth(6)
        lay.addWidget(self.bar)
        self.number = QLabel(str(number))
        self.number.setObjectName("small")
        self.number.setFixedWidth(14)
        self.number.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.number)
        names = QVBoxLayout()
        names.setContentsMargins(0, 1, 0, 1)
        names.setSpacing(0)
        self.role = None
        if input_index is not None:
            self.role = _RoleCombo()
            self.role.setFocusPolicy(Qt.NoFocus)
            for key, text in ROLES:
                self.role.addItem(text, key)
            self.role.setToolTip(f"O que está plugado na entrada {input_index + 1} da interface: Guitarra/violão, "
                                 "Baixo, Vocal ou nada.\nCada entrada da placa vira uma trilha; com a placa de uma "
                                 "entrada só, as outras trilhas ficam esperando a vez.")
            self.role.activated.connect(lambda i: tracks.set_role(input_index, self.role.itemData(i)))
            self.role.setFixedHeight(20)
            names.addWidget(self.role)
            self.name = None
        else:
            self.name = QLabel(title)
            self.name.setStyleSheet("font-weight: 700;")
            names.addWidget(self.name)
        self.sub = _small("", C["dim"])
        names.addWidget(self.sub)
        box = QWidget()
        box.setLayout(names)
        box.setFixedWidth(124)
        box.setToolTip("Clique: os pedais desta trilha em cima · duplo-clique: a aba completa")
        lay.addWidget(box)
        self.mute = _tiny("M", "Mudo (o volume fica onde está)")
        self.mute.clicked.connect(lambda on: tracks.set_mute(rid, on))
        lay.addWidget(self.mute)
        self.solo = _tiny("S", "Solo: só as trilhas em solo tocam (as outras ficam mudas até tirar o solo)")
        self.solo.clicked.connect(lambda on: tracks.set_solo(rid, on))
        lay.addWidget(self.solo)
        self.fx = FxButton(*tracks.fx_target(rid), state_fn=tracks.fx_state(rid))
        self.fx.setObjectName("desk_fx")
        self.fx.setFixedSize(30, 22)
        lay.addWidget(self.fx)
        self.vol = _hslider(0, 100, "Volume da trilha")
        self.vol.setFixedWidth(86)
        self.vol.valueChanged.connect(lambda v: tracks.set_volume(rid, v))
        lay.addWidget(self.vol)
        self.value = _small("")
        self.value.setFixedWidth(44)
        self.value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        lay.addWidget(self.value)
        self.pan = _hslider(-100, 100, "Pan (esquerda / direita)")
        self.pan.setFixedWidth(42)
        self.pan.valueChanged.connect(lambda v: tracks.set_pan(rid, v))
        lay.addWidget(self.pan)
        if input_index is None:
            self.pan.setEnabled(False)
            self.pan.setToolTip("O pad e os pads saem em estéreo (sem pan)")
        self.meters = TrackMeters()
        lay.addWidget(self.meters)
        self.lane = Lane(color)
        lay.addWidget(self.lane, 1)
        self.set_color(color)

    def set_color(self, color):
        self.bar.setStyleSheet(f"background: {color}; border-top-left-radius: 8px; border-bottom-left-radius: 8px;")
        self.lane.color = QColor(color)

    def mousePressEvent(self, e):
        self.tracks.select(self.rid)
        super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e):
        self.tracks.open_full(self.rid)


class MasterRow(QFrame):
    """A trilha Master no fim, alinhada com as outras: FX (plugins do Master), volume, medidor e a faixa da saída. O
    quanto comprimir fica na caixa Compressor da saída, embaixo."""

    def __init__(self, tracks):
        super().__init__()
        from .plugin_slot import FxButton
        win, e = tracks.win, tracks.engine
        self.setObjectName("card")
        self.setFixedHeight(ROW_H)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 4, 0)
        lay.setSpacing(5)
        bar = QFrame()
        bar.setFixedWidth(6)
        bar.setStyleSheet(f"background: {C['dim']}; border-top-left-radius: 8px; border-bottom-left-radius: 8px;")
        lay.addWidget(bar)
        lay.addSpacing(14)
        names = QVBoxLayout()
        names.setContentsMargins(0, 1, 0, 1)
        names.setSpacing(0)
        name = QLabel("MASTER")
        name.setStyleSheet("font-weight: 800;")
        names.addWidget(name)
        self.sub = _small("", C["dim"])
        names.addWidget(self.sub)
        box = QWidget()
        box.setLayout(names)
        box.setFixedWidth(124 + 5 + 24 + 5 + 24)          # alinha o FX e o volume com os das trilhas
        lay.addWidget(box)
        self.fx = FxButton(lambda: e.master_chain, lambda: win.open_master_plugin())
        self.fx.setObjectName("desk_fx")
        self.fx.setFixedSize(30, 22)
        self.fx.setToolTip("Plugins VST3 no Master (antes do compressor e do limitador)")
        lay.addWidget(self.fx)
        self.vol = _hslider(0, 100, "Volume do Master")
        self.vol.setFixedWidth(86)
        self.vol.valueChanged.connect(lambda v: tracks.set_volume("master", v))
        lay.addWidget(self.vol)
        self.value = _small("")
        self.value.setFixedWidth(44)
        self.value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        lay.addWidget(self.value)
        lay.addSpacing(42)
        self.meters = TrackMeters(with_in=True)
        self.meters.m_in.setToolTip("Mixagem antes do compressor e do Master")
        self.meters.m_out.setToolTip("O que sai para as caixas (depois do Master, do compressor e do limitador)")
        lay.addWidget(self.meters)
        self.lane = Lane("#9aa7bd")
        lay.addWidget(self.lane, 1)


class TrackList(QWidget):
    """As trilhas da aba Palco: as entradas da interface em cima, Pad contínuo, Pads e o Master embaixo."""

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.win = page.win
        self.engine = page.engine
        self.inst = page.inst
        self._updating = False
        self.solo = set()                 # trilhas em solo
        self._solo_muted = set()          # trilhas que o solo mutou (voltam quando tira o solo)
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(2)
        self.rows = {}
        self.n_inputs = 0
        self.inputs_box = QVBoxLayout()
        self.inputs_box.setSpacing(2)
        self.lay.addLayout(self.inputs_box)
        self.bus_box = QVBoxLayout()
        self.bus_box.setSpacing(2)
        self.lay.addLayout(self.bus_box)
        self.lay.addSpacing(3)
        self.master = MasterRow(self)
        self.lay.addWidget(self.master)
        self.lay.addStretch(1)
        self._build_inputs(self.hardware_inputs())
        for rid, title, color in BUS_ROWS:
            row = TrackRow(self, rid, 0, title, color)
            self.rows[rid] = row
            self.bus_box.addWidget(row)
        self._renumber()

    # ------------------------------------------------------------------ entradas da interface
    def hardware_inputs(self):
        """Quantas entradas a interface tem (aberta agora; com o áudio desligado, a escolhida em ⚙ Áudio)."""
        e = self.engine
        n = e.n_in if e.running else 0
        if not n and e.config.input_device:
            from ..audio import devices as dev
            try:
                d = dev.find_device(e.config.hostapi, e.config.input_device, "input")
            except Exception:  # noqa: BLE001 - lista de aparelhos indisponível: fica com uma entrada
                d = None
            n = d.max_in if d is not None else 1
        return max(1, min(n or 1, MAX_INPUT_ROWS))

    def _build_inputs(self, n):
        for i in range(self.n_inputs):
            row = self.rows.pop(f"in{i}")
            self.solo.discard(row.rid)
            self._solo_muted.discard(row.rid)
            row.setParent(None)
            row.deleteLater()
        self.n_inputs = n
        for i in range(n):
            row = TrackRow(self, f"in{i}", i + 1, "", ROLE_COLORS[None], input_index=i)
            self.rows[f"in{i}"] = row
            self.inputs_box.addWidget(row)
        # a ordem: entradas, Pad contínuo, Pads
        self.rows = {**{k: v for k, v in self.rows.items() if k.startswith("in")},
                     **{k: v for k, v in self.rows.items() if not k.startswith("in")}}
        self._renumber()

    def _renumber(self):
        for n, row in enumerate(self.rows.values(), 1):
            row.number.setText(str(n))

    def role_of(self, i):
        """A trilha (guitar/bass/vocal) que toca na entrada i agora, ou None. Com a placa de uma entrada só, todas
        ouvem a entrada 1: vale a ligada (na ordem guitarra, baixo, vocal)."""
        e = self.engine
        n = self.n_inputs
        found = []
        for name in ("guitar", "bass", "vocal"):
            ch = e.input_channel[name]
            if ch == INPUT_SUM:
                ch = 0
            elif ch >= n:
                ch = 0 if n == 1 else None
            if ch == i:
                found.append(name)
        on = [x for x in found if self._on(x)]
        return on[0] if on else None

    def _on(self, name):
        t = self.engine.tracks[name]
        return bool(t.values["track"]["on"])

    def set_role(self, i, role):
        """Escolheu o que está plugado na entrada i: a trilha passa a ouvir essa entrada e liga; quem ouvia a mesma
        entrada desliga (com uma entrada só, ligar duas trilhas somaria o mesmo som duas vezes)."""
        e = self.engine
        for name in ("guitar", "bass", "vocal"):
            if name != role and self.role_of(i) == name:
                self._set_on(name, False)
        if role is not None:
            e.input_channel[role] = i
            for name in ("guitar", "bass", "vocal"):          # quem mais está nessa entrada, desliga
                if name != role and self._on(name) and self.role_of(i) == name:
                    self._set_on(name, False)
            self._set_on(role, True)
            if role in ("guitar", "bass"):
                self.page.set_instrument(role)
            if e.running and i >= e.n_in:
                self.win._start_audio()                  # a placa foi aberta com menos canais: reabre
        self.win.refresh_track(role or "guitar")
        self.refresh()

    def _set_on(self, name, on):
        t = self.engine.tracks[name]
        if name == "vocal":
            t.set_switch("on", bool(on))
        else:
            t.set_param("track", "on", bool(on))

    # ------------------------------------------------------------------ o que cada trilha é
    def _track_name(self, rid):
        if rid.startswith("in"):
            return self.role_of(int(rid[2:]))
        return None

    def fx_target(self, rid):
        e, win = self.engine, self.win
        if rid.startswith("in"):
            def chain(r=rid):
                name = self._track_name(r)
                return e.tracks[name].fx_chain if name else None

            def open_fx(r=rid):
                name = self._track_name(r)
                if name == "vocal":
                    win.open_effect("vocal")
                elif name:
                    win.open_fx("track", name)
            return chain, open_fx
        return (lambda b=rid: e.bus_chains[b]), (lambda b=rid: win.open_bus_fx(b))

    def fx_state(self, rid):
        if rid in ("pad", "drums"):
            return lambda b=rid: bus_fx_state(self.win, b)
        return None

    def select(self, rid):
        name = self._track_name(rid)
        if name in ("guitar", "bass"):
            self.page.set_instrument(name)

    def open_full(self, rid):
        win = self.win
        name = self._track_name(rid)
        if name:
            win.tabs.setCurrentWidget(win.pages[name])
        elif not rid.startswith("in"):
            win.tabs.setCurrentWidget(win.pad_view)

    def _muted(self, rid):
        name = self._track_name(rid)
        if name is not None:
            return bool(self.engine.tracks[name].values["track"].get("mute"))
        if rid.startswith("in"):
            return False
        return FUNC_OF[rid] in self.inst.mutes

    def _apply_mute(self, rid, on):
        name = self._track_name(rid)
        if name == "vocal":
            self.engine.tracks["vocal"].set_switch("mute", bool(on))
        elif name is not None:
            self.engine.tracks[name].set_param("track", "mute", bool(on))
        elif not rid.startswith("in"):
            self.inst.set_mute(FUNC_OF[rid], bool(on))

    # ------------------------------------------------------------------ mexer
    def set_mute(self, rid, on):
        self._solo_muted.discard(rid)       # mexeu no M: agora o mudo é da pessoa, não do solo
        self._apply_mute(rid, on)
        self._after(rid)

    def set_solo(self, rid, on):
        if on:
            self.solo.add(rid)
        else:
            self.solo.discard(rid)
        self._apply_solo()
        self._after(None)

    def _apply_solo(self):
        """Com alguma trilha em solo, as outras ficam mudas; tirando o solo, só voltam as que o solo mutou."""
        for rid in self.rows:
            want = bool(self.solo) and rid not in self.solo
            if want and not self._muted(rid):
                self._apply_mute(rid, True)
                self._solo_muted.add(rid)
            elif not want and rid in self._solo_muted:
                self._apply_mute(rid, False)
                self._solo_muted.discard(rid)

    def clear_solo(self):
        """Tira todos os solos (antes de salvar a sessão: o mudo do solo não fica gravado)."""
        if self.solo or self._solo_muted:
            self.solo.clear()
            self._apply_solo()
            self.refresh()

    def set_volume(self, rid, v):
        if self._updating:
            return
        name = self._track_name(rid) if rid != "master" else None
        if name is not None:
            lo, hi = VOL_RANGE
            self.engine.tracks[name].set_param("track", "volume", lo + (hi - lo) * v / 100)
        elif rid.startswith("in"):
            return
        else:
            func = FUNC_OF[rid]
            _, lo, hi, _ = FUNC_RANGES[func]
            set_func(self.engine, func, lo + (hi - lo) * v / 100)
        self._after(rid)

    def set_pan(self, rid, v):
        if self._updating:
            return
        name = self._track_name(rid)
        if name is not None:
            self.engine.tracks[name].set_param("track", "pan", float(v))
            self._after(rid)

    def _after(self, rid):
        """Algo mudou aqui: as outras telas (abas, mesa da barra de baixo, painel da direita) acompanham."""
        name = self._track_name(rid) if rid and rid != "master" else None
        if name is not None:
            self.win.refresh_track(name)
        else:
            self.win.pad_view.refresh_values()
        self.win.dock.refresh_levels()
        self.refresh()

    # ------------------------------------------------------------------ mostrar
    def refresh(self):
        n = self.hardware_inputs()
        if n != self.n_inputs:
            self._build_inputs(n)
        self._updating = True
        try:
            e = self.engine
            for rid, row in self.rows.items():
                name = self._track_name(rid)
                if rid.startswith("in"):
                    i = int(rid[2:])
                    row.role.setCurrentIndex(row.role.findData(name))
                    row.set_color(ROLE_COLORS[name])
                    for w in (row.mute, row.solo, row.fx, row.vol, row.pan):
                        w.setEnabled(name is not None)
                if name is not None:
                    tv = e.tracks[name].values["track"]
                    lo, hi = VOL_RANGE
                    row.vol.setValue(round((tv["volume"] - lo) / (hi - lo) * 100))
                    row.pan.setValue(int(round(tv.get("pan", 0))))
                    text = f"{tv['volume']:+.1f} dB"
                    if not e.running:
                        sub = f"Entrada {i + 1}"
                    elif not e.config.input_device:
                        sub = "sem entrada (⚙ Áudio)"
                    else:
                        where, ok = e.effective_channel(name)
                        sub = where[0].upper() + where[1:]
                elif rid.startswith("in"):
                    row.vol.setValue(0)
                    text = ""
                    sub = f"Entrada {i + 1}: nada plugado"
                else:
                    func = FUNC_OF[rid]
                    _, lo, hi, _ = FUNC_RANGES[func]
                    v = round((func_value(e, func) - lo) / (hi - lo) * 100)
                    row.vol.setValue(v)
                    text = f"{v}%"
                    if rid == "pad":
                        key = self.inst.cont_key
                        sub = f"tocando em {key}" if key else "parado"
                    else:
                        sub = self.inst.pad_preset or "pads personalizados"
                muted = self._muted(rid)
                by_solo = rid in self._solo_muted
                row.sub.setText(sub)
                row.value.setText("MUDO" if muted and not by_solo else text)
                row.value.setStyleSheet(f"color: {C['red']}; font-weight: 800;" if muted and not by_solo else "")
                row.mute.setChecked(muted)
                row.mute.setStyleSheet(MUTE_ON if muted and not by_solo else MUTE_OFF)
                row.mute.setToolTip("Mudo pelo solo de outra trilha" if by_solo else "Mudo (o volume fica onde está)")
                row.solo.setChecked(rid in self.solo)
                row.solo.setStyleSheet(SOLO_ON if rid in self.solo else SOLO_OFF)
                sel = name is not None and name == self.page.instrument
                row.setStyleSheet(f"QFrame#card {{ border: 1px solid {C['accent']}; }}" if sel else "")
                row.lane.set_dim(muted or (rid.startswith("in") and name is None))
                row.fx.sync()
            m = self.master
            _, lo, hi, _ = FUNC_RANGES["Master"]
            v = round((func_value(e, "Master") - lo) / (hi - lo) * 100)
            m.vol.setValue(v)
            m.value.setText(f"{v}%")
            amount = int(self.inst.levels.get("comp", 0))
            m.sub.setText(f"compressor em {amount}%" if amount else "compressor desligado")
            m.fx.sync()
        finally:
            self._updating = False

    def push(self, meters, inputs, track_meters):
        """meters: {"pad"/"drums"/"master": (entrada, saída)}; inputs: pico de cada entrada da placa;
        track_meters: {"guitar"/"bass"/"vocal": (entrada, saída)} das trilhas."""
        for rid, row in self.rows.items():
            if rid.startswith("in"):
                i = int(rid[2:])
                name = self._track_name(rid)
                hw = inputs[i] if i < len(inputs) else 0.0
                out = track_meters.get(name, (0.0, 0.0))[1] if name else 0.0
                row.meters.push(hw, out)
                row.lane.push(out if name else hw)
            else:
                pin, pout = meters.get(rid, (0.0, 0.0))
                row.meters.push(pin, pout)
                row.lane.push(pout)
        pin, pout = meters.get("master", (0.0, 0.0))
        self.master.meters.push(pin, pout)
        self.master.lane.push(pout)


def bus_fx_state(win, bus):
    """Botão FX do canal Pad contínuo/Pads: (texto, estado); verde com o EQ ou um plugin ligado."""
    inst = win.inst
    eq_on = bool(inst.pad_eq.get("on") if bus == "pad" else inst.drums_eq.get("on"))
    text, st = win.engine.bus_chains[bus].summary()
    if st != "error" and eq_on:
        st = "on"
    name = "Pad contínuo" if bus == "pad" else "Pads"
    return f"{name}: EQ {'ligado' if eq_on else 'desligado'} · plugins: {text}\nClique: EQ e plugins do canal", st


# ====================================================================== mesa (faders)
# Embaixo, como uma mesa: uma faixa por trilha (Guitarra, Baixo, Vocal, Pad contínuo, Pads) com ⚙ (qual entrada da
# interface ela ouve), FX, Ganho, Comp, o fader e o medidor; depois as saídas da interface, um par estéreo por faixa
# (⚙: o que sai ali, Master ou o click do metrônomo). Nada novo no som: os mesmos ajustes das abas e da barra de baixo.
STRIP_W = 70
MAX_OUT_PAIRS = 4
STRIP_TRACKS = (("guitar", "Guitarra"), ("bass", "Baixo"), ("vocal", "Vocal"))
STRIP_BUSES = (("pad", "Pad", "#3fb6c9"), ("drums", "Pads", "#e2685e"))
COMP_PARAM = None                     # criado ao usar


def _comp_param():
    global COMP_PARAM
    if COMP_PARAM is None:
        from ..dsp.params import Param
        COMP_PARAM = Param("comp", "Comp", 0, 100, 0, "%")
    return COMP_PARAM


def comp_amount(track, name):
    """Quanto o compressor da trilha comprime, de 0 (desligado) a 100: a Vocal tem "Quantidade"; Guitarra e Baixo,
    o Limiar do pedal Compressor (0 dB a -50 dB)."""
    c = track.values["comp"]
    if not c.get("on"):
        return 0.0
    if name == "vocal":
        return float(c["amount"])
    return float(min(max(-c["threshold"] * 2.0, 0.0), 100.0))


def set_comp_amount(track, name, v):
    v = float(min(max(v, 0.0), 100.0))
    if v <= 0.0:
        track.set_on("comp", False)
        return
    if name == "vocal":
        track.set_param("comp", "amount", v)
    else:
        track.set_param("comp", "threshold", -v / 2.0)
    track.set_on("comp", True)


class _Fader(QWidget):
    """Fader vertical com o medidor ao lado."""

    def __init__(self, tip):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(3)
        lay.addStretch(1)
        self.slider = QSlider(Qt.Vertical)
        self.slider.setRange(0, 100)
        self.slider.setFocusPolicy(Qt.NoFocus)
        self.slider.setToolTip(tip)
        self.slider.setMinimumHeight(70)
        lay.addWidget(self.slider)
        self.meter = Meter()
        self.meter.setMinimumHeight(70)
        self.meter.setFixedWidth(8)
        lay.addWidget(self.meter)
        lay.addStretch(1)


class Strip(QFrame):
    """Uma faixa da mesa. kind: "track" (guitar/bass/vocal), "bus" (pad/drums) ou "out" (par de saída)."""

    def __init__(self, mixer, kind, key, title, color):
        super().__init__()
        from .plugin_slot import FxButton
        self.mixer, self.kind, self.key = mixer, kind, key
        self.setObjectName("strip")
        self.setFixedWidth(STRIP_W)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(3, 0, 3, 3)
        lay.setSpacing(2)
        self.bar = QFrame()
        self.bar.setFixedHeight(4)
        lay.addWidget(self.bar)
        self.name = QLabel(title)
        self.name.setAlignment(Qt.AlignCenter)
        self.name.setStyleSheet("font-weight: 700; font-size: 8.5pt;")
        lay.addWidget(self.name)
        self.where = _small("")
        self.where.setAlignment(Qt.AlignCenter)
        self.where.setStyleSheet(f"color: {C['dim']}; font-size: 7.5pt;")
        lay.addWidget(self.where)
        top = QHBoxLayout()
        top.setSpacing(2)
        self.gear = None
        if kind in ("track", "out"):
            self.gear = QPushButton()
            self.gear.setIcon(icon("gear", C["text"], 13))
            self.gear.setFixedSize(26, 22)
            self.gear.setFocusPolicy(Qt.NoFocus)
            self.gear.setToolTip("Qual entrada da interface esta faixa ouve" if kind == "track"
                                 else "O que sai neste par de saídas da interface")
            self.gear.clicked.connect(lambda *_: mixer.gear_menu(self))
            top.addWidget(self.gear)
        self.fx = None
        target = mixer.fx_target(kind, key)
        if target is not None:
            chain, open_fn, state_fn = target
            self.fx = FxButton(chain, open_fn, state_fn=state_fn)
            self.fx.setObjectName("desk_fx")
            self.fx.setFixedSize(30, 22)
            top.addWidget(self.fx)
        if self.gear is None or self.fx is None:
            top.addStretch(1)
        lay.addLayout(top)
        knobs = QHBoxLayout()
        knobs.setSpacing(0)
        self.gain = self.comp = None
        gp = mixer.gain_param(kind, key)
        if gp is not None:
            self.gain = Knob(dataclasses.replace(gp, label="Ganho", unit=""), ACCENT, size="strip")
            self.gain.setToolTip("Ganho de entrada da trilha, em dB (o mesmo knob Entrada da aba)")
            self.gain.valueChanged.connect(lambda v: mixer.set_gain(self, v))
            knobs.addWidget(self.gain)
        if mixer.has_comp(kind, key):
            self.comp = Knob(_comp_param(), ACCENT, size="strip")
            self.comp.setToolTip("Quanto comprimir (0 = compressor desligado). Na Guitarra e no Baixo é o Limiar do "
                                 "pedal Compressor;\nna Vocal, a Quantidade do Compressor vocal; na saída, o fader "
                                 "Comp. da mesa.")
            self.comp.valueChanged.connect(lambda v: mixer.set_comp(self, v))
            knobs.addWidget(self.comp)
        if self.gain is None and self.comp is None:
            spacer = QWidget()
            spacer.setFixedHeight(KNOB_SIZES["strip"][1])
            knobs.addWidget(spacer)
        lay.addLayout(knobs)
        self.fader = _Fader("Volume")
        self.fader.slider.valueChanged.connect(lambda v: mixer.set_volume(self, v))
        lay.addWidget(self.fader, 1)
        self.value = _small("")
        self.value.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.value)
        self.mute = None
        if True:
            self.mute = _tiny("M", "Mudo (o volume fica onde está)" if kind != "out"
                              else "Mudo geral da saída principal (Alt+Espaço)", w=STRIP_W - 8)
            self.mute.clicked.connect(lambda on: mixer.set_mute(self, on))
            lay.addWidget(self.mute)
        self.set_color(color)

    def set_color(self, color):
        self.bar.setStyleSheet(f"background: {color}; border-radius: 2px;")


class Mixer(QWidget):
    """A mesa: faixas das trilhas e, depois de um separador, as saídas da interface."""

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.win = page.win
        self.engine = page.engine
        self.inst = page.inst
        self._updating = False
        self.lay = QHBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(4)
        self.strips = {}
        for name, title in STRIP_TRACKS:
            self._add(Strip(self, "track", name, title, ROLE_COLORS[name]), name)
        for bus, title, color in STRIP_BUSES:
            self._add(Strip(self, "bus", bus, title, color), bus)
        sep = QFrame()
        sep.setObjectName("sep")
        self.lay.addWidget(sep)
        self.outs_box = QHBoxLayout()
        self.outs_box.setSpacing(4)
        self.lay.addLayout(self.outs_box)
        self.lay.addStretch(1)
        self.n_pairs = 0
        self._build_outs(self.output_pairs())

    def _add(self, strip, key):
        self.strips[key] = strip
        self.lay.addWidget(strip)

    # ------------------------------------------------------------------ saídas da interface
    def output_pairs(self):
        """Quantos pares estéreo de saída a interface tem (no máximo MAX_OUT_PAIRS)."""
        e = self.engine
        n = 2
        if e.config.output_device:
            from ..audio import devices as dev
            try:
                d = dev.find_device(e.config.hostapi, e.config.output_device, "output")
            except Exception:  # noqa: BLE001 - lista de aparelhos indisponível: fica com um par
                d = None
            if d is not None and d.max_out:
                n = d.max_out
        return max(1, min(n // 2, MAX_OUT_PAIRS))

    def _build_outs(self, n):
        for k in range(self.n_pairs):
            s = self.strips.pop(f"out{k}")
            s.setParent(None)
            s.deleteLater()
        self.n_pairs = n
        for k in range(n):
            s = Strip(self, "out", k, f"Saída {2 * k + 1}-{2 * k + 2}", C["dim"])
            self.strips[f"out{k}"] = s
            self.outs_box.addWidget(s)

    def out_role(self, k):
        """O que sai no par k: "master", "click" ou None."""
        cfg = self.engine.config
        main = cfg.output_offset // 2 if cfg.output_offset < 2 * self.n_pairs else 0
        if k == main:
            return "master"
        if cfg.click_offset >= 0 and cfg.click_offset // 2 == k:
            return "click"
        return None

    # ------------------------------------------------------------------ o que cada faixa controla
    def fx_target(self, kind, key):
        """(cadeia, abrir, estado) do botão FX, ou None (par de saída sem o Master)."""
        win, e = self.win, self.engine
        if kind == "track":
            if key == "vocal":
                return (lambda: e.tracks["vocal"].fx_chain), (lambda: win.open_effect("vocal")), None
            return (lambda k=key: e.tracks[k].fx_chain), (lambda k=key: win.open_fx("track", k)), None
        if kind == "bus":
            return (lambda b=key: e.bus_chains[b]), (lambda b=key: win.open_bus_fx(b)), \
                (lambda b=key: bus_fx_state(win, b))
        return (lambda: e.master_chain), (lambda: win.open_master_plugin()), None     # ligado só no par do Master

    def gain_param(self, kind, key):
        if kind != "track":
            return None
        from ..dsp.vocal import VOCAL_TRACK_PARAMS
        params = VOCAL_TRACK_PARAMS if key == "vocal" else TRACK_PARAMS
        return next(p for p in params if p.key == "input_gain")

    def has_comp(self, kind, key):
        return kind in ("track", "out")

    # ------------------------------------------------------------------ mexer
    def _track(self, strip):
        return self.engine.tracks[strip.key]

    def set_gain(self, strip, v):
        if not self._updating:
            self._track(strip).set_param("track", "input_gain", v)
            self.win.refresh_track(strip.key)

    def set_comp(self, strip, v):
        if self._updating:
            return
        if strip.kind == "track":
            set_comp_amount(self._track(strip), strip.key, v)
            self.win.refresh_track(strip.key)
        else:
            _, lo, hi, _ = FUNC_RANGES["Compressor"]
            set_func(self.engine, "Compressor", lo + (hi - lo) * v / 100)
            self.win.dock.refresh_levels()
        self.page.refresh()

    def set_volume(self, strip, v):
        if self._updating:
            return
        e = self.engine
        if strip.kind == "track":
            lo, hi = VOL_RANGE
            self._track(strip).set_param("track", "volume", lo + (hi - lo) * v / 100)
            self.win.refresh_track(strip.key)
        elif strip.kind == "bus" or self.out_role(strip.key) == "master":
            func = FUNC_OF[strip.key] if strip.kind == "bus" else "Master"
            _, lo, hi, _ = FUNC_RANGES[func]
            set_func(e, func, lo + (hi - lo) * v / 100)
            self.win.pad_view.refresh_values()
        elif self.out_role(strip.key) == "click":
            e.metronome.volume = v / 100.0
        self.win.dock.refresh_levels()
        self.page.tracks.refresh()
        self.refresh()

    def set_mute(self, strip, on):
        if strip.kind == "track":
            t = self._track(strip)
            if strip.key == "vocal":
                t.set_switch("mute", bool(on))
            else:
                t.set_param("track", "mute", bool(on))
            self.win.refresh_track(strip.key)
        elif strip.kind == "bus":
            self.inst.set_mute(FUNC_OF[strip.key], bool(on))
            self.win.pad_view.refresh_values()
        else:
            self.win.toggle_mute_all(bool(on))          # a saída principal: o mute geral (Alt+Espaço)
        self.win.dock.refresh_levels()
        self.page.tracks.refresh()
        self.refresh()

    # ------------------------------------------------------------------ ⚙
    def gear_menu(self, strip):
        from PySide6.QtWidgets import QMenu
        m = QMenu(self)
        if strip.kind == "track":
            self._input_menu(m, strip.key)
        else:
            self._output_menu(m, strip.key)
        m.exec(strip.gear.mapToGlobal(strip.gear.rect().bottomLeft()))

    def _input_menu(self, m, name):
        e = self.engine
        n = self.page.tracks.hardware_inputs()
        on = bool(e.tracks[name].values["track"]["on"])
        cur = e.input_channel[name]
        m.addSection(f"{dict(STRIP_TRACKS)[name]}: qual entrada da interface")
        for i in range(n):
            a = m.addAction(f"Entrada {i + 1}", lambda i=i: self.map_input(name, i))
            a.setCheckable(True)
            a.setChecked(on and cur == i)
        if n >= 2:
            a = m.addAction("Entradas 1+2 (média, mesinha com pan no meio)", lambda: self.map_input(name, INPUT_SUM))
            a.setCheckable(True)
            a.setChecked(on and cur == INPUT_SUM)
        m.addSeparator()
        a = m.addAction("Desligada (não ouve nenhuma entrada)", lambda: self.map_input(name, None))
        a.setCheckable(True)
        a.setChecked(not on)
        if not e.config.input_device:
            m.addSeparator()
            m.addAction("Escolher a placa de entrada em ⚙ Áudio…", self.win.open_audio_dialog)

    def map_input(self, name, ch):
        """A faixa `name` passa a ouvir a entrada `ch` da interface (None: desliga a trilha)."""
        tl = self.page.tracks
        if ch is None:
            tl._set_on(name, False)
        elif ch == INPUT_SUM:
            self.engine.input_channel[name] = INPUT_SUM
            tl._set_on(name, True)
            if self.engine.running and self.engine.n_in < 2:
                self.win._start_audio()
        else:
            tl.set_role(ch, name)
        self.win.refresh_track(name)
        self.page.refresh()

    def _output_menu(self, m, k):
        role = self.out_role(k)
        m.addSection(f"Saída {2 * k + 1}-{2 * k + 2}: o que sai aqui")
        a = m.addAction("Master (a mixagem toda)", lambda: self.map_output(k, "master"))
        a.setCheckable(True)
        a.setChecked(role == "master")
        a = m.addAction("Click do metrônomo (só o click, para o fone)", lambda: self.map_output(k, "click"))
        a.setCheckable(True)
        a.setChecked(role == "click")
        a.setEnabled(role != "master")
        a = m.addAction("Nada", lambda: self.map_output(k, None))
        a.setCheckable(True)
        a.setChecked(role is None)
        a.setEnabled(role != "master")             # o Master sempre sai em algum par
        if role == "master":
            m.addSection("Caráter do compressor da saída")
            cur = outcomp.preset_name(self.engine.comp_settings)
            for name in outcomp.PRESETS:
                a = m.addAction(name, lambda n=name: self.set_comp_preset(n))
                a.setCheckable(True)
                a.setChecked(name == cur)
        m.addSeparator()
        m.addAction("Compressor da saída (ajuste completo)…", lambda: self.win.open_effect("comp"))
        m.addAction("Placa de som e saídas em ⚙ Áudio…", self.win.open_audio_dialog)

    def set_comp_preset(self, name):
        self.engine.set_comp_settings(outcomp.PRESETS[name])
        self.win.sync_effect_windows()
        self.refresh()

    def map_output(self, k, role):
        """Muda o que sai no par k e reabre o áudio (a placa é aberta com os canais escolhidos)."""
        cfg = self.engine.config
        if role == "master":
            if cfg.click_offset == 2 * k:
                cfg.click_offset = -1                # o click estava aqui: vai junto com a principal
            cfg.output_offset = 2 * k
        elif role == "click":
            cfg.click_offset = 2 * k
        elif self.out_role(k) == "click":
            cfg.click_offset = -2
        if self.engine.running:
            self.win._start_audio()
        self.refresh()

    # ------------------------------------------------------------------ mostrar
    def refresh(self):
        n = self.output_pairs()
        if n != self.n_pairs:
            self._build_outs(n)
        e = self.engine
        self._updating = True
        try:
            for s in self.strips.values():
                key = s.key
                if s.kind == "track":
                    t = e.tracks[key]
                    tv = t.values["track"]
                    on = bool(tv["on"])
                    lo, hi = VOL_RANGE
                    s.fader.slider.setValue(round((tv["volume"] - lo) / (hi - lo) * 100))
                    s.gain.setValue(tv["input_gain"])
                    s.comp.setValue(comp_amount(t, key))
                    muted = bool(tv.get("mute"))
                    s.value.setText("MUDO" if muted else f"{tv['volume']:+.1f} dB")
                    s.where.setText(self._where(key) if on else "desligada")
                    for w in (s.fader, s.gain, s.comp, s.fx, s.mute):
                        w.setEnabled(on)
                elif s.kind == "bus":
                    func = FUNC_OF[key]
                    _, lo, hi, _ = FUNC_RANGES[func]
                    v = round((func_value(e, func) - lo) / (hi - lo) * 100)
                    s.fader.slider.setValue(v)
                    muted = func in self.inst.mutes
                    s.value.setText("MUDO" if muted else f"{v}%")
                    if key == "pad":
                        s.where.setText(f"contínuo · {self.inst.cont_key}" if self.inst.cont_key else "contínuo")
                    else:
                        s.where.setText("bateria")
                else:
                    role = self.out_role(key)
                    muted = role == "master" and e.muted
                    if role == "master":
                        _, lo, hi, _ = FUNC_RANGES["Master"]
                        v = round((func_value(e, "Master") - lo) / (hi - lo) * 100)
                        s.value.setText("MUDO" if muted else f"{v}%")
                        s.where.setText("Master")
                    elif role == "click":
                        v = round(e.metronome.volume * 100)
                        s.value.setText(f"{v}%")
                        s.where.setText("click")
                    else:
                        v = 0
                        s.value.setText("")
                        s.where.setText("nada")
                    s.fader.slider.setValue(v)
                    s.fader.setEnabled(role is not None)
                    if s.comp is not None:
                        s.comp.setValue(float(self.inst.levels.get("comp", 0)))
                        s.comp.setEnabled(role == "master")
                    if s.fx is not None:
                        s.fx.setEnabled(role == "master")
                    s.mute.setEnabled(role == "master")
                if s.mute is not None:
                    s.mute.setChecked(muted)
                    s.mute.setStyleSheet(MUTE_ON if muted else MUTE_OFF)
                if s.fx is not None:
                    s.fx.sync()
        finally:
            self._updating = False

    def _where(self, name):
        ch = self.engine.input_channel[name]
        return "Entr. 1+2" if ch == INPUT_SUM else f"Entrada {ch + 1}"

    def push(self, buses, master_out, track_meters):
        for s in self.strips.values():
            if s.kind == "track":
                s.fader.meter.push(track_meters.get(s.key, (0.0, 0.0))[1])
            elif s.kind == "bus":
                s.fader.meter.push(buses.get(s.key, (0.0, 0.0))[1])
            else:
                s.fader.meter.push(master_out if self.out_role(s.key) == "master" else 0.0)


# ====================================================================== a aba
class PalcoPage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.engine = win.engine
        self.inst = win.inst
        self.instrument = "bass"
        self._building = True
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        outer.addWidget(scroll)
        body = QWidget()
        scroll.setWidget(body)
        root = QVBoxLayout(body)
        root.setContentsMargins(2, 2, 2, 2)
        root.setSpacing(6)
        root.addWidget(self._build_instrument())
        # no meio, o principal: as trilhas (como no REAPER) e o RTA ao lado
        row = QHBoxLayout()
        row.setSpacing(6)
        card, lay = _card("Trilhas", "Como no REAPER: em cima as entradas da interface (escolha o que está plugado em "
                                     "cada uma), depois o Pad contínuo, os Pads e o Master. M = mudo, S = solo, FX = "
                                     "efeitos e plugins; a faixa mostra o som passando. Clique numa trilha: os pedais "
                                     "dela em cima · duplo-clique: a aba completa")
        self.tracks = TrackList(self)
        # placa com muitas entradas (ASIO4ALL junta todas, chega a 8): só a lista de trilhas rola, a aba não
        self.tracks_scroll = QScrollArea()
        self.tracks_scroll.setWidgetResizable(True)
        self.tracks_scroll.setFrameShape(QFrame.NoFrame)
        self.tracks_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.tracks_scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        self.tracks_scroll.setWidget(self.tracks)
        lay.addWidget(self.tracks_scroll, 1)
        row.addWidget(card, 3)
        card, lay = _card(None)
        from .eq_tab import EqPanel
        self.rta = EqPanel(win)
        self.rta.float_btn.hide()           # aqui ele fica sempre na aba (a barra de baixo tem o dela)
        self.rta.hint.hide()                # (a dica dos pontos aparece no mouse; aqui falta espaço)
        self.rta.reset_btn.hide()           # (zerar: duplo-clique nos pontos ou na aba Equalizador)
        self.rta.combo.setMinimumWidth(100)
        self.rta.show_out.setText("RTA saída")
        self.rta.show_in.setText("entrada")
        self.rta.graph.setMinimumHeight(110)
        lay.addWidget(self.rta, 1)
        row.addWidget(card, 2)
        self.middle = QWidget()                 # some com a barra de baixo aberta (set_compact)
        self.middle.setLayout(row)
        row.setContentsMargins(0, 0, 0, 0)
        root.addWidget(self.middle, 1)
        # embaixo: a mesa (faders de cada trilha e das saídas) e o que se toca com o controlador
        row = QHBoxLayout()
        row.setSpacing(6)
        card, lay = _card("Mesa", "Uma faixa por trilha e, depois da linha, uma por par de saídas da interface. "
                                  "⚙: qual entrada a trilha ouve (ou o que sai naquele par) · FX: efeitos e plugins · "
                                  "Ganho, Comp, volume e M (mudo)")
        self.mixer = Mixer(self)
        lay.addWidget(self.mixer, 1)
        row.addWidget(card, 0)
        card, lay = _card("Pad contínuo", "Clique num tom para tocar; o mesmo tom de novo para (com fade)")
        self.cont = ContPadBox(win)
        lay.addWidget(self.cont)
        lay.addWidget(self._keys_mode_box())
        lay.addStretch(1)
        row.addWidget(card, 0)
        card, lay = _card("Pads")
        self.drums = DrumPadsBox(win)
        lay.addWidget(self.drums, 1)
        row.addWidget(card, 1)
        root.addLayout(row)
        self._building = False
        self.set_instrument("bass")

    # ------------------------------------------------------------------ instrumento
    def _build_instrument(self):
        card, lay = _card(None)
        top = QHBoxLayout()
        top.setSpacing(8)
        title = QLabel("Instrumento")
        title.setObjectName("section")
        top.addWidget(title)
        self.inst_group = QButtonGroup(self)
        self.inst_buttons = {}
        for key, text in INSTRUMENTS:
            b = _chip(text, f"Mostrar e controlar a trilha {text} aqui")
            b.setMinimumWidth(80)
            b.clicked.connect(lambda *_, k=key: self.set_instrument(k))
            self.inst_group.addButton(b)
            self.inst_buttons[key] = b
            top.addWidget(b)
        self.enabled = ToggleSwitch()
        self.enabled.setToolTip("Liga/desliga a trilha (o som da placa passa pelo amp e pelos pedais)")
        self.enabled.toggled.connect(self._toggle_on)
        top.addWidget(self.enabled)
        self.on_label = _small("ligada")
        top.addWidget(self.on_label)
        self.tuner_btn = _chip("Afinador", "Abre o afinador nesta entrada (o som fica mudo enquanto afina)")
        self.tuner_btn.clicked.connect(lambda *_: self.win.toggle_tuner(self.instrument))
        top.addWidget(self.tuner_btn)
        self.iface_btn = _chip("Interface USB simples…", "Guitar Link, mesinha Q-12 e parecidas: canal, ganho, "
                               "buffer e dicas", False)
        self.iface_btn.clicked.connect(lambda *_: InterfaceDialog(self.win, self.instrument).exec())
        top.addWidget(self.iface_btn)
        self.full_btn = _chip("Aba completa", "Abre a aba do instrumento com o amp e os pedais inteiros", False)
        self.full_btn.clicked.connect(lambda *_: self.win.tabs.setCurrentWidget(self.win.pages[self.instrument]))
        top.addWidget(self.full_btn)
        top.addStretch(1)
        self.where = _small("")
        top.addWidget(self.where)
        self.inputs = InputMeters()
        top.addWidget(self.inputs)
        lay.addLayout(top)
        row = QHBoxLayout()
        row.setSpacing(4)
        self.pedals = {}
        for key, text in PEDALS:
            b = _chip(text, f"{EFFECT_BY_KEY[key].title}: liga/desliga (ajustes na aba completa)")
            b.setMinimumWidth(50)
            b.toggled.connect(lambda on, k=key: self._pedal(k, on))
            self.pedals[key] = b
            row.addWidget(b)
        row.addSpacing(10)
        self.knobs = {}
        params = {p.key: p for p in EFFECT_BY_KEY["amp"].params}
        for key in AMP_KNOBS:
            k = Knob(params[key], ACCENT, size="mini")
            k.valueChanged.connect(lambda v, kk=key: self._amp(kk, v))
            self.knobs[key] = k
            row.addWidget(k)
        row.addStretch(1)
        lay.addLayout(row)
        return card

    def _keys_mode_box(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 4, 0, 0)
        lay.setSpacing(2)
        lay.addWidget(_small("Teclas do controlador:"))
        self.keys_mode = QComboBox()
        self.keys_mode.setFocusPolicy(Qt.NoFocus)
        for key, text in KEYS_MODES:
            self.keys_mode.addItem(text, key)
        self.keys_mode.setToolTip("O que as teclas do controlador MIDI fazem (em qualquer aba). Pads e botões\n"
                                  "mapeados continuam valendo. “Tom do pad contínuo”: qualquer Dó toca o pad em\n"
                                  "Dó; o mesmo tom de novo para.")
        self.keys_mode.activated.connect(self._keys_mode)
        lay.addWidget(self.keys_mode)
        return w

    def _keys_mode(self, i):
        self.inst.keys_mode = self.keys_mode.itemData(i)
        self.inst.all_off()

    def set_instrument(self, key):
        if key not in dict(INSTRUMENTS):
            return
        self.instrument = key
        for k, b in self.inst_buttons.items():
            b.setChecked(k == key)
        if not self._building:
            self.rta.select(key)
        else:
            self.rta.select(key)
        win = self.win
        if win.tabs.currentWidget() is self:
            win.bank.set_page(key)
            win._sync_bank()
        self.sync_preset()
        self.refresh()

    def _track(self):
        return self.engine.tracks[self.instrument]

    def _toggle_on(self, on):
        if getattr(self, "_updating", False):
            return
        self._track().set_param("track", "on", bool(on))
        self.win.refresh_track(self.instrument)
        self.refresh()

    def _pedal(self, key, on):
        if getattr(self, "_updating", False):
            return
        self._track().set_on(key, bool(on))
        self.win.refresh_track(self.instrument)

    def _amp(self, key, v):
        if getattr(self, "_updating", False):
            return
        self._track().set_param("amp", key, v)
        self.win.refresh_track(self.instrument)

    # ------------------------------------------------------------------ preset (barra de cima)
    def sync_preset(self):
        """O combo de preset da barra de cima, na aba Palco, é uma cópia do combo do instrumento."""
        mirror = getattr(self, "preset", None)
        if mirror is None:
            return
        src = self.win.pages[self.instrument].preset
        items = [(src.itemText(i), src.itemData(i)) for i in range(src.count())]
        if items != getattr(self, "_preset_items", None):
            self._preset_items = items
            mirror.blockSignals(True)
            mirror.clear()
            for text, data in items:
                mirror.addItem(text, data)
            mirror.blockSignals(False)
        mirror.blockSignals(True)
        mirror.setCurrentIndex(src.currentIndex())
        mirror.blockSignals(False)

    def make_preset_combo(self):
        c = QComboBox()
        c.setFocusPolicy(Qt.NoFocus)
        c.setToolTip("Preset do instrumento escolhido na aba Palco (★ = de fábrica)")
        c.activated.connect(self._preset_chosen)
        self.preset = c
        self.sync_preset()
        return c

    def _preset_chosen(self, i):
        data = self.preset.itemData(i)
        if data:
            self.win.pages[self.instrument].load_preset(*data)
            self.win._sync_bank()
            self.refresh()

    # ------------------------------------------------------------------ mostrar
    def refresh(self):
        t = self._track()
        v = t.values
        self._updating = True
        try:
            self.enabled.setChecked(bool(v["track"]["on"]))
            self.on_label.setText("ligada" if v["track"]["on"] else "desligada")
            for key, b in self.pedals.items():
                b.setChecked(bool(v[key].get("on", False)))
            for key, k in self.knobs.items():
                k.setValue(v["amp"][key])
            self.tuner_btn.setChecked(self.win.tuner_open_on(self.instrument))
            i = self.keys_mode.findData(self.inst.keys_mode)
            if i >= 0:
                self.keys_mode.setCurrentIndex(i)
        finally:
            self._updating = False
        self.refresh_input_text()
        self.sync_preset()
        self.refresh_sounds()
        self.tracks.refresh()
        self.mixer.refresh()

    def refresh_input_text(self):
        e = self.engine
        if not e.running:
            self.where.setText("áudio desligado")
        elif not e.config.input_device:
            self.where.setText("sem entrada de áudio (⚙ Áudio)")
        else:
            where, ok = e.effective_channel(self.instrument)
            self.where.setText(("Ouvindo a " if ok else "⚠ ") + where)
        self.where.setStyleSheet("" if e.running and e.config.input_device else f"color: {C['yellow']};")

    def refresh_sounds(self):
        self.cont.refresh()
        self.drums.refresh()

    def update_meters(self, peaks, buses, inputs, comp):
        """Medidores (~30x/s, só com a aba aberta): peaks das trilhas ("last_meters" das abas), canais Pad/Pads,
        entradas da placa e o compressor (entrada, redução, saída)."""
        w = self.win
        m = {"inst": getattr(w.track_pages[self.instrument], "last_meters", (0.0, 0.0)),
             "vocal": getattr(w.track_pages["vocal"], "last_meters", (0.0, 0.0)),
             "pad": buses.get("pad", (0.0, 0.0)), "drums": buses.get("drums", (0.0, 0.0)),
             "master": (comp[0], peaks.get("master", 0.0))}
        tm = {name: getattr(w.track_pages[name], "last_meters", (0.0, 0.0)) for name in ("guitar", "bass", "vocal")}
        self.tracks.push(m, inputs, tm)
        self.inputs.push(inputs)
        self.mixer.push(m, peaks.get("master", 0.0), tm)

    def showEvent(self, e):
        super().showEvent(e)
        self.refresh()

    def set_compact(self, on):
        """Barra de baixo aberta: as Trilhas e o RTA saem da tela (a mesa, o pad contínuo e os pads ficam); fechando
        a barra, eles voltam."""
        self.middle.setVisible(not on)

    # ------------------------------------------------------------------ sessão
    def get_state(self):
        return dict(instrument=self.instrument, rta=self.rta.get_state())

    def load_state(self, st):
        if not isinstance(st, dict):
            return
        if st.get("instrument") in dict(INSTRUMENTS):
            self.set_instrument(st["instrument"])
        rta = st.get("rta")
        if isinstance(rta, dict):
            rta = {k: v for k, v in rta.items() if k in ("target", "rta_out", "rta_in")}
            self.rta.load_state(rta)


# ====================================================================== canal Pad contínuo / Pads
class BusFxWindow(QDialog):
    """Janela do botão FX do canal Pad contínuo ou Pads: o EQ do canal e os plugins VST3 (até 4)."""

    def __init__(self, win, bus):
        super().__init__(win)
        from .eq_tab import EqPanel
        from .plugin_slot import FxChainPanel
        self.win = win
        self.bus = bus
        name = "Pad contínuo" if bus == "pad" else "Pads (bateria e gravações)"
        self.setWindowTitle(f"Canal {name}")
        self.setModal(False)
        self.resize(720, 640)
        lay = QVBoxLayout(self)
        lay.setSpacing(6)
        card, cl = _card("Equalizador do canal")
        self.eq = EqPanel(win)
        self.eq.float_btn.hide()
        self.eq.combo.hide()
        for lab in self.eq.findChildren(QLabel):
            if lab.text() == "Pista":            # a pista é sempre este canal
                lab.hide()
        self.eq.show_out.setChecked(False)       # o RTA fica com a aba Palco/barra de baixo (um analisador por vez)
        self.eq.select(bus)
        self.eq.graph.setMinimumHeight(170)
        cl.addWidget(self.eq, 1)
        if bus == "pad":
            more = QPushButton("Ambiente, largura e fades do pad…")
            more.setFocusPolicy(Qt.NoFocus)
            more.clicked.connect(lambda *_: win.open_pad_eq())
            cl.addWidget(more, 0, Qt.AlignLeft)
        else:
            row = QHBoxLayout()
            from ..dsp.params import Param
            self.room = Knob(Param("drumverb", "Sala da bateria", 0, 127, 40, step=1.0), ACCENT, size="mini")
            self.room.setToolTip("Ambiente (sala) da bateria e das gravações nos pads")
            self.room.setValue(win.inst.levels.get("drumverb", 40))
            self.room.valueChanged.connect(self._room)
            row.addWidget(self.room)
            row.addStretch(1)
            cl.addLayout(row)
        lay.addWidget(card, 1)
        card, cl = _card("Plugins VST3 do canal")
        intro = (f"Plugins só do {name}, em série (até 4), depois do EQ e antes do Master. O painel de cada plugin "
                 "(⚙) abre numa janela própria.")
        self.plugins = FxChainPanel(lambda: win.engine.bus_chains[bus], on_downloads=lambda: win.open_packs(),
                                    parent=self, intro=intro, chain_id=f"bus_{bus}")
        cl.addWidget(self.plugins, 1)
        lay.addWidget(card, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.rejected.connect(self.close)
        lay.addWidget(buttons)

    def _room(self, v):
        self.win.inst.levels["drumverb"] = int(round(v))      # o motor lê a cada bloco

    def sync(self):
        self.eq.refresh()
        if hasattr(self.plugins, "bind"):
            self.plugins.bind()


# ====================================================================== interface USB simples
IFACE_TIPS = {
    "link": ("Guitar Link e adaptadores de uma entrada",
             "• Uma entrada só: Guitarra, Baixo e Vocal ouvem a Entrada 1. Ligue só a trilha do instrumento plugado.\n"
             "• Chave HI/LO: baixo ativo ou captador forte em LO; passivo em HI. O CLIP da placa (acima) não pode "
             "acender.\n"
             "• Driver: o Guitar Link não tem ASIO próprio. Use ASIO4ALL (entrada e saída do Guitar Link marcadas "
             "no painel dele) ou WASAPI exclusivo, buffer 256 a 48 kHz. Se picotar, 512.\n"
             "• O fone do Guitar Link é a saída: escolha-o como saída em ⚙ Áudio para tudo (baixo, pad e pads) sair "
             "por ele."),
    "mixer": ("Mesinha USB tipo Q-12 (duas entradas)",
              "• Pelo USB a mesinha manda a mistura em estéreo: o PAN de cada canal decide o lado. Pan do "
              "instrumento todo para um lado e escolha aqui a Entrada 1 (esquerda) ou 2 (direita); com o pan no "
              "meio, escolha 1+2.\n"
              "• Monitor direto: a mesinha já toca o instrumento seco no fone/PA. Abaixe o volume do canal na "
              "mesinha (o som processado volta pelo USB) ou o seco soma com o do AmpSim.\n"
              "• Se houver chave LOOPBACK/USB→MIX desligue-a para o som do PC não voltar para a entrada (eco).\n"
              "• Driver: ASIO4ALL ou WASAPI exclusivo, buffer 256 a 48 kHz (512 se picotar)."),
}


class InterfaceDialog(QDialog):
    """Ajuda e ajustes para interfaces baratas (Guitar Link, mesinhas tipo Q-12)."""

    def __init__(self, win, instrument):
        super().__init__(win)
        from ..audio.engine import INPUT_SUM
        self.win = win
        self.instrument = instrument
        self.setWindowTitle("Interface USB simples")
        self.setMinimumWidth(560)
        lay = QVBoxLayout(self)
        name = dict(INSTRUMENTS)[instrument]
        lay.addWidget(_small(f"Qual interface está ligando o {name.lower()}?"))
        self.kind = QButtonGroup(self)
        for i, (key, (title, _tips)) in enumerate(IFACE_TIPS.items()):
            r = QRadioButton(title)
            r.setProperty("key", key)
            self.kind.addButton(r, i)
            lay.addWidget(r)
        row = QHBoxLayout()
        row.addWidget(_small(f"O {name.lower()} entra pela:"))
        self.channel = QComboBox()
        for text, ch in (("Entrada 1", 0), ("Entrada 2", 1), ("Entradas 1+2 (pan no meio)", INPUT_SUM)):
            self.channel.addItem(text, ch)
        row.addWidget(self.channel)
        row.addStretch(1)
        lay.addLayout(row)
        self.tips = QLabel("")
        self.tips.setWordWrap(True)
        self.tips.setStyleSheet(f"color: {C['dim']};")
        lay.addWidget(self.tips)
        self.gate = QCheckBox("Ligar o Noise Gate e o Redutor de Ruído (essas interfaces chiam)")
        self.gate.setChecked(True)
        lay.addWidget(self.gate)
        buttons = QDialogButtonBox()
        audio = buttons.addButton("Placa de som e driver…", QDialogButtonBox.ActionRole)
        audio.clicked.connect(lambda *_: (self.apply(), self.accept(), win.open_audio_dialog()))
        ok = buttons.addButton("Aplicar", QDialogButtonBox.AcceptRole)
        ok.clicked.connect(lambda *_: (self.apply(), self.accept()))
        buttons.addButton(QDialogButtonBox.Cancel).clicked.connect(self.reject)
        lay.addWidget(buttons)
        self.kind.idToggled.connect(lambda *_: self._kind_changed())
        e = win.engine
        guess = "link" if e.n_in == 1 else "mixer"
        for b in self.kind.buttons():
            b.setChecked(b.property("key") == guess)
        i = self.channel.findData(e.input_channel[instrument])
        self.channel.setCurrentIndex(max(0, i))
        self._kind_changed()

    def _key(self):
        b = self.kind.checkedButton()
        return b.property("key") if b is not None else "link"

    def _kind_changed(self):
        key = self._key()
        self.tips.setText(IFACE_TIPS[key][1])
        if key == "link":
            self.channel.setCurrentIndex(0)
        self.channel.setEnabled(key != "link")

    def apply(self):
        win, e = self.win, self.win.engine
        name = self.instrument
        e.input_channel[name] = self.channel.currentData()
        t = e.tracks[name]
        t.set_param("track", "on", True)
        if self.gate.isChecked():
            t.set_on("gate", True)
            t.set_on("denoise", True)
        win.refresh_track(name)
        if e.running:
            win._start_audio()                  # reabre com o canal novo (a placa pode ter 1 ou 2 entradas)
        win.palco.refresh()
