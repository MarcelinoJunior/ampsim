"""Afinador de instrumentos (guitarra, violão, baixo, ukulele ou cromático).

Roda na thread da interface, só com a janela do afinador aberta: o motor apenas guarda a entrada num anel
(AudioEngine.tuner_ring). Nada aqui encosta no caminho do áudio, e o detector é outro, não o do Autotune da voz
(dsp/vocal.py): lá a resposta precisa vir em milissegundos e a voz não desce de 70 Hz; aqui dá para esperar um
pouco, em troca de alcançar a 5ª corda do baixo (B0, 31 Hz) e de ler a nota com menos de 1 cent de erro.

Duas etapas:
    1. YIN num sinal reduzido a ~6 kHz acha o período; se um múltiplo dele casa bem melhor na taxa cheia, o período era
       o múltiplo (corda com fundamental fraca, comum em baixo e em captador perto da ponte).
    2. Na taxa cheia, compara o sinal com ele mesmo atrasado 1, 2, 4... períodos: quanto mais períodos, menor o erro
       ao dividir de volta. É isso que dá a precisão de afinador.
"""
import math
from collections import deque

import numpy as np

A4_DEFAULT = 440
A4_MIN, A4_MAX = 430, 450
NOTE_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")

GATE_RMS = 10 ** (-62 / 20)          # abaixo disso (-62 dBFS) é ruído de cabo, não é corda
YIN_LIMIT = 0.13                     # 1º vale abaixo disso é o período
YIN_ACCEPT = 0.35                    # sem vale fundo, o menor vale só vale até aqui
FMIN, FMAX = 27.0, 1400.0            # do B0 um pouco frouxo ao mi agudo na casa 24
ANALYSIS_S = 0.26                    # quanto da entrada recente a análise olha
HOLD_S = 1.2                         # a corda parou de soar: a última leitura fica na tela esse tempo
GOOD_CENTS = 3.0                     # "afinado"

# cordas da mais grave para a mais aguda, exceto o ukulele, na ordem de tocar: G C E A (o G é agudo)
INSTRUMENTS = {
    "Guitarra": (40, 45, 50, 55, 59, 64),
    "Violão": (40, 45, 50, 55, 59, 64),
    "Baixo 4 cordas": (28, 33, 38, 43),
    "Baixo 5 cordas": (23, 28, 33, 38, 43),
    "Ukulele": (67, 60, 64, 69),
    "Cromático": (),
}
TUNINGS = ("Padrão", "½ tom abaixo", "1 tom abaixo", "Drop (grave 1 tom abaixo)")
DEFAULT_INSTRUMENT = {"guitar": "Guitarra", "bass": "Baixo 4 cordas", "vocal": "Violão"}


def tunings_for(instrument):
    """Afinações que fazem sentido no instrumento (cromático não tem cordas; ukulele não tem corda grave)."""
    if not INSTRUMENTS.get(instrument):
        return TUNINGS[:1]
    return TUNINGS[:3] if instrument == "Ukulele" else TUNINGS


def strings_of(instrument, tuning=TUNINGS[0]):
    """Notas MIDI das cordas do instrumento nessa afinação."""
    notes = list(INSTRUMENTS.get(instrument, ()))
    if tuning == TUNINGS[1]:
        notes = [n - 1 for n in notes]
    elif tuning == TUNINGS[2]:
        notes = [n - 2 for n in notes]
    elif tuning == TUNINGS[3] and notes:
        notes[0] -= 2
    return tuple(notes)


def note_name(midi):
    """60 -> "C4"."""
    return f"{NOTE_NAMES[midi % 12]}{midi // 12 - 1}"


def hz_of(midi, a4=A4_DEFAULT):
    return float(a4) * 2.0 ** ((midi - 69) / 12.0)


def search_range(strings, a4=A4_DEFAULT):
    """Faixa do detector: da corda mais grave (uns tons abaixo, para corda frouxa) até FMAX. Faixa estreita acerta
    mais: guitarra não precisa ouvir 30 Hz, e o zumbido da rede fica de fora."""
    if not strings:
        return FMIN, FMAX
    return max(FMIN, hz_of(min(strings), a4) * 0.72), FMAX


def _smooth(x, n):
    """Média móvel de n amostras (corta o que dobraria na redução para ~6 kHz). Sai com len(x) - n + 1 amostras."""
    if n <= 1:
        return x
    c = np.cumsum(np.concatenate(((0.0,), x)))
    return (c[n:] - c[:-n]) / n


def _vertex(a, b, c):
    """Deslocamento do fundo da parábola que passa pelos três pontos."""
    den = a - 2.0 * b + c
    return min(1.0, max(-1.0, 0.5 * (a - c) / den)) if den > 1e-30 else 0.0


def _coarse(s, fsd, fmin, fmax):
    """YIN: período em amostras de `s`, ou 0 se o trecho não tem nota."""
    tmax = int(fsd / fmin) + 2
    tmin = max(2, int(fsd / fmax))
    w = int(max(1.5 * tmax, 0.03 * fsd))
    if len(s) < w + tmax + 2:
        return 0.0
    win = s[-w:]
    if math.sqrt(float(np.mean(win * win))) < GATE_RMS:
        return 0.0
    rows = np.lib.stride_tricks.sliding_window_view(s, w)[::-1][:tmax + 2]
    d = np.sum((rows - win) ** 2, axis=1)
    cum = np.cumsum(d[1:])
    dn = np.ones_like(d)
    dn[1:] = d[1:] * np.arange(1, len(d)) / np.maximum(cum, 1e-20)
    best = -1
    below = np.nonzero(dn[tmin:tmax + 1] < YIN_LIMIT)[0]
    if len(below):
        best = tmin + int(below[0])
        while best < tmax and dn[best + 1] < dn[best]:
            best += 1
    else:
        best = tmin + int(np.argmin(dn[tmin:tmax + 1]))
        if dn[best] > YIN_ACCEPT:
            return 0.0
    if best <= 0 or best + 1 >= len(d):
        return float(max(best, 0))
    return best + _vertex(d[best - 1], d[best], d[best + 1])


def _valley(y, c, r, w):
    """Menor diferença de y contra ele mesmo em atrasos de c - r a c + r (taxa cheia)."""
    a = y[-w:]
    return min(float(np.sum((a - y[-w - lag:-lag]) ** 2)) for lag in range(max(1, c - r), c + r + 1))


def _true_period(y, T, fs, fmin, fmax, r):
    """Confere na taxa cheia o período que veio do sinal reduzido.
    Para menos: T/2 ou T/3 também são período de verdade (o dobro passa à frente em nota aguda, onde o período quase
    nunca é um número inteiro de amostras reduzidas, ou com zumbido da rede somado à corda).
    Para mais: fundamental fraca. T/2 ou T/3 já parecem período, mas no período de verdade a diferença cai bem mais."""
    w = int(0.04 * fs)
    a = y[-w:]
    energy = float(np.sum(a * a))
    floor = 0.04 * energy
    for _ in range(2):
        base = _valley(y, int(round(T)), r, w)
        for m in (3, 2):
            if fs * m / T <= fmax * 1.02 and _valley(y, int(round(T / m)), r, w) <= max(floor, 1.5 * base):
                T /= m
                break
        else:
            break
    base = _valley(y, int(round(T)), r, w)
    if base <= 0.15 * energy:                  # fundamental fraca de verdade deixa muito mais diferença que isso
        return T
    for m in (2, 3):
        if fs / (m * T) < fmin or m * T + m * r + w + 2 > len(y):
            break
        if _valley(y, int(round(m * T)), m * r, w) < 0.5 * base:
            return m * T
    return T


def _refine(y, T, fs, r):
    """Período T (amostras de `y`, taxa cheia) mais exato: o vale da diferença em 1, 2, 4... períodos."""
    # janela de períodos inteiros: com pedaço de período, a corda perdendo volume desloca o vale
    w = int(round(max(1, math.ceil(0.04 * fs / T)) * T))
    longest = min(0.09 * fs, len(y) - w - 8)
    a = y[-w:]
    k = 1
    while k * T + r + 2 <= longest:
        c = int(round(k * T))
        lags = np.arange(c - r - 1, c + r + 2)
        if lags[0] < 1:
            break
        d = np.array([np.sum((a - y[-w - int(lag):-int(lag)]) ** 2) for lag in lags])
        j = int(np.argmin(d))
        if j == 0 or j == len(d) - 1:         # sem vale no meio: a nota está mudando, fica o que já se sabe
            break
        T = (lags[j] + _vertex(d[j - 1], d[j], d[j + 1])) / k
        k *= 2
        r = 3
    return T


def detect(x, fs, fmin=FMIN, fmax=FMAX):
    """Frequência (Hz) da nota nos sinais mais recentes de `x`, ou 0.0 se não houver nota."""
    x = np.asarray(x, dtype=np.float64)
    dec = max(1, int(round(fs / 6000.0)))
    y = _smooth(x, dec)
    s = y[::-dec][::-1]
    T = _coarse(s, fs / dec, fmin, fmax)
    if T <= 0.0:
        return 0.0
    r = dec // 2 + 2
    T = _true_period(y, T * dec, fs, fmin, fmax, r)
    # o ajuste fino ouve só a fundamental: as médias de T/2 e T/3 anulam os harmônicos 2, 3, 4, 6... e quase todo o
    # resto, e os harmônicos de uma corda grossa saem agudos e puxariam a leitura para cima
    T = _refine(_smooth(_smooth(y, max(1, int(T / 2))), max(1, int(T / 3))), T, fs, max(r, int(T * 0.012)))
    return float(fs / T) if T > 0.0 else 0.0


class TunerReader:
    """Leituras seguidas viram uma nota estável: a mediana descarta uma leitura errada isolada (o ataque da palheta,
    um salto de oitava), e a última fica na tela um pouco depois de a corda parar de soar."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.hist = deque(maxlen=5)
        self.midi = None
        self.seen = -1e9

    def push(self, f, a4, now):
        """Leitura nova (0 = sem nota). -> (nota MIDI fracionária ou None, a corda está soando agora)."""
        if f > 0.0:
            self.hist.append(69.0 + 12.0 * math.log2(f / a4))
            m = float(np.median(self.hist))
            near = self.midi is not None and abs(m - self.midi) < 0.5
            self.midi = self.midi + (m - self.midi) * 0.4 if near else m
            self.seen = now
            return self.midi, True
        self.hist.clear()
        if now - self.seen > HOLD_S:
            self.midi = None
        return self.midi, False


def nearest_string(midi, strings):
    """Índice da corda mais perto da nota."""
    return min(range(len(strings)), key=lambda i: abs(midi - strings[i]))


def reading(midi, strings, locked=None):
    """O que mostrar para a nota `midi` (fracionária). locked: corda travada pelo músico (índice) ou None.
    Com cordas, os cents são em relação à corda; no cromático, em relação à nota mais perto."""
    if midi is None:
        return None
    near = int(math.floor(midi + 0.5))
    if strings:
        i = locked if locked is not None and 0 <= locked < len(strings) else nearest_string(midi, strings)
        target = strings[i]
    else:
        i, target = None, near
    return {"midi": midi, "played": note_name(near), "string": i, "target": target, "note": note_name(target),
            "cents": (midi - target) * 100.0}


def advice(cents):
    """O que fazer na tarraxa."""
    if abs(cents) <= GOOD_CENTS:
        return "Afinado"
    return "Apertar" if cents < 0 else "Afrouxar"


def clean_state(d):
    """Ajustes do afinador vindos da sessão: só o que existe."""
    out = {"instrumento": dict(DEFAULT_INSTRUMENT), "afinacao": TUNINGS[0], "a4": A4_DEFAULT, "mudo": True}
    if not isinstance(d, dict):
        return out
    inst = d.get("instrumento")
    if isinstance(inst, dict):
        for k in DEFAULT_INSTRUMENT:
            if isinstance(inst.get(k), str) and inst[k] in INSTRUMENTS:
                out["instrumento"][k] = inst[k]
    if isinstance(d.get("afinacao"), str) and d["afinacao"] in TUNINGS:
        out["afinacao"] = d["afinacao"]
    a4 = d.get("a4")
    if isinstance(a4, int) and not isinstance(a4, bool) and A4_MIN <= a4 <= A4_MAX:
        out["a4"] = a4
    if isinstance(d.get("mudo"), bool):
        out["mudo"] = d["mudo"]
    return out
