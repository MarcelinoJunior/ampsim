"""Trilha Vocal (microfone): cadeia de efeitos de voz, sem amplificador nem gabinete.

    Entrada (ganho, inverter fase, medidor e clip) -> Filtro de graves -> Noise gate -> Autotune
    -> Compressor -> EQ de voz -> De-esser -> [mono -> estéreo] -> (plugins, se "antes") -> Harmonia
    -> Dobra -> Delay -> Reverb -> (plugins, se "no fim") -> Volume/Pan/Mute -> soma na mixagem

Tudo roda no callback de áudio em Numba, sem alocação. Só o Autotune atrasa a voz, e pouco: 1 ms mais
cerca de meio período da nota. Como em dsp/track.py, a thread de interface calcula os valores derivados
(ganhos lineares, coeficientes, tempos em amostras) e grava em VP; os kernels só leem VP/BQ e mexem no
estado (VS, Z e buffers), tudo pré-alocado no VocalChain.

Afinação ao vivo, em três partes:
 - Detector de nota (YIN numa cópia da voz a ~12 kHz): roda sempre que o microfone está ligado, porque o
   afinador da tela usa o resultado mesmo com o Autotune desligado.
 - Autotune: lê a voz de uma linha de atraso curta, numa velocidade um pouco diferente da entrada. Quando o
   atraso sai da faixa, a leitura salta exatamente um período da nota, com uma transição curta: a voz é
   periódica, então o salto não aparece. Som sem nota (o "S", respiração) passa sem mudar de afinação.
 - Harmonia: PSOLA, grãos de dois períodos re-espaçados no período da nota nova. Mantém o timbre da voz
   mesmo em saltos grandes (terça, quinta, oitava), que soariam como "voz de esquilo" na leitura acelerada.

A cadeia de plugins VST3 é a mesma das outras partes do app (audio/vst.py, PluginChain, em
`VocalChain.fx_chain`, salva em get_state()["fx_chain"] como nas trilhas): ela processa o buffer estéreo
KB [n, 2] no ponto escolhido em values["track"]["plug_pos"]. O reverb é o mesmo Freeverb das trilhas (kernels.fx_reverb), alimentado
por um envio com pré-delay e filtros.

Proteção: a saída da trilha continua passando pelo compressor/limitador do Master (write_output_lim).
Um "anti-microfonia" automático (detectar e cortar a frequência que apita) ficou de fora de propósito:
os métodos simples confundem nota cantada sustentada com microfonia e cortam a voz no meio do culto.
"""
import copy
import math

import numpy as np
from numba import njit

from . import layout as Ly
from .filters import IDENTITY, biquad, db, onepole_coef
from .kernels import JIT, flush_denormals, fx_reverb
from .params import EffectDef, Param

TWO_PI = 2.0 * math.pi

# ======================================================================= parâmetros (o que a tela mostra)
HPF_SLOPES = ("Suave (12 dB/oitava)", "Forte (24 dB/oitava)")
COMP_SPEEDS = ("Ataque suave", "Ataque normal", "Ataque rápido")
COMP_TIMES = ((0.010, 0.250), (0.005, 0.140), (0.002, 0.070))      # (ataque, volta) em segundos
DELAY_SYNC = ("Tempo livre (ms)", "BPM: 1/4", "BPM: 1/8", "BPM: 1/8 pontuada", "BPM: 1/4 pontuada",
              "BPM: 1/2")
DELAY_MODES = ("Mono", "Ping-pong")
DELAY_BEATS = (0.0, 1.0, 0.5, 0.75, 1.5, 2.0)
REVERB_TYPES = ("Sala", "Hall", "Placa")
PLUG_POS = ("Antes da harmonia/dobra/delay/reverb", "No fim da cadeia")
NOTE_NAMES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
KEY_CHROMATIC, KEY_FOLLOW_PAD, KEY_FIRST = 0, 1, 2
TUNE_KEYS = ("Sem tom (qualquer nota)", "Seguir o tom do pad") + NOTE_NAMES
TUNE_SCALES = ("Maior", "Menor")
SCALE_STEPS = ((0, 2, 4, 5, 7, 9, 11), (0, 2, 3, 5, 7, 8, 10))
# Harmonia: (nome, voz 1, voz 2), cada voz em (graus da escala, semitons se não houver tom escolhido)
HARMONY_VOICES = (
    ("Terça acima", (2, 4), None),
    ("Terça abaixo", (-2, -3), None),
    ("Quinta acima", (4, 7), None),
    ("Quarta abaixo", (-3, -5), None),
    ("Oitava abaixo", (-7, -12), None),
    ("Terça e quinta acima", (2, 4), (4, 7)),
    ("Terça acima e abaixo", (2, 4), (-2, -3)),
)
PITCH_MIN_HZ, PITCH_MAX_HZ = 70.0, 1100.0
DELAY_MAX_MS = 2000.0
PREDELAY_MAX_MS = 120.0

VOCAL_EFFECTS = (
    EffectDef("tune", "Autotune", (
        Param("key", "Tom", 0, len(TUNE_KEYS) - 1, 0, choices=TUNE_KEYS),
        Param("scale", "Escala", 0, len(TUNE_SCALES) - 1, 0, choices=TUNE_SCALES),
        Param("speed", "Velocidade", 0, 100, 45, "%"),
        Param("amount", "Quantidade", 0, 100, 100, "%"),
        Param("tolerance", "Tolerância", 0, 50, 5, "¢"),
    )),
    EffectDef("harmony", "Harmonia", (
        Param("voices", "Vozes", 0, len(HARMONY_VOICES) - 1, 0, choices=tuple(h[0] for h in HARMONY_VOICES)),
        Param("mix", "Quantidade", 0, 100, 45, "%"),
        Param("width", "Largura", 0, 100, 70, "%"),
    )),
    EffectDef("hpf", "Filtro de graves", (
        Param("freq", "Corte", 60, 200, 100, "Hz", log=True),
        Param("slope", "Inclinação", 0, 1, 1, choices=HPF_SLOPES),
    )),
    EffectDef("gate", "Noise gate", (
        Param("threshold", "Limiar", -80, -20, -52, "dB"),
        Param("range", "Redução", 6, 80, 30, "dB"),
        Param("release", "Volta", 20, 1000, 180, "ms", log=True),
    )),
    EffectDef("comp", "Compressor vocal", (
        Param("amount", "Quantidade", 0, 100, 40, "%"),
        Param("gain", "Ganho extra", -6, 12, 0, "dB"),
        Param("speed", "Velocidade", 0, 2, 1, choices=COMP_SPEEDS),
    )),
    EffectDef("eq", "EQ de voz", (
        Param("low", "Graves", -12, 12, 0, "dB"),
        Param("body", "Corpo", -12, 12, 0, "dB"),
        Param("presence", "Presença", -12, 12, 0, "dB"),
        Param("air", "Brilho", -12, 12, 0, "dB"),
        Param("highcut", "Corte agudo", 3000, 20000, 20000, "Hz", log=True),
    )),
    EffectDef("deess", "De-esser (suaviza o “S”)", (
        Param("amount", "Quantidade", 0, 100, 50, "%"),
        Param("freq", "Frequência", 4000, 10000, 6500, "Hz", log=True),
    )),
    EffectDef("double", "Dobra (doubler)", (
        Param("mix", "Quantidade", 0, 100, 40, "%"),
        Param("width", "Largura", 0, 100, 80, "%"),
    )),
    EffectDef("delay", "Delay", (
        Param("time", "Tempo", 60, 1500, 320, "ms", log=True),
        Param("sync", "No BPM", 0, len(DELAY_SYNC) - 1, 0, choices=DELAY_SYNC),
        Param("feedback", "Repetições", 0, 85, 25, "%"),
        Param("mix", "Mix", 0, 100, 18, "%"),
        Param("ping", "Ping-pong", 0, 1, 0, choices=DELAY_MODES),
    )),
    EffectDef("reverb", "Reverb", (
        Param("type", "Tipo", 0, len(REVERB_TYPES) - 1, 1, choices=REVERB_TYPES),
        Param("size", "Tamanho", 0, 100, 55, "%"),
        Param("predelay", "Pré-delay", 0, PREDELAY_MAX_MS, 20, "ms"),
        Param("mix", "Mix", 0, 100, 20, "%"),
    )),
)
VOCAL_EFFECT_BY_KEY = {e.key: e for e in VOCAL_EFFECTS}

VOCAL_TRACK_PARAMS = (
    Param("input_gain", "Entrada", -24, 36, 0, "dB"),
    Param("volume", "Volume", -60, 12, 0, "dB"),
    Param("pan", "Pan", -100, 100, 0, ""),
)
PLUG_POS_PARAM = Param("plug_pos", "Plugins", 0, 1, 0, choices=PLUG_POS)
TRACK_SWITCHES = ("on", "mute", "phase", "talk")      # booleanos de values["track"]

# ======================================================================= layout dos arrays
# VP: valores derivados (escritos pela interface, lidos pelo áudio)
(P_INGAIN, P_GL, P_GR, P_SMOOTH,
 P_HPF_ON, P_HPF_N,
 P_G_ON, P_G_THR, P_G_CLOSE, P_G_FLOOR, P_G_ATT, P_G_REL, P_G_HOLD, P_G_DET,
 P_C_ON, P_C_THR, P_C_SLOPE, P_C_ATT, P_C_REL, P_C_MAKEUP,
 P_EQ_ON, P_EQ_LP,
 P_DS_ON, P_DS_THR, P_DS_MAX, P_DS_EATT, P_DS_EREL, P_DS_GATT, P_DS_GREL, P_DS_FLOOR,
 P_DB_ON, P_DB_MIX, P_DB_WIDTH, P_DB_BASE1, P_DB_BASE2, P_DB_DEPTH, P_DB_RATE1, P_DB_RATE2,
 P_DL_ON, P_DL_TIME, P_DL_FB, P_DL_MIX, P_DL_DAMP, P_DL_PING,
 P_RV_ON, P_RV_PRE, P_RV_DRY,
 P_PLUG_POS, _P_FREE, P_DS_CW, P_DS_AL, P_C_FAST,
 P_FS, P_D_DEC, P_D_HOP, P_D_W, P_D_TMIN, P_D_TMAX, P_D_ENERGY, P_D_CHUNK,
 P_AT_ON, P_AT_TOL, P_AT_AMT, P_AT_COEF, P_AT_UNV, P_AT_RK, P_AT_FSTEP, P_AT_DMIN, P_AT_XFMIN, P_AT_XFMAX,
 P_CHROM, P_H_ON, P_H_MIX, P_H_WIDTH, P_H_N, P_H_D1, P_H_S1, P_H_D2, P_H_S2, P_H_GK,
 P_TALK, P_TALK_K) = range(82)
VP_SIZE = 96

# VS: estado escalar
(S_GIN, S_GL, S_GR, S_PEAK_IN, S_PEAK_OUT, S_CLIP,
 S_G_ENV, S_G_GAIN, S_G_OPEN, S_G_HOLD,
 S_C_GR, S_C_GRMAX,
 S_DS_EH, S_DS_EF, S_DS_G, S_DS_GMIN,
 S_DB_PH1, S_DB_PH2, S_DB_POS,
 S_DL_POS, S_DL_LPL, S_DL_LPR,
 S_PD_POS, S_BAD,
 S_D_CNT, S_D_POS, S_D_HC,
 S_AT_F0, S_AT_MIDI, S_AT_T, S_AT_NOTE, S_AT_CORR, S_AT_RTGT, S_AT_VOICED, S_AT_UNV, S_AT_JUMP,
 S_AT_W, S_AT_D, S_AT_D2, S_AT_XF, S_AT_XFN, S_AT_R, S_AT_FADE, S_AT_WARM,
 S_H_G, S_H_W, S_H_O, S_H_AGE, S_H_N1, S_H_N2,
 S_TALK, S_AT_HOPS) = range(52)
VS_SIZE = 64

# biquads (BQ/Z)
BQ_HPF1, BQ_HPF2 = 0, 1
BQ_EQ_LOW, BQ_EQ_BODY, BQ_EQ_PRES, BQ_EQ_AIR, BQ_EQ_LP = 2, 3, 4, 5, 6
BQ_DS = 7
BQ_DL_HPL, BQ_DL_HPR = 8, 9
BQ_RV_HP, BQ_RV_LP = 10, 11
BQ_DS_SHELF = 12                # só o estado (Z): os coeficientes do shelf dinâmico são calculados no kernel
BQ_D1, BQ_D2 = 13, 14            # passa-baixas do detector de nota, antes de reduzir a taxa
NBQ = 15

EQ_FREQS = dict(low=150.0, body=400.0, presence=3200.0, air=10000.0)

# reverb por tipo: (sala base, sala extra pelo Tamanho, abafar, largura, corte grave do envio, corte agudo)
REVERB_VOICING = (
    (0.70, 0.17, 0.45, 0.80, 220.0, 7000.0),     # Sala: curta e quente
    (0.80, 0.18, 0.30, 1.00, 180.0, 9000.0),     # Hall: longa e aberta
    (0.78, 0.19, 0.12, 1.00, 300.0, 12000.0),    # Placa: brilhante, sem graves embolando
)


def default_values():
    vals = {e.key: {p.key: p.default for p in e.params} for e in VOCAL_EFFECTS}
    for e in VOCAL_EFFECTS:
        vals[e.key]["on"] = False
    tr = {p.key: p.default for p in VOCAL_TRACK_PARAMS}
    # desligada por padrão: abrir o app (ou uma sessão antiga) não liga o microfone sem querer
    tr.update(on=False, mute=False, phase=False, talk=False, plug_pos=PLUG_POS_PARAM.default)
    vals["track"] = tr
    return vals


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and abs(v) != float("inf")


def clean_values(d):
    """Valores vindos de arquivo (sessão, preset, tela remota): só chaves conhecidas, com tipo e faixa
    válidos, sobre os padrões. Nunca lança exceção."""
    out = default_values()
    if not isinstance(d, dict):
        return out
    groups = [(e.key, e.params) for e in VOCAL_EFFECTS] + [("track", VOCAL_TRACK_PARAMS + (PLUG_POS_PARAM,))]
    for key, params in groups:
        src = d.get(key)
        if not isinstance(src, dict):
            continue
        for p in params:
            v = src.get(p.key)
            if _num(v):
                v = float(min(max(v, p.lo), p.hi))
                out[key][p.key] = float(round(v)) if p.is_choice or p.step else v
        bools = TRACK_SWITCHES if key == "track" else ("on",)
        for b in bools:
            if isinstance(src.get(b), bool):
                out[key][b] = src[b]
    return out


def latency_note(blocksize, fs):
    """Aviso para a aba Vocal quando o buffer da placa deixa a voz no retorno atrasada (ou "")."""
    ms = 1000.0 * blocksize / max(float(fs), 1.0)
    if ms <= 10.7:            # até 512 amostras a 48 kHz
        return ""
    return (f"Buffer da placa em {int(blocksize)} amostras (~{ms:.0f} ms por bloco): quem canta ouve a "
            "própria voz atrasada no retorno. Para o vocal, use 128 ou 256 no ⚙ Áudio.")


def _next_pow2(n):
    return 1 << max(0, int(math.ceil(math.log2(max(n, 1)))))


# ======================================================================= kernels (tempo real)
@njit(**JIT)
def _bq(x, BQ, Z, i):
    y = BQ[i, 0] * x + Z[i, 0]
    Z[i, 0] = BQ[i, 1] * x - BQ[i, 3] * y + Z[i, 1]
    Z[i, 1] = BQ[i, 2] * x - BQ[i, 4] * y
    return y


@njit(**JIT)
def v_input(src, ch, n, x, VP, VS):
    """Ganho de entrada (com rampa) e fase; medidor de pico e indicador de clip."""
    tgt = VP[P_INGAIN]
    c = VP[P_SMOOTH]
    g = VS[S_GIN]
    pk = VS[S_PEAK_IN]
    clip = VS[S_CLIP]
    for i in range(n):
        if g != tgt:
            g += (tgt - g) * c
            if abs(tgt - g) < 1e-7:
                g = tgt
        raw = src[i, ch]
        v = raw * g
        a = abs(v)
        if a > pk:
            pk = a
        if a >= 1.0 or abs(raw) >= 0.999:      # passou do máximo (no app) ou já chegou cortado da placa
            clip = 1.0
        x[i] = v
    VS[S_GIN] = g
    VS[S_PEAK_IN] = pk
    VS[S_CLIP] = clip


@njit(**JIT)
def v_hpf(x, n, VP, BQ, Z):
    two = VP[P_HPF_N] > 1.5
    for i in range(n):
        v = _bq(x[i], BQ, Z, BQ_HPF1)
        if two:
            v = _bq(v, BQ, Z, BQ_HPF2)
        x[i] = v


@njit(**JIT)
def v_gate(x, n, VP, VS):
    """Abre quando o nível RMS passa do limiar; fecha 3 dB abaixo dele depois de um tempo de espera (não
    corta o fim das palavras) e abaixa até a "Redução" (não muta: respiração e fim de frase continuam
    naturais). O detector é a média quadrática (RMS de ~8 ms, subida e descida iguais): o chiado de fundo
    fica no nível RMS dele, sem picos que segurem o gate aberto."""
    thr = VP[P_G_THR]
    close = VP[P_G_CLOSE]
    floor = VP[P_G_FLOOR]
    att = VP[P_G_ATT]
    rel = VP[P_G_REL]
    hold = VP[P_G_HOLD]
    det = VP[P_G_DET]
    env = VS[S_G_ENV]               # média quadrática (comparada com os limiares ao quadrado)
    g = VS[S_G_GAIN]
    is_open = VS[S_G_OPEN]
    hc = VS[S_G_HOLD]
    for i in range(n):
        v = x[i]
        env += (v * v - env) * det
        if env > thr:
            is_open = 1.0
            hc = hold
        elif is_open > 0.5:
            if env < close:
                hc -= 1.0
                if hc <= 0.0:
                    is_open = 0.0
            else:
                hc = hold
        if is_open > 0.5:
            g += (1.0 - g) * att
        else:
            g += (floor - g) * rel
        x[i] *= g
    VS[S_G_ENV] = env if env > 1e-20 else 0.0
    VS[S_G_GAIN] = g
    VS[S_G_OPEN] = is_open
    VS[S_G_HOLD] = hc


@njit(**JIT)
def v_comp(x, n, VP, VS):
    """Compressor de pico no domínio dB (joelho de 6 dB), ganho suavizado com ataque/volta; guarda a maior
    redução desde a última leitura para o medidor."""
    thr = VP[P_C_THR]
    slope = VP[P_C_SLOPE]
    att = VP[P_C_ATT]
    rel = VP[P_C_REL]
    mk = VP[P_C_MAKEUP]
    fast = VP[P_C_FAST]
    knee = 6.0
    half = 3.0
    gr = VS[S_C_GR]
    grmax = VS[S_C_GRMAX]
    for i in range(n):
        v = x[i]
        over = 20.0 * math.log10(abs(v) + 1e-9) - thr
        if over <= -half:
            t = 0.0
        elif over < half:
            k = over + half
            t = slope * k * k / (2.0 * knee)
        else:
            t = slope * over
        if t > gr:
            # pico muito acima (grito, batida no microfone): ataque rápido para não estourar com o ganho
            # de compensação; subidas normais usam o ataque da Velocidade
            gr += (t - gr) * (fast if t - gr > 6.0 else att)
        else:
            gr += (t - gr) * rel
        if gr < 1e-6:
            gr = 0.0
            x[i] = v * mk
        else:
            if gr > grmax:
                grmax = gr
            x[i] = v * math.pow(10.0, -0.05 * gr) * mk
    VS[S_C_GR] = gr
    VS[S_C_GRMAX] = grmax


@njit(**JIT)
def v_eq(x, n, VP, BQ, Z):
    lp = VP[P_EQ_LP] > 0.5
    for i in range(n):
        v = _bq(x[i], BQ, Z, BQ_EQ_LOW)
        v = _bq(v, BQ, Z, BQ_EQ_BODY)
        v = _bq(v, BQ, Z, BQ_EQ_PRES)
        v = _bq(v, BQ, Z, BQ_EQ_AIR)
        if lp:
            v = _bq(v, BQ, Z, BQ_EQ_LP)
        x[i] = v


@njit(**JIT)
def v_deess(x, n, VP, VS, BQ, Z):
    """De-esser: um passa-altas na Frequência só para detectar o "S" (agudos dominando o sinal); quando
    detecta, um shelf de agudos (abaixo da Frequência) abaixa na hora e volta devagar. Vogais e consoantes
    graves passam intactas. Shelf em 0 dB é exatamente o sinal de entrada (b = a)."""
    thr = VP[P_DS_THR]
    mx = VP[P_DS_MAX]
    eatt = VP[P_DS_EATT]
    erel = VP[P_DS_EREL]
    gatt = VP[P_DS_GATT]
    grel = VP[P_DS_GREL]
    floor = VP[P_DS_FLOOR]
    cw = VP[P_DS_CW]
    al = VP[P_DS_AL]
    eh = VS[S_DS_EH]
    ef = VS[S_DS_EF]
    g = VS[S_DS_G]
    gmin = VS[S_DS_GMIN]
    z0 = Z[BQ_DS_SHELF, 0]
    z1 = Z[BQ_DS_SHELF, 1]
    for i in range(n):
        v = x[i]
        h = _bq(v, BQ, Z, BQ_DS)
        ah = abs(h)
        af = abs(v)
        eh += (ah - eh) * (eatt if ah > eh else erel)
        ef += (af - ef) * (eatt if af > ef else erel)
        tgt = 1.0
        if ef > floor:
            r = 20.0 * math.log10((eh + 1e-12) / (ef + 1e-12)) - thr
            if r > 0.0:
                red = r * 2.0
                if red > mx:
                    red = mx
                tgt = math.pow(10.0, -0.05 * red)
        g += (tgt - g) * (gatt if tgt < g else grel)
        if g > 1.0 - 1e-7:
            g = 1.0
            if z0 == 0.0 and z1 == 0.0:
                continue                       # x[i] fica igual (bit a bit)
        if g < gmin:
            gmin = g
        # shelf de agudos (RBJ) com ganho g: A = sqrt(g), sqrt(A) = g ** 0.25
        A = math.sqrt(g)
        sq = 2.0 * math.sqrt(A) * al
        ap = A + 1.0
        am = A - 1.0
        ia0 = 1.0 / (ap - am * cw + sq)
        b0 = A * (ap + am * cw + sq) * ia0
        b1 = -2.0 * A * (am + ap * cw) * ia0
        b2 = A * (ap + am * cw - sq) * ia0
        a1 = 2.0 * (am - ap * cw) * ia0
        a2 = (ap - am * cw - sq) * ia0
        y = b0 * v + z0
        z0 = b1 * v - a1 * y + z1
        z1 = b2 * v - a2 * y
        if g == 1.0 and abs(z0) < 1e-12 and abs(z1) < 1e-12:
            z0 = 0.0
            z1 = 0.0
        x[i] = y
    Z[BQ_DS_SHELF, 0] = z0
    Z[BQ_DS_SHELF, 1] = z1
    VS[S_DS_EH] = eh if eh > 1e-20 else 0.0
    VS[S_DS_EF] = ef if ef > 1e-20 else 0.0
    VS[S_DS_G] = g
    VS[S_DS_GMIN] = gmin


# ----------------------------------------------------------------------- detector de nota
@njit(**JIT)
def _yin(DEC, pos, VP, YS, YD, YR):
    """Período (em amostras do detector) dos sinais mais recentes de DEC, ou 0 se não houver nota.
    YIN: diferença da janela contra ela mesma atrasada, normalizada pela média acumulada."""
    W = int(VP[P_D_W])
    tmin = int(VP[P_D_TMIN])
    tmax = int(VP[P_D_TMAX])
    N = W + tmax + 2
    mask = DEC.shape[0] - 1
    for k in range(N):
        YS[k] = DEC[(pos - N + k) & mask]
    base = N - W
    energy = 0.0
    for j in range(W):
        v = YS[base + j]
        energy += v * v
    if energy < VP[P_D_ENERGY]:
        return 0.0
    YD[0] = 1.0
    YR[0] = 0.0
    total = 0.0
    for tau in range(1, tmax + 2):
        d = 0.0
        for j in range(W):
            e = YS[base + j] - YS[base + j - tau]
            d += e * e
        total += d
        YR[tau] = d
        YD[tau] = d * tau / total if total > 1e-20 else 1.0
    best = -1
    t = tmin
    while t <= tmax:
        if YD[t] < 0.15:
            while t < tmax and YD[t + 1] < YD[t]:
                t += 1
            best = t
            break
        t += 1
    if best < 0:                                # nada abaixo do limiar: o mínimo global, se for razoável
        lowest = 0.3
        for t in range(tmin, tmax + 1):
            if YD[t] < lowest:
                lowest = YD[t]
                best = t
        if best < 0:
            return 0.0
    a, b, c = YR[best - 1], YR[best], YR[best + 1]      # o vale da diferença sem normalizar é o mais exato
    den = a - 2.0 * b + c
    shift = 0.5 * (a - c) / den if den > 1e-12 else 0.0
    if shift > 1.0:
        shift = 1.0
    elif shift < -1.0:
        shift = -1.0
    return best + shift


@njit(**JIT)
def _nearest_note(midi, NOTES):
    """Nota permitida mais próxima de `midi` (fracionário)."""
    base = int(math.floor(midi + 0.5))
    bestn = base
    bestd = 1e9
    for k in range(base - 7, base + 8):
        if NOTES[k % 12] > 0.5:
            dist = abs(midi - k)
            if dist < bestd:
                bestd = dist
                bestn = k
    return bestn


@njit(**JIT)
def _pitch_update(per, VP, VS, NOTES):
    """Uma estimativa nova do detector: nota cantada, nota alvo e correção que o Autotune vai aplicar."""
    corr = VS[S_AT_CORR]
    if per > 0.0:
        midi = 69.0 + 12.0 * math.log2(VP[P_FS] / per / 440.0)
        # um salto grande isolado costuma ser erro de oitava: só vale se repetir na estimativa seguinte
        if VS[S_AT_F0] > 0.0 and abs(midi - VS[S_AT_MIDI]) > 5.0 and VS[S_AT_JUMP] < 1.0:
            VS[S_AT_JUMP] += 1.0
            return
        VS[S_AT_JUMP] = 0.0
        VS[S_AT_UNV] = 0.0
        VS[S_AT_VOICED] = 1.0
        VS[S_AT_F0] = VP[P_FS] / per
        VS[S_AT_MIDI] = midi
        VS[S_AT_T] = per
        near = _nearest_note(midi, NOTES)
        cur = int(VS[S_AT_NOTE])
        if cur <= 0:
            VS[S_AT_HOPS] = 0.0
        VS[S_AT_HOPS] += 1.0
        # no ataque (~40 ms) a leitura ainda vem misturada com o silêncio de antes: o alvo acompanha. Depois,
        # histerese: troca só 15 cents depois do meio do caminho, e um vibrato largo não muda a nota
        if VS[S_AT_HOPS] <= 10.0 or NOTES[cur % 12] < 0.5 or abs(midi - near) + 0.3 < abs(midi - cur):
            cur = near
        VS[S_AT_NOTE] = cur
        err = cur - midi
        if abs(err) * 100.0 <= VP[P_AT_TOL]:
            err = 0.0
        err *= VP[P_AT_AMT]
        corr += (err - corr) * VP[P_AT_COEF]
    else:
        VS[S_AT_VOICED] = 0.0
        VS[S_AT_UNV] += 1.0
        corr *= VP[P_AT_UNV]                    # sem nota, a correção some aos poucos
        if abs(corr) < 1e-4:
            corr = 0.0
        if VS[S_AT_UNV] > 30.0:                 # ~120 ms: o afinador apaga
            VS[S_AT_F0] = 0.0
        if VS[S_AT_UNV] > 100.0:                # ~400 ms: a frase acabou, a próxima nota escolhe o alvo de novo
            VS[S_AT_NOTE] = 0.0
    VS[S_AT_CORR] = corr
    VS[S_AT_RTGT] = math.pow(2.0, corr / 12.0)


@njit(**JIT)
def v_detect(x, a, b, VP, VS, BQ, Z, DEC, YS, YD, YR, NOTES):
    dec = int(VP[P_D_DEC])
    hop = int(VP[P_D_HOP])
    cnt = int(VS[S_D_CNT])
    pos = int(VS[S_D_POS])
    hc = int(VS[S_D_HC])
    mask = DEC.shape[0] - 1
    for i in range(a, b):
        y = _bq(_bq(x[i], BQ, Z, BQ_D1), BQ, Z, BQ_D2)
        cnt += 1
        if cnt >= dec:
            cnt = 0
            DEC[pos] = y
            pos = (pos + 1) & mask
            hc += 1
            if hc >= hop:
                hc = 0
                _pitch_update(_yin(DEC, pos, VP, YS, YD, YR) * dec, VP, VS, NOTES)
    VS[S_D_CNT] = cnt
    VS[S_D_POS] = pos
    VS[S_D_HC] = hc


# ----------------------------------------------------------------------- autotune
@njit(**JIT)
def _hermite(buf, mask, pos):
    il = int(math.floor(pos))
    fr = pos - il
    xm = buf[(il - 1) & mask]
    x0 = buf[il & mask]
    x1 = buf[(il + 1) & mask]
    x2 = buf[(il + 2) & mask]
    c1 = 0.5 * (x1 - xm)
    c2 = xm - 2.5 * x0 + 2.0 * x1 - 0.5 * x2
    c3 = 0.5 * (x2 - xm) + 1.5 * (x0 - x1)
    return ((c3 * fr + c2) * fr + c1) * fr + x0


@njit(**JIT)
def _best_jump(TB, mask, w, d, T, sign, dmin):
    """Atraso novo a um período de `d` (para mais ou para menos) em que a voz mais se parece com a atual:
    o período do detector é uma estimativa, e aqui a emenda cai no ponto certo da onda."""
    L = int(T)
    if L > 96:
        L = 96
    lo = int(T * 0.9)
    hi = int(T * 1.1) + 1
    if lo < 1:
        lo = 1
    d0 = int(d + 0.5)
    best = -1.0
    bestv = 1e30
    for J in range(lo, hi + 1):
        nd = d0 + sign * J
        if nd < dmin:
            continue
        v = 0.0
        for k in range(L):
            v += abs(TB[(w - d0 - k) & mask] - TB[(w - nd - k) & mask])
        if v < bestv:
            bestv = v
            best = float(J)
    return d + sign * best if best > 0.0 else -1.0


@njit(**JIT)
def v_tune(x, a, b, VP, VS, TB):
    """Correção da afinação. Sem pedal (ou no modo fala), depois da rampa, x fica intacto."""
    on = VP[P_AT_ON] > 0.5
    fade = VS[S_AT_FADE]
    if not on and fade <= 0.0:
        VS[S_AT_R] = 1.0
        return
    mask = TB.shape[0] - 1
    w = int(VS[S_AT_W])
    d = VS[S_AT_D]
    d2 = VS[S_AT_D2]
    xf = VS[S_AT_XF]
    xfn = VS[S_AT_XFN]
    r = VS[S_AT_R]
    warm = VS[S_AT_WARM]
    rt = VS[S_AT_RTGT] if on else 1.0
    rk = VP[P_AT_RK]
    fstep = VP[P_AT_FSTEP]
    T = VS[S_AT_T]
    dmin = VP[P_AT_DMIN]
    dmax = float(TB.shape[0] - 8)
    voiced = VS[S_AT_VOICED] > 0.5
    for i in range(a, b):
        v = x[i]
        TB[w] = v
        if fade <= 0.0 and warm <= 0.0:
            if not on:                          # a rampa de saída acabou neste pedaço: daqui em diante é a entrada
                r = 1.0
                w = (w + 1) & mask
                continue
            d = dmin + 0.5 * T                  # ligou agora: enche a linha de atraso antes de entrar
            d2 = d
            xf = 0.0
            r = 1.0
            warm = d + 4.0
        if warm > 0.0:
            warm -= 1.0
            w = (w + 1) & mask
            if warm <= 0.0:
                fade = fstep
            continue
        r += (rt - r) * rk
        d += 1.0 - r
        wet = _hermite(TB, mask, w - d)
        if xf > 0.0:
            d2 += 1.0 - r
            t = xf / xfn                        # 1 -> 0: quanto ainda vem da leitura antiga
            t = t * t * (3.0 - 2.0 * t)
            wet = wet * (1.0 - t) + _hermite(TB, mask, w - d2) * t
            xf -= 1.0
        elif voiced or d < dmin:
            nd = -1.0
            if d < dmin:
                nd = _best_jump(TB, mask, w, d, T, 1, dmin)
            elif d > dmin + 1.15 * T + 2.0:
                nd = _best_jump(TB, mask, w, d, T, -1, dmin)
            if nd >= dmin and nd < dmax:
                d2 = d
                d = nd
                xfn = 0.5 * T
                if xfn < VP[P_AT_XFMIN]:
                    xfn = VP[P_AT_XFMIN]
                elif xfn > VP[P_AT_XFMAX]:
                    xfn = VP[P_AT_XFMAX]
                xf = xfn
        if on:
            if fade < 1.0:
                fade += fstep
                if fade > 1.0:
                    fade = 1.0
        else:
            fade -= fstep
            if fade < 0.0:
                fade = 0.0
        x[i] = v + (wet - v) * fade
        w = (w + 1) & mask
    VS[S_AT_W] = w
    VS[S_AT_D] = d
    VS[S_AT_D2] = d2
    VS[S_AT_XF] = xf
    VS[S_AT_XFN] = xfn
    VS[S_AT_R] = r
    VS[S_AT_FADE] = fade
    VS[S_AT_WARM] = warm


@njit(**JIT)
def v_pitch(x, n, VP, VS, BQ, Z, NOTES, DEC, YS, YD, YR, TB):
    """Detector e Autotune em pedaços curtos: a correção acompanha o detector mesmo em blocos grandes."""
    step = int(VP[P_D_CHUNK])
    a = 0
    while a < n:
        b = a + step
        if b > n:
            b = n
        v_detect(x, a, b, VP, VS, BQ, Z, DEC, YS, YD, YR, NOTES)
        v_tune(x, a, b, VP, VS, TB)
        a = b


@njit(**JIT)
def v_pre(src, ch, n, VP, VS, BQ, Z, X, KB, NOTES, DEC, YS, YD, YR, TB):
    """Parte mono: entrada -> filtro de graves -> gate -> autotune -> compressor -> EQ -> de-esser -> KB (L = R)."""
    v_input(src, ch, n, X, VP, VS)
    if VP[P_HPF_ON] > 0.5:
        v_hpf(X, n, VP, BQ, Z)
    if VP[P_G_ON] > 0.5:
        v_gate(X, n, VP, VS)
    v_pitch(X, n, VP, VS, BQ, Z, NOTES, DEC, YS, YD, YR, TB)
    if VP[P_C_ON] > 0.5:
        v_comp(X, n, VP, VS)
    if VP[P_EQ_ON] > 0.5:
        v_eq(X, n, VP, BQ, Z)
    if VP[P_DS_ON] > 0.5:
        v_deess(X, n, VP, VS, BQ, Z)
    for i in range(n):
        KB[i, 0] = X[i]
        KB[i, 1] = X[i]


@njit(**JIT)
def _frac_read(buf, mask, pos_f):
    il = int(math.floor(pos_f))
    fr = pos_f - il
    return buf[il & mask] * (1.0 - fr) + buf[(il + 1) & mask] * fr


# ----------------------------------------------------------------------- harmonia
@njit(**JIT)
def _harmony_ratio(note, steps, semis, VP, NOTES):
    """Razão de frequência da voz: `steps` graus da escala a partir de `note` (`semis` semitons sem tom)."""
    if VP[P_CHROM] > 0.5:
        return math.pow(2.0, semis / 12.0)
    k = note
    s = 1 if steps > 0 else -1
    left = abs(steps)
    while left > 0:
        k += s
        if NOTES[k % 12] > 0.5:
            left -= 1
    return math.pow(2.0, (k - note) / 12.0)


@njit(**JIT)
def _grain(OB, v, omask, o, HB, hmask, start, L, HN, gain):
    """Soma um grão de L amostras (janela de Hann), lido de HB a partir de `start`, na saída da voz `v`."""
    scale = (HN.shape[0] - 1.0) / L
    il = int(math.floor(start))
    fr = start - il
    for j in range(L):
        s = HB[(il + j) & hmask] * (1.0 - fr) + HB[(il + j + 1) & hmask] * fr
        OB[v, (o + j) & omask] += s * HN[int(j * scale)] * gain


@njit(**JIT)
def v_harmony(KB, n, VP, VS, NOTES, HB, OB, HN):
    """Vozes de harmonia (PSOLA). Som sem nota não vira harmonia: as vozes somem no "S" e na respiração."""
    on = VP[P_H_ON] > 0.5
    g = VS[S_H_G]
    if not on and g <= 0.0:
        return
    note = int(VS[S_AT_NOTE])
    voiced = on and VP[P_TALK] > 0.5 and VS[S_AT_VOICED] > 0.5 and note > 0
    tgt = 1.0 if voiced else 0.0
    gk = VP[P_H_GK]
    r1 = 1.0
    r2 = 1.0
    two = VP[P_H_N] > 1.5
    if voiced:
        r1 = _harmony_ratio(note, int(VP[P_H_D1]), VP[P_H_S1], VP, NOTES)
        if two:
            r2 = _harmony_ratio(note, int(VP[P_H_D2]), VP[P_H_S2], VP, NOTES)
    T = VS[S_AT_T] / VS[S_AT_R]                 # período da voz que entra aqui (já afinada)
    if T < 8.0:
        T = 8.0
    L = int(2.0 * T)
    hmask = HB.shape[0] - 1
    omask = OB.shape[1] - 1
    w = int(VS[S_H_W])
    o = int(VS[S_H_O])
    age = VS[S_H_AGE]
    n1 = VS[S_H_N1]
    n2 = VS[S_H_N2]
    mix = VP[P_H_MIX]
    width = VP[P_H_WIDTH] if two else 0.0
    near = 0.5 * (1.0 + width) * mix
    far = 0.5 * (1.0 - width) * mix
    for i in range(n):
        HB[w] = (KB[i, 0] + KB[i, 1]) * 0.5
        age += 1.0
        while age >= 2.0 * T + 3.0:             # a marca de análise anda de período em período
            age -= T
        while age < T + 3.0:                    # o grão inteiro precisa já ter entrado no buffer
            age += T
        if voiced:
            n1 -= 1.0
            if n1 <= 0.0:
                if n1 < -1.0:
                    n1 = 0.0
                _grain(OB, 0, omask, o, HB, hmask, w - age - T - n1, L, HN, 1.0 / r1)
                n1 += T / r1
            if two:
                n2 -= 1.0
                if n2 <= 0.0:
                    if n2 < -1.0:
                        n2 = 0.0
                    _grain(OB, 1, omask, o, HB, hmask, w - age - T - n2, L, HN, 1.0 / r2)
                    n2 += T / r2
        g += (tgt - g) * gk
        if tgt == 0.0 and g < 1e-4:
            g = 0.0
        a = OB[0, o]
        b = OB[1, o]
        OB[0, o] = 0.0
        OB[1, o] = 0.0
        if two:
            KB[i, 0] += (a * near + b * far) * g
            KB[i, 1] += (a * far + b * near) * g
        else:
            KB[i, 0] += a * mix * g
            KB[i, 1] += a * mix * g
        w = (w + 1) & hmask
        o = (o + 1) & omask
    VS[S_H_G] = g
    VS[S_H_W] = w
    VS[S_H_O] = o
    VS[S_H_AGE] = age
    VS[S_H_N1] = n1
    VS[S_H_N2] = n2


@njit(**JIT)
def v_double(KB, n, VP, VS, DBB, TG):
    """Duas cópias da voz com atraso curto (12 e 19 ms) que oscila devagar (pequena variação de afinação
    e tempo, como uma segunda tomada), abertas para os lados conforme a Largura."""
    mix = VP[P_DB_MIX]
    width = VP[P_DB_WIDTH]
    b1 = VP[P_DB_BASE1]
    b2 = VP[P_DB_BASE2]
    dep = VP[P_DB_DEPTH]
    r1 = VP[P_DB_RATE1]
    r2 = VP[P_DB_RATE2]
    near = 0.5 * (1.0 + width) * mix
    far = 0.5 * (1.0 - width) * mix
    mask = DBB.shape[0] - 1
    ph1 = VS[S_DB_PH1]
    ph2 = VS[S_DB_PH2]
    pos = int(VS[S_DB_POS])
    for i in range(n):
        m = (KB[i, 0] + KB[i, 1]) * 0.5
        DBB[pos] = m
        d1 = b1 + dep * (0.5 + 0.5 * math.sin(TWO_PI * ph1))
        d2 = b2 + dep * (0.5 + 0.5 * math.sin(TWO_PI * ph2))
        a = _frac_read(DBB, mask, pos - d1)
        b = _frac_read(DBB, mask, pos - d2)
        KB[i, 0] += (a * near + b * far) * TG[i]
        KB[i, 1] += (a * far + b * near) * TG[i]
        pos = (pos + 1) & mask
        ph1 += r1
        if ph1 >= 1.0:
            ph1 -= 1.0
        ph2 += r2
        if ph2 >= 1.0:
            ph2 -= 1.0
    VS[S_DB_PH1] = ph1
    VS[S_DB_PH2] = ph2
    VS[S_DB_POS] = pos


@njit(**JIT)
def v_delay(KB, n, VP, VS, BQ, Z, DLB, TG):
    """Delay com as repetições mais escuras e sem graves (ficam atrás da voz). Ping-pong opcional. No modo
    fala a voz para de entrar (TG), e as repetições que já estavam no ar terminam sozinhas."""
    size = DLB.shape[1]
    mask = size - 1
    t = int(VP[P_DL_TIME])
    if t >= size:
        t = size - 1
    if t < 1:
        t = 1
    fb = VP[P_DL_FB]
    mix = VP[P_DL_MIX]
    damp = VP[P_DL_DAMP]
    ping = VP[P_DL_PING] > 0.5
    pos = int(VS[S_DL_POS])
    lpl = VS[S_DL_LPL]
    lpr = VS[S_DL_LPR]
    for i in range(n):
        rd = (pos - t) & mask
        lpl += (DLB[0, rd] - lpl) * damp
        lpr += (DLB[1, rd] - lpr) * damp
        el = _bq(lpl, BQ, Z, BQ_DL_HPL)
        er = _bq(lpr, BQ, Z, BQ_DL_HPR)
        m = (KB[i, 0] + KB[i, 1]) * 0.5 * TG[i]
        if ping:
            DLB[0, pos] = m + er * fb
            DLB[1, pos] = el * fb
        else:
            DLB[0, pos] = m + el * fb
            DLB[1, pos] = m + er * fb
        KB[i, 0] += el * mix
        KB[i, 1] += er * mix
        pos = (pos + 1) & mask
    VS[S_DL_POS] = pos
    VS[S_DL_LPL] = lpl if abs(lpl) > 1e-15 else 0.0
    VS[S_DL_LPR] = lpr if abs(lpr) > 1e-15 else 0.0


@njit(**JIT)
def v_reverb(KB, n, VP, VS, BQ, Z, PDB, RW, RVD, RVB, RVOFF, RVLEN, RVPOS, RVFS, TG):
    """Envio (pré-delay + corte de graves/agudos) -> Freeverb do app (só o molhado) -> soma na voz."""
    mask = PDB.shape[0] - 1
    pre = int(VP[P_RV_PRE])
    if pre > mask:
        pre = mask
    pos = int(VS[S_PD_POS])
    L = RW[0]
    R = RW[1]
    for i in range(n):
        PDB[pos] = (KB[i, 0] + KB[i, 1]) * 0.5 * TG[i]
        s = PDB[(pos - pre) & mask]
        s = _bq(s, BQ, Z, BQ_RV_HP)
        s = _bq(s, BQ, Z, BQ_RV_LP)
        L[i] = s
        R[i] = s
        pos = (pos + 1) & mask
    VS[S_PD_POS] = pos
    fx_reverb(L, R, n, RVD, RVB, RVOFF, RVLEN, RVPOS, RVFS)
    dry = VP[P_RV_DRY]
    for i in range(n):
        dr = 1.0 + (dry - 1.0) * TG[i]          # no modo fala a voz seca volta ao nível cheio
        KB[i, 0] = KB[i, 0] * dr + L[i]
        KB[i, 1] = KB[i, 1] * dr + R[i]


@njit(**JIT)
def v_ambient(n, VP, VS, BQ, Z, KB, DBB, DLB, PDB, RW, RVD, RVB, RVOFF, RVLEN, RVPOS, RVFS, NOTES, HB, OB, HN, TG):
    """Parte estéreo: harmonia -> dobra -> delay -> reverb. TG é a rampa do modo fala (1 = normal)."""
    g = VS[S_TALK]
    tgt = VP[P_TALK]
    k = VP[P_TALK_K]
    for i in range(n):
        g += (tgt - g) * k
        TG[i] = g
    VS[S_TALK] = tgt if abs(tgt - g) < 1e-6 else g
    v_harmony(KB, n, VP, VS, NOTES, HB, OB, HN)
    if VP[P_DB_ON] > 0.5:
        v_double(KB, n, VP, VS, DBB, TG)
    if VP[P_DL_ON] > 0.5:
        v_delay(KB, n, VP, VS, BQ, Z, DLB, TG)
    if VP[P_RV_ON] > 0.5:
        v_reverb(KB, n, VP, VS, BQ, Z, PDB, RW, RVD, RVB, RVOFF, RVLEN, RVPOS, RVFS, TG)


@njit(**JIT)
def v_out(n, mix, VP, VS, Z, KB):
    """Volume/pan/mute (com rampa, sem estalo) e soma na mixagem. Amostra inválida (NaN/inf de um
    plugin, por exemplo) vira silêncio e marca S_BAD para o estado ser zerado no próximo bloco."""
    tl = VP[P_GL]
    tr = VP[P_GR]
    c = VP[P_SMOOTH]
    gl = VS[S_GL]
    gr = VS[S_GR]
    pk = VS[S_PEAK_OUT]
    bad = False
    for i in range(n):
        if gl != tl:
            gl += (tl - gl) * c
            if abs(tl - gl) < 1e-7:
                gl = tl
        if gr != tr:
            gr += (tr - gr) * c
            if abs(tr - gr) < 1e-7:
                gr = tr
        l = KB[i, 0] * gl
        r = KB[i, 1] * gr
        if not (abs(l) < 1e6 and abs(r) < 1e6):
            l = 0.0
            r = 0.0
            bad = True
        mix[i, 0] += l
        mix[i, 1] += r
        a = max(abs(l), abs(r))
        if a > pk:
            pk = a
    VS[S_GL] = gl
    VS[S_GR] = gr
    VS[S_PEAK_OUT] = pk
    if bad:
        VS[S_BAD] = 1.0
    flush_denormals(Z)


@njit(**JIT)
def process_vocal(src, ch, n, mix, VP, VS, BQ, Z, X, KB, DBB, DLB, PDB, RW, RVD, RVB, RVOFF, RVLEN, RVPOS,
                  RVFS, NOTES, DEC, YS, YD, YR, TB, HB, OB, HN, TG):
    """Cadeia inteira numa chamada (sem plugins na trilha)."""
    v_pre(src, ch, n, VP, VS, BQ, Z, X, KB, NOTES, DEC, YS, YD, YR, TB)
    v_ambient(n, VP, VS, BQ, Z, KB, DBB, DLB, PDB, RW, RVD, RVB, RVOFF, RVLEN, RVPOS, RVFS, NOTES, HB, OB, HN, TG)
    v_out(n, mix, VP, VS, Z, KB)


# ======================================================================= estado da trilha
class VocalChain:
    """Trilha Vocal: valores dos controles (values), arrays de DSP e a ponte para a thread de áudio.

    Mesma interface pública do TrackDSP onde faz sentido (values["track"], set_param, set_on, get_state,
    load_state, meters, reset_dsp_state), para a mesa, a tela remota e a sessão tratarem as trilhas igual.
    """

    def __init__(self, fs=48000.0, max_block=Ly.MAX_BLOCK):
        self.fs = float(fs)
        self.max_block = int(max_block)
        self.values = default_values()
        self.bpm = 120.0
        self.pad_root = None                    # tom do pad contínuo (0-11), para "Seguir o tom do pad"
        self.tuner_mute = False                 # o afinador está aberto neste canal (não vai para a sessão)
        from ..audio.vst import PluginChain
        self.fx_chain = PluginChain(self.fs, self.max_block, "Vocal")     # cadeia FX (plugins VST3)

        fs = self.fs
        self.VP = np.zeros(VP_SIZE)
        self.VS = np.zeros(VS_SIZE)
        self.BQ = np.zeros((NBQ, 5))
        self.BQ[:] = IDENTITY
        self.Z = np.zeros((NBQ, 2))
        self.X = np.zeros(self.max_block)
        self.KB = np.zeros((self.max_block, 2))
        self.RW = np.zeros((2, self.max_block))
        self.DBB = np.zeros(_next_pow2(int(0.035 * fs) + 4))
        self.DLB = np.zeros((2, _next_pow2(int(DELAY_MAX_MS / 1000.0 * fs) + 2)))
        self.PDB = np.zeros(_next_pow2(int(PREDELAY_MAX_MS / 1000.0 * fs) + 2))
        # reverb: mesmas linhas do Freeverb das trilhas (dsp/track.py)
        scale = fs / 44100.0
        lens = []
        for side in range(2):
            lens += [max(1, int((t + Ly.RV_STEREO_SPREAD * side) * scale)) for t in Ly.RV_COMB_TUNING]
        for side in range(2):
            lens += [max(1, int((t + Ly.RV_STEREO_SPREAD * side) * scale)) for t in Ly.RV_AP_TUNING]
        self.RVLEN = np.array(lens, dtype=np.int64)
        self.RVOFF = np.concatenate(([0], np.cumsum(self.RVLEN)[:-1])).astype(np.int64)
        self.RVB = np.zeros(int(self.RVLEN.sum()))
        self.RVPOS = np.zeros(Ly.RV_UNITS, dtype=np.int64)
        self.RVFS = np.zeros(2 * Ly.RV_COMBS)
        self.RVD = np.zeros(Ly.D_SIZE)          # parâmetros do fx_reverb (índices RV_* do layout)
        # afinação: detector a ~12 kHz, linha de atraso do Autotune, entrada e saída da Harmonia
        dec = max(1, int(round(fs / 12000.0)))
        fd = fs / dec
        self._det = (dec, max(8, int(0.004 * fd)), int(0.020 * fd), int(fd / PITCH_MAX_HZ), int(fd / PITCH_MIN_HZ))
        n_det = self._det[2] + self._det[4] + 2
        self.NOTES = np.ones(12)
        self.DEC = np.zeros(_next_pow2(n_det + self._det[1] + 2))
        self.YS = np.zeros(n_det + 2)
        self.YD = np.zeros(self._det[4] + 3)
        self.YR = np.zeros(self._det[4] + 3)
        period = fs / PITCH_MIN_HZ
        self.TB = np.zeros(_next_pow2(int(2.5 * period) + 16))
        self.HB = np.zeros(_next_pow2(int(3.5 * period) + 16))
        self.OB = np.zeros((2, _next_pow2(int(2.2 * period) + 16)))
        self.HN = 0.5 - 0.5 * np.cos(2.0 * np.pi * np.arange(2048) / 2047.0)
        self.TG = np.ones(self.max_block)
        self.pre_arrays = (self.VP, self.VS, self.BQ, self.Z, self.X, self.KB, self.NOTES, self.DEC, self.YS, self.YD,
                           self.YR, self.TB)
        self.amb_arrays = (self.VP, self.VS, self.BQ, self.Z, self.KB, self.DBB, self.DLB, self.PDB, self.RW,
                           self.RVD, self.RVB, self.RVOFF, self.RVLEN, self.RVPOS, self.RVFS, self.NOTES, self.HB,
                           self.OB, self.HN, self.TG)
        self.out_arrays = (self.VP, self.VS, self.Z, self.KB)
        self.arrays = (self.VP, self.VS, self.BQ, self.Z, self.X, self.KB, self.DBB, self.DLB, self.PDB,
                       self.RW, self.RVD, self.RVB, self.RVOFF, self.RVLEN, self.RVPOS, self.RVFS, self.NOTES,
                       self.DEC, self.YS, self.YD, self.YR, self.TB, self.HB, self.OB, self.HN, self.TG)
        self.reset_dsp_state()
        self.update_all()
        self._snap_gains()

    # ------------------------------------------------------------------ API pública
    @property
    def on(self):
        return bool(self.values["track"]["on"])

    @property
    def running(self):
        """O motor chama process(): ligada, ou ainda terminando a rampa de desligar."""
        return self.on or self.VS[S_GL] != 0.0 or self.VS[S_GR] != 0.0

    def set_param(self, effect, key, value):
        if effect == "track" and key in TRACK_SWITCHES:
            self.set_switch(key, value)
            return
        self.values[effect][key] = value
        self._update(effect)

    def set_on(self, effect, on):
        if effect == "track":
            self.set_switch("on", on)
            return
        was = self.values[effect]["on"]
        self.values[effect]["on"] = bool(on)
        if on and not was:
            self._reset_effect(effect)        # religar sem a cauda/estado antigo
        self._update(effect)

    def set_switch(self, key, value):
        """Liga/desliga da trilha, mute e inverter fase (com rampa no áudio)."""
        value = bool(value)
        tr = self.values["track"]
        if key == "on" and value and not tr["on"] and not self.running:
            self.reset_dsp_state()            # parada de verdade: religa sem a cauda antiga
        tr[key] = value
        self._update("track")
        if key == "talk":
            self._update("tune")

    def set_tuner_mute(self, on):
        """Silêncio enquanto o afinador está aberto neste canal (violão no microfone, por exemplo)."""
        self.tuner_mute = bool(on)
        self._update("track")

    def set_pad_root(self, root):
        """Tom do pad contínuo (0-11), ou None se ele não está tocando ou está mudando com os acordes."""
        if root != self.pad_root:
            self.pad_root = root
            self._update("tune")

    def set_bpm(self, bpm):
        self.bpm = float(bpm)
        if int(round(self.values["delay"]["sync"])):
            self._update("delay")

    def get_state(self):
        return {"values": copy.deepcopy(self.values), "fx_chain": self.fx_chain.to_list()}

    def load_state(self, state):
        """Sessão/preset completo. Chaves desconhecidas e valores fora da faixa são ignorados/corrigidos.
        Sem "fx_chain" (preset sem plugins, sessão antiga): a trilha fica sem plugins, como no TrackDSP."""
        state = state if isinstance(state, dict) else {}
        was_running = self.running
        old = self.values
        self.values = clean_values(state.get("values", {}))
        if not was_running:
            self.reset_dsp_state()
        else:
            for e in VOCAL_EFFECTS:           # efeito que liga agora começa sem estado antigo
                if self.values[e.key]["on"] and not old[e.key]["on"]:
                    self._reset_effect(e.key)
        self.fx_chain.apply(state.get("fx_chain", []))
        self.update_all()

    def apply_preset(self, preset):
        """Preset de voz (efeitos e plugins): mantém liga/desliga, volume e ganho de entrada, e também o tom do
        Autotune: o tom é da música, não do timbre, e trocar de preset não pode desafinar a voz no meio dela."""
        preset = preset if isinstance(preset, dict) else {}
        vals = dict(preset.get("values", {})) if isinstance(preset.get("values"), dict) else {}
        vals["track"] = copy.deepcopy(self.values["track"])
        tune = dict(vals["tune"]) if isinstance(vals.get("tune"), dict) else {}
        tune["key"] = self.values["tune"]["key"]
        tune["scale"] = self.values["tune"]["scale"]
        vals["tune"] = tune
        self.load_state({"values": vals, "fx_chain": preset.get("fx_chain", [])})

    def meters(self):
        """Lê e zera os picos (entrada, saída) desde a última leitura (mesmo formato do TrackDSP)."""
        VS = self.VS
        pin, pout = float(VS[S_PEAK_IN]), float(VS[S_PEAK_OUT])
        VS[S_PEAK_IN] = 0.0
        VS[S_PEAK_OUT] = 0.0
        return pin, pout

    def dyn_meters(self):
        """Lê e zera (redução do compressor em dB, redução do de-esser em dB, gate aberto, clip)."""
        VS = self.VS
        gr = float(VS[S_C_GRMAX]) if self.values["comp"]["on"] else 0.0
        gmin = float(VS[S_DS_GMIN])
        ds = -20.0 * math.log10(gmin) if 0.0 < gmin < 1.0 and self.values["deess"]["on"] else 0.0
        gate_open = (not self.values["gate"]["on"]) or VS[S_G_OPEN] > 0.5
        clip = VS[S_CLIP] > 0.5
        VS[S_C_GRMAX] = 0.0
        VS[S_DS_GMIN] = 1.0
        VS[S_CLIP] = 0.0
        return gr, ds, bool(gate_open), bool(clip)

    def tuner(self):
        """Afinador: None sem nota, ou dict com a nota cantada, os cents (-50 a 50) e a nota alvo."""
        VS = self.VS
        if VS[S_AT_F0] <= 0.0:
            return None
        midi = float(VS[S_AT_MIDI])
        near = int(math.floor(midi + 0.5))
        target = int(VS[S_AT_NOTE])
        return {"hz": float(VS[S_AT_F0]), "note": note_name(near), "cents": (midi - near) * 100.0,
                "target": note_name(target) if target > 0 else ""}

    def tune_active(self):
        return bool(self.VP[P_AT_ON] > 0.5)

    def tune_latency_ms(self):
        """Atraso da voz causado pelo Autotune agora (0 com ele desligado)."""
        if self.VP[P_AT_ON] < 0.5 and self.VS[S_AT_FADE] <= 0.0:
            return 0.0
        return 1000.0 * float(self.VS[S_AT_D]) / self.fs

    def tune_key_text(self):
        """Nome do tom em uso, como o Autotune entende agora."""
        root = self._tune_root()
        if root is None:
            return "qualquer nota"
        return f"{NOTE_NAMES[root]} {TUNE_SCALES[int(round(self.values['tune']['scale']))].lower()}"

    def reset_dsp_state(self):
        """Zera filtros, envelopes e linhas de atraso (stream parado ou trilha parada)."""
        for a in (self.Z, self.X, self.KB, self.RW, self.DBB, self.DLB, self.PDB, self.RVB, self.RVFS,
                  self.DEC, self.TB, self.HB, self.OB):
            a[:] = 0.0
        self.RVPOS[:] = 0
        VS = self.VS
        keep = VS[S_GIN], VS[S_GL], VS[S_GR]
        VS[:] = 0.0
        VS[S_GIN], VS[S_GL], VS[S_GR] = keep
        VS[S_G_GAIN] = 1.0
        VS[S_G_OPEN] = 1.0
        VS[S_DS_G] = 1.0
        VS[S_DS_GMIN] = 1.0
        VS[S_DB_PH2] = 0.37
        VS[S_AT_T] = 0.005 * self.fs
        VS[S_AT_D] = 0.003 * self.fs
        VS[S_AT_D2] = VS[S_AT_D]
        VS[S_AT_R] = 1.0
        VS[S_AT_RTGT] = 1.0
        VS[S_AT_XFN] = 1.0
        VS[S_TALK] = 0.0 if self.values["track"].get("talk") else 1.0

    def _reset_effect(self, effect):
        VS, Z = self.VS, self.Z
        if effect == "hpf":
            Z[BQ_HPF1:BQ_HPF2 + 1] = 0.0
        elif effect == "gate":
            VS[S_G_ENV] = 0.0
            VS[S_G_GAIN] = 1.0
            VS[S_G_OPEN] = 1.0
            VS[S_G_HOLD] = 0.0
        elif effect == "comp":
            VS[S_C_GR] = 0.0
        elif effect == "eq":
            Z[BQ_EQ_LOW:BQ_EQ_LP + 1] = 0.0
        elif effect == "deess":
            Z[BQ_DS] = 0.0
            Z[BQ_DS_SHELF] = 0.0
            VS[S_DS_EH] = VS[S_DS_EF] = 0.0
            VS[S_DS_G] = 1.0
        elif effect == "harmony":
            self.HB[:] = 0.0
            self.OB[:] = 0.0
            VS[S_H_AGE] = VS[S_H_N1] = VS[S_H_N2] = 0.0
        elif effect == "double":
            self.DBB[:] = 0.0
        elif effect == "delay":
            self.DLB[:] = 0.0
            Z[BQ_DL_HPL:BQ_DL_HPR + 1] = 0.0
            VS[S_DL_LPL] = VS[S_DL_LPR] = 0.0
        elif effect == "reverb":
            self.PDB[:] = 0.0
            self.RVB[:] = 0.0
            self.RVFS[:] = 0.0
            Z[BQ_RV_HP:BQ_RV_LP + 1] = 0.0

    def _snap_gains(self):
        """Ganhos já no valor final (sem rampa): construção e testes."""
        self.VS[S_GIN] = self.VP[P_INGAIN]
        self.VS[S_GL] = self.VP[P_GL]
        self.VS[S_GR] = self.VP[P_GR]

    # ------------------------------------------------------------------ áudio (tempo real)
    def process(self, src, ch, n, mix):
        """Thread de áudio: canal `ch` de src [n, canais] (float32 do driver) -> soma estéreo em mix."""
        mb = self.max_block
        if n > mb:                            # nunca escrever além dos buffers (os kernels não conferem)
            for i in range(0, n, mb):
                m = min(mb, n - i)
                self.process(src[i:i + m], ch, m, mix[i:i + m])
            return
        if self.VS[S_BAD] > 0.5:
            self._recover()
        plug = self.fx_chain
        if not (plug.slots and plug.active):
            process_vocal(src, ch, n, mix, *self.arrays)
            return
        v_pre(src, ch, n, *self.pre_arrays)
        end = self.VP[P_PLUG_POS] > 0.5
        if not end:
            plug.process(self.KB, n)
        v_ambient(n, *self.amb_arrays)
        if end:
            plug.process(self.KB, n)
        v_out(n, mix, *self.out_arrays)

    def _recover(self):
        """Depois de uma amostra inválida: zera o estado (sem alocar) para o som voltar no próximo bloco."""
        for a in (self.Z, self.X, self.KB, self.RW, self.DBB, self.DLB, self.PDB, self.RVB, self.RVFS,
                  self.DEC, self.TB, self.HB, self.OB):
            a[:] = 0.0
        VS = self.VS
        for k in (S_G_ENV, S_C_GR, S_DS_EH, S_DS_EF, S_DL_LPL, S_DL_LPR, S_BAD, S_H_G, S_AT_F0, S_AT_MIDI,
                  S_AT_NOTE, S_AT_CORR, S_AT_VOICED, S_AT_XF, S_AT_FADE, S_AT_WARM):
            VS[k] = 0.0
        VS[S_DS_G] = 1.0
        VS[S_AT_R] = 1.0
        VS[S_AT_RTGT] = 1.0

    def render(self, x, block=256):
        """Offline (testes/ferramentas): processa o sinal mono x e devolve a saída estéreo [len(x), 2]."""
        x = np.asarray(x, dtype=np.float32).reshape(-1, 1)
        n = len(x)
        out = np.zeros((n, 2))
        mix = np.zeros((self.max_block, 2))
        for i in range(0, n, block):
            m = min(block, n - i)
            mix[:m] = 0.0
            self.process(x[i:i + m], 0, m, mix)
            out[i:i + m] = mix[:m]
        return out

    # ------------------------------------------------------------------ curva (para a tela)
    def response(self, freqs):
        """Resposta em dB do filtro de graves + EQ de voz (os que estão ligados)."""
        z = np.exp(-2j * np.pi * np.asarray(freqs, dtype=float) / self.fs)
        h = np.ones_like(z)
        slots = []
        if self.values["hpf"]["on"]:
            slots += [BQ_HPF1] + ([BQ_HPF2] if self.VP[P_HPF_N] > 1.5 else [])
        if self.values["eq"]["on"]:
            slots += [BQ_EQ_LOW, BQ_EQ_BODY, BQ_EQ_PRES, BQ_EQ_AIR] + ([BQ_EQ_LP] if self.VP[P_EQ_LP] > 0.5 else [])
        for s in slots:
            b0, b1, b2, a1, a2 = self.BQ[s]
            h *= (b0 + b1 * z + b2 * z * z) / (1.0 + a1 * z + a2 * z * z)
        return 20.0 * np.log10(np.maximum(np.abs(h), 1e-9))

    # ------------------------------------------------------------------ cálculo de coeficientes
    def update_all(self):
        for e in VOCAL_EFFECTS:
            self._update(e.key)
        self._update("track")

    def _update(self, effect):
        v = self.values[effect]
        if effect != "track":
            self.VP[_ON_SLOT[effect]] = 1.0 if v["on"] else 0.0
        getattr(self, "_upd_" + effect)(v, self.VP, self.fs)

    def _upd_track(self, v, VP, fs):
        VP[P_SMOOTH] = onepole_coef(fs, 0.015)
        VP[P_INGAIN] = db(v["input_gain"]) * (-1.0 if v["phase"] else 1.0)
        live = v["on"] and not v["mute"] and not self.tuner_mute
        vol = db(v["volume"]) if v["volume"] > -59.9 and live else 0.0
        pan = float(v["pan"])
        if pan == 0.0:
            pl = pr = 1.0                     # centro exato: com tudo desligado a saída é a entrada
        else:
            p = (pan + 100.0) / 200.0 * (math.pi / 2)
            pl, pr = math.cos(p) * math.sqrt(2), math.sin(p) * math.sqrt(2)
        VP[P_GL] = vol * pl
        VP[P_GR] = vol * pr
        VP[P_PLUG_POS] = float(round(v.get("plug_pos", 0)))
        VP[P_TALK] = 0.0 if v.get("talk") else 1.0
        VP[P_TALK_K] = onepole_coef(fs, 0.05)

    def _tune_root(self):
        """Tom em uso (0-11), ou None para aceitar qualquer nota."""
        k = int(round(self.values["tune"]["key"]))
        if k == KEY_CHROMATIC:
            return None
        return self.pad_root if k == KEY_FOLLOW_PAD else k - KEY_FIRST

    def _upd_tune(self, v, VP, fs):
        dec, hop, win, tmin, tmax = self._det
        VP[P_FS] = fs
        VP[P_D_DEC] = dec
        VP[P_D_HOP] = hop
        VP[P_D_W] = win
        VP[P_D_TMIN] = max(2, tmin)
        VP[P_D_TMAX] = tmax
        VP[P_D_ENERGY] = win * db(-55.0) ** 2           # abaixo disso (RMS) não procura nota
        VP[P_D_CHUNK] = hop * dec
        self.BQ[BQ_D1] = biquad("lp", fs, 3000.0, q=0.5412)
        self.BQ[BQ_D2] = biquad("lp", fs, 3000.0, q=1.3066)
        hop_s = hop * dec / fs
        tau = 0.25 * (0.002 / 0.25) ** (v["speed"] / 100.0)     # 250 ms (natural) a 2 ms (efeito robótico)
        VP[P_AT_COEF] = 1.0 if v["speed"] >= 99.5 else 1.0 - math.exp(-hop_s / tau)
        VP[P_AT_UNV] = math.exp(-hop_s / 0.03)
        VP[P_AT_TOL] = v["tolerance"]
        VP[P_AT_AMT] = v["amount"] / 100.0
        VP[P_AT_RK] = onepole_coef(fs, 0.002)
        VP[P_AT_FSTEP] = 1.0 / (0.010 * fs)             # entra e sai em 10 ms, sem estalo
        VP[P_AT_DMIN] = 0.001 * fs + 4.0
        VP[P_AT_XFMIN] = 0.001 * fs
        VP[P_AT_XFMAX] = 0.004 * fs
        VP[P_AT_ON] = 1.0 if v["on"] and not self.values["track"].get("talk") else 0.0
        root = self._tune_root()
        VP[P_CHROM] = 1.0 if root is None else 0.0
        if root is None:
            self.NOTES[:] = 1.0
        else:
            allowed = np.zeros(12)
            for step in SCALE_STEPS[int(round(v["scale"]))]:
                allowed[(root + step) % 12] = 1.0
            self.NOTES[:] = allowed

    def _upd_harmony(self, v, VP, fs):
        _name, one, two = HARMONY_VOICES[int(round(v["voices"]))]
        VP[P_H_D1], VP[P_H_S1] = one
        VP[P_H_N] = 1.0
        if two is not None:
            VP[P_H_D2], VP[P_H_S2] = two
            VP[P_H_N] = 2.0
        VP[P_H_MIX] = 0.8 * v["mix"] / 100.0
        VP[P_H_WIDTH] = v["width"] / 100.0
        VP[P_H_GK] = onepole_coef(fs, 0.02)

    def _upd_hpf(self, v, VP, fs):
        f = v["freq"]
        if int(round(v["slope"])):            # Butterworth de 4ª ordem
            self.BQ[BQ_HPF1] = biquad("hp", fs, f, q=0.5412)
            self.BQ[BQ_HPF2] = biquad("hp", fs, f, q=1.3066)
            VP[P_HPF_N] = 2.0
        else:
            self.BQ[BQ_HPF1] = biquad("hp", fs, f, q=0.7071)
            self.BQ[BQ_HPF2] = IDENTITY
            VP[P_HPF_N] = 1.0

    def _upd_gate(self, v, VP, fs):
        thr = db(v["threshold"])
        VP[P_G_THR] = thr * thr                         # o detector trabalha com a média quadrática
        VP[P_G_CLOSE] = thr * thr * 0.5                 # fecha 3 dB abaixo do limiar
        VP[P_G_FLOOR] = db(-v["range"])
        VP[P_G_ATT] = onepole_coef(fs, 0.002)
        VP[P_G_REL] = onepole_coef(fs, v["release"] / 1000.0)
        VP[P_G_HOLD] = 0.08 * fs
        VP[P_G_DET] = 1.0 - math.exp(-1.0 / (0.008 * fs))

    def _upd_comp(self, v, VP, fs):
        amt = v["amount"] / 100.0
        thr = -8.0 - 27.0 * amt                       # -8 .. -35 dBFS
        ratio = 1.5 + 4.5 * amt                       # 1,5:1 .. 6:1
        slope = 1.0 - 1.0 / ratio
        att, rel = COMP_TIMES[int(round(v["speed"]))]
        VP[P_C_THR] = thr
        VP[P_C_SLOPE] = slope
        VP[P_C_ATT] = 1.0 - math.exp(-1.0 / (att * fs))
        VP[P_C_REL] = 1.0 - math.exp(-1.0 / (rel * fs))
        VP[P_C_FAST] = 1.0 - math.exp(-1.0 / (0.0004 * fs))
        # compensação automática: um pico de voz a -12 dBFS sai no mesmo nível (as partes baixas sobem)
        auto = max(0.0, -12.0 - thr) * slope
        VP[P_C_MAKEUP] = db(auto + v["gain"])

    def auto_makeup_db(self):
        return 20.0 * math.log10(self.VP[P_C_MAKEUP]) - self.values["comp"]["gain"]

    def _upd_eq(self, v, VP, fs):
        self.BQ[BQ_EQ_LOW] = biquad("ls", fs, EQ_FREQS["low"], v["low"], q=0.7)
        self.BQ[BQ_EQ_BODY] = biquad("peak", fs, EQ_FREQS["body"], v["body"], q=0.9)
        self.BQ[BQ_EQ_PRES] = biquad("peak", fs, EQ_FREQS["presence"], v["presence"], q=0.9)
        self.BQ[BQ_EQ_AIR] = biquad("hs", fs, EQ_FREQS["air"], v["air"], q=0.7)
        hc = v["highcut"]
        VP[P_EQ_LP] = 1.0 if hc < 19500.0 else 0.0
        self.BQ[BQ_EQ_LP] = biquad("lp", fs, hc, q=0.7071) if hc < 19500.0 else IDENTITY

    def _upd_deess(self, v, VP, fs):
        amt = v["amount"] / 100.0
        self.BQ[BQ_DS] = biquad("hp", fs, v["freq"], q=0.7071)
        VP[P_DS_THR] = -4.0 - 12.0 * amt              # agudos a menos de 4..16 dB do sinal todo = "S"
        VP[P_DS_MAX] = 3.0 + 12.0 * amt               # até 3..15 dB de redução nos agudos
        VP[P_DS_EATT] = 1.0 - math.exp(-1.0 / (0.0005 * fs))
        VP[P_DS_EREL] = 1.0 - math.exp(-1.0 / (0.030 * fs))
        VP[P_DS_GATT] = 1.0 - math.exp(-1.0 / (0.001 * fs))
        VP[P_DS_GREL] = 1.0 - math.exp(-1.0 / (0.050 * fs))
        VP[P_DS_FLOOR] = db(-60.0)
        w = 2.0 * math.pi * min(0.75 * v["freq"], 0.45 * fs) / fs     # shelf um pouco abaixo do "S"
        VP[P_DS_CW] = math.cos(w)
        VP[P_DS_AL] = math.sin(w) / (2.0 * 0.7)

    def _upd_double(self, v, VP, fs):
        VP[P_DB_MIX] = 0.8 * v["mix"] / 100.0
        VP[P_DB_WIDTH] = v["width"] / 100.0
        VP[P_DB_BASE1] = 0.012 * fs
        VP[P_DB_BASE2] = 0.019 * fs
        VP[P_DB_DEPTH] = 0.0015 * fs
        VP[P_DB_RATE1] = 0.31 / fs
        VP[P_DB_RATE2] = 0.43 / fs

    def delay_ms(self):
        v = self.values["delay"]
        beats = DELAY_BEATS[int(round(v["sync"]))]
        ms = 60000.0 / max(self.bpm, 30.0) * beats if beats else v["time"]
        return min(ms, DELAY_MAX_MS)

    def _upd_delay(self, v, VP, fs):
        VP[P_DL_TIME] = self.delay_ms() / 1000.0 * fs
        VP[P_DL_FB] = v["feedback"] / 100.0
        VP[P_DL_MIX] = v["mix"] / 100.0
        VP[P_DL_DAMP] = 1.0 - math.exp(-2.0 * math.pi * 5000.0 / fs)
        VP[P_DL_PING] = float(round(v["ping"]))
        hp = biquad("hp", fs, 180.0, q=0.7071)
        self.BQ[BQ_DL_HPL] = hp
        self.BQ[BQ_DL_HPR] = hp

    def _upd_reverb(self, v, VP, fs):
        base, extra, damp, width, lo, hi = REVERB_VOICING[int(round(v["type"]))]
        mix = v["mix"] / 100.0
        D = self.RVD
        D[Ly.RV_FB] = min(base + extra * v["size"] / 100.0, 0.985)
        D[Ly.RV_DAMP] = damp
        D[Ly.RV_WET] = mix * 1.2
        D[Ly.RV_DRY] = 0.0                      # o fx_reverb devolve só o molhado; o seco fica em KB
        D[Ly.RV_WIDTH] = width
        VP[P_RV_DRY] = 1.0 - 0.3 * mix
        VP[P_RV_PRE] = min(v["predelay"], PREDELAY_MAX_MS) / 1000.0 * fs
        self.BQ[BQ_RV_HP] = biquad("hp", fs, lo, q=0.7071)
        self.BQ[BQ_RV_LP] = biquad("lp", fs, min(hi, 0.45 * fs), q=0.7071)


_ON_SLOT = dict(hpf=P_HPF_ON, gate=P_G_ON, comp=P_C_ON, eq=P_EQ_ON, deess=P_DS_ON, double=P_DB_ON,
                delay=P_DL_ON, reverb=P_RV_ON, tune=P_AT_ON, harmony=P_H_ON)


def note_name(midi):
    """Nome da nota MIDI, como A3 (69 é A4)."""
    midi = int(midi)
    return f"{NOTE_NAMES[midi % 12]}{midi // 12 - 1}"


class _NoPlugins:
    active = False
    slots = ()


def warmup(fs=48000.0):
    """Compila (ou carrega do cache) os kernels da trilha Vocal antes de abrir o stream."""

    class _Fake:
        active = True
        slots = (1,)

        @staticmethod
        def process(KB, n):
            pass

    v = VocalChain(fs, 64)
    for e in VOCAL_EFFECTS:
        v.set_on(e.key, True)
    v.set_switch("on", True)
    src = np.full((64, 2), 0.1, dtype=np.float32)
    mix = np.zeros((64, 2))
    v.process(src, 0, 64, mix)
    v.fx_chain = _Fake()
    v.process(src, 1, 64, mix)
    # voz sintética até o detector achar a nota e o Autotune e a Harmonia entrarem de verdade
    v.fx_chain = _NoPlugins
    t = np.arange(64 * 40) / fs
    voice = (0.2 * np.sin(2.0 * np.pi * 220.0 * t)).astype(np.float32).reshape(-1, 1)
    for i in range(0, len(voice), 64):
        v.process(voice[i:i + 64], 0, 64, mix)
