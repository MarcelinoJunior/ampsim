"""Coluna da direita das trilhas: a mesma em Guitarra, Baixo e Vocal, na ordem do sinal.

    Entrada         ganho, medidor com CLIP, Afinador e o botão próprio da trilha (Calibrar ruído / Inverter fase)
    Processamento   plugins (FX), canal Gate/…/Compressor e o que for da trilha (gabinete, modo fala)
    Saída           volume, pan, medidor e Mudo

As páginas (panels.TrackPage e vocal_page.VocalPage) ligam os controles; aqui só fica a montagem, para as abas não
voltarem a ficar diferentes uma da outra.
"""
import time

from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from .icons import icon
from .theme import C
from .widgets import Knob, Meter, ToggleSwitch

SIDE_W = 262
CLIP_HOLD_S = 1.5


class ElidedLabel(QLabel):
    """Texto de uma linha que nunca alarga o painel: corta com "…" e mostra tudo na dica."""

    def __init__(self):
        super().__init__()
        self.setObjectName("small")
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

    def setText(self, text):
        super().setText(text)
        self.setToolTip(text)

    def paintEvent(self, _):
        qp = QPainter(self)
        qp.drawText(self.rect(), Qt.AlignRight | Qt.AlignVCenter,
                    self.fontMetrics().elidedText(self.text(), Qt.ElideLeft, self.width()))


class ClipLight(QLabel):
    """Acende quando a entrada passou do máximo e fica acesa um pouco para dar tempo de ver."""

    def __init__(self):
        super().__init__("CLIP")
        self.setToolTip("Acende quando a entrada passou do máximo: abaixe o ganho na placa de som (ou o knob Entrada)")
        self.setAlignment(Qt.AlignCenter)
        self.setFixedSize(34, 14)
        self._until = 0.0
        self.lit = None
        self._show(False)

    def _show(self, on):
        if on == self.lit:
            return
        self.lit = on
        self.setStyleSheet(
            f"background: {C['red']}; color: white; font-weight: 800; font-size: 7pt; border-radius: 3px;"
            if on else f"background: {C['card']}; color: {C['faint']}; font-weight: 700; font-size: 7pt; "
                       f"border: 1px solid {C['border2']}; border-radius: 3px;")

    def push(self, clipped):
        now = time.monotonic()
        if clipped:
            self._until = now + CLIP_HOLD_S
        self._show(now < self._until)


def side_button(text, tip="", checkable=True):
    """O botão da coluna: mesma altura e mesmo jeito em todas as trilhas."""
    b = QPushButton(text)
    b.setObjectName("sidebtn")
    b.setCheckable(checkable)
    b.setFocusPolicy(Qt.NoFocus)
    b.setFixedHeight(25)
    if tip:
        b.setToolTip(tip)
    return b


class TrackSide(QFrame):
    """Monta a coluna. params: os Param de input_gain, volume e pan da trilha. has_input e has_mute: a trilha das
    teclas não tem entrada da placa nem mudo próprio (os dela ficam na mesa)."""

    def __init__(self, title, icon_name, params, accent, has_input=True, has_mute=True):
        super().__init__()
        self.setObjectName("side")
        self.setFixedWidth(SIDE_W)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()          # janela baixa: a coluna rola por dentro, a janela nunca cresce por ela
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        inner = QWidget()
        scroll.setWidget(inner)
        outer.addWidget(scroll)
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(10, 6, 10, 6)
        lay.setSpacing(3)

        head = QHBoxLayout()
        hi = QLabel()
        hi.setPixmap(icon(icon_name, C["text"], 18).pixmap(18, 18))
        head.addWidget(hi)
        t = QLabel(title)
        t.setObjectName("h2")
        head.addWidget(t, 1)
        self.enabled = ToggleSwitch()
        head.addWidget(self.enabled)
        lay.addLayout(head)
        self.mute_label = QLabel("")
        self.mute_label.setObjectName("bad")
        self.mute_label.setWordWrap(True)
        self.mute_label.setVisible(False)
        lay.addWidget(self.mute_label)

        by_key = {p.key: p for p in params}
        self.knobs = {}
        self.m_in, self.m_out = Meter(horizontal=True), Meter(horizontal=True)
        self.input_label = ElidedLabel()
        self.clip = ClipLight()
        self.tuner_btn = None
        self.input_buttons = QHBoxLayout()
        if has_input:
            self.tuner_btn = side_button("Afinador", "Afinador: guitarra, violão, baixo, ukulele ou cromático.\n"
                                                     "Lê a entrada desta trilha, mesmo com ela desligada.")
            self.input_buttons.setSpacing(4)
            self.input_buttons.addWidget(self.tuner_btn, 1)
            lay.addLayout(self._section("Entrada", self.input_label))
            top = QHBoxLayout()
            top.setSpacing(4)
            self.m_in.setFixedHeight(8)
            self.m_in.setMinimumWidth(100)
            self.m_in.setMaximumWidth(16777215)
            self.m_in.setToolTip("Nível na entrada da trilha, depois do knob Entrada")
            top.addWidget(self.m_in, 1)
            top.addWidget(self.clip)
            lay.addWidget(self._row(self._knob(by_key["input_gain"], accent), top, self.input_buttons))

        self.proc_head = self._section("Processamento")
        lay.addLayout(self.proc_head)
        self.proc = QVBoxLayout()
        self.proc.setSpacing(3)
        lay.addLayout(self.proc)

        lay.addLayout(self._section("Saída"))
        self.mute_btn = None
        top = QHBoxLayout()
        self.m_out.setFixedHeight(8)
        self.m_out.setMinimumWidth(80)
        self.m_out.setMaximumWidth(16777215)
        self.m_out.setToolTip("Nível na saída da trilha, depois do Volume e do Pan")
        top.addWidget(self.m_out, 1)
        bottom = QHBoxLayout()
        if has_mute:
            self.mute_btn = side_button("Mudo", "Silencia a trilha sem mexer no Volume (os medidores de entrada e os "
                                                "efeitos continuam).")
            bottom.addWidget(self.mute_btn, 1)
        lay.addWidget(self._row([self._knob(by_key["volume"], accent), self._knob(by_key["pan"], accent)], top, bottom))
        lay.addStretch(1)

    def _knob(self, p, accent):
        k = Knob(p, accent, size="small")
        self.knobs[p.key] = k
        return k

    @staticmethod
    def _section(text, extra=None):
        """Título da seção; o que vier junto (texto curto, botão) fica na mesma linha, à direita."""
        row = QHBoxLayout()
        row.setSpacing(6)
        row.setContentsMargins(0, 3, 0, 0)
        t = QLabel(text.upper())
        t.setObjectName("sidesec")
        row.addWidget(t)
        if extra is not None:
            row.addWidget(extra, 1)
        else:
            row.addStretch(1)
        return row

    @staticmethod
    def _row(knobs, top, bottom):
        """Cartão: knob(s) à esquerda; medidor em cima e botões embaixo, à direita."""
        card = QFrame()
        card.setObjectName("card")
        row = QHBoxLayout(card)
        row.setContentsMargins(2, 2, 6, 2)
        row.setSpacing(4)
        for k in (knobs if isinstance(knobs, list) else [knobs]):
            row.addWidget(k)
        col = QVBoxLayout()
        col.setContentsMargins(0, 8, 0, 4)
        col.setSpacing(8)
        col.addLayout(top)
        col.addStretch(1)
        col.addLayout(bottom)
        row.addLayout(col, 1)
        return card

    def add_proc_extra(self, w):
        """Na linha do título Processamento, à direita (os plugins, FX)."""
        i = self.proc_head.count() - 1
        self.proc_head.takeAt(i)                # sai o espaço esticável: o widget ocupa o resto da linha
        self.proc_head.addWidget(w, 1)
