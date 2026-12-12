"""Curvas de EQ e analisador de espectro (RTA) para as abas de guitarra/baixo e o pad contínuo."""
import base64
import dataclasses
import math
import time

import numpy as np
from PySide6.QtCore import QByteArray, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton,
    QVBoxLayout, QWidget,
)
from shiboken6 import isValid

from ..audio.engine import RTA_N
from ..dsp.filters import biquad
from ..dsp.padeq import DEFAULT_PAD_EQ, PAD_AMB_PARAMS, PAD_EQ_PARAMS, PAD_EQ_PRESETS, VOICINGS
from ..dsp.params import EQ_FREQS
from ..dsp.params import EFFECT_BY_KEY
from .widgets import Knob, ToggleSwitch

F_LO, F_HI = 20.0, 20000.0
GRID_F = (50, 100, 200, 500, 1000, 2000, 5000, 10000)
RTA_TOP, RTA_BOTTOM = -6.0, -90.0        # faixa do RTA na tela (dB)
RTA_TILT = 3.0                           # dB por oitava em torno de 1 kHz: música (e ruído rosa) fica "reta"
RTA_MS = 33                              # ritmo do analisador
FLOAT_TEXT = "⇱ Abrir em janela"
FLOAT_TIP = "Abre numa janela própria (dá para levar para outro monitor). Fechar a janela fixa de volta aqui."
DOCK_TEXT = "⇲ Fixar embaixo"
DOCK_TIP = "Fecha a janela e fixa de volta na tela principal"


def _fx(f, x0, w):
    return x0 + w * math.log(f / F_LO) / math.log(F_HI / F_LO)


def _fpos(x, x0, w):
    return F_LO * (F_HI / F_LO) ** min(max((x - x0) / w, 0.0), 1.0)


def _hz_text(f):
    return f"{f / 1000:.2f} kHz".replace(".", ",") if f >= 1000 else f"{f:.0f} Hz"


class Handle:
    """Ponto de um EQ paramétrico no gráfico: arrasta a frequência (freq_key), o ganho (gain_key) ou os
    dois; a roda do mouse muda a largura (q_key). fixed_freq: banda de frequência fixa (só ganho)."""

    def __init__(self, label, freq_key=None, gain_key=None, q_key=None, fixed_freq=None):
        self.label = label
        self.freq_key = freq_key
        self.gain_key = gain_key
        self.q_key = q_key
        self.fixed_freq = fixed_freq

    def keys(self):
        return [k for k in (self.freq_key, self.gain_key, self.q_key) if k]


# nomes curtos nos knobs do pad contínuo (os completos ficam na dica)
SHORT_LABELS = {"lowcut": "Corte grave", "mid_f": "Médios Hz", "mid_q": "Largura", "highcut": "Corte agudo",
                "width": "Estéreo", "gain": "Volume", "fade_in": "Fade-in", "fade_out": "Fade-out"}

# pontos do EQ do pad contínuo (dsp/padeq.py: graves em 220 Hz e agudos em 4,5 kHz são prateleiras)
PAD_HANDLES = (Handle("Corte grave", freq_key="lowcut"), Handle("Graves", gain_key="low", fixed_freq=220.0),
               Handle("Médios", freq_key="mid_f", gain_key="mid", q_key="mid_q"),
               Handle("Agudos", gain_key="high", fixed_freq=4500.0), Handle("Corte agudo", freq_key="highcut"))

def _bq_mag(c, z):
    b0, b1, b2, a1, a2 = c
    return np.abs((b0 + b1 * z + b2 * z * z) / (1.0 + a1 * z + a2 * z * z))


class _Fft:
    """Uma FFT com janela de Hann, reduzida às bandas de ~1/6 de oitava do eixo log. Banda mais estreita que
    a resolução da FFT (graves) é interpolada entre as raias: a curva não vira escadinha."""

    def __init__(self, fs, n, freqs):
        self.n = n
        self.win = np.hanning(n)
        self.norm = 2.0 / self.win.sum()
        self.bins = np.fft.rfftfreq(n, 1.0 / fs)
        self.freqs = freqs
        lo = np.searchsorted(self.bins, freqs * 2 ** (-1 / 12))
        hi = np.searchsorted(self.bins, freqs * 2 ** (1 / 12))
        self.lo, self.hi = lo, np.minimum(hi, len(self.bins))
        self.narrow = (self.hi - self.lo) < 2

    def bands(self, x):
        """Potência média por banda em dB."""
        mag = np.abs(np.fft.rfft(x[-self.n:] * self.win)) * self.norm
        p = mag * mag
        c = np.concatenate(([0.0], np.cumsum(p)))
        band = (c[self.hi] - c[self.lo]) / np.maximum(self.hi - self.lo, 1)
        band[self.narrow] = np.interp(self.freqs[self.narrow], self.bins, p)
        return 10.0 * np.log10(band + 1e-14)


class Spectrum:
    """RTA em tempo real. Duas FFTs: a longa dá definição nos graves; a curta, nos médios e agudos, responde na
    hora (uma janela de ~43 ms em vez de ~170 ms, que era o que deixava o RTA "atrasado"). Sobe na hora, desce num
    ritmo constante e guarda a linha de pico. Inclinação de 3 dB/oitava para a música aparecer reta."""

    RELEASE_DB_S = 45.0
    PEAK_DB_S = 9.0
    PEAK_HOLD_S = 1.0

    def __init__(self, fs, n_points=220):
        self.fs = fs
        self.freqs = np.geomspace(F_LO, F_HI, n_points)
        self.long = _Fft(fs, RTA_N, self.freqs)
        self.short = _Fft(fs, RTA_N // 4, self.freqs)
        # transição entre as duas de 250 a 700 Hz
        t = np.clip(np.log(self.freqs / 250.0) / np.log(700.0 / 250.0), 0.0, 1.0)
        self.mix = t * t * (3.0 - 2.0 * t)
        self.tilt = RTA_TILT * np.log2(self.freqs / 1000.0)
        self.level = np.full(n_points, -120.0)
        self.peak = np.full(n_points, -120.0)
        self.hold = np.zeros(n_points)
        self._at = None

    def reset(self):
        self.level[:] = -120.0
        self.peak[:] = -120.0
        self.hold[:] = 0.0

    def update(self, ring, pos):
        now = time.monotonic()
        dt = 0.033 if self._at is None else min(now - self._at, 0.25)
        self._at = now
        x = np.roll(ring, -pos)
        db = self.long.bands(x) * (1.0 - self.mix) + self.short.bands(x) * self.mix + self.tilt
        db = np.convolve(np.pad(db, 1, mode="edge"), (0.25, 0.5, 0.25), mode="valid")   # sem serrilhado
        self.level = np.maximum(db, self.level - self.RELEASE_DB_S * dt)
        up = self.level >= self.peak
        self.hold = np.where(up, self.PEAK_HOLD_S, np.maximum(self.hold - dt, 0.0))
        fall = (self.hold <= 0.0) * self.PEAK_DB_S * dt
        self.peak = np.where(up, self.level, self.peak - fall)
        return self.level


class EqGraph(QWidget):
    """Grade log de 20 Hz a 20 kHz com curva(s) de EQ e, opcionalmente, o RTA por trás.

    Com `bands` (lista de frequências), cada banda vira um ponto que se arrasta na vertical.
    """

    bandMoved = Signal(int, float)          # índice da banda, ganho em dB
    handleMoved = Signal(dict)              # EQ paramétrico: {parâmetro: valor novo}
    pointInfo = Signal(str)                 # "Banda 3 · 700 Hz · +4,5 dB · Q 1,2" do ponto sob o mouse ("" = nenhum)

    def __init__(self, accent="#e8a33d", db_range=15.0, bands=(), parent=None):
        super().__init__(parent)
        self.accent = QColor(accent)
        self.db_range = db_range
        self.bands = list(bands)
        self.gains = [0.0] * len(self.bands)
        self.curve = None                   # dB nos pontos self.freqs
        self.freqs = np.geomspace(F_LO, F_HI, 240)
        self.rta_out = None
        self.rta_in = None
        self.rta_peak = None                # linha de pico do RTA (mesmas frequências do rta_out)
        self._hover = None                  # posição do mouse (leitura de frequência e nível)
        self._drag = None
        self.handles = []                   # EQ paramétrico: [Handle]
        self.values = {}                    # valores atuais dos parâmetros dos handles
        self.params = {}                    # chave -> Param (faixa e padrão)
        self._hdrag = None
        self.setMinimumHeight(110)
        self.setMouseTracking(True)

    def set_handles(self, handles, params):
        self.handles = list(handles)
        self.params = {p.key: p for p in params}

    def _handle_pos(self, h, r):
        f = self.values.get(h.freq_key, h.fixed_freq) if h.freq_key else h.fixed_freq
        x = _fx(min(max(f, F_LO), F_HI), r.left(), r.width())
        if h.gain_key:
            g = self.values.get(h.gain_key, 0.0)
        elif self.curve is not None:                 # corte: o ponto fica em cima da curva
            g = float(np.interp(math.log(f), np.log(self.freqs), self.curve))
        else:
            g = 0.0
        y = min(max(self._y(g, r), r.top()), r.bottom())
        return QPointF(x, y)

    def _handle_at(self, pos):
        r = self._area()
        best, bd = None, 16.0
        for i, h in enumerate(self.handles):
            c = self._handle_pos(h, r)
            d = math.hypot(pos.x() - c.x(), pos.y() - c.y())
            if d < bd:
                best, bd = i, d
        return best

    def _clamp(self, key, v):
        p = self.params.get(key)
        return v if p is None else min(max(v, p.lo), p.hi)

    def _area(self):
        return QRectF(34, 6, self.width() - 42, self.height() - 22)

    def _y(self, db, r):
        return r.center().y() - db / self.db_range * r.height() / 2

    def _y_rta(self, db, r):                 # RTA: RTA_TOP em cima, RTA_BOTTOM embaixo
        return r.top() + min(max((RTA_TOP - db) / (RTA_TOP - RTA_BOTTOM), 0.0), 1.0) * r.height()

    def point_text(self, h):
        """Texto do ponto do EQ: nome, frequência, ganho e largura."""
        v = self.values
        parts = [h.label if len(h.label) > 1 else f"Banda {h.label}"]
        f = v.get(h.freq_key, h.fixed_freq) if h.freq_key else h.fixed_freq
        if f:
            parts.append(_hz_text(f))
        if h.gain_key:
            parts.append(f"{v.get(h.gain_key, 0.0):+.1f} dB".replace(".", ","))
        if h.q_key:
            parts.append(f"Q {v.get(h.q_key, 1.0):.1f}".replace(".", ","))
        return " · ".join(parts)

    def _paint_hover(self, qp, r):
        """Linha do mouse e a leitura: frequência, ganho da curva e nível do RTA naquele ponto."""
        x = self._hover.x()
        if not r.left() <= x <= r.right() or self._hdrag is not None or self._drag is not None:
            return
        qp.setPen(QPen(QColor(255, 255, 255, 45), 1))
        qp.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
        f = _fpos(x, r.left(), r.width())
        parts = [_hz_text(f)]
        lf = math.log(f)
        if self.curve is not None:
            parts.append("EQ " + f"{float(np.interp(lf, np.log(self.freqs), self.curve)):+.1f} dB".replace(".", ","))
        if self.rta_out is not None:
            fr, lv = self.rta_out
            parts.append("RTA " + f"{float(np.interp(lf, np.log(fr), lv)):.0f} dB")
        text = " · ".join(parts)
        w = qp.fontMetrics().horizontalAdvance(text) + 12
        box = QRectF(min(max(x + 8, r.left()), r.right() - w), r.top() + 2, w, 15)
        qp.setPen(Qt.NoPen)
        qp.setBrush(QColor(10, 14, 22, 215))
        qp.drawRoundedRect(box, 3, 3)
        qp.setPen(QColor("#e6edf8"))
        qp.drawText(box, Qt.AlignCenter, text)

    def paintEvent(self, _):
        qp = QPainter(self)
        qp.setRenderHint(QPainter.Antialiasing)
        qp.fillRect(self.rect(), QColor("#15171c"))
        r = self._area()
        f = QFont(self.font())
        f.setPointSizeF(7.5)
        qp.setFont(f)
        qp.setPen(QPen(QColor("#2a2e36"), 1))
        for g in GRID_F:
            x = _fx(g, r.left(), r.width())
            qp.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
        for d in (-12, -6, 0, 6, 12):
            if abs(d) <= self.db_range:
                y = self._y(d, r)
                qp.setPen(QPen(QColor("#3a404b") if d == 0 else QColor("#24272e"), 1))
                qp.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
                qp.setPen(QColor("#7d8590"))
                qp.drawText(QRectF(0, y - 7, 30, 14), Qt.AlignRight | Qt.AlignVCenter, f"{d:+d}" if d else "0")
        qp.setPen(QColor("#7d8590"))
        for g in GRID_F:
            x = _fx(g, r.left(), r.width())
            qp.drawText(QRectF(x - 20, r.bottom() + 2, 40, 12), Qt.AlignCenter,
                        f"{g // 1000}k" if g >= 1000 else str(g))
        if self.rta_out is not None or self.rta_in is not None:
            qp.setPen(QColor("#5f6670"))             # escala do RTA à direita
            for d in (-24, -48, -72):
                y = self._y_rta(d, r)
                qp.drawText(QRectF(r.right() - 60, y - 13, 56, 12), Qt.AlignRight, f"{d} dB")
        a = self.accent
        fill = QLinearGradient(0, r.top(), 0, r.bottom())
        fill.setColorAt(0.0, QColor(a.red(), a.green(), a.blue(), 110))
        fill.setColorAt(1.0, QColor(a.red(), a.green(), a.blue(), 12))
        for data, color, brush, width in ((self.rta_in, QColor(190, 198, 210, 150), None, 1.0),
                                          (self.rta_peak, QColor(a.red(), a.green(), a.blue(), 120), None, 1.0),
                                          (self.rta_out, QColor(a), fill, 1.4)):
            if data is None:
                continue
            freqs, lv = data
            lv = np.asarray(lv)
            if lv.max() < RTA_BOTTOM:                # silêncio: sem risco parado no fundo do gráfico
                continue
            path = QPainterPath()
            for k, (fq, d) in enumerate(zip(freqs, lv)):
                pt = QPointF(_fx(fq, r.left(), r.width()), self._y_rta(d, r))
                path.lineTo(pt) if k else path.moveTo(pt)
            if brush is not None:
                area = QPainterPath(path)
                area.lineTo(r.right(), r.bottom())
                area.lineTo(r.left(), r.bottom())
                area.closeSubpath()
                qp.fillPath(area, brush)
            qp.setPen(QPen(color, width))
            qp.drawPath(path)
        if self.curve is not None:
            path = QPainterPath()
            for k, (fq, d) in enumerate(zip(self.freqs, self.curve)):
                y = min(max(self._y(d, r), r.top()), r.bottom())
                pt = QPointF(_fx(fq, r.left(), r.width()), y)
                path.lineTo(pt) if k else path.moveTo(pt)
            qp.setPen(QPen(QColor("#f2f2f2"), 2))
            qp.drawPath(path)
        for i, (fq, g) in enumerate(zip(self.bands, self.gains)):
            c = QPointF(_fx(fq, r.left(), r.width()), self._y(g, r))
            qp.setPen(QPen(QColor("#111"), 1))
            qp.setBrush(self.accent if self._drag != i else QColor("#ffffff"))
            qp.drawEllipse(c, 6, 6)
        f.setPointSizeF(7.0)
        qp.setFont(f)
        for i, h in enumerate(self.handles):
            c = self._handle_pos(h, r)
            qp.setPen(QPen(QColor("#111"), 1))
            qp.setBrush(QColor("#ffffff") if self._hdrag == i else self.accent)
            qp.drawEllipse(c, 7, 7)
            qp.setPen(QColor("#c9d1dc"))
            ty = c.y() - 22 if c.y() - 22 > r.top() else c.y() + 9
            # o nome não sai da tela nos pontos da ponta (Corte agudo em 20 kHz)
            tx = min(max(c.x() - 40, 0.0), self.width() - 80.0)
            qp.drawText(QRectF(tx, ty, 80, 13), Qt.AlignCenter, h.label)
        if self._hover is not None:
            self._paint_hover(qp, r)

    def _band_at(self, pos):
        r = self._area()
        best, bd = None, 18.0
        for i, fq in enumerate(self.bands):
            d = abs(pos.x() - _fx(fq, r.left(), r.width()))
            if d < bd:
                best, bd = i, d
        return best

    def mousePressEvent(self, e):
        if self.handles:
            self._hdrag = self._handle_at(e.position())
            self.update()
            return
        self._drag = self._band_at(e.position())
        self.mouseMoveEvent(e)

    def leaveEvent(self, e):
        self._hover = None
        self.pointInfo.emit("")
        self.update()
        super().leaveEvent(e)

    def _move_handle(self, h, pos):
        r = self._area()
        out = {}
        if h.freq_key:
            out[h.freq_key] = round(self._clamp(h.freq_key, _fpos(pos.x(), r.left(), r.width())), 1)
        if h.gain_key:
            g = (r.center().y() - pos.y()) / (r.height() / 2) * self.db_range
            out[h.gain_key] = round(self._clamp(h.gain_key, g) * 2) / 2
        if out:
            self.values.update(out)
            self.handleMoved.emit(out)
            self.pointInfo.emit(self.point_text(h))
            self.update()

    def wheelEvent(self, e):
        i = self._handle_at(e.position()) if self.handles else None
        h = self.handles[i] if i is not None else None
        if h is None or not h.q_key:
            return super().wheelEvent(e)
        q = self.values.get(h.q_key, 1.0) * (1.12 if e.angleDelta().y() > 0 else 1 / 1.12)
        out = {h.q_key: round(self._clamp(h.q_key, q), 2)}
        self.values.update(out)
        self.handleMoved.emit(out)
        self.pointInfo.emit(self.point_text(h))
        self.update()

    def mouseMoveEvent(self, e):
        self._hover = e.position()
        self.update()
        if self.handles:
            if self._hdrag is not None:
                self._move_handle(self.handles[self._hdrag], e.position())
                return
            i = self._handle_at(e.position())
            h = self.handles[i] if i is not None else None
            self.pointInfo.emit(self.point_text(h) if h is not None else "")
            if h is None:
                self.setCursor(Qt.ArrowCursor)
            elif h.freq_key and h.gain_key:
                self.setCursor(Qt.SizeAllCursor)
            else:
                self.setCursor(Qt.SizeHorCursor if h.freq_key else Qt.SizeVerCursor)
            return
        if self._drag is None:
            i = self._band_at(e.position())
            self.setCursor(Qt.SizeVerCursor if i is not None else Qt.ArrowCursor)
            return
        r = self._area()
        g = (r.center().y() - e.position().y()) / (r.height() / 2) * self.db_range
        g = round(min(max(g, -12.0), 12.0) * 2) / 2
        self.bandMoved.emit(self._drag, g)

    def mouseReleaseEvent(self, _):
        self._drag = None
        self._hdrag = None
        self.update()

    def mouseDoubleClickEvent(self, e):
        if self.handles:
            i = self._handle_at(e.position())
            if i is not None:                        # volta o ponto ao padrão
                out = {k: self.params[k].default for k in self.handles[i].keys() if k in self.params}
                self.values.update(out)
                self.handleMoved.emit(out)
                self.update()
            return
        i = self._band_at(e.position())
        if i is not None:
            self.bandMoved.emit(i, 0.0)


class FloatWindow(QWidget):
    """Janela própria de verdade: aparece na barra de tarefas, vai para outro monitor, maximiza e pode ficar atrás da
    principal (ou sempre na frente, se a pessoa marcar). Fechar é o mesmo que fixar de volta (on_close)."""

    def __init__(self, title, content, on_close, geometry=None, pinned=False, w=900, h=420):
        super().__init__(None, Qt.Window)
        self.setObjectName("floatwin")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setWindowTitle(title)
        self.on_close = on_close
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 8)
        lay.setSpacing(4)
        top = QHBoxLayout()
        top.addStretch(1)
        self.pin = QCheckBox("Sempre na frente")
        self.pin.setFocusPolicy(Qt.NoFocus)
        self.pin.setToolTip("Mantém esta janela por cima das outras, mesmo clicando na janela principal")
        self.pin.toggled.connect(self._pin)
        top.addWidget(self.pin)
        lay.addLayout(top)
        lay.addWidget(content, 1)
        self.resize(w, h)
        if geometry:
            try:
                self.restoreGeometry(QByteArray(base64.b64decode(geometry.encode("ascii"), validate=True)))
            except (ValueError, AttributeError):
                pass                                 # sessão estragada: abre no tamanho padrão
        if pinned:
            self.pin.setChecked(True)

    def _pin(self, on):
        was_visible = self.isVisible()
        self.setWindowFlag(Qt.WindowStaysOnTopHint, bool(on))
        if was_visible:
            self.show()                              # trocar essa opção esconde a janela

    def closeEvent(self, e):
        if self.on_close is not None:
            on_close, self.on_close = self.on_close, None
            on_close()
        super().closeEvent(e)

    def dispose(self):
        """O conteúdo já voltou para o lugar dele."""
        self.on_close = None
        self.close()
        self.deleteLater()

    def geometry_text(self):
        return base64.b64encode(bytes(self.saveGeometry())).decode("ascii")


def window_state(win):
    """O que a sessão guarda de um conteúdo que pode estar em janela."""
    if win is None:
        return {"janela": False}
    return {"janela": True, "geometria": win.geometry_text(), "na_frente": win.pin.isChecked()}


def open_saved_window(owner, st):
    """Sessão salva com o conteúdo em janela: abre de novo (depois de a janela principal aparecer)."""
    if not isinstance(st, dict) or st.get("janela") is not True:
        return
    geom = st.get("geometria") if isinstance(st.get("geometria"), str) else None
    pinned = st.get("na_frente") is True
    QTimer.singleShot(0, lambda: isValid(owner) and owner.set_window(True, geom, pinned))


class TrackAnalyzer(QFrame):
    """Guitarra/baixo: EQ gráfico (o pedal Equalizador, arrastando os pontos) + RTA entrada/saída."""

    def __init__(self, page, accent):
        super().__init__()
        self.page = page
        self.setObjectName("effect")
        self.spec_in = self.spec_out = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 4, 8, 6)
        lay.setSpacing(3)
        head = QHBoxLayout()
        self.eq_on = ToggleSwitch()
        self.eq_on.setToolTip("Liga/desliga o Equalizador")
        self.eq_on.toggled.connect(self._eq_toggled)
        head.addWidget(self.eq_on)
        title = QLabel("Equalizador e RTA")
        title.setObjectName("fxtitle")
        head.addWidget(title)
        head.addSpacing(6)
        level = next(p for p in EFFECT_BY_KEY["eq"].params if p.key == "level")
        self.eq_level = Knob(level, accent, size="mini")
        self.eq_level.valueChanged.connect(lambda v: self._eq_param("level", v))
        head.addWidget(self.eq_level)
        head.addSpacing(6)
        self.show_eq = QCheckBox("Curva")
        self.show_eq.setChecked(True)
        self.show_rta = QCheckBox("RTA saída")
        self.show_rta.setChecked(True)
        self.show_in = QCheckBox("RTA entrada")
        self.show_in.setToolTip("Espectro do sinal seco (antes do amp e dos efeitos), para comparar")
        for w in (self.show_eq, self.show_rta, self.show_in):
            w.setFocusPolicy(Qt.NoFocus)
            w.toggled.connect(self._options)
            head.addWidget(w)
        head.addStretch(1)
        self.graph_tip = "Arraste os pontos para mexer no Equalizador · duplo-clique zera a banda"
        self.float_btn = QPushButton(FLOAT_TEXT)
        self.float_btn.setToolTip(FLOAT_TIP)
        self.float_btn.setFocusPolicy(Qt.NoFocus)
        self.float_btn.clicked.connect(self._toggle_window)
        head.addWidget(self.float_btn)
        lay.addLayout(head)
        self.graph = EqGraph(accent, 15.0, EQ_FREQS)
        self.graph.setToolTip(self.graph_tip)
        self.graph.bandMoved.connect(self._band_moved)
        lay.addWidget(self.graph, 1)
        self.float_win = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(RTA_MS)

    def track(self):
        return self.page.track()

    def _options(self):
        self.refresh()

    def _eq_toggled(self, on):
        self.track().set_on("eq", bool(on))
        self.refresh()

    def _eq_param(self, key, v):
        self.track().set_param("eq", key, v)
        self.refresh()

    def _band_moved(self, i, g):
        page = self.page
        if not self.track().values["eq"]["on"]:
            self.track().set_on("eq", True)         # mexeu na curva: liga o Equalizador
        self.track().set_param("eq", f"b{i}", g)
        for p in page.panels:
            if p.eff.key == "eq":
                p.refresh()
        self.refresh()

    def refresh(self):
        v = self.track().values["eq"]
        fs = self.page.engine.fs
        g = self.graph
        for w, val in ((self.eq_on, bool(v["on"])), (self.eq_level, v["level"])):
            w.blockSignals(True)
            (w.setChecked if w is self.eq_on else w.setValue)(val)
            w.blockSignals(False)
        g.gains = [v[f"b{i}"] for i in range(len(EQ_FREQS))]
        if self.show_eq.isChecked():
            z = np.exp(-2j * np.pi * g.freqs / fs)
            h = np.ones_like(g.freqs)
            for i, fq in enumerate(EQ_FREQS):
                h = h * _bq_mag(biquad("peak", fs, fq, g.gains[i], q=1.0), z)
            g.curve = 20 * np.log10(h) + (v["level"] if v["on"] else 0.0)
            if not v["on"]:
                g.curve = g.curve * 0.0
        else:
            g.curve = None
        g.update()

    def _tick(self):
        eng = self.page.engine
        tap = eng.track_taps[self.page.name]
        if not self.isVisible():
            tap.on = False
            return
        v = self.track().values["eq"]
        sig = tuple(sorted(v.items()))
        if sig != getattr(self, "_eq_sig", None):    # knobs do pedal mudaram: redesenha a curva
            self._eq_sig = sig
            self.refresh()
        want = self.show_rta.isChecked() or self.show_in.isChecked()
        tap.on = want
        if not want or eng.stream is None:
            if self.graph.rta_out is not None or self.graph.rta_in is not None:
                self.graph.rta_out = self.graph.rta_in = self.graph.rta_peak = None
                self.graph.update()
            return
        if self.spec_out is None or self.spec_out.fs != eng.fs:
            self.spec_out, self.spec_in = Spectrum(eng.fs), Spectrum(eng.fs)
        g = self.graph
        g.rta_out = ((self.spec_out.freqs, self.spec_out.update(tap.out, tap.pos_out))
                     if self.show_rta.isChecked() else None)
        g.rta_peak = (self.spec_out.freqs, self.spec_out.peak) if self.show_rta.isChecked() else None
        g.rta_in = ((self.spec_in.freqs, self.spec_in.update(tap.inp, tap.pos_in))
                    if self.show_in.isChecked() else None)
        g.update()

    # ---------------------------------------------------------------- janela separada
    def _toggle_window(self):
        self.set_window(self.float_win is None)

    def set_window(self, on, geometry=None, pinned=False):
        """Abre o analisador numa janela própria (on) ou fixa de volta na aba da trilha."""
        if bool(on) == (self.float_win is not None):
            return
        if on:
            self._home = self.parentWidget().layout()
            self._home_index = self._home.indexOf(self)
            self.float_win = FloatWindow("EQ e RTA — " + {"guitar": "Guitarra", "bass": "Baixo"}[self.page.name], self,
                                         lambda: self.set_window(False), geometry, pinned, 900, 420)
            self.float_btn.setText(DOCK_TEXT)
            self.float_btn.setToolTip(DOCK_TIP)
            self.float_win.show()
            self.show()
        else:
            w, self.float_win = self.float_win, None
            self._home.insertWidget(self._home_index, self, 1)
            self.float_btn.setText(FLOAT_TEXT)
            self.float_btn.setToolTip(FLOAT_TIP)
            self.setVisible(not self.page.compact)
            w.dispose()

    def get_state(self):
        return window_state(self.float_win)

    def load_state(self, st):
        open_saved_window(self, st)


class PadEqDialog(QDialog):
    """Botão direito no pad B: EQ (tirar harmônicos em cima/embaixo), ambiente e tom do pad contínuo."""

    def __init__(self, inst, accent, parent=None):
        super().__init__(parent)
        self.inst = inst
        self.setWindowTitle("Pad contínuo — equalizador e ambiente")
        self.resize(760, 470)
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.on = QCheckBox("EQ ligado")
        self.on.setFocusPolicy(Qt.NoFocus)
        self.on.toggled.connect(lambda v: self._set(on=v))
        top.addWidget(self.on)
        top.addSpacing(12)
        top.addWidget(QLabel("Atalhos:"))
        self.preset = QComboBox()
        self.preset.addItems(list(PAD_EQ_PRESETS))
        self.preset.activated.connect(self._preset)
        top.addWidget(self.preset)
        top.addSpacing(12)
        top.addWidget(QLabel("Notas do pad:"))
        self.voicing = QComboBox()
        self.voicing.addItems(list(VOICINGS))
        self.voicing.setToolTip("Quais notas o pad toca a partir do tom escolhido.\n"
                                "“sem grave” ajuda quando o baixo/teclado já ocupa a região grave.")
        self.voicing.activated.connect(lambda _: self._set(voicing=self.voicing.currentText()))
        top.addWidget(self.voicing)
        top.addStretch(1)
        lay.addLayout(top)
        self.graph = EqGraph(accent, 15.0)
        self.graph.setMinimumHeight(170)
        self.graph.set_handles(PAD_HANDLES, PAD_EQ_PARAMS)
        self.graph.setToolTip("Arraste os pontos direto na curva (ou use os knobs) · roda do mouse nos "
                              "Médios: largura · duplo-clique num ponto: volta ao padrão")
        self.graph.handleMoved.connect(self._handle)
        lay.addWidget(self.graph, 1)
        self.knobs = {}
        grid = QGridLayout()
        grid.setHorizontalSpacing(2)
        for row, params, caption in ((0, PAD_EQ_PARAMS, "Equalizador"), (1, PAD_AMB_PARAMS, "Ambiente")):
            lab = QLabel(caption)
            lab.setObjectName("fxtitle")
            grid.addWidget(lab, row, 0)
            for col, p in enumerate(params):
                k = Knob(dataclasses.replace(p, label=SHORT_LABELS.get(p.key, p.label)), accent, size="small")
                k.setToolTip(p.label)
                k.valueChanged.connect(lambda v, key=p.key: self._set(**{key: v}))
                self.knobs[p.key] = k
                grid.addWidget(k, row, col + 1)
        grid.setColumnStretch(len(PAD_EQ_PARAMS) + 1, 1)
        lay.addLayout(grid)
        bottom = QHBoxLayout()
        tip = QLabel("Arraste os pontos na curva ou use os knobs (roda do mouse nos Médios: largura). "
                     "Os cortes tiram harmônicos embaixo/em cima. Vale para todos os tons do banco B.")
        tip.setObjectName("small")
        bottom.addWidget(tip, 1)
        reset = QPushButton("Restaurar padrão")
        reset.clicked.connect(self._reset)
        bottom.addWidget(reset)
        close = QPushButton("Fechar")
        close.clicked.connect(self.accept)
        bottom.addWidget(close)
        lay.addLayout(bottom)
        self.refresh()

    def _set(self, **values):
        self.inst.set_pad_eq(**values)
        self._curve()

    def _handle(self, values):
        """Arrastou um ponto na curva: aplica, liga o EQ e move os knobs junto."""
        if not self.inst.pad_eq["on"]:
            values = dict(values, on=True)
        self.inst.set_pad_eq(**values)
        for key, v in values.items():
            if key in self.knobs:
                self.knobs[key].setValue(v)
        if values.get("on"):
            self.on.blockSignals(True)
            self.on.setChecked(True)
            self.on.blockSignals(False)
        self._curve()

    def _preset(self, _):
        v = {p.key: p.default for p in PAD_EQ_PARAMS}
        v.update(PAD_EQ_PRESETS[self.preset.currentText()])
        v["on"] = True
        self.inst.set_pad_eq(**v)
        self.refresh()

    def _reset(self):
        self.inst.set_pad_eq(**DEFAULT_PAD_EQ)
        self.refresh()

    def refresh(self):
        pe = self.inst.pad_eq
        self.on.blockSignals(True)
        self.on.setChecked(bool(pe["on"]))
        self.on.blockSignals(False)
        self.voicing.setCurrentText(pe["voicing"])
        for key, k in self.knobs.items():
            k.setValue(pe[key])
        self._curve()

    def _curve(self):
        eq = self.inst.engine.pad_eq
        g = self.graph
        g.curve = eq.response(g.freqs) if self.inst.pad_eq["on"] else np.zeros_like(g.freqs)
        g.values = dict(self.inst.pad_eq)
        g.update()
