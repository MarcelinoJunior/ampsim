"""Aba Equalizador da barra de baixo: curva + RTA da pista escolhida em cima (entradas e saídas).

Cada pista usa o EQ que ela já tem, para nunca haver dois EQs fazendo o mesmo trabalho:
    Guitarra/Baixo   o pedal Equalizador da trilha (bandas fixas: arrastar na vertical)
    Vocal            o EQ de voz da trilha
    Pad contínuo     o EQ do pad (o mesmo da janela do pad)
    Layers, Pads e Master  o EQ de pista (dsp/channeleq.py)
O RTA usa os anéis do motor (engine.rta_track), uma pista por vez; o analisador da aba Guitarra/Baixo tem os dele
(engine.track_taps), e os dois funcionam juntos.

O painel pode ficar fixo na barra de baixo ou numa janela própria (botão no painel, menu Exibir): em janela ele
continua funcionando com qualquer aba aberta, e a barra de baixo mostra só o aviso com o botão de fixar de volta.
"""
import numpy as np
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from ..dsp.channeleq import CH_EQ_PARAMS, DEFAULT_CH_EQ, PEAKS
from ..dsp.filters import biquad
from ..dsp.padeq import PAD_EQ_PARAMS
from ..dsp.params import EQ_FREQS, EFFECT_BY_KEY
from ..dsp.vocal import EQ_FREQS as VOCAL_FREQS, VOCAL_EFFECT_BY_KEY
from .analyzer import (
    DOCK_TEXT, DOCK_TIP, FLOAT_TEXT, FLOAT_TIP, EqGraph, FloatWindow, Handle, PAD_HANDLES, RTA_MS, Spectrum, _bq_mag,
    open_saved_window, window_state,
)
from .theme import ACCENT, C
from .widgets import ToggleSwitch

VOCAL_HANDLES = (Handle("Graves", gain_key="low", fixed_freq=VOCAL_FREQS["low"]),
                 Handle("Corpo", gain_key="body", fixed_freq=VOCAL_FREQS["body"]),
                 Handle("Presença", gain_key="presence", fixed_freq=VOCAL_FREQS["presence"]),
                 Handle("Brilho", gain_key="air", fixed_freq=VOCAL_FREQS["air"]),
                 Handle("Corte agudo", freq_key="highcut"))
# Layers e Master: 2 cortes, 2 prateleiras e 6 bandas de pico
CH_HANDLES = (Handle("Corte", freq_key="lowcut"), Handle("Graves", freq_key="low_f", gain_key="low"),
              *[Handle(str(n), freq_key=f"{k}_f", gain_key=k, q_key=f"{k}_q") for n, (k, _) in enumerate(PEAKS, 1)],
              Handle("Agudos", freq_key="high_f", gain_key="high"), Handle("Corte", freq_key="highcut"))
TIP_POINTS = "Arraste os pontos direto na curva · roda do mouse num ponto: largura · duplo-clique: volta ao padrão"
TIP_BANDS = "Arraste as bandas na vertical · duplo-clique: zera a banda"


class TrackTarget:
    """Guitarra/Baixo: o pedal Equalizador (bandas fixas)."""
    handles, params = (), ()
    bands = EQ_FREQS

    def __init__(self, win, name):
        self.win = win
        self.name = name
        self.rta = name
        self.track = win.engine.tracks[name]

    def values(self):
        return self.track.values["eq"]

    def is_on(self):
        return bool(self.values()["on"])

    def set_on(self, on):
        self.track.set_on("eq", bool(on))
        self._sync()

    def set_values(self, v):
        for key, val in v.items():
            self.track.set_param("eq", key, val)
        self._sync()

    def _sync(self):
        for p in self.win.track_pages[self.name].panels:     # o pedal na aba da trilha acompanha
            if p.eff.key == "eq":
                p.refresh()

    def gains(self):
        v = self.values()
        return [v[f"b{i}"] for i in range(len(EQ_FREQS))]

    def curve(self, freqs):
        fs = self.win.engine.fs
        z = np.exp(-2j * np.pi * freqs / fs)
        h = np.ones_like(freqs)
        for fq, g in zip(EQ_FREQS, self.gains()):
            h = h * _bq_mag(biquad("peak", fs, fq, g, q=1.0), z)
        return 20 * np.log10(h) + self.values()["level"]

    def reset(self):
        self.set_values({p.key: p.default for p in EFFECT_BY_KEY["eq"].params})


class VocalTarget:
    """Vocal: o EQ de voz da trilha."""
    bands = ()
    handles = VOCAL_HANDLES
    params = VOCAL_EFFECT_BY_KEY["eq"].params
    rta = "vocal"

    def __init__(self, win):
        self.win = win
        self.track = win.engine.tracks["vocal"]

    def values(self):
        return self.track.values["eq"]

    def is_on(self):
        return bool(self.values()["on"])

    def set_on(self, on):
        self.track.set_on("eq", bool(on))
        self._sync()

    def set_values(self, v):
        for key, val in v.items():
            self.track.set_param("eq", key, val)
        self._sync()

    def _sync(self):
        self.win.pages["vocal"].refresh()

    def curve(self, freqs):
        v = self.values()
        fs = self.win.engine.fs
        z = np.exp(-2j * np.pi * freqs / fs)
        h = (_bq_mag(biquad("ls", fs, VOCAL_FREQS["low"], v["low"], q=0.7), z)
             * _bq_mag(biquad("peak", fs, VOCAL_FREQS["body"], v["body"], q=0.9), z)
             * _bq_mag(biquad("peak", fs, VOCAL_FREQS["presence"], v["presence"], q=0.9), z)
             * _bq_mag(biquad("hs", fs, VOCAL_FREQS["air"], v["air"], q=0.7), z))
        if v["highcut"] < 19500.0:
            h = h * _bq_mag(biquad("lp", fs, v["highcut"], q=0.7071), z)
        return 20 * np.log10(np.maximum(h, 1e-6))

    def reset(self):
        self.set_values({p.key: p.default for p in self.params})


class PadTarget:
    """Pad contínuo: o EQ dele (o mesmo da janela do pad; ambiente e largura ficam lá)."""
    bands = ()
    handles = PAD_HANDLES
    params = PAD_EQ_PARAMS
    rta = "pad"

    def __init__(self, win):
        self.inst = win.inst
        self.engine = win.engine

    def values(self):
        return self.inst.pad_eq

    def is_on(self):
        return bool(self.inst.pad_eq["on"])

    def set_on(self, on):
        self.inst.set_pad_eq(on=bool(on))

    def set_values(self, v):
        self.inst.set_pad_eq(**v)

    def curve(self, freqs):
        return self.engine.pad_eq.response(freqs)

    def reset(self):
        self.inst.set_pad_eq(**{p.key: p.default for p in PAD_EQ_PARAMS})


class ChannelTarget:
    """Layer, Pads (bateria) ou Master: o EQ de pista (dsp/channeleq.py)."""
    bands = ()
    handles = CH_HANDLES
    params = CH_EQ_PARAMS

    def __init__(self, win, which):
        self.inst = win.inst
        self.engine = win.engine
        self.which = which                       # 0-3 (camada), "drums" ou "master"
        self.rta = which if which in ("master", "drums") else f"L{which + 1}"

    def values(self):
        return self.inst._ch_eq(self.which)

    def is_on(self):
        return bool(self.values()["on"])

    def set_on(self, on):
        self.inst.set_channel_eq(self.which, on=bool(on))

    def set_values(self, v):
        self.inst.set_channel_eq(self.which, **v)

    def curve(self, freqs):
        w = self.which
        eq = (self.engine.master_eq if w == "master" else self.engine.drums_eq if w == "drums"
              else self.engine.layer_eq[w])
        return eq.response(freqs)

    def reset(self):
        self.inst.set_channel_eq(self.which, **{k: v for k, v in DEFAULT_CH_EQ.items() if k != "on"})


class EqPanel(QWidget):
    def __init__(self, win, parent=None):
        super().__init__(parent)
        self.win = win
        self.engine = win.engine
        self.inst = win.engine.instruments
        self.target = None
        self.target_id = "master"
        self._sig = None
        self.spec_in = self.spec_out = None
        self.float_win = None
        self.home = None                         # layout na barra de baixo (BottomDock._build_eq)
        self.away = None                         # aviso que fica na barra enquanto o painel está em janela
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 0, 4, 2)
        lay.setSpacing(3)
        top = QHBoxLayout()
        top.setSpacing(8)
        title = QLabel("Pista")
        title.setObjectName("section")
        top.addWidget(title)
        self.combo = QComboBox()
        self.combo.setFocusPolicy(Qt.NoFocus)
        self.combo.setMinimumWidth(230)
        self.combo.setMaxVisibleItems(14)
        self.combo.setToolTip("Qual pista de entrada ou de saída este equalizador está ajustando")
        self.combo.activated.connect(lambda _: self.select(self.combo.currentData()))
        top.addWidget(self.combo)
        self.on = ToggleSwitch()
        self.on.setToolTip("Liga/desliga o EQ desta pista")
        self.on.toggled.connect(self._toggled)
        top.addWidget(self.on)
        self.on_label = QLabel("EQ")
        top.addWidget(self.on_label)
        top.addSpacing(6)
        self.show_out = QCheckBox("RTA saída")
        self.show_out.setChecked(True)
        self.show_out.setToolTip("Espectro da pista depois do EQ")
        self.show_in = QCheckBox("RTA entrada")
        self.show_in.setToolTip("Espectro da pista antes do EQ (na Guitarra, Baixo e Vocal: o sinal seco da entrada)")
        for w in (self.show_out, self.show_in):
            w.setFocusPolicy(Qt.NoFocus)
            top.addWidget(w)
        self.reset_btn = QPushButton("Zerar")
        self.reset_btn.setFocusPolicy(Qt.NoFocus)
        self.reset_btn.setToolTip("Volta a curva desta pista para plana")
        self.reset_btn.clicked.connect(lambda *_: self.reset())
        top.addWidget(self.reset_btn)
        self.hint = QLabel("")
        self.hint.setObjectName("small")
        self.hint.setStyleSheet(f"color: {C['dim']};")
        self.hint.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        top.addWidget(self.hint, 1)
        self.float_btn = QPushButton(FLOAT_TEXT)
        self.float_btn.setFocusPolicy(Qt.NoFocus)
        self.float_btn.setToolTip(FLOAT_TIP)
        self.float_btn.clicked.connect(lambda *_: self.set_window(self.float_win is None))
        top.addWidget(self.float_btn)
        lay.addLayout(top)
        self.graph = EqGraph(ACCENT, 15.0)
        self.graph.setMinimumHeight(80)
        self.graph.bandMoved.connect(self._band_moved)
        self.graph.handleMoved.connect(self._handle_moved)
        self.graph.pointInfo.connect(self._point_info)
        lay.addWidget(self.graph, 1)
        self.timer = QTimer(self)
        self.timer.setInterval(RTA_MS)
        self.timer.timeout.connect(self._tick)
        self.refresh_targets()
        self.select(self.target_id)

    # ------------------------------------------------------------------ lista de pistas
    def _items(self):
        """[(id, texto)]; id None = título de grupo."""
        out = [(None, "Entradas"), ("guitar", "Guitarra"), ("bass", "Baixo"), ("vocal", "Vocal (microfone)"),
               (None, "Saídas")]
        for n, sound, on in self.inst.layer_sounds():
            out.append((f"L{n}", f"Layer {n} · {sound or 'sem timbre'}" + ("" if on else " (desligada)")))
        out += [("pad", "Pad contínuo"), ("drums", "Pads (bateria e gravações)"), ("master", "Master (saída principal)")]
        return out

    def refresh_targets(self):
        items = self._items()
        if items != getattr(self, "_shown_items", None):
            self._shown_items = items
            c = self.combo
            c.blockSignals(True)
            c.clear()
            for tid, text in items:
                c.addItem(text if tid else f"— {text} —", tid)
                if tid is None:
                    c.model().item(c.count() - 1).setEnabled(False)
            c.blockSignals(False)
            i = c.findData(self.target_id)
            if i < 0:                        # a camada escolhida foi removida
                self.select("master")
            else:
                c.setCurrentIndex(i)

    def _make(self, tid):
        if tid in ("guitar", "bass"):
            return TrackTarget(self.win, tid)
        if tid == "vocal":
            return VocalTarget(self.win)
        if tid == "pad":
            return PadTarget(self.win)
        if tid in ("master", "drums"):
            return ChannelTarget(self.win, tid)
        return ChannelTarget(self.win, int(tid[1:]) - 1)

    def select(self, tid):
        if not tid:
            return
        eng = self.engine
        self._release()
        self.target_id = tid
        t = self.target = self._make(tid)
        i = self.combo.findData(tid)
        if i >= 0:
            self.combo.setCurrentIndex(i)
        g = self.graph
        g.bands = list(t.bands)
        g.gains = [0.0] * len(g.bands)
        g.set_handles(t.handles, t.params)
        g.rta_in = g.rta_out = g.rta_peak = None
        self.tip = TIP_BANDS if t.bands else TIP_POINTS
        self.hint.setText(self.tip)
        self.hint.setToolTip(self.tip)
        if self.spec_out is not None:
            self.spec_in.reset()
            self.spec_out.reset()
        eng.rta_clear()
        self._sig = None
        self.refresh()

    def _point_info(self, text):
        self.hint.setText(text or self.tip)       # o ponto sob o mouse: nome, Hz, dB e largura

    # ------------------------------------------------------------------ mexer
    def _toggled(self, on):
        if self.target is not None:
            self.target.set_on(on)
            self.refresh()

    def _turn_on(self):
        if not self.target.is_on():
            self.target.set_on(True)

    def _band_moved(self, i, g):
        self._turn_on()
        self.target.set_values({f"b{i}": g})
        self.refresh()

    def _handle_moved(self, values):
        self._turn_on()
        self.target.set_values(values)
        self.refresh()

    def reset(self):
        self.target.reset()
        self.refresh()

    def refresh(self):
        t = self.target
        if t is None:
            return
        g = self.graph
        self.on.blockSignals(True)
        self.on.setChecked(t.is_on())
        self.on.blockSignals(False)
        v = t.values()
        if t.bands:
            g.gains = t.gains()
        else:
            g.values = dict(v)
        g.curve = t.curve(g.freqs) if t.is_on() else np.zeros_like(g.freqs)
        self._sig = self._signature()
        g.update()

    def _signature(self):
        return tuple(sorted((k, repr(x)) for k, x in self.target.values().items()))

    # ------------------------------------------------------------------ RTA
    def showEvent(self, e):
        super().showEvent(e)
        self.refresh_targets()
        self.refresh()
        self.timer.start()

    def hideEvent(self, e):
        super().hideEvent(e)
        self.timer.stop()
        self._release()

    def _release(self):
        eng = self.engine
        eng.rta_claim = None
        if self.target is not None and eng.rta_track == self.target.rta:
            eng.rta_track = None

    def _tick(self):
        if self._signature() != self._sig:           # o pedal, um preset ou o controlador mudou o EQ
            self.refresh()
        eng = self.engine
        g = self.graph
        want = self.show_out.isChecked() or self.show_in.isChecked()
        if want:
            eng.rta_claim = eng.rta_track = self.target.rta
        else:
            self._release()
        if not want or eng.stream is None:
            if g.rta_out is not None or g.rta_in is not None:
                g.rta_in = g.rta_out = g.rta_peak = None
                g.update()
            return
        if self.spec_out is None or self.spec_out.fs != eng.fs:
            self.spec_out, self.spec_in = Spectrum(eng.fs), Spectrum(eng.fs)
        g.rta_out = ((self.spec_out.freqs, self.spec_out.update(eng.rta_out, eng.rta_pos_out))
                     if self.show_out.isChecked() else None)
        g.rta_peak = (self.spec_out.freqs, self.spec_out.peak) if self.show_out.isChecked() else None
        g.rta_in = ((self.spec_in.freqs, self.spec_in.update(eng.rta_in, eng.rta_pos_in))
                    if self.show_in.isChecked() else None)
        g.update()

    # ------------------------------------------------------------------ fixo embaixo ou em janela
    def set_window(self, on, geometry=None, pinned=False):
        """Abre o painel numa janela própria (on) ou fixa de volta na barra de baixo."""
        if bool(on) == (self.float_win is not None) or self.home is None:
            return
        if on:
            self.home.removeWidget(self)
            self.float_win = FloatWindow("Equalizador — AmpSim", self, lambda: self.set_window(False), geometry, pinned,
                                         980, 460)
            self.away.show()
            self.float_btn.setText(DOCK_TEXT)
            self.float_btn.setToolTip(DOCK_TIP)
            self.float_win.show()
            self.show()
        else:
            w, self.float_win = self.float_win, None
            self.home.insertWidget(0, self, 1)
            self.away.hide()
            self.float_btn.setText(FLOAT_TEXT)
            self.float_btn.setToolTip(FLOAT_TIP)
            self.show()
            w.dispose()
        changed = getattr(self.win, "eq_window_changed", None)
        if changed is not None:
            changed()

    # ------------------------------------------------------------------ sessão
    def get_state(self):
        return dict(target=self.target_id, rta_out=self.show_out.isChecked(), rta_in=self.show_in.isChecked(),
                    **window_state(self.float_win))

    def load_state(self, st):
        if not isinstance(st, dict):
            return
        if isinstance(st.get("rta_out"), bool):
            self.show_out.setChecked(st["rta_out"])
        if isinstance(st.get("rta_in"), bool):
            self.show_in.setChecked(st["rta_in"])
        if self.combo.findData(st.get("target")) >= 0:
            self.select(st["target"])
        open_saved_window(self, st)
