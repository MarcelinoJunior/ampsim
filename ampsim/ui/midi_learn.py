"""Mapeamento de controle físico: botão direito em qualquer knob/botão da tela ->
"Mapear controle físico…" abre um medidor ao vivo do que chega do controlador MIDI.
"""
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QDialogButtonBox, QLabel, QMenu, QProgressBar, QTreeWidget, QTreeWidgetItem, QVBoxLayout,
    QWidget,
)

from ..instruments import KNOB_FUNCS
from .theme import C


KIND_NAMES = {"cc": "CC", "note": "Nota", "pc": "Programa"}


def key_text(k):
    if not k:
        return "não mapeado"
    try:                                        # entrada estragada (arquivo antigo/mexido) não derruba a tela
        kind, ch, num = k
        return f"{KIND_NAMES.get(kind, kind)} {int(num)} · canal {int(ch) + 1}"
    except (TypeError, ValueError):
        return "não mapeado"


class MidiLearnDialog(QDialog):
    """Medidor ao vivo do controlador: mostra o que você está girando/apertando e mapeia."""

    def __init__(self, inst, bridge, func, parent=None, kinds=None, current=None, want=None, latch=None):
        """kinds: tipos aceitos ("cc", "note", "pc"); current: mapeamento atual [tipo, canal, nº].
        latch: None = sem a opção; False/True = mostra "Botão que trava" (marcado ou não) para um botão por CC.
        Ao confirmar, self.latch diz o tipo: o medidor vê se o 0 chega ao soltar (momentâneo) ou não (trava)."""
        super().__init__(parent)
        self.inst = inst
        self.func = func
        self.choice = None
        self.latch = bool(latch)
        self._vals = {}                          # (tipo, canal, nº) -> valores vistos (CC)
        self._latch_touched = False
        if kinds is None:
            kinds = ("cc",) if func in KNOB_FUNCS else ("cc", "note", "pc")
        self.kinds = tuple(kinds)
        self.setWindowTitle(f"Mapear: {func}")
        self.resize(480, 440)
        lay = QVBoxLayout(self)
        if want is None:
            want = "gire o knob ou mova o fader" if self.kinds == ("cc",) else "aperte o botão ou pad"
        t = QLabel(f"<b>{func}</b><br>No seu controlador, {want} que quer usar.<br>"
                   "O último controle movido fica selecionado; clique em outro da lista se preferir.<br>"
                   "<span style='color:#8796ae'>Se nada aparecer na lista, esse controle não manda MIDI "
                   "pelo USB (ex.: alguns botões só mudam o modo do próprio teclado).</span>")
        t.setWordWrap(True)
        lay.addWidget(t)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Controle físico", "Valor", ""])
        self.tree.setColumnWidth(0, 200)
        self.tree.setColumnWidth(1, 150)
        self.tree.setRootIsDecorated(False)
        self.tree.itemClicked.connect(lambda *_: (setattr(self, "_manual", True), self._sync_latch()))
        lay.addWidget(self.tree, 1)
        self.current = QLabel(f"Atual: {key_text(current if current is not None else inst.free_map.get(func))}")
        self.current.setObjectName("small")
        lay.addWidget(self.current)
        self.latch_box = None
        if latch is not None:
            self.latch_box = QCheckBox("Botão que trava (manda “ligado” num toque e “desligado” no outro)")
            self.latch_box.setChecked(bool(latch))
            self.latch_box.setToolTip("Desmarcado (o comum): o botão manda um valor ao apertar e 0 ao soltar; só "
                                      "o apertar conta, segure o quanto quiser.\nMarcado: cada mensagem do botão "
                                      "alterna. O AmpSim marca sozinho quando o 0 não chega ao soltar.")
            self.latch_box.clicked.connect(lambda *_: setattr(self, "_latch_touched", True))
            self.latch_box.setVisible(False)
            lay.addWidget(self.latch_box)
        buttons = QDialogButtonBox()
        self.ok = buttons.addButton("Usar este controle", QDialogButtonBox.AcceptRole)
        rm = buttons.addButton("Remover mapeamento", QDialogButtonBox.ResetRole)
        buttons.addButton(QDialogButtonBox.Cancel)
        self.ok.setEnabled(False)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        rm.clicked.connect(self._remove)
        lay.addWidget(buttons)
        self._rows = {}
        self._manual = False
        self._bridge = bridge
        bridge.monitor.connect(self._activity)
        inst.capture = True
        self._fade = QTimer(self)
        self._fade.timeout.connect(self._decay)
        self._fade.start(80)

    def _activity(self, kind, ch, num, val):
        if kind not in ("cc", "note", "pc"):
            return
        key = (kind, ch, num)
        it = self._rows.get(key)
        if it is None:
            it = QTreeWidgetItem([key_text(list(key)), "", ""])
            bar = QProgressBar()
            bar.setRange(0, 127)
            bar.setTextVisible(False)
            bar.setFixedHeight(12)
            self.tree.addTopLevelItem(it)
            self.tree.setItemWidget(it, 1, bar)
            self._rows[key] = it
            it.setData(0, Qt.UserRole, list(key))
        self.tree.itemWidget(it, 1).setValue(val if kind == "cc" else (127 if val > 0 or kind == "pc" else 0))
        it.setText(2, str(val))
        it.setData(0, Qt.UserRole + 1, time.monotonic())
        if kind == "cc":
            self._vals.setdefault(key, set()).add(int(val))
        usable = kind in self.kinds
        if not usable:                          # aparece (para você ver), mas não serve aqui
            it.setText(2, "não serve aqui")
            it.setFlags(it.flags() & ~Qt.ItemIsSelectable)
        elif not self._manual:
            self.tree.setCurrentItem(it)
        cur = self.tree.currentItem()
        self.ok.setEnabled(cur is not None and (cur.data(0, Qt.UserRole) or [None])[0] in self.kinds)
        self._sync_latch()

    def latch_guess(self, key):
        """Botão por CC que trava? Só valor alto (sempre o mesmo) e nenhum 0 ao soltar -> True."""
        vals = self._vals.get(tuple(key or ()))
        return bool(vals) and 0 not in vals and len(vals) == 1

    def _sync_latch(self):
        if self.latch_box is None:
            return
        cur = self.tree.currentItem()
        key = cur.data(0, Qt.UserRole) if cur is not None else None
        is_cc = bool(key) and key[0] == "cc"
        self.latch_box.setVisible(is_cc)
        if is_cc and not self._latch_touched:
            self.latch_box.setChecked(self.latch_guess(key))

    def _decay(self):
        now = time.monotonic()
        for it in self._rows.values():
            age = now - (it.data(0, Qt.UserRole + 1) or 0)
            f = it.font(0)
            f.setBold(age < 0.6)
            it.setFont(0, f)

    def _accept(self):
        it = self.tree.currentItem()
        if it is not None:
            self.choice = it.data(0, Qt.UserRole)
            self.latch = bool(self.latch_box is not None and self.choice and self.choice[0] == "cc"
                              and self.latch_box.isChecked())
            self.accept()

    def _remove(self):
        self.choice = []
        self.accept()

    def done(self, r):
        self.inst.capture = False
        try:
            self._bridge.monitor.disconnect(self._activity)
        except (RuntimeError, TypeError):
            pass
        super().done(r)


class Mapped(QWidget):
    """Controle + etiqueta com o mapeamento físico; botão direito abre o mapeamento."""

    def __init__(self, panel, func, inner, extra=None):
        super().__init__()
        self.panel = panel
        self.func = func
        self.extra = extra                  # extra(menu): opções a mais no botão direito
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(inner, 0, Qt.AlignHCenter)
        self.tag = QLabel("")
        self.tag.setAlignment(Qt.AlignCenter)
        self.tag.setFixedHeight(13)
        lay.addWidget(self.tag)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        inner.setContextMenuPolicy(Qt.CustomContextMenu)
        inner.customContextMenuRequested.connect(self._menu)

    def _menu(self, _pos):
        self.menu().exec(self.cursor().pos())

    def menu(self):
        m = QMenu(self)
        m.addSection(self.func)                     # mapear vem primeiro: é o que mais se procura aqui
        a = m.addAction("Mapear controle físico…")
        a.triggered.connect(lambda: self.panel.learn(self.func))
        b = m.addAction("Remover mapeamento")
        b.setEnabled(self.func in self.panel.inst.free_map)
        b.triggered.connect(lambda: self.panel.unmap(self.func))
        if self.extra is not None:
            self.extra(m)
        return m

    def refresh(self):
        k = self.panel.inst.free_map.get(self.func)
        short = (f"{'CC' if k[0] == 'cc' else 'N'}{k[2]}" if k else "")
        self.tag.setText("⇄ " + short if k else short)
        self.tag.setStyleSheet(f"color: {C['green']}; font-size: 7.5pt;" if k else f"color: {C['faint']}; font-size: 7.5pt;")
        tip = (f"{self.func}\nMapeado em: {key_text(k)}" if k
               else f"{self.func}\nBotão direito: mapear controle físico")
        self.setToolTip(tip)
