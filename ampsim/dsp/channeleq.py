"""Equalizador de pista (aba Equalizador da barra de baixo): cada camada das teclas e o Master têm um.

Paramétrico em estéreo: corte de graves, prateleira de graves, 6 bandas de pico, prateleira de agudos e corte de
agudos. Os coeficientes são calculados na thread da interface (configure); o callback de áudio só aplica os
biquads, sem alocação. Desligado ou com a curva plana não gasta nada (`active`).
"""
import numpy as np
from numba import njit

from .filters import IDENTITY, biquad
from .kernels import JIT, bq, flush_denormals
from .params import Param

# bandas de pico: (chave, frequência padrão). "mid" é o nome antigo da banda 3 (sessões e presets da 1.6.0).
PEAKS = (("p1", 150.0), ("p2", 300.0), ("mid", 700.0), ("p4", 1500.0), ("p5", 3000.0), ("p6", 6000.0))
N_STAGES = 4 + 2 + len(PEAKS)   # corte grave (2x, 24 dB/oit) + 2 prateleiras + picos + corte agudo (2x)


def _peak_params(n, key, f):
    return (Param(f"{key}_f", f"Banda {n} (freq.)", 40.0, 16000.0, f, "Hz", log=True),
            Param(key, f"Banda {n}", -15.0, 15.0, 0.0, "dB"),
            Param(f"{key}_q", f"Banda {n} (largura)", 0.3, 8.0, 1.0, "Q", log=True))


CH_EQ_PARAMS = (
    Param("lowcut", "Corte de graves", 20.0, 800.0, 20.0, "Hz", log=True),
    Param("low_f", "Graves (freq.)", 30.0, 500.0, 70.0, "Hz", log=True),
    Param("low", "Graves", -15.0, 15.0, 0.0, "dB"),
    *[p for n, (k, f) in enumerate(PEAKS, 1) for p in _peak_params(n, k, f)],
    Param("high_f", "Agudos (freq.)", 1500.0, 16000.0, 11000.0, "Hz", log=True),
    Param("high", "Agudos", -15.0, 15.0, 0.0, "dB"),
    Param("highcut", "Corte de agudos", 1000.0, 20000.0, 20000.0, "Hz", log=True),
)
DEFAULT_CH_EQ = {p.key: p.default for p in CH_EQ_PARAMS}
DEFAULT_CH_EQ["on"] = False
# EQ salvo pela 1.6.0: prateleiras em frequência fixa (o som salvo não muda)
OLD_FIXED_FREQ = {"low": ("low_f", 220.0), "high": ("high_f", 4500.0)}


def clean_ch_eq(d):
    """EQ vindo de arquivo: só as chaves conhecidas, com tipo e faixa válidos; o que faltar fica no padrão."""
    out = dict(DEFAULT_CH_EQ)
    if not isinstance(d, dict):
        return out
    for key, (fkey, f) in OLD_FIXED_FREQ.items():
        if key in d and fkey not in d:
            out[fkey] = f
    for p in CH_EQ_PARAMS:
        v = d.get(p.key)
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v:
            out[p.key] = float(min(max(v, p.lo), p.hi))
    if isinstance(d.get("on"), bool):
        out["on"] = d["on"]
    return out


@njit(**JIT)
def process_eq(buf, n, BQ, Z):
    """buf: [n, 2] estéreo, processado no lugar. BQ/Z: a 1ª metade das linhas é a esquerda, a 2ª a direita."""
    ns = BQ.shape[0] // 2
    for i in range(n):
        l = buf[i, 0]
        r = buf[i, 1]
        for j in range(ns):
            l = bq(l, BQ, Z, j)
            r = bq(r, BQ, Z, j + ns)
        buf[i, 0] = l
        buf[i, 1] = r
    flush_denormals(Z)
    # NaN/inf (arquivo estragado, driver): o estado volta a zero em vez de travar o canal em silêncio
    for j in range(Z.shape[0]):
        if not (abs(Z[j, 0]) < 1e6 and abs(Z[j, 1]) < 1e6):
            Z[j, 0] = 0.0
            Z[j, 1] = 0.0


class ChannelEQ:
    def __init__(self, fs):
        self.fs = fs
        self.BQ = np.zeros((2 * N_STAGES, 5))
        self.Z = np.zeros((2 * N_STAGES, 2))
        self.active = False
        self.configure(DEFAULT_CH_EQ)

    def configure(self, v):
        fs = self.fs
        nyq = fs * 0.45
        lc, hc = v["lowcut"], v["highcut"]
        stages = [
            biquad("hp", fs, lc, q=0.54) if lc > 21.0 else IDENTITY,
            biquad("hp", fs, lc, q=1.31) if lc > 21.0 else IDENTITY,
            biquad("ls", fs, v["low_f"], v["low"], q=0.7) if v["low"] else IDENTITY,
        ]
        for key, _ in PEAKS:
            stages.append(biquad("peak", fs, min(v[f"{key}_f"], nyq), v[key], q=v[f"{key}_q"]) if v[key] else IDENTITY)
        stages += [
            biquad("hs", fs, min(v["high_f"], nyq), v["high"], q=0.7) if v["high"] else IDENTITY,
            biquad("lp", fs, min(hc, nyq), q=0.54) if hc < 19500.0 else IDENTITY,
            biquad("lp", fs, min(hc, nyq), q=1.31) if hc < 19500.0 else IDENTITY,
        ]
        for i, c in enumerate(stages):
            self.BQ[i] = c
            self.BQ[i + N_STAGES] = c
        flat = lc <= 21.0 and hc >= 19500.0 and not (v["low"] or v["high"] or any(v[k] for k, _ in PEAKS))
        active = bool(v.get("on")) and not flat
        if active and not self.active:
            self.Z[:] = 0.0                     # volta a agir: sem resto do som antigo no filtro
        self.active = active

    def process(self, buf, n):
        process_eq(buf, n, self.BQ, self.Z)

    def response(self, freqs):
        """Resposta em dB para desenhar a curva na tela."""
        z = np.exp(-2j * np.pi * np.asarray(freqs) / self.fs)
        h = np.ones_like(z)
        for b0, b1, b2, a1, a2 in self.BQ[:N_STAGES]:
            h *= (b0 + b1 * z + b2 * z * z) / (1.0 + a1 * z + a2 * z * z)
        return 20.0 * np.log10(np.maximum(np.abs(h), 1e-6))
