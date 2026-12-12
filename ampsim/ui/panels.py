"""Página de cada trilha: cabeçalho fino, seletor de amplificador e pedais compactos.

Layout:
    centro: Amplificador (seletor único: modelos AmpSim / capturas NAM / plugins VST3 / sem amp)
            e os controles do amp escolhido; pedais antes do amp (redutor de ruído, gate,
            compressor, overdrive) e depois (chorus, delay, reverb); EQ gráfico + RTA
    direita: a trilha (ui/track_side.py): entrada, processamento e saída, igual nas três abas
"""
import dataclasses
import math
import os
import shutil

from PySide6.QtCore import QObject, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QStandardItemModel
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout,
    QInputDialog, QLabel, QMessageBox, QPushButton, QScrollArea, QSizePolicy,
    QVBoxLayout, QWidget,
)

from .. import storage
from ..audio import vst
from ..dsp.nam import CAPTURE_TRIM_DB, list_captures
from ..dsp.params import AMP_MODELS, CAB_IR_INDEX, EFFECT_BY_KEY, SYNTH_GROUPS, TRACK_PARAMS
from ..dsp.synth import SYNTH_PRESETS
from ..dsp.vocal import VOCAL_EFFECT_BY_KEY
from ..presets import FACTORY
from .amp_skins import SKINS, TRADEMARK_NOTICE, capture_face, paint_face
from .icons import icon
from .theme import ACCENT, C
from .widgets import Knob, LedButton, ToggleSwitch, find_data, fmt_value

CALIB_TICKS = 70          # ~2,3 s com o timer de 33 ms da janela principal
CALIB_SKIP = 10           # ignora o começo (clique do mouse, transientes)
CALIB_MARGIN_DB = 6.0     # limiar fica 6 dB acima do pico do ruído
CLIP_LEVEL = 0.999        # pico na entrada que acende o CLIP

PRE_AMP = ("denoise", "gate", "comp", "overdrive")
POST_AMP = ("eq", "chorus", "delay", "reverb")


def _flex(knob):
    """Knob de pedal que estreita quando falta largura (tela de 1366 px), até onde o rótulo e o valor
    ainda cabem inteiros; com espaço continua com a largura normal."""
    f = QFont("Segoe UI")                     # a fonte do tema (o knob ainda não recebeu o estilo aqui)
    f.setPointSizeF(7.5)
    fm = QFontMetrics(f)
    p = knob.p
    texts = [p.label] + [fmt_value(p, v) for v in (p.lo, p.hi, p.default)]
    need = max(fm.horizontalAdvance(t) for t in texts) + 6
    knob.setMinimumWidth(max(40, min(knob.maximumWidth(), need)))
    return knob


def _key(kind, arg):
    """Identificador (texto) de um item do seletor de amplificador."""
    return f"{kind}:{arg}"


def _combo():
    c = QComboBox()
    c.setFocusPolicy(Qt.NoFocus)
    return c


def _small(text=""):
    lab = QLabel(text)
    lab.setObjectName("small")
    return lab


# parte "amplificador" de um preset (o resto são os pedais de efeito)
AMP_PART = ("amp", "nam", "vst", "cab")


class _Face(QWidget):
    """Área da fachada do amp: o desenho fica por conta do painel dono."""

    def __init__(self, painter):
        super().__init__()
        self._painter = painter

    def paintEvent(self, event):
        self._painter(event)


class _VLabel(QWidget):
    """Legenda vertical discreta ao lado de uma fileira de pedais."""

    def __init__(self, text):
        super().__init__()
        self.text = text
        self.setFixedWidth(16)
        self.setToolTip(text)

    def paintEvent(self, _):
        qp = QPainter(self)
        qp.setPen(QColor("#6f7480"))
        f = QFont(self.font())
        f.setPointSizeF(7.5)
        qp.setFont(f)
        qp.translate(self.width() / 2 + 4, self.height() / 2)
        qp.rotate(-90)
        qp.drawText(QRectF(-self.height() / 2, -10, self.height(), 14), Qt.AlignCenter, self.text)


class EffectPanel(QFrame):
    """Pedal compacto: LED + nome (+ seletores) numa linha, knobs pequenos na outra."""
    KNOB_SIZE = "small"

    def __init__(self, eff, accent, page):
        super().__init__()
        self.eff = eff
        self.page = page
        self.setObjectName("effect")
        self.controls = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 5, 6, 4)
        lay.setSpacing(2)
        head = QHBoxLayout()
        head.setSpacing(6)
        self.led = LedButton(accent)
        self.led.toggled.connect(lambda on: self.track().set_on(self.eff.key, on))
        title = QLabel(eff.title)
        title.setObjectName("fxtitle")
        head.addWidget(self.led)
        head.addWidget(title)
        head.addStretch(1)
        knobs = QHBoxLayout()
        knobs.setSpacing(0)
        for p in eff.params:
            if p.is_choice:
                combo = _combo()
                combo.addItems(p.choices)
                combo.setToolTip(p.label)
                combo.currentIndexChanged.connect(lambda i, k=p.key: self._changed(k, float(i)))
                self.controls[p.key] = combo
                head.addWidget(combo)
            else:
                knob = Knob(p, accent, size=self.KNOB_SIZE)
                if self.KNOB_SIZE == "small":
                    _flex(knob)
                knob.valueChanged.connect(lambda v, k=p.key: self._changed(k, v))
                self.controls[p.key] = knob
                knobs.addWidget(knob)
        knobs.addStretch(1)
        lay.addLayout(head)
        lay.addLayout(knobs)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)

    def track(self):
        return self.page.track()

    def _changed(self, key, value):
        self.track().set_param(self.eff.key, key, value)

    def refresh(self):
        vals = self.track().values[self.eff.key]
        self.led.blockSignals(True)
        self.led.setChecked(bool(vals["on"]))
        self.led.blockSignals(False)
        for key, w in self.controls.items():
            w.blockSignals(True)
            if isinstance(w, QComboBox):
                w.setCurrentIndex(int(round(vals[key])))
            else:
                w.setValue(vals[key])
            w.blockSignals(False)


class CabPanel(EffectPanel):
    """Gabinete, na coluna da trilha."""
    KNOB_SIZE = "mini"

    def __init__(self, eff, accent, page):
        super().__init__(eff, accent, page)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        lay = self.layout()
        btn = QPushButton("Carregar IR…")
        btn.setFocusPolicy(Qt.NoFocus)
        btn.setToolTip("Usa um impulso de gabinete (.wav) no lugar dos modelos internos")
        btn.clicked.connect(self._load_ir)
        lay.itemAt(1).layout().addWidget(btn, 0, Qt.AlignVCenter)      # na linha do Nível, ao lado do knob
        self.ir_label = _small()
        self.ir_label.setWordWrap(True)
        lay.addWidget(self.ir_label)
        lay.addStretch(1)

    def _load_ir(self):
        path, _ = QFileDialog.getOpenFileName(self, "Escolher impulso de gabinete (IR)", "",
                                              "Arquivos WAV (*.wav)")
        if not path:
            return
        t = self.track()
        if not t.load_ir_file(path):
            QMessageBox.warning(self, "IR", f"Não foi possível ler o arquivo:\n{t.ir_error}")
            return
        t.set_on("cab", True)
        t.set_param("cab", "model", CAB_IR_INDEX)
        self.refresh()

    def refresh(self):
        super().refresh()
        t = self.track()
        txt = f"IR: {os.path.basename(t.ir_path)}" if t.ir_path else ""
        if t.ir_error:
            txt = f"erro na IR: {t.ir_error}"
        self.ir_label.setText(txt)
        self.ir_label.setVisible(bool(txt))


class _EditorSignals(QObject):
    closed = Signal(str)            # painel do plugin fechou (vem da thread dos plugins)


class AmpRigPanel(QFrame):
    """Escolha do amplificador em cima; embaixo só os controles do amp escolhido."""

    def __init__(self, page, accent):
        super().__init__()
        self.page = page
        self._editor_sig = _EditorSignals(self)        # filho do painel: some com ele
        self._editor_sig.closed.connect(self._vst_editor_closed)
        self.setObjectName("amppanel")
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(6)

        self.face = _Face(self._paint_face)
        self.face.setObjectName("ampface")
        fl = QVBoxLayout(self.face)
        fl.setContentsMargins(14, 8, 14, 24)
        fl.setSpacing(4)

        top = QHBoxLayout()
        lab = QLabel("Amplificador")
        lab.setObjectName("fxtitle")
        top.addWidget(lab)
        self.selector = _combo()
        self.selector.setMinimumWidth(380)
        self.selector.setMaxVisibleItems(30)
        self.selector.activated.connect(self._selected)
        top.addWidget(self.selector, 1)
        top.addStretch(0)
        fl.addLayout(top)

        self.grille = QWidget()
        self.grille.setFixedHeight(58)
        fl.addWidget(self.grille)

        # controles de cada tipo de amp (só um grupo fica visível)
        self.knobs = {}
        self.model_box = QWidget()
        ml = QHBoxLayout(self.model_box)
        ml.setContentsMargins(0, 12, 0, 0)
        ml.setSpacing(4)
        ml.addStretch(1)
        for p in EFFECT_BY_KEY["amp"].params:
            if p.is_choice:
                continue
            k = Knob(p, accent)
            k.valueChanged.connect(lambda v, key=p.key: self.track().set_param("amp", key, v))
            self.knobs[p.key] = k
            ml.addWidget(k)
        ml.addStretch(1)

        self.nam_box = QWidget()
        nl = QHBoxLayout(self.nam_box)
        nl.setContentsMargins(0, 12, 0, 0)
        nl.addStretch(1)
        self.nam_knobs = {}
        for p in EFFECT_BY_KEY["nam"].params:
            k = Knob(p, accent)
            k.valueChanged.connect(lambda v, key=p.key: self.track().set_param("nam", key, v))
            self.nam_knobs[p.key] = k
            nl.addWidget(k)
        nl.addSpacing(16)
        ncol = QVBoxLayout()
        add = QPushButton("Adicionar captura .nam…")
        add.setFocusPolicy(Qt.NoFocus)
        add.setToolTip("Copia um arquivo .nam (ex.: do ToneHunt) para a sua pasta de capturas")
        add.clicked.connect(self._add_capture)
        ncol.addWidget(add)
        self.nam_status = _small()
        ncol.addWidget(self.nam_status)
        nl.addLayout(ncol)
        nl.addStretch(1)

        self.vst_box = QWidget()
        vl = QHBoxLayout(self.vst_box)
        vl.setContentsMargins(0, 12, 0, 0)
        vl.addStretch(1)
        self.vst_mix = Knob(EFFECT_BY_KEY["vst"].params[0], accent)
        self.vst_mix.valueChanged.connect(lambda v: self.track().set_param("vst", "mix", v))
        vl.addWidget(self.vst_mix)
        vl.addSpacing(16)
        vcol = QVBoxLayout()
        self.edit_btn = QPushButton("Abrir editor do plugin")
        self.edit_btn.setFocusPolicy(Qt.NoFocus)
        self.edit_btn.clicked.connect(self._edit_vst)
        vcol.addWidget(self.edit_btn)
        self.vst_status = _small()
        vcol.addWidget(self.vst_status)
        vl.addLayout(vcol)
        vl.addStretch(1)

        self.di_box = QLabel("Sem amplificador: o sinal vai direto para o gabinete e os efeitos.")
        self.di_box.setAlignment(Qt.AlignCenter)

        for box in (self.model_box, self.nam_box, self.vst_box, self.di_box):
            box.setFixedHeight(104)          # espaço para o modelo escrito e o aviso de marca
            fl.addWidget(box)

        outer.addWidget(self.face, 1)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self._fill_selector()

    def track(self):
        return self.page.track()

    # ------------------------------------------------------------------ seletor
    def _fill_selector(self):
        sel = self.selector
        sel.blockSignals(True)
        sel.clear()
        model = sel.model()

        def header(text):
            sel.addItem(text, None)
            item = model.item(sel.count() - 1) if isinstance(model, QStandardItemModel) else None
            if item is not None:
                item.setEnabled(False)

        sel.addItem("Sem amplificador (DI)", _key("none", ""))
        header("──  Modelos AmpSim  ──")
        for i, m in enumerate(AMP_MODELS):
            sel.addItem(f"{m['name']}   ·   estilo {m['inspired']}", _key("model", i))
        caps = list(list_captures())
        header("──  Capturas NAM (amps reais)  ──")
        for name in caps:
            sel.addItem(f"{name}   ·   captura NAM", _key("nam", name))
        sel.addItem("Adicionar captura .nam…", _key("nam_add", ""))
        header("──  Plugins VST3  ──")
        for path in vst.find_plugins():
            sel.addItem(f"{os.path.splitext(os.path.basename(path))[0]}   ·   plugin VST3", _key("vst", path))
        sel.addItem("Outro plugin .vst3…", _key("vst_other", ""))
        sel.blockSignals(False)

    def source(self):
        t = self.track()
        v = t.values
        if v["vst"]["on"] and v["vst"]["path"]:
            return ("vst", v["vst"]["path"])
        if v["nam"]["on"] and v["nam"]["file"]:
            return ("nam", v["nam"]["file"])
        if v["amp"]["on"]:
            return ("model", int(round(v["amp"]["model"])))
        return ("none", None)

    def _selected(self, _):
        data = self.selector.currentData()
        if not data:
            self.refresh()
            return
        kind, arg = data.split(":", 1)
        if kind == "model":
            arg = int(arg)
        t = self.track()
        if kind == "nam_add":
            self._add_capture()
            return
        if kind == "vst_other":
            path, _ = QFileDialog.getOpenFileName(self, "Escolher plugin VST3", vst.SYSTEM_VST3_DIR,
                                                  "Plugins VST3 (*.vst3)")
            if not path:
                self.refresh()
                return
            kind, arg = "vst", vst.bundle_of(os.path.normpath(path))
            browsed = True
        else:
            browsed = False
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            if kind == "model":
                t.set_param("amp", "model", float(arg))
            elif kind == "nam":
                t.set_nam_file(arg)
                if arg in CAPTURE_TRIM_DB:      # captura conhecida: já entra no volume das outras
                    t.set_param("nam", "output", max(-24.0, min(24.0, CAPTURE_TRIM_DB[arg])))
            elif kind == "vst" and (t.vst is None or t.vst.path != arg):
                if not t.load_vst(arg):
                    QMessageBox.warning(self, "Plugin VST3", t.vst_error)
                elif browsed:
                    vst.trust_plugin(arg)       # escolhido aqui e abriu: presets deste PC abrem com ele
            t.set_on("amp", kind == "model")
            t.set_on("nam", kind == "nam")
            t.set_on("vst", kind == "vst" and t.vst is not None)
            if kind == "nam" and not t.values["cab"]["on"]:
                t.set_on("cab", True)          # as capturas são só o amp, sem falante
        finally:
            QApplication.restoreOverrideCursor()
        self.refresh()

    def _add_capture(self):
        path, _ = QFileDialog.getOpenFileName(self, "Adicionar captura NAM", "", "Capturas NAM (*.nam)")
        if not path:
            self.refresh()
            return
        dest = storage.APP_DIR / "nam"
        dest.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dest / os.path.basename(path))
        self._fill_selector()
        name = os.path.splitext(os.path.basename(path))[0]
        i = self.selector.findData(_key("nam", name))
        if i >= 0:
            self.selector.setCurrentIndex(i)
            self._selected(i)

    def _edit_vst(self):
        t = self.track()
        if t.vst is None:
            return
        # o painel abre numa janela própria, na thread dos plugins: o AmpSim continua usável
        t.vst.show_editor(on_closed=self._editor_sig.closed.emit)
        self.vst_status.setText("Painel do plugin aberto numa janela própria (o AmpSim continua funcionando).")

    def _vst_editor_closed(self, err):
        t = self.track()
        if t.vst is not None:
            t.get_state()                # guarda o novo estado do plugin
        self.refresh()
        if err:
            self.vst_status.setText(f"Não deu para abrir o painel do plugin: {err}")

    # ------------------------------------------------------------------ aparência
    def _face_info(self):
        """(fachada, texto da marca/logo, modelo escrito no painel, aviso de marca)."""
        kind, arg = self.source()
        if kind == "model":
            m = AMP_MODELS[arg]
            if not m["brand"]:
                return m["skin"], m["name"], "", ""
            return (m["skin"], m["brand"], f"{m['model']}  ·  AmpSim {m['name']}",
                    TRADEMARK_NOTICE.format(brand=m["brand"]))
        if kind == "nam":
            skin, brand, model = capture_face(arg)
            if skin == "nam":
                return skin, arg, "captura NAM", ""
            return skin, brand, f"{model}  ·  captura NAM", TRADEMARK_NOTICE.format(brand=brand)
        if kind == "vst":
            t = self.track()
            return "vst", t.vst.name if t.vst else os.path.basename(arg), "plugin VST3", ""
        return "di", "Sinal direto (DI)", "", ""

    def _paint_face(self, _):
        skin, logo, model, notice = self._face_info()
        paint_face(self.face, skin, logo, self.grille.geometry(), model, notice)

    def refresh(self):
        t = self.track()
        kind, arg = self.source()
        key = _key(kind, arg if arg is not None else "")
        i = self.selector.findData(key)
        if i < 0 and kind == "nam":
            self._fill_selector()
            i = self.selector.findData(key)
        if i < 0 and kind == "vst":
            self.selector.insertItem(self.selector.count() - 1,
                                     f"{os.path.splitext(os.path.basename(arg))[0]}   ·   plugin VST3", key)
            i = self.selector.findData(key)
        self.selector.blockSignals(True)
        self.selector.setCurrentIndex(max(i, 0))
        self.selector.blockSignals(False)

        for box, k in ((self.model_box, "model"), (self.nam_box, "nam"), (self.vst_box, "vst"),
                       (self.di_box, "none")):
            box.setVisible(kind == k)

        skin = SKINS[self._face_info()[0]]
        for knob in list(self.knobs.values()) + list(self.nam_knobs.values()) + [self.vst_mix]:
            knob.set_skin(skin.accent, skin.knob_cap, skin.knob_ring, skin.text, skin.dim, skin.pointer,
                          style=skin.knob_style, skirt=skin.knob_skirt, upper=skin.upper)
        self.di_box.setStyleSheet(f"color: {skin.dim};")
        for key, k in self.knobs.items():
            k.setValue(t.values["amp"][key])
        for key, k in self.nam_knobs.items():
            k.setValue(t.values["nam"][key])
        self.vst_mix.setValue(t.values["vst"]["mix"])

        if t.nam_error:
            self.nam_status.setText(t.nam_error)
        else:
            self.nam_status.setText("Amp real capturado (Neural Amp Modeler).")
        self.edit_btn.setEnabled(t.vst is not None)
        if t.vst_error:
            self.vst_status.setText(f"Erro: {t.vst_error}")
        elif t.vst is not None and t.vst.error:
            self.vst_status.setText(f"Plugin desativado após erro: {t.vst.error}")
        elif t.vst is not None:
            self.vst_status.setText(f"{t.vst.name} · o estado do plugin fica salvo no preset")
        for lab in (self.nam_status, self.vst_status):
            lab.setStyleSheet(f"color: {skin.dim};")
        self.face.update()


class SynthPanel(QFrame):
    def __init__(self, engine, accent):
        super().__init__()
        self.engine = engine
        self.setObjectName("effect")
        self.controls = {}
        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 5, 8, 4)
        outer.setSpacing(2)
        head = QHBoxLayout()
        title = QLabel("Synth de Pads")
        title.setObjectName("fxtitle")
        head.addWidget(title)
        head.addSpacing(12)
        head.addWidget(QLabel("Som:"))
        self.preset = _combo()
        self.preset.addItems(list(SYNTH_PRESETS))
        self.preset.activated.connect(self._apply_preset)
        head.addWidget(self.preset)
        head.addStretch(1)
        outer.addLayout(head)
        groups = QHBoxLayout()
        groups.setSpacing(4)
        for gname, params in SYNTH_GROUPS:
            box = QVBoxLayout()
            box.setSpacing(0)
            box.addWidget(_small(gname))
            grid = QGridLayout()
            grid.setSpacing(0)
            col = 0
            for p in params:
                if p.is_choice:
                    combo = _combo()
                    combo.addItems(p.choices)
                    combo.setToolTip(p.label)
                    combo.currentIndexChanged.connect(lambda i, k=p.key: self._changed(k, float(i)))
                    self.controls[p.key] = combo
                    box.addWidget(combo)
                    continue
                knob = Knob(p, accent, size="small")
                knob.valueChanged.connect(lambda v, k=p.key: self._changed(k, v))
                self.controls[p.key] = knob
                grid.addWidget(knob, col // 4, col % 4)
                col += 1
            box.addLayout(grid)
            box.addStretch(1)
            groups.addLayout(box)
            groups.addSpacing(10)
        groups.addStretch(1)
        outer.addLayout(groups)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)

    def _changed(self, key, value):
        self.engine.synth.set_param(key, value)

    def _apply_preset(self, _):
        self.engine.synth.apply_preset(self.preset.currentText())
        self.refresh()

    def refresh(self):
        vals = self.engine.synth.values
        for key, w in self.controls.items():
            w.blockSignals(True)
            if isinstance(w, QComboBox):
                w.setCurrentIndex(int(round(vals[key])))
            else:
                w.setValue(vals[key])
            w.blockSignals(False)


class ChannelStrip(QFrame):
    """Canal na trilha: Gate, Ganho e Compressor em knobs de painel analógico, sempre à mão (na Vocal, Gate, De-esser
    e Compressor). São os mesmos ajustes dos pedais e do amplificador (não há efeito novo): mexer aqui move lá e
    vice-versa."""

    def __init__(self, page, accent, vocal=False):
        super().__init__()
        self.page = page
        self.effects = VOCAL_EFFECT_BY_KEY if vocal else EFFECT_BY_KEY
        self.setObjectName("card")
        self.knobs = {}                     # (efeito, parâmetro) -> knob
        self.leds = {}                      # efeito -> LED
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 4, 0, 0)
        grid.setHorizontalSpacing(0)
        grid.setVerticalSpacing(0)
        grid.addLayout(self._head("gate", "Gate", accent), 0, 0, Qt.AlignHCenter)
        if vocal:
            grid.addLayout(self._head("deess", "De-ess", accent), 0, 1, Qt.AlignHCenter)
            self.leds["deess"].setToolTip("Liga/desliga: De-esser (suaviza o “S”)")
            grid.addLayout(self._head("comp", "Compressor", accent), 0, 2, 1, 2, Qt.AlignHCenter)
            grid.addWidget(self._knob("gate", "threshold", "Limiar"), 1, 0)
            grid.addWidget(self._knob("deess", "amount", "Quant."), 1, 1)
            grid.addWidget(self._knob("comp", "amount", "Quant."), 1, 2)
            grid.addWidget(self._knob("comp", "gain", "Volume"), 1, 3)
            return
        gain = QLabel("Ganho")
        gain.setObjectName("striptitle")
        gain.setMinimumHeight(22)
        grid.addWidget(gain, 0, 1, Qt.AlignHCenter)
        grid.addLayout(self._head("comp", "Compressor", accent), 0, 2, 1, 2, Qt.AlignHCenter)
        grid.addWidget(self._knob("gate", "threshold", "Limiar"), 1, 0)
        # o Ganho é o do que está tocando: amplificador AmpSim ou captura NAM (a entrada dela)
        grid.addWidget(self._knob("amp", "gain", "Amp"), 1, 1)
        grid.addWidget(self._knob("nam", "input", "Captura"), 1, 1)
        grid.addWidget(self._knob("comp", "threshold", "Limiar"), 1, 2)
        grid.addWidget(self._knob("comp", "makeup", "Volume"), 1, 3)

    def _head(self, effect, text, accent):
        row = QHBoxLayout()
        row.setSpacing(3)
        led = LedButton(accent)
        led.setToolTip(f"Liga/desliga: {text}")
        led.toggled.connect(lambda on, e=effect: self._toggled(e, on))
        self.leds[effect] = led
        row.addWidget(led)
        t = QLabel(text)
        t.setObjectName("striptitle")
        row.addWidget(t)
        return row

    def _knob(self, effect, key, label):
        p = next(x for x in self.effects[effect].params if x.key == key)
        k = Knob(dataclasses.replace(p, label=label), ACCENT, size="analog")
        k.set_skin(ACCENT, "#30343c", "#3d4250", C["text"], C["dim"], "#ffffff", style="skirt", skirt="#14161b")
        k.valueChanged.connect(lambda v, e=effect, kk=key: self._changed(e, kk, v))
        self.knobs[(effect, key)] = k
        return k

    def register(self, install, name):
        """Botão direito "Mapear controle físico…" (o mesmo id dos controles de lá)."""
        for (effect, key), k in self.knobs.items():
            install(k, f"{name}/{effect}/{key}")
        for effect, led in self.leds.items():
            install(led, f"{name}/{effect}/on")

    def _follow(self, effect):
        """Pedal e amplificador na tela acompanham o que mudou aqui."""
        page = self.page
        for p in page.panels:
            if p.eff.key == effect:
                p.refresh()
        if effect in ("amp", "nam"):
            page.rig.refresh()

    def _changed(self, effect, key, v):
        self.page.track().set_param(effect, key, v)
        self._follow(effect)

    def _toggled(self, effect, on):
        self.page.track().set_on(effect, bool(on))
        self._follow(effect)

    def sync(self):
        """Acompanha pedais, presets, calibração e controlador (a cada ciclo da tela, só com a aba aberta)."""
        vals = self.page.track().values
        for (effect, key), k in self.knobs.items():
            if k._drag is None and abs(k.value() - vals[effect][key]) > 1e-6:
                k.setValue(vals[effect][key])
        for effect, led in self.leds.items():
            if led.isChecked() != bool(vals[effect]["on"]):
                led.blockSignals(True)
                led.setChecked(bool(vals[effect]["on"]))
                led.blockSignals(False)
        if not hasattr(self.page, "rig"):       # a Vocal não tem amplificador
            return
        kind = self.page.rig.source()[0]
        nam = kind == "nam"
        self.knobs[("nam", "input")].setVisible(nam)
        self.knobs[("amp", "gain")].setVisible(not nam)
        self.knobs[("amp", "gain")].setEnabled(kind == "model")


class TrackPage(QWidget):
    """Guitarra, baixo ou amp/efeitos das teclas: amp e pedais no centro, trilha à direita."""

    def __init__(self, name, engine, accent=ACCENT):
        super().__init__()
        self.name = name
        self.engine = engine
        self.panels = []
        self.controls_by_id = {}        # id estável "guitar/<efeito>/<parâmetro>" -> controle (midi_map.py)
        self.compact = False
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(10)

        body = QWidget()
        bl = QVBoxLayout(body)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(8)
        self.rig = AmpRigPanel(self, accent)
        bl.addWidget(self.rig)
        self.pre_panels = []
        has_rta = name != "pads"
        for caption, keys in (("Antes do amp", PRE_AMP), ("Depois do amp", POST_AMP)):
            row = QHBoxLayout()
            row.setSpacing(4)
            row.addWidget(_VLabel(caption))
            for key in keys:
                if key == "eq" and has_rta:
                    continue                     # o EQ fica no gráfico (EQ e RTA) logo abaixo
                panel = EffectPanel(EFFECT_BY_KEY[key], accent, self)
                self.panels.append(panel)
                if key in PRE_AMP:
                    self.pre_panels.append(panel)
                row.addWidget(panel, sum(1 for p in EFFECT_BY_KEY[key].params if not p.is_choice))
            bl.addLayout(row)
        self.analyzer = None
        if has_rta:
            from .analyzer import TrackAnalyzer

            self.analyzer = TrackAnalyzer(self, accent)
            bl.addWidget(self.analyzer, 1)
        else:
            bl.addStretch(1)
        scroll = QScrollArea()          # só aparece se a janela for pequena demais
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(body)
        root.addWidget(scroll, 1)
        root.addWidget(self._build_side(accent))

        self.preset = _combo()          # fica na barra superior (TopBar.preset_stack)
        self.preset.setToolTip("Preset desta aba (★ = de fábrica)")
        self.preset.activated.connect(self._load_preset)
        self.reload_presets()
        if name in ("guitar", "bass"):
            self._register_controls()

    def _register_controls(self):
        """Ids estáveis (como na aba Vocal) e o botão direito "Mapear controle físico…" em cada knob, LED e
        chave: "guitar/delay/mix", "guitar/delay/on", "guitar/amp/gain", "guitar/track/volume"…"""
        from .ctl_map_ui import install
        n = self.name

        def reg(cid, w):
            self.controls_by_id[cid] = w
            install(w, cid)
        for panel in self.panels + [self.cab]:
            reg(f"{n}/{panel.eff.key}/on", panel.led)
            for key, w in panel.controls.items():
                reg(f"{n}/{panel.eff.key}/{key}", w)
        for key, w in self.rig.knobs.items():
            reg(f"{n}/amp/{key}", w)
        for key, w in self.rig.nam_knobs.items():
            reg(f"{n}/nam/{key}", w)
        reg(f"{n}/vst/mix", self.rig.vst_mix)
        reg(f"{n}/track/on", self.enabled)
        reg(f"{n}/track/mute", self.mute_btn)
        reg(f"{n}/track/tuner", self.tuner_btn)
        for key, w in self.track_knobs.items():
            reg(f"{n}/track/{key}", w)
        if self.channel is not None:
            self.channel.register(install, n)

    def control_ids(self):
        """Identificadores estáveis dos controles da aba (para o mapeamento MIDI)."""
        return list(self.controls_by_id)

    def _build_side(self, accent):
        from .plugin_slot import FxLine
        from .track_side import TrackSide, side_button
        keys = self.name == "pads"
        title = {"guitar": "Trilha da Guitarra", "bass": "Trilha do Baixo"}.get(self.name, "Trilha das teclas")
        side = TrackSide(title, {"guitar": "guitar", "bass": "bass"}.get(self.name, "eq"), TRACK_PARAMS, accent,
                         has_input=not keys, has_mute=not keys)
        self.side = side
        self.enabled = side.enabled
        self.enabled.setToolTip("Liga/desliga a trilha")
        self.enabled.toggled.connect(lambda on: self._track_param("on", on))
        self.input_label, self.mute_label = side.input_label, side.mute_label
        self.m_in, self.m_out, self.clip = side.m_in, side.m_out, side.clip
        self.track_knobs = side.knobs
        for key, k in self.track_knobs.items():
            k.valueChanged.connect(lambda v, key=key: self._track_param(key, v))
        self.mute_btn, self.tuner_btn = side.mute_btn, side.tuner_btn
        self._calib = None
        self.channel = None
        if keys:
            row = QHBoxLayout()
            row.addWidget(QLabel("Teclas passam pelo amplificador"), 1)
            self.amp_check = ToggleSwitch()
            self.amp_check.setToolTip("Ligado: as teclas (ex.: timbre de guitarra) passam pelo amplificador,\n"
                                      "gabinete e pedais. Desligado: som limpo do timbre, só com os efeitos.\n"
                                      "A bateria dos pads nunca passa pelo amplificador.")
            self.amp_check.toggled.connect(self._amp_toggled)
            row.addWidget(self.amp_check)
            side.proc.addLayout(row)
        else:
            self.tuner_btn.clicked.connect(lambda *_: self._toggle_tuner())
            self.calib_btn = side_button("Calibrar ruído", "Com o instrumento plugado e as cordas abafadas, mede o "
                                         "chiado da\nentrada por 2 s e ajusta os limiares do Gate e do Redutor de "
                                         "Ruído.", checkable=False)
            self.calib_btn.clicked.connect(self._start_calibration)
            side.input_buttons.addWidget(self.calib_btn, 1)
            self.mute_btn.setObjectName("sidemute")
            self.mute_btn.clicked.connect(lambda on: self._set_mute(on))
            # plugins VST3 da trilha (cadeia FX no fim: depois do reverb, antes do volume da trilha)
            self.fx_line = FxLine(lambda: self.track().fx_chain, self._open_fx, "")
            self.fx_line.label.hide()
            self.fx_btn = self.fx_line.button
            side.add_proc_extra(self.fx_line)
            self.channel = ChannelStrip(self, accent)
            side.proc.addWidget(self.channel)
        self.cab = CabPanel(EFFECT_BY_KEY["cab"], accent, self)
        side.proc.addWidget(self.cab)
        return side

    def track(self):
        return self.engine.tracks[self.name]

    def _open_fx(self):
        win = self.window()
        if hasattr(win, "open_fx"):
            win.open_fx("track", self.name)

    def _toggle_tuner(self):
        win = self.window()
        if hasattr(win, "toggle_tuner"):
            win.toggle_tuner(self.name)

    def set_compact(self, on):
        """Barra inferior aberta: o EQ/RTA sai da tela (continua disponível em janela)."""
        self.compact = on
        a = self.analyzer
        if a is not None and a.float_win is None:
            a.setVisible(not on)

    def _amp_toggled(self, on):
        self.track().set_param("track", "use_amp", bool(on))
        self.engine.instruments.all_off()
        self.refresh()

    def _track_param(self, key, value):
        self.track().set_param("track", key, value)
        self._update_mute_label()

    def _set_mute(self, on):
        self.track().set_param("track", "mute", bool(on))
        self._update_mute_label()

    def _update_mute_label(self):
        t = self.track()
        v = t.values["track"]
        if not v["on"]:
            txt = "⚠ trilha desligada"
        elif v.get("mute"):
            txt = "⚠ trilha no MUDO"
        elif t.tuner_mute:
            txt = "Afinando: trilha sem som até fechar o afinador"
        elif v["volume"] <= -59.9:
            txt = "⚠ trilha muda (volume no mínimo)"
        else:
            txt = ""
        self.mute_label.setText(txt)
        self.mute_label.setVisible(bool(txt))
        if self.mute_btn is not None:
            self.mute_btn.setText("MUDO" if v.get("mute") else "Mudo")

    def refresh(self):
        v = self.track().values["track"]
        self.enabled.blockSignals(True)
        self.enabled.setChecked(bool(v["on"]))
        self.enabled.blockSignals(False)
        for key, k in self.track_knobs.items():
            k.setValue(v[key])
        if self.mute_btn is not None:
            self.mute_btn.setChecked(bool(v.get("mute")))
        self._update_mute_label()
        self.rig.refresh()
        self.cab.refresh()
        for p in self.panels:
            p.refresh()
        use_amp = v.get("use_amp", True)
        self.rig.setEnabled(use_amp)
        for p in self.pre_panels:
            p.setEnabled(use_amp)
        if self.name == "pads":
            self.amp_check.blockSignals(True)
            self.amp_check.setChecked(use_amp)
            self.amp_check.blockSignals(False)
        if self.analyzer is not None:
            self.analyzer.refresh()

    def update_meters(self):
        pin, pout = self.track().meters()
        if self.name == "pads":          # teclas/bateria que saem direto (sem a trilha)
            pout = max(pout, self.engine.sf_peak)
            self.engine.sf_peak = 0.0
        self.last_meters = (pin, pout)     # a aba Palco mostra os mesmos números (sem ler o motor de novo)
        self.m_in.push(pin)
        self.m_out.push(pout)
        self.clip.push(pin >= CLIP_LEVEL)
        if self.channel is not None and self.isVisible():
            self.channel.sync()
        if self._calib is not None:
            self._calib.append(pin)
            if len(self._calib) >= CALIB_TICKS:
                self._finish_calibration()
        return pout


    # ------------------------------------------------------------------ calibração de ruído
    def _start_calibration(self):
        if not self.engine.running:
            QMessageBox.information(self, "Calibrar ruído", "Ligue o áudio antes de calibrar.")
            return
        self._calib = []
        self.calib_btn.setEnabled(False)
        self.calib_btn.setText("Medindo…")

    def _finish_calibration(self):
        peaks = self._calib[CALIB_SKIP:]
        self._calib = None
        self.calib_btn.setEnabled(True)
        self.calib_btn.setText("Calibrar ruído")
        noise = max(peaks) if peaks else 0.0
        if noise <= 1e-6:
            QMessageBox.information(self, "Calibrar ruído",
                                    "Nenhum sinal na entrada. Confira o canal da trilha em ⚙ Áudio.")
            return
        noise_db = 20 * math.log10(noise)
        thr = round(min(max(noise_db + CALIB_MARGIN_DB, -80.0), -20.0))
        t = self.track()
        t.set_on("denoise", True)
        t.set_param("denoise", "sens", thr)
        t.set_on("gate", True)
        t.set_param("gate", "threshold", thr)
        self.refresh()
        msg = (f"Ruído de entrada medido: {noise_db:.0f} dB (pico).\n"
               f"Gate e Redutor de Ruído ajustados para {thr} dB.")
        if noise_db > -40:
            msg += ("\n\nO ruído está alto. Verifique cabo e captadores, abaixe o ganho de entrada "
                    "do microfone no Windows ou afaste o instrumento do computador/monitor.")
        QMessageBox.information(self, "Calibrar ruído", msg)

    # ------------------------------------------------------------------ presets
    def reload_presets(self, select=None):
        self.preset.blockSignals(True)
        self.preset.clear()
        for n in FACTORY.get(self.name, {}):
            self.preset.addItem(f"★ {n}", ("factory", n))
        for n in storage.list_user_presets(self.name):
            self.preset.addItem(n, ("user", n))
        if select:
            i = find_data(self.preset, select)
            if i >= 0:
                self.preset.setCurrentIndex(i)
        self.preset.blockSignals(False)

    def apply_preset_data(self, data):
        keep_track = dict(self.track().values["track"])     # volume/pan não mudam com preset
        state = {"values": dict(data.get("values", {})), "ir_path": data.get("ir_path")}
        state["values"]["track"] = keep_track
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self.track().load_state(state)
        finally:
            QApplication.restoreOverrideCursor()
        if self.name == "pads" and "synth" in data:
            self.engine.synth.load_state(data["synth"])
        self.refresh()

    def apply_preset_part(self, data, part):
        """Só uma parte do preset: "amp" (amplificador, captura, plugin e gabinete) ou "fx" (pedais)."""
        from ..dsp.track import default_values

        cur = self.track().get_state()
        vals, dv, pv = cur["values"], default_values(), data.get("values", {})
        keys = AMP_PART if part == "amp" else [e for e in vals if e not in AMP_PART + ("track",)]
        for eff in keys:
            v = dict(dv[eff])
            v.update(pv.get(eff, {}))
            vals[eff] = v
        if part == "amp":
            cur["ir_path"] = data.get("ir_path")
        self.apply_preset_data(cur)

    def _load_preset(self, _):
        kind, n = self.preset.currentData()
        data = FACTORY[self.name][n] if kind == "factory" else storage.load_user_preset(self.name, n)
        if data:
            self.apply_preset_data(data)

    def preset_step(self, d):
        n = self.preset.count()
        if n:
            self.preset.setCurrentIndex((self.preset.currentIndex() + d) % n)
            self._load_preset(self.preset.currentIndex())

    def load_preset(self, kind, n):
        i = find_data(self.preset, (kind, n))
        if i >= 0:
            self.preset.setCurrentIndex(i)
            self._load_preset(i)

    def preset_data(self):
        data = self.track().get_state()
        data["values"].pop("track", None)
        if self.name == "pads":
            data["synth"] = self.engine.synth.get_state()
        return data

    def save_preset(self):
        n, ok = QInputDialog.getText(self, "Salvar preset", "Nome do preset:")
        if not ok or not n.strip():
            return None
        return self.save_preset_as(n)

    def save_preset_as(self, name):
        """Salva o som atual (amp e pedais) como preset do usuário, sem perguntar nada (tela remota)."""
        n = (name or "").strip()
        if not n:
            return None
        storage.save_user_preset(self.name, n, self.preset_data())
        self.reload_presets(select=("user", storage._safe(n)))
        return n

    def delete_user_preset(self, n):
        if QMessageBox.question(self, "Excluir preset", f"Excluir o preset “{n}”?") == QMessageBox.Yes:
            storage.delete_user_preset(self.name, n)
            self.reload_presets()
            return True
        return False
