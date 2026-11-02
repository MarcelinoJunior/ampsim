"""Compressor da saída (o fader "Comp." da mesa): o caráter que a janela "Compressor da saída" ajusta.

O processamento está em kernels.write_output_lim (mix -> compressor -> Master -> limitador). O fader Comp.
é "quanto comprimir" (0 = desligado e o som não muda; 100 = o máximo configurado aqui): o limiar desce de
-10 dBFS até o Limiar daqui e a razão sobe de 1:1 até a Razão daqui conforme o fader.

Os ajustes ficam na sessão (como o fader Comp.: presets, cenas e músicas não levam nem mudam), em
AudioEngine.comp_settings; `apply` grava no estado do limitador (lim) lido pela thread de áudio.
"""
import math

from .kernels import COMP_DETECT_S, _coef
from .params import Param

PARAMS = (
    Param("threshold", "Limiar", -50.0, -10.0, -38.0, "dB"),
    Param("ratio", "Razão", 1.5, 20.0, 6.0, ":1", log=True),
    Param("attack", "Ataque", 1.0, 100.0, 10.0, "ms", log=True),
    Param("release", "Release (volta)", 50.0, 2000.0, 300.0, "ms", log=True),
    Param("knee", "Joelho", 0.0, 18.0, 8.0, "dB"),
    Param("makeup", "Ganho manual", 0.0, 18.0, 0.0, "dB"),
)
PARAM_BY_KEY = {p.key: p for p in PARAMS}
DEFAULTS = dict({p.key: p.default for p in PARAMS}, auto=True)
PRESETS = {
    "Suave": dict(threshold=-30.0, ratio=3.0, attack=20.0, release=450.0, knee=10.0, auto=True, makeup=0.0),
    "Segurar o pedal": dict(DEFAULTS),
    "Forte": dict(threshold=-44.0, ratio=10.0, attack=5.0, release=200.0, knee=6.0, auto=True, makeup=0.0),
}
TIPS = {
    "threshold": "A partir de que volume ele começa a abaixar (com o fader Comp. em 100).\n"
                 "Mais para baixo = comprime mais coisa.",
    "ratio": "Quanto ele abaixa o que passa do limiar (6:1 = cada 6 dB a mais viram 1 dB), com o fader em 100.",
    "attack": "Rapidez para abaixar quando o volume sobe (curto segura os ataques; longo deixa o ataque passar).",
    "release": "Rapidez para o volume voltar quando o som diminui (ex.: ao soltar o pedal).",
    "knee": "Transição suave em volta do limiar (0 = começa de uma vez).",
    "makeup": "Ganho fixo depois de comprimir (com Automática desligada), no máximo do fader Comp.",
}


def clean(d, base=None):
    """Ajustes vindos de fora (sessão, tela): só chaves conhecidas, números válidos dentro da faixa."""
    out = dict(DEFAULTS if base is None else base)
    if not isinstance(d, dict):
        return out
    for k, v in d.items():
        if k == "auto":
            if isinstance(v, bool):
                out[k] = v
            continue
        p = PARAM_BY_KEY.get(k)
        if p is None or isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            continue
        out[k] = float(min(max(v, p.lo), p.hi))
    return out


def apply(lim, s, fs):
    """Grava os ajustes `s` (já limpos) no estado do limitador (ver kernels.limiter_state)."""
    lim[6] = _coef(s["attack"] / 1000.0, fs)
    lim[7] = _coef(s["release"] / 1000.0, fs)
    lim[8] = _coef(COMP_DETECT_S, fs)
    lim[12] = s["threshold"]
    lim[13] = s["ratio"]
    lim[14] = s["knee"]
    lim[15] = -1.0 if s["auto"] else s["makeup"]


def preset_name(s):
    """Nome do preset igual aos ajustes, ou ""."""
    for name, p in PRESETS.items():
        if s["auto"] != p["auto"]:
            continue
        keys = [k for k in p if k != "auto" and not (k == "makeup" and p["auto"])]
        if all(abs(float(s[k]) - float(p[k])) < 0.05 for k in keys):
            return name
    return ""
