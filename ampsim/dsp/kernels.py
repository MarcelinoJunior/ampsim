"""Kernels de DSP em tempo real, compilados para código nativo com Numba.

Tudo aqui roda dentro do callback de áudio: sem alocação, sem objetos Python.
A cadeia de cada trilha é:

    Gate -> Compressor -> Overdrive(4x) -> Amp(4x) -> Gabinete -> EQ
         -> [mono->estéreo] -> Chorus -> Delay -> Reverb -> Volume/Pan
"""
import math

import numpy as np
from numba import njit

from .layout import (
    A_BIAS, A_BLEND, A_G1, A_G2, A_G3, A_HEAD, A_ON, A_OUT, A_PDRIVE, A_SAG, A_SAGCOEF, A_STAGES,
    BQ_A_BASS, BQ_A_DEPTH, BQ_A_DI, BQ_A_HPF, BQ_A_INTER1, BQ_A_INTER2, BQ_A_MID, BQ_A_PRES,
    BQ_A_TREB, BQ_CAB, BQ_EQ, BQ_NR_HPF, BQ_NR_HUM, BQ_NR_LPF, BQ_OD_HPF, BQ_OD_TONE,
    C_ATT, C_MAKEUP, C_ON, C_REL, C_SLOPE, C_THR_DB,
    CAB_GAIN, CAB_IRLEN, CAB_MODE, CAB_NBQ, CAB_ON,
    CH_BASE, CH_DEPTH, CH_MIX, CH_ON, CH_RATE, CHORUS_BUF,
    DL_DAMP, DL_FB, DL_MIX, DL_ON, DL_PING, DL_TIME,
    EQ_BANDS, EQ_LEVEL, EQ_ON,
    EV_ALL_OFF, EV_BEND, EV_MOD, EV_NOTE_OFF, EV_NOTE_ON, EV_SUSTAIN,
    G_ATT, G_DET, G_ON, G_REL, G_THR,
    IR_BUF, MAX_VOICES,
    NR_ATT, NR_DYN, NR_FMAX, NR_FMIN, NR_HPF, NR_HUM, NR_LPF, NR_ON, NR_REL, NR_THR,
    O_DRIVE, O_LEVEL, O_ON, OS_PHASE, OS_TAPS, OVERSAMPLE,
    RV_APS, RV_COMBS, RV_DAMP, RV_DRY, RV_FB, RV_ON, RV_WET, RV_WIDTH,
    S_CH_PHASE, S_CH_POS, S_COMP_ENV, S_DL_LEN, S_DL_LP_L, S_DL_LP_R, S_DL_POS,
    S_GATE_ENV, S_GATE_GAIN, S_GATE_OPEN, S_IR_POS, S_OSD0, S_OSD1, S_OSU0, S_OSU1,
    S_NR_ENV, S_NR_IC1, S_NR_IC2, S_PEAK_IN, S_PEAK_OUT, S_SAG, S_VOL_L, S_VOL_R, S_VOL_SET,
    SS_AGE, SS_BEND, SS_LFO, SS_MOD, SS_PRESTART, SS_PULSE, SS_SUSTAIN, SS_XF, SS_XFMUL, SS_XFOCT,
    SY_AATT, SY_ADEC, SY_AREL, SY_ASUS, SY_BEND_RANGE, SY_CUTOFF, SY_DETUNE, SY_FATT,
    SY_FDEC, SY_FENV, SY_FREL, SY_FSUS, SY_KEYTRK, SY_LFODEPTH, SY_LFORATE, SY_MIX2,
    SY_PULSE_DEPTH, SY_PULSE_FILT, SY_PULSE_RATE, SY_PULSE_RETRIG, SY_PULSE_SHAPE,
    SY_RESO, SY_SEMI2, SY_SUB, SY_VELSENS, SY_VOL, SY_WAVE1, SY_WAVE2,
    T_AMP, T_INGAIN, T_PANL, T_PANR, T_SMOOTH, T_VOL,
    V_ACTIVE, V_AGE, V_ELEVEL, V_ESTAGE, V_FLEVEL, V_FREQ, V_FSTAGE, V_GATE, V_HELD,
    V_IC1, V_IC2, V_NOTE, V_PH1, V_PH2, V_PHS, V_VEL,
)

# nogil=True de propósito: o callback chama ~10 kernels por bloco e cada retomada do GIL espera a
# thread de UI (repintar o instrumento leva ~9 ms). Segurando o GIL o bloco todo, a espera é uma só.
JIT = dict(cache=True, fastmath=True, nogil=False, error_model="numpy")
TWO_PI = 2.0 * math.pi


# ======================================================================= utilitários
@njit(**JIT)
def bq(x, BQ, Z, i):
    """Biquad Transposed Direct Form II."""
    y = BQ[i, 0] * x + Z[i, 0]
    Z[i, 0] = BQ[i, 1] * x - BQ[i, 3] * y + Z[i, 1]
    Z[i, 1] = BQ[i, 2] * x - BQ[i, 4] * y
    return y


@njit(**JIT)
def flush_denormals(Z):
    for i in range(Z.shape[0]):
        for j in range(Z.shape[1]):
            if -1e-15 < Z[i, j] < 1e-15:
                Z[i, j] = 0.0


@njit(**JIT)
def peak_stereo(B, n):
    """Pico de um buffer estéreo (medidor de entrada dos canais Pad contínuo/Pads)."""
    p = 0.0
    for i in range(n):
        a = max(abs(B[i, 0]), abs(B[i, 1]))
        if a > p:
            p = a
    return p


@njit(**JIT)
def peak_inputs(A, n, PEAK):
    """Pico de cada canal da placa (A: entrada do driver, n amostras) guardado em PEAK (o maior desde a
    última leitura): medidores "Entrada 1, 2…" da aba Palco, com CLIP."""
    nc = min(A.shape[1], PEAK.shape[0])
    for c in range(nc):
        p = PEAK[c]
        for i in range(n):
            a = abs(A[i, c])
            if a > p:
                p = a
        PEAK[c] = p


@njit(**JIT)
def sum_inputs(A, n, OUT):
    """Entrada "1+2": a média dos canais 1 e 2 da placa em OUT[:, 0] (mesinhas como a Q-12 mandam o
    instrumento pelos dois lados quando o pan está no meio)."""
    for i in range(n):
        OUT[i, 0] = (A[i, 0] + A[i, 1]) * 0.5


@njit(**JIT)
def clip_asym(x, bias, tbias):
    # tanh com polarização: gera harmônicos pares como um estágio valvulado
    return math.tanh(x + bias) - tbias


@njit(**JIT)
def upsample_block(x, n, h, buf, ST, si, u):
    pos = int(ST[si])
    for i in range(n):
        pos -= 1
        if pos < 0:
            pos = OS_PHASE - 1
        buf[pos] = x[i]
        buf[pos + OS_PHASE] = x[i]
        for k in range(OVERSAMPLE):
            acc = 0.0
            for j in range(OS_PHASE):
                acc += h[j * OVERSAMPLE + k] * buf[pos + j]
            u[i * OVERSAMPLE + k] = acc * OVERSAMPLE
    ST[si] = pos


@njit(**JIT)
def downsample_block(u, n, h, buf, ST, si, y):
    pos = int(ST[si])
    for i in range(n):
        for k in range(OVERSAMPLE):
            pos -= 1
            if pos < 0:
                pos = OS_TAPS - 1
            v = u[i * OVERSAMPLE + k]
            buf[pos] = v
            buf[pos + OS_TAPS] = v
        acc = 0.0
        for j in range(OS_TAPS):
            acc += h[j] * buf[pos + j]
        y[i] = acc
    ST[si] = pos


# ======================================================================= efeitos (mono)
@njit(**JIT)
def fx_denoise(x, n, D, BQ, Z, ST):
    """Corte grave, notches da rede elétrica (hum) e corte agudo fixos, mais um passa-baixa
    dinâmico (anti-chiado) que fecha os agudos quando o sinal cai abaixo do limiar."""
    hum = int(D[NR_HUM])
    hpf = D[NR_HPF] > 0.5
    lpf = D[NR_LPF] > 0.5
    amt = D[NR_DYN]
    thr = D[NR_THR]
    att = D[NR_ATT]
    rel = D[NR_REL]
    fmin = D[NR_FMIN]
    fmax = D[NR_FMAX]
    ratio = fmin / fmax
    k = 1.4142135623730951          # Q = 0.707
    env = ST[S_NR_ENV]
    ic1 = ST[S_NR_IC1]
    ic2 = ST[S_NR_IC2]
    for i in range(n):
        v = x[i]
        if hpf:
            v = bq(v, BQ, Z, BQ_NR_HPF)
        for h in range(hum):
            v = bq(v, BQ, Z, BQ_NR_HUM + h)
        if lpf:
            v = bq(v, BQ, Z, BQ_NR_LPF)
        if amt > 0.0:
            a = abs(v)
            env += (a - env) * (att if a > env else rel)
            o = (20.0 * math.log10(env + 1e-9) - thr) / 20.0 + 1.0    # 0 = 20 dB abaixo do limiar
            if o > 1.0:
                o = 1.0
            elif o < 0.0:
                o = 0.0
            g = math.tan(math.pi * fmax * math.pow(ratio, (1.0 - o) * amt))
            a1 = 1.0 / (1.0 + g * (g + k))
            a2 = g * a1
            v3 = v - ic2
            v1 = a1 * ic1 + a2 * v3
            v2 = ic2 + a2 * ic1 + g * a2 * v3
            ic1 = 2.0 * v1 - ic1
            ic2 = 2.0 * v2 - ic2
            v = v2
        x[i] = v
    ST[S_NR_ENV] = env
    ST[S_NR_IC1] = ic1 if abs(ic1) > 1e-15 else 0.0
    ST[S_NR_IC2] = ic2 if abs(ic2) > 1e-15 else 0.0


@njit(**JIT)
def fx_gate(x, n, D, ST):
    thr = D[G_THR]
    det = D[G_DET]
    att = D[G_ATT]
    rel = D[G_REL]
    env = ST[S_GATE_ENV]
    g = ST[S_GATE_GAIN]
    is_open = ST[S_GATE_OPEN]
    for i in range(n):
        a = abs(x[i])
        env = a if a > env else env * det
        if is_open > 0.5:
            if env < thr * 0.5:
                is_open = 0.0
        elif env > thr:
            is_open = 1.0
        if is_open > 0.5:
            g += (1.0 - g) * att
        else:
            g += (0.0 - g) * rel
        x[i] *= g
    ST[S_GATE_ENV] = env
    ST[S_GATE_GAIN] = g
    ST[S_GATE_OPEN] = is_open


@njit(**JIT)
def fx_comp(x, n, D, ST):
    thr = D[C_THR_DB]
    slope = D[C_SLOPE]
    att = D[C_ATT]
    rel = D[C_REL]
    makeup = D[C_MAKEUP]
    knee = 6.0
    env = ST[S_COMP_ENV]
    for i in range(n):
        a = abs(x[i])
        env += (a - env) * (att if a > env else rel)
        over = 20.0 * math.log10(env + 1e-9) - thr
        if over <= -knee * 0.5:
            gr = 0.0
        elif over < knee * 0.5:
            t = over + knee * 0.5
            gr = -slope * t * t / (2.0 * knee)
        else:
            gr = -slope * over
        x[i] *= math.pow(10.0, gr * 0.05) * makeup
    ST[S_COMP_ENV] = env


@njit(**JIT)
def fx_overdrive(x, n, D, BQ, Z, ST, h, OSU, OSD, t1, u):
    drive = D[O_DRIVE]
    level = D[O_LEVEL]
    for i in range(n):
        t1[i] = bq(x[i], BQ, Z, BQ_OD_HPF) * drive
    upsample_block(t1, n, h, OSU[0], ST, S_OSU0, u)
    tb = math.tanh(0.15)
    for m in range(n * OVERSAMPLE):
        u[m] = clip_asym(u[m], 0.15, tb)
    downsample_block(u, n, h, OSD[0], ST, S_OSD0, t1)
    for i in range(n):
        x[i] = bq(x[i] * 0.5 + t1[i], BQ, Z, BQ_OD_TONE) * level


@njit(**JIT)
def fx_amp(x, n, D, BQ, Z, ST, h, OSU, OSD, t1, u, di):
    stages = int(D[A_STAGES])
    g1 = D[A_G1]
    g2 = D[A_G2]
    g3 = D[A_G3]
    bias = D[A_BIAS]
    tb1 = math.tanh(bias)
    tb2 = math.tanh(bias * 0.7)
    tb3 = math.tanh(bias * 0.5)
    pd = D[A_PDRIVE]
    sag_amt = D[A_SAG]
    sag_c = D[A_SAGCOEF]
    head = D[A_HEAD]
    inv_head = 1.0 / head
    out = D[A_OUT]
    blend = D[A_BLEND]
    sag = ST[S_SAG]

    if blend > 0.0:
        for i in range(n):
            di[i] = bq(x[i], BQ, Z, BQ_A_DI)

    upsample_block(x, n, h, OSU[1], ST, S_OSU1, u)
    for m in range(n * OVERSAMPLE):
        v = bq(u[m], BQ, Z, BQ_A_HPF)
        v = clip_asym(v * g1, bias, tb1)
        v = bq(v, BQ, Z, BQ_A_INTER1)
        if stages >= 2:
            v = clip_asym(v * g2, bias * 0.7, tb2)
            v = bq(v, BQ, Z, BQ_A_INTER2)
        if stages >= 3:
            v = clip_asym(v * g3, bias * 0.5, tb3)
        v = bq(v, BQ, Z, BQ_A_BASS)
        v = bq(v, BQ, Z, BQ_A_MID)
        v = bq(v, BQ, Z, BQ_A_TREB)
        # estágio de potência com "sag" (a fonte cede quando o sinal é alto)
        p = v * pd
        sag += (abs(p) - sag) * sag_c
        # head < 1: mesma amplitude em sinal baixo, mas satura bem mais tarde (amp limpo)
        u[m] = math.tanh(p * head / (1.0 + sag_amt * sag * head)) * inv_head
    downsample_block(u, n, h, OSD[1], ST, S_OSD1, t1)
    for i in range(n):
        y = bq(t1[i], BQ, Z, BQ_A_PRES)
        y = bq(y, BQ, Z, BQ_A_DEPTH) * out
        if blend > 0.0:
            y = y * (1.0 - blend) + di[i] * blend
        x[i] = y
    ST[S_SAG] = sag


@njit(**JIT)
def fx_cab(x, n, D, BQ, Z, ST, IR, IRH):
    gain = D[CAB_GAIN]
    if int(D[CAB_MODE]) == 0:
        nbq = int(D[CAB_NBQ])
        for i in range(n):
            y = x[i]
            for b in range(nbq):
                y = bq(y, BQ, Z, BQ_CAB + b)
            x[i] = y * gain
    else:
        # convolução direta (latência zero); histórico gravado em dobro para leitura contígua
        L = int(D[CAB_IRLEN])
        pos = int(ST[S_IR_POS])
        for i in range(n):
            pos -= 1
            if pos < 0:
                pos = IR_BUF - 1
            IRH[pos] = x[i]
            IRH[pos + IR_BUF] = x[i]
            acc = 0.0
            for k in range(L):
                acc += IR[k] * IRH[pos + k]
            x[i] = acc * gain
        ST[S_IR_POS] = pos


@njit(**JIT)
def fx_eq(x, n, D, BQ, Z):
    level = D[EQ_LEVEL]
    for i in range(n):
        y = x[i]
        for b in range(EQ_BANDS):
            y = bq(y, BQ, Z, BQ_EQ + b)
        x[i] = y * level


# ======================================================================= efeitos (estéreo)
@njit(**JIT)
def fx_chorus(L, R, n, D, ST, CHB):
    rate = D[CH_RATE]
    depth = D[CH_DEPTH]
    base = D[CH_BASE]
    mix = D[CH_MIX]
    ph = ST[S_CH_PHASE]
    pos = int(ST[S_CH_POS])
    mask = CHORUS_BUF - 1
    for i in range(n):
        x = (L[i] + R[i]) * 0.5
        CHB[pos] = x
        dl = base + depth * (0.5 + 0.5 * math.sin(TWO_PI * ph))
        dr = base + depth * (0.5 + 0.5 * math.sin(TWO_PI * (ph + 0.25)))
        # leitura fracionária (interpolação linear)
        fl = pos - dl
        il = int(math.floor(fl))
        fr = fl - il
        wl = CHB[il & mask] * (1.0 - fr) + CHB[(il + 1) & mask] * fr
        fl = pos - dr
        il = int(math.floor(fl))
        fr = fl - il
        wr = CHB[il & mask] * (1.0 - fr) + CHB[(il + 1) & mask] * fr
        L[i] = L[i] * (1.0 - 0.5 * mix) + wl * mix
        R[i] = R[i] * (1.0 - 0.5 * mix) + wr * mix
        pos = (pos + 1) & mask
        ph += rate
        if ph >= 1.0:
            ph -= 1.0
    ST[S_CH_PHASE] = ph
    ST[S_CH_POS] = pos


@njit(**JIT)
def fx_delay(L, R, n, D, ST, DLB):
    size = int(ST[S_DL_LEN])
    mask = size - 1
    t = int(D[DL_TIME])
    if t >= size:
        t = size - 1
    fb = D[DL_FB]
    mix = D[DL_MIX]
    damp = D[DL_DAMP]
    ping = D[DL_PING] > 0.5
    pos = int(ST[S_DL_POS])
    lpl = ST[S_DL_LP_L]
    lpr = ST[S_DL_LP_R]
    for i in range(n):
        rd = (pos - t) & mask
        rl = DLB[0, rd]
        rr = DLB[1, rd]
        lpl += (rl - lpl) * damp
        lpr += (rr - lpr) * damp
        if ping:
            DLB[0, pos] = (L[i] + R[i]) * 0.5 + lpr * fb
            DLB[1, pos] = lpl * fb
        else:
            DLB[0, pos] = L[i] + lpl * fb
            DLB[1, pos] = R[i] + lpr * fb
        L[i] += rl * mix
        R[i] += rr * mix
        pos = (pos + 1) & mask
    if -1e-15 < lpl < 1e-15:
        lpl = 0.0
    if -1e-15 < lpr < 1e-15:
        lpr = 0.0
    ST[S_DL_POS] = pos
    ST[S_DL_LP_L] = lpl
    ST[S_DL_LP_R] = lpr


@njit(**JIT)
def fx_reverb(L, R, n, D, RVB, RVOFF, RVLEN, RVPOS, RVFS):
    room = D[RV_FB]
    damp = D[RV_DAMP]
    wet = D[RV_WET]
    dry = D[RV_DRY]
    width = D[RV_WIDTH]
    wet1 = wet * (width * 0.5 + 0.5)
    wet2 = wet * ((1.0 - width) * 0.5)
    for i in range(n):
        inp = (L[i] + R[i]) * 0.015
        outs_l = 0.0
        outs_r = 0.0
        for side in range(2):
            acc = 0.0
            for c in range(RV_COMBS):
                ui = side * RV_COMBS + c
                p = RVOFF[ui] + RVPOS[ui]
                o = RVB[p]
                f = o * (1.0 - damp) + RVFS[ui] * damp
                if -1e-15 < f < 1e-15:
                    f = 0.0
                RVFS[ui] = f
                RVB[p] = inp + f * room
                RVPOS[ui] += 1
                if RVPOS[ui] >= RVLEN[ui]:
                    RVPOS[ui] = 0
                acc += o
            for a in range(RV_APS):
                ui = 2 * RV_COMBS + side * RV_APS + a
                p = RVOFF[ui] + RVPOS[ui]
                bo = RVB[p]
                o = -acc + bo
                RVB[p] = acc + bo * 0.5
                RVPOS[ui] += 1
                if RVPOS[ui] >= RVLEN[ui]:
                    RVPOS[ui] = 0
                acc = o
            if side == 0:
                outs_l = acc
            else:
                outs_r = acc
        L[i] = outs_l * wet1 + outs_r * wet2 + L[i] * dry
        R[i] = outs_r * wet1 + outs_l * wet2 + R[i] * dry


# ======================================================================= trilha completa
# A cadeia é dividida em duas metades para que a captura NAM e o plugin VST3 (que rodam
# fora deste kernel) entrem entre o amplificador e o gabinete. O sinal mono fica em W[0].
@njit(**JIT)
def process_pre(src, ch, n, D, BQ, Z, ST, H, OSU, OSD, W):
    """Entrada -> redutor de ruído -> gate -> compressor -> overdrive -> amp."""
    x = W[0]
    t1 = W[1]
    u = W[2]
    di = W[5]
    ingain = D[T_INGAIN]
    peak = ST[S_PEAK_IN]
    for i in range(n):
        v = src[i, ch] * ingain
        x[i] = v
        if abs(v) > peak:
            peak = abs(v)
    ST[S_PEAK_IN] = peak
    if D[T_AMP] < 0.5:
        return

    if D[NR_ON] > 0.5:
        fx_denoise(x, n, D, BQ, Z, ST)
    if D[G_ON] > 0.5:
        fx_gate(x, n, D, ST)
    if D[C_ON] > 0.5:
        fx_comp(x, n, D, ST)
    if D[O_ON] > 0.5:
        fx_overdrive(x, n, D, BQ, Z, ST, H, OSU, OSD, t1, u)
    if D[A_ON] > 0.5:
        fx_amp(x, n, D, BQ, Z, ST, H, OSU, OSD, t1, u, di)


@njit(**JIT)
def process_post(n, mix, D, BQ, Z, ST, IR, IRH, CHB, DLB, RVB, RVOFF, RVLEN, RVPOS, RVFS, W):
    """Gabinete -> EQ -> chorus -> delay -> reverb -> volume/pan, somando em `mix`."""
    process_post_fx(n, D, BQ, Z, ST, IR, IRH, CHB, DLB, RVB, RVOFF, RVLEN, RVPOS, RVFS, W)
    process_post_out(n, mix, D, Z, ST, W)


# a cadeia FX (plugins VST3) de uma trilha entra entre as duas metades: depois do reverb (W[3]/W[4],
# estéreo) e antes do volume/pan da trilha
@njit(**JIT)
def process_post_fx(n, D, BQ, Z, ST, IR, IRH, CHB, DLB, RVB, RVOFF, RVLEN, RVPOS, RVFS, W):
    """Gabinete -> EQ -> chorus -> delay -> reverb, em W[3] (L) e W[4] (R)."""
    x = W[0]
    L = W[3]
    R = W[4]
    if D[CAB_ON] > 0.5 and D[T_AMP] > 0.5:
        fx_cab(x, n, D, BQ, Z, ST, IR, IRH)
    if D[EQ_ON] > 0.5:
        fx_eq(x, n, D, BQ, Z)

    for i in range(n):
        L[i] = x[i]
        R[i] = x[i]
    if D[CH_ON] > 0.5:
        fx_chorus(L, R, n, D, ST, CHB)
    if D[DL_ON] > 0.5:
        fx_delay(L, R, n, D, ST, DLB)
    if D[RV_ON] > 0.5:
        fx_reverb(L, R, n, D, RVB, RVOFF, RVLEN, RVPOS, RVFS)


@njit(**JIT)
def process_post_out(n, mix, D, Z, ST, W):
    """Volume/pan/mudo da trilha (com rampa, sem estalo), somando W[3]/W[4] em `mix`."""
    L = W[3]
    R = W[4]
    vl = D[T_VOL] * D[T_PANL]
    vr = D[T_VOL] * D[T_PANR]
    if ST[S_VOL_SET] < 0.5:
        ST[S_VOL_SET] = 1.0
        ST[S_VOL_L] = vl
        ST[S_VOL_R] = vr
    gl = ST[S_VOL_L]
    gr = ST[S_VOL_R]
    c = D[T_SMOOTH]
    peak = ST[S_PEAK_OUT]
    for i in range(n):
        if gl != vl:
            gl += (vl - gl) * c
            if abs(vl - gl) < 1e-6:
                gl = vl
        if gr != vr:
            gr += (vr - gr) * c
            if abs(vr - gr) < 1e-6:
                gr = vr
        l = L[i] * gl
        r = R[i] * gr
        mix[i, 0] += l
        mix[i, 1] += r
        a = max(abs(l), abs(r))
        if a > peak:
            peak = a
    ST[S_VOL_L] = gl
    ST[S_VOL_R] = gr
    ST[S_PEAK_OUT] = peak
    flush_denormals(Z)


@njit(**JIT)
def process_track(src, ch, n, mix, D, BQ, Z, ST, H, OSU, OSD, IR, IRH, CHB, DLB,
                  RVB, RVOFF, RVLEN, RVPOS, RVFS, W):
    """Cadeia inteira numa chamada (quando não há NAM/VST na trilha)."""
    process_pre(src, ch, n, D, BQ, Z, ST, H, OSU, OSD, W)
    process_post(n, mix, D, BQ, Z, ST, IR, IRH, CHB, DLB, RVB, RVOFF, RVLEN, RVPOS, RVFS, W)


@njit(**JIT)
def mix_soundfont(B, n, BUSP, BUSD, synth_out, shim, KBS, ROUTE, to_chain, keys_gain, drums_gain, pad_gain,
                  keys_shim, pad_shim, EQB, EQZ, EQP, TAP, PADTAP):
    """Soma a saída do FluidSynth (um grupo por canal; ver audio/soundfont.py) e monta o envio do
    Shimmer.

    ROUTE[canal]: 0-3 = camada das teclas (vai para KBS[camada], onde cada uma tem os seus efeitos),
    4 = pad contínuo (com o EQ próprio: EQB/EQZ/EQP; soma em BUSP), 5 = bateria (soma em BUSD), -1 = não usado.
    BUSP/BUSD são os canais do Pad contínuo e dos Pads (o motor passa os plugins e os medidores deles e só
    depois soma na mixagem).
    Teclas com to_chain vão para a trilha (mono, passam pelo amplificador), menos as camadas com
    TAP[camada] > 0.5 (cadeia FX ligada): essas vão para KBS também com to_chain, e o motor passa a cadeia
    nelas antes de somar no caminho do amplificador. Retorna o pico do que foi direto para a saída.
    PADTAP[i]: pad contínuo em mono antes e depois do EQ dele (RTA da aba Equalizador).
    """
    peak = 0.0
    eq_on = EQP[0] > 0.5
    width = EQP[1]
    eq_gain = EQP[2]
    ns = EQB.shape[0] // 2
    ng = ROUTE.shape[0]
    fx0 = 2 * ng
    nl = KBS.shape[0]
    for k in range(nl):
        for i in range(n):
            KBS[k, i, 0] = 0.0
            KBS[k, i, 1] = 0.0
    for i in range(n):
        dl = 0.0
        dr = 0.0
        pl = 0.0
        pr = 0.0
        keys_mono = 0.0
        for g in range(ng):
            dest = ROUTE[g]
            if dest < 0:
                continue
            f = fx0 + 4 * g
            l = B[2 * g, i] + B[f, i] + B[f + 2, i]
            r = B[2 * g + 1, i] + B[f + 1, i] + B[f + 3, i]
            if dest < nl:
                l *= keys_gain
                r *= keys_gain
                if to_chain and TAP[dest] > 0.5:
                    KBS[dest, i, 0] += l           # plugins da camada antes do amplificador
                    KBS[dest, i, 1] += r
                    continue
                keys_mono += (l + r) * 0.5
                if not to_chain:
                    KBS[dest, i, 0] += l
                    KBS[dest, i, 1] += r
            elif dest == 4:
                pl += l
                pr += r
            else:
                dl += l
                dr += r
        dl *= drums_gain
        dr *= drums_gain
        pl *= pad_gain
        pr *= pad_gain
        PADTAP[i, 0] = (pl + pr) * 0.5
        if eq_on:
            for j in range(ns):
                pl = bq(pl, EQB, EQZ, j)
                pr = bq(pr, EQB, EQZ, j + ns)
            m = (pl + pr) * 0.5
            sd = (pl - pr) * 0.5 * width
            pl = (m + sd) * eq_gain
            pr = (m - sd) * eq_gain
        PADTAP[i, 1] = (pl + pr) * 0.5
        send = (pl + pr) * 0.5 * pad_shim
        if to_chain:
            synth_out[i, 0] += keys_mono
        else:
            send += keys_mono * keys_shim
        shim[i] = send
        BUSP[i, 0] += pl
        BUSP[i, 1] += pr
        BUSD[i, 0] += dl
        BUSD[i, 1] += dr
        l = dl + pl
        r = dr + pr
        a = max(abs(l), abs(r))
        if a > peak:
            peak = a
    flush_denormals(EQZ)
    return peak


LIM_CEIL = 0.9          # teto do limitador da saída (folga de ~1 dB para o conversor)
LIM_RELEASE_S = 0.3     # tempo para o volume voltar depois de um pico
# compressor da saída ("nivelador"): segura o acúmulo de notas com o pedal e suaviza a queda ao soltar.
# Fica ANTES do Master (mix -> compressor -> Master -> limitador): o Master não muda o quanto ele comprime.
# O caráter (limiar/razão no máximo, ataque, release, joelho, compensação) vem da janela "Compressor da
# saída" (dsp/outcomp.py grava em lim[6], lim[7] e lim[12..15]); o fader Comp. é a quantidade (lim[3]).
COMP_DETECT_S = 0.01    # janela do detector (média quadrática, ~RMS)
COMP_ATTACK_S = 0.010   # padrões (os mesmos de outcomp.DEFAULTS)
COMP_RELEASE_S = 0.30
COMP_THR_DB = -38.0     # limiar com a quantidade no máximo
COMP_RATIO = 6.0        # razão com a quantidade no máximo
COMP_KNEE_DB = 8.0      # joelho suave em volta do limiar
COMP_THR_TOP = -10.0    # limiar com a quantidade quase zero (só os picos muito altos)
# compensação automática: devolve a redução MÉDIA que o compressor está fazendo na música (média de ~2 s,
# só enquanto há som), então o volume percebido fica onde estava com qualquer caráter (Suave ou Forte) e em
# qualquer nível; os picos e o acúmulo de notas continuam segurados. Ao ligar, começa pela redução que o
# caráter configurado faria num sinal típico (COMP_AUTO_REF_DB) em vez de começar do zero.
COMP_AUTO_REF_DB = -24.0
COMP_AUTO_AVG_S = 2.0   # janela da média da redução
COMP_AUTO_GATE = 1e-6   # (-60 dBFS de média quadrática) abaixo disso é silêncio: a média fica parada
COMP_MAKEUP_MAX = 24.0  # compensação máxima (dB)
COMP_MAKEUP_S = 0.15    # a compensação muda aos poucos (sem degrau ao mexer no fader)
LIM_SIZE = 28


def _coef(seconds, fs):
    return 1.0 - math.exp(-1.0 / (seconds * fs))


def limiter_state(fs):
    """Estado da saída (guardado entre blocos, sem alocar no callback):
    [0] ganho do limitador, [1] coeficiente de volta do limitador, [2] menor ganho desde a última leitura,
    [3] quantidade do compressor 0..1 (o motor escreve a cada bloco), [4] média quadrática do detector,
    [5] ganho atual do compressor (com a compensação), [6]/[7]/[8] coeficientes de ataque, release e
    detector, [9] pico da saída (depois do compressor, do Master e do limitador) e [10] menor ganho nos
    picos (compressor x limitador, sem a compensação) desde a última leitura: medidores do Master e do
    Compressor (a interface lê e zera, ver AudioEngine.read_output_meter); [11] redução atual do compressor
    (ganho sem a compensação). Caráter (janela "Compressor da saída"): [12] limiar no máximo (dBFS),
    [13] razão no máximo, [14] joelho (dB), [15] compensação (< 0 = automática, senão dB no máximo).
    Estado: [16] compensação atual (dB), [17] redução atual (dB), [21] coeficiente da compensação,
    [22] redução média (dB, compensação automática), [23] média já iniciada (1/0), [24] coeficiente da média.
    Medidores da janela do compressor (lidos e zerados por AudioEngine.read_comp_meter): [18] pico da
    entrada (antes do compressor e do Master), [19] menor ganho do compressor, [20] pico da saída."""
    s = np.zeros(LIM_SIZE)
    s[0] = 1.0
    s[1] = _coef(LIM_RELEASE_S, fs)
    s[2] = 1.0
    s[5] = 1.0
    s[6] = _coef(COMP_ATTACK_S, fs)
    s[7] = _coef(COMP_RELEASE_S, fs)
    s[8] = _coef(COMP_DETECT_S, fs)
    s[10] = 1.0
    s[11] = 1.0
    s[12] = COMP_THR_DB
    s[13] = COMP_RATIO
    s[14] = COMP_KNEE_DB
    s[15] = -1.0
    s[19] = 1.0
    s[21] = _coef(COMP_MAKEUP_S, fs)
    s[24] = _coef(COMP_AUTO_AVG_S, fs)
    return s


@njit(**JIT)
def comp_curve(level_db, thr, slope, knee):
    """Redução estática (dB) para um nível (dBFS): joelho suave de `knee` dB em volta do limiar."""
    over = level_db - thr
    half = 0.5 * knee
    if knee > 0.0 and -half < over < half:
        x = over + half
        return slope * x * x / (2.0 * knee)
    if over > 0.0:
        return slope * over
    return 0.0


@njit(**JIT)
def comp_setting(amt, thr_max, ratio_max, knee, makeup):
    """(limiar, inclinação, compensação em dB) para a quantidade `amt` 0..1: o limiar desce de
    COMP_THR_TOP até o da janela (mais depressa no começo do fader) e a razão sobe de 1:1 até a da janela.
    Compensação automática (makeup < 0): o ponto de partida, a redução que este caráter faz num sinal
    típico (COMP_AUTO_REF_DB; depois ela acompanha a redução média, ver write_output_lim); manual:
    makeup x quantidade."""
    thr = COMP_THR_TOP + (thr_max - COMP_THR_TOP) * math.sqrt(amt)
    ratio = 1.0 + (max(ratio_max, 1.0) - 1.0) * amt
    slope = 1.0 - 1.0 / ratio
    if makeup < 0.0:
        mk = comp_curve(COMP_AUTO_REF_DB, thr, slope, knee)
    else:
        mk = makeup * amt
    return thr, slope, min(max(mk, 0.0), COMP_MAKEUP_MAX)


@njit(**JIT)
def write_output_lim(mix, n, out, off, master, lim):
    """Copia a mixagem para o buffer do driver: compressor -> Master -> limitador da saída.

    Compressor (lim[3] = quantidade 0..1; 0 = desligado, o som não muda): detector ~RMS de 10 ms ANTES
    do Master (o volume do Master não muda o quanto ele comprime), ataque/release da janela, limiar e
    razão que crescem com a quantidade até os da janela, joelho suave e compensação automática (a redução
    média de ~2 s: o volume percebido não cai) ou manual. Muitas notas presas no pedal somam menos volume,
    e ao soltar o pedal o volume volta aos poucos em vez de despencar.

    Limitador: quando a soma passa do teto, o ganho cai na hora e volta devagar (~0,3 s): o volume
    abaixa um pouco em vez de a onda ser cortada (cortar cada pico é o que vira chiado/"ruído" no
    alto-falante com pad alto + piano). Ganho igual nos dois lados para não mexer no estéreo."""
    nout = out.shape[1]
    g = lim[0]
    rel = lim[1]
    gmin = lim[2]
    amt = min(max(lim[3], 0.0), 1.0)
    ms = lim[4]
    cg = lim[5]
    catt = lim[6]
    crel = lim[7]
    cdet = lim[8]
    opk = lim[9]
    tmin = lim[10]
    cr = lim[11]
    mk = lim[16]
    env = lim[17]
    ipk = lim[18]
    cmin = lim[19]
    opk2 = lim[20]
    cmk = lim[21]
    avg = lim[22]
    started = lim[23] > 0.5
    cavg = lim[24]
    comp = amt > 0.0 or env != 0.0 or mk != 0.0
    knee = max(lim[14], 0.0)
    auto = lim[15] < 0.0
    thr, slope, mk_t = comp_setting(amt, lim[12], lim[13], knee, lim[15])
    if auto and amt > 0.0 and not started:
        avg = mk_t                          # ligou agora: começa pela redução típica deste caráter
        started = True
    if auto:
        mk_t = min(avg, COMP_MAKEUP_MAX) if amt > 0.0 else 0.0
    for i in range(n):
        for c in range(nout):
            out[i, c] = 0.0
        xl = mix[i, 0]
        xr = mix[i, 1]
        if not (abs(xl) < 1e6):            # NaN/inf de algum efeito: silencia esta amostra
            xl = 0.0
        if not (abs(xr) < 1e6):
            xr = 0.0
        a = max(abs(xl), abs(xr))
        if a > ipk:
            ipk = a
        if comp:
            ms += (0.5 * (xl * xl + xr * xr) - ms) * cdet
            gr = 0.0
            if amt > 0.0:
                gr = comp_curve(10.0 * math.log10(ms + 1e-12), thr, slope, knee)
            env += (gr - env) * (catt if gr > env else crel)
            if auto and amt > 0.0:
                if ms > COMP_AUTO_GATE:     # a média só anda com som (pausa não zera a compensação)
                    avg += (env - avg) * cavg
                mk_t = min(avg, COMP_MAKEUP_MAX)
            mk += (mk_t - mk) * cmk
            if amt <= 0.0 and abs(env) < 1e-4 and abs(mk) < 1e-4:
                env = 0.0                   # desligado e já de volta: passa direto
                mk = 0.0
                avg = 0.0
                started = False
                cg = 1.0
                cr = 1.0
                comp = False
            else:
                cg = 10.0 ** ((mk - env) / 20.0)
                cr = 10.0 ** (-env / 20.0)  # redução de verdade (sem a compensação), com ataque/release
                xl *= cg
                xr *= cg
            if cr < cmin:
                cmin = cr
        vl = xl * master
        vr = xr * master
        a = max(abs(vl), abs(vr))
        if a * g > LIM_CEIL:
            g = LIM_CEIL / a
        else:
            g += (1.0 - g) * rel
            if a * g > LIM_CEIL:            # a volta do ganho não pode passar do teto (sinal muito alto)
                g = LIM_CEIL / a
        if g < gmin:
            gmin = g
        # redução total nos picos (compressor x limitador): o que o fader Compressor mostra
        tot = g * cr
        if tot < tmin:
            tmin = tot
        vl *= g
        vr *= g
        a = max(abs(vl), abs(vr))
        if a > opk:
            opk = a
        if a > opk2:
            opk2 = a
        if off < nout:
            out[i, off] = vl
        if off + 1 < nout:
            out[i, off + 1] = vr
        mix[i, 0] = 0.0
        mix[i, 1] = 0.0
    lim[0] = g
    lim[2] = gmin
    lim[4] = ms
    lim[5] = cg
    lim[9] = opk
    lim[10] = tmin
    lim[11] = cr
    lim[16] = mk
    lim[17] = env
    lim[18] = ipk
    lim[19] = cmin
    lim[20] = opk2
    lim[22] = avg
    lim[23] = 1.0 if started else 0.0


@njit(**JIT)
def write_output(mix, n, out, off, master):
    """write_output_lim sem guardar o estado entre blocos (testes e aquecimento; compressor desligado)."""
    lim = np.zeros(LIM_SIZE)
    lim[0] = 1.0
    lim[1] = 1.0 - math.exp(-1.0 / (LIM_RELEASE_S * 48000.0))
    lim[2] = 1.0
    lim[5] = 1.0
    lim[6] = 1.0 - math.exp(-1.0 / (COMP_ATTACK_S * 48000.0))
    lim[7] = 1.0 - math.exp(-1.0 / (COMP_RELEASE_S * 48000.0))
    lim[8] = 1.0 - math.exp(-1.0 / (COMP_DETECT_S * 48000.0))
    lim[10] = 1.0
    lim[11] = 1.0
    lim[12] = COMP_THR_DB
    lim[13] = COMP_RATIO
    lim[14] = COMP_KNEE_DB
    lim[15] = -1.0
    lim[19] = 1.0
    lim[21] = 1.0 - math.exp(-1.0 / (COMP_MAKEUP_S * 48000.0))
    lim[24] = 1.0 - math.exp(-1.0 / (COMP_AUTO_AVG_S * 48000.0))
    write_output_lim(mix, n, out, off, master, lim)


# ======================================================================= synth de pads
@njit(**JIT)
def polyblep(t, dt):
    if t < dt:
        t /= dt
        return t + t - t * t - 1.0
    if t > 1.0 - dt:
        t = (t - 1.0) / dt
        return t * t + t + t + 1.0
    return 0.0


@njit(**JIT)
def osc(ph, dt, wave):
    if wave == 0:
        return math.sin(TWO_PI * ph)
    if wave == 1:
        return 2.0 * abs(2.0 * ph - 1.0) - 1.0
    if wave == 2:
        return 2.0 * ph - 1.0 - polyblep(ph, dt)
    v = 1.0 if ph < 0.5 else -1.0
    t2 = ph + 0.5
    if t2 >= 1.0:
        t2 -= 1.0
    return v + polyblep(ph, dt) - polyblep(t2, dt)


@njit(**JIT)
def _release(VS, v):
    VS[v, V_ESTAGE] = 4.0
    VS[v, V_FSTAGE] = 4.0
    VS[v, V_HELD] = 0.0


@njit(**JIT)
def synth_events(ev, nev, VS, SST, retrig):
    for e in range(nev):
        kind = ev[e, 0]
        a = ev[e, 1]
        b = ev[e, 2]
        if kind == EV_NOTE_ON and b == 0:
            kind = EV_NOTE_OFF
        if kind == EV_NOTE_ON:
            if retrig:                            # 1ª nota depois de soltar tudo: pulso começa no tempo
                held = False
                for k in range(MAX_VOICES):
                    if VS[k, V_ACTIVE] > 0.5 and (VS[k, V_GATE] > 0.5 or VS[k, V_HELD] > 0.5):
                        held = True
                        break
                if not held:
                    SST[SS_PULSE] = 0.0
            v = -1
            for k in range(MAX_VOICES):          # mesma nota já soando: reaproveita
                if VS[k, V_ACTIVE] > 0.5 and int(VS[k, V_NOTE]) == a:
                    v = k
                    break
            if v < 0:
                for k in range(MAX_VOICES):      # voz livre
                    if VS[k, V_ACTIVE] < 0.5:
                        v = k
                        break
            if v < 0:                            # rouba: a mais silenciosa em release, senão a mais antiga
                best = 1e9
                for k in range(MAX_VOICES):
                    if VS[k, V_ESTAGE] == 4.0 and VS[k, V_ELEVEL] < best:
                        best = VS[k, V_ELEVEL]
                        v = k
                if v < 0:
                    best = 1e18
                    for k in range(MAX_VOICES):
                        if VS[k, V_AGE] < best:
                            best = VS[k, V_AGE]
                            v = k
            if VS[v, V_ACTIVE] < 0.5:
                VS[v, V_PH1] = 0.0
                VS[v, V_PH2] = 0.37
                VS[v, V_PHS] = 0.0
                VS[v, V_ELEVEL] = 0.0
                VS[v, V_FLEVEL] = 0.0
                VS[v, V_IC1] = 0.0
                VS[v, V_IC2] = 0.0
            VS[v, V_ACTIVE] = 1.0
            VS[v, V_NOTE] = a
            VS[v, V_VEL] = b / 127.0
            VS[v, V_FREQ] = 440.0 * math.pow(2.0, (a - 69) / 12.0)
            VS[v, V_ESTAGE] = 1.0
            VS[v, V_FSTAGE] = 1.0
            VS[v, V_GATE] = 1.0
            VS[v, V_HELD] = 0.0
            SST[SS_AGE] += 1.0
            VS[v, V_AGE] = SST[SS_AGE]
        elif kind == EV_NOTE_OFF:
            for k in range(MAX_VOICES):
                if VS[k, V_ACTIVE] > 0.5 and VS[k, V_GATE] > 0.5 and int(VS[k, V_NOTE]) == a:
                    VS[k, V_GATE] = 0.0
                    if SST[SS_SUSTAIN] > 0.5:
                        VS[k, V_HELD] = 1.0
                    else:
                        _release(VS, k)
        elif kind == EV_SUSTAIN:
            SST[SS_SUSTAIN] = 1.0 if a >= 64 else 0.0
            if a < 64:
                for k in range(MAX_VOICES):
                    if VS[k, V_HELD] > 0.5:
                        _release(VS, k)
        elif kind == EV_BEND:
            SST[SS_BEND] = (a - 8192) / 8192.0
        elif kind == EV_MOD:
            SST[SS_MOD] = a / 127.0
        elif kind == EV_ALL_OFF:
            for k in range(MAX_VOICES):
                if VS[k, V_ACTIVE] > 0.5:
                    VS[k, V_GATE] = 0.0
                    _release(VS, k)
            SST[SS_SUSTAIN] = 0.0


@njit(**JIT)
def _env_step(stage, level, att, dec, sus, rel):
    if stage == 1.0:
        level += att
        if level >= 1.0:
            level = 1.0
            stage = 2.0
    elif stage == 2.0:
        level += (sus - level) * dec
        if abs(level - sus) < 1e-4:
            stage = 3.0
    elif stage == 3.0:
        level = sus
    elif stage == 4.0:
        level -= level * rel
        if level < 1e-4:
            level = 0.0
            stage = 0.0
    return stage, level


@njit(**JIT)
def pulse_shape(ph, shape):
    """Envelope rítmico 0..1 dentro de um ciclo do pulso (ph = 0 no tempo)."""
    if shape == 0:      # "Pulso": cai no tempo e volta subindo (efeito sidechain)
        # a queda é uma curva suave (6% do ciclo); um degrau de 1 para 0 faria um clique
        duck = 0.06
        if ph < duck:
            return 0.5 + 0.5 * math.cos(math.pi * ph / duck)
        t = (ph - duck) / (1.0 - duck)
        return (1.0 - math.exp(-5.0 * t)) / (1.0 - math.exp(-5.0))
    if shape == 1:      # "Ondas": vai e volta suave
        return 0.5 - 0.5 * math.cos(TWO_PI * ph)
    # "Gate": nota picada (metade do tempo)
    return (1.0 - math.exp(-ph * 120.0)) / (1.0 + math.exp((ph - 0.5) * 60.0))


@njit(**JIT)
def render_synth(out, n, ev, nev, SD, VS, SST, fs):
    synth_events(ev, nev, VS, SST, SD[SY_PULSE_RETRIG] > 0.5)
    for i in range(n):
        out[i, 0] = 0.0

    wave1 = int(SD[SY_WAVE1])
    wave2 = int(SD[SY_WAVE2])
    mix2 = SD[SY_MIX2]
    sub = SD[SY_SUB]
    ratio2 = math.pow(2.0, SD[SY_SEMI2] / 12.0 + SD[SY_DETUNE] / 1200.0)
    cutoff = SD[SY_CUTOFF]
    k = 2.0 - 2.0 * SD[SY_RESO]
    fenv = SD[SY_FENV]
    keytrk = SD[SY_KEYTRK]
    lfo_depth = SD[SY_LFODEPTH] + SST[SS_MOD] * 1.5
    lfo_inc = SD[SY_LFORATE] / fs
    velsens = SD[SY_VELSENS]
    bend = math.pow(2.0, SST[SS_BEND] * SD[SY_BEND_RANGE] / 12.0)
    vol = SD[SY_VOL] * 0.18
    nyq = 0.45 * fs
    inv_fs = 1.0 / fs
    p_depth = SD[SY_PULSE_DEPTH]
    p_inc = SD[SY_PULSE_RATE] * inv_fs
    p_shape = int(SD[SY_PULSE_SHAPE])
    p_filt = SD[SY_PULSE_FILT]
    pph0 = SST[SS_PULSE]
    if SST[SS_PRESTART] > 0.5:           # Tap: recomeça o ciclo com 12 ms de transição
        pv = pulse_shape(pph0, p_shape)
        SST[SS_XFMUL] = 1.0 - p_depth * (1.0 - pv)
        SST[SS_XFOCT] = p_filt * (pv - 1.0)
        SST[SS_XF] = 0.012 * fs
        SST[SS_PRESTART] = 0.0
        pph0 = 0.0
    xf_len = 0.012 * fs
    xf_left = SST[SS_XF]
    xf_mul = SST[SS_XFMUL]
    xf_oct = SST[SS_XFOCT]

    lfo_ph0 = SST[SS_LFO]
    for v in range(MAX_VOICES):
        if VS[v, V_ACTIVE] < 0.5:
            continue
        f1 = VS[v, V_FREQ] * bend
        dt1 = f1 * inv_fs
        dt2 = dt1 * ratio2
        dts = dt1 * 0.5
        ph1 = VS[v, V_PH1]
        ph2 = VS[v, V_PH2]
        phs = VS[v, V_PHS]
        es = VS[v, V_ESTAGE]
        el = VS[v, V_ELEVEL]
        fsg = VS[v, V_FSTAGE]
        fl = VS[v, V_FLEVEL]
        ic1 = VS[v, V_IC1]
        ic2 = VS[v, V_IC2]
        vel = 1.0 - velsens + velsens * VS[v, V_VEL]
        key_oct = keytrk * (VS[v, V_NOTE] - 60.0) / 12.0
        lph = lfo_ph0
        pph = pph0
        for i in range(n):
            s = osc(ph1, dt1, wave1) * (1.0 - mix2) + osc(ph2, dt2, wave2) * mix2
            if sub > 0.0:
                s += sub * math.sin(TWO_PI * phs)
            ph1 += dt1
            if ph1 >= 1.0:
                ph1 -= 1.0
            ph2 += dt2
            if ph2 >= 1.0:
                ph2 -= 1.0
            phs += dts
            if phs >= 1.0:
                phs -= 1.0

            es, el = _env_step(es, el, SD[SY_AATT], SD[SY_ADEC], SD[SY_ASUS], SD[SY_AREL])
            fsg, fl = _env_step(fsg, fl, SD[SY_FATT], SD[SY_FDEC], SD[SY_FSUS], SD[SY_FREL])

            lfo = math.sin(TWO_PI * lph)
            lph += lfo_inc
            if lph >= 1.0:
                lph -= 1.0
            pmul = 1.0
            poct = 0.0
            if p_depth > 0.0:
                pv = pulse_shape(pph, p_shape)
                pmul = 1.0 - p_depth * (1.0 - pv)
                poct = p_filt * (pv - 1.0)
                pph += p_inc
                if pph >= 1.0:
                    pph -= 1.0
                if xf_left > i:
                    w = (xf_left - i) / xf_len
                    pmul = pmul * (1.0 - w) + xf_mul * w
                    poct = poct * (1.0 - w) + xf_oct * w
            fc = cutoff * math.pow(2.0, fenv * fl + lfo * lfo_depth + key_oct + poct)
            if fc > nyq:
                fc = nyq
            elif fc < 20.0:
                fc = 20.0
            # filtro de variáveis de estado TPT (Zavalishin), passa-baixa ressonante
            g = math.tan(math.pi * fc * inv_fs)
            a1 = 1.0 / (1.0 + g * (g + k))
            a2 = g * a1
            a3 = g * a2
            v3 = s - ic2
            v1 = a1 * ic1 + a2 * v3
            v2 = ic2 + a2 * ic1 + a3 * v3
            ic1 = 2.0 * v1 - ic1
            ic2 = 2.0 * v2 - ic2
            out[i, 0] += v2 * el * vel * vol * pmul
            if es == 0.0:
                break
        if es == 0.0:
            VS[v, V_ACTIVE] = 0.0
            VS[v, V_GATE] = 0.0
            VS[v, V_HELD] = 0.0
        VS[v, V_PH1] = ph1
        VS[v, V_PH2] = ph2
        VS[v, V_PHS] = phs
        VS[v, V_ESTAGE] = es
        VS[v, V_ELEVEL] = el
        VS[v, V_FSTAGE] = fsg
        VS[v, V_FLEVEL] = fl
        VS[v, V_IC1] = ic1 if abs(ic1) > 1e-15 else 0.0
        VS[v, V_IC2] = ic2 if abs(ic2) > 1e-15 else 0.0
    ph = lfo_ph0 + lfo_inc * n
    SST[SS_LFO] = ph - math.floor(ph)
    ph = pph0 + p_inc * n
    SST[SS_PULSE] = ph - math.floor(ph)
    SST[SS_XF] = max(0.0, xf_left - n)


def warmup(fs=48000.0):
    """Força a compilação (ou carga do cache) de todos os kernels antes de abrir o stream."""
    from .track import TrackDSP
    from .synth import SynthDSP

    from .params import EFFECTS

    t = TrackDSP(fs)
    for e in EFFECTS:
        t.set_on(e.key, True)
    n = 64
    src = np.zeros((n, 2), dtype=np.float32)
    src[:, 0] = 0.1
    mix = np.zeros((n, 2), dtype=np.float64)
    process_track(src, 0, n, mix, *t.arrays)
    process_pre(src, 0, n, *t.pre_arrays)
    process_post(n, mix, *t.post_arrays)
    t.set_cab_ir(np.array([1.0, 0.5, 0.25]))
    process_track(src, 0, n, mix, *t.arrays)
    out = np.zeros((n, 2), dtype=np.float32)
    write_output(mix, n, out, 0, 1.0)
    write_output_lim(mix, n, out, 0, 1.0, limiter_state(48000.0))
    so = np.zeros((n, 1), dtype=np.float32)
    peak_stereo(mix, n)
    pin = np.zeros((n, 2), dtype=np.float32)
    peak_inputs(pin, n, np.zeros(8))
    sum_inputs(pin, n, so)
    sh = np.zeros(n)
    route = np.full(8, -1, dtype=np.int64)
    route[0], route[1], route[4], route[5] = 0, 1, 4, 5
    kbs = np.zeros((4, n, 2))
    for chain in (True, False):
        mix_soundfont(np.zeros((48, n), dtype=np.float32), n, mix, np.zeros((n, 2)), so, sh, kbs, route, chain,
                      1.0, 1.0, 1.0,
                      0.5, 0.5, np.zeros((14, 5)), np.zeros((14, 2)), np.array([1.0, 1.0, 1.0]),
                      np.array([0.0, 1.0, 0.0, 0.0]), np.zeros((n, 2)))
    from .channeleq import process_eq
    process_eq(np.zeros((n, 2)), n, np.zeros((14, 5)), np.zeros((14, 2)))
    from .keysfx import warmup as warmup_keysfx
    from .worship import warmup as warmup_worship

    from ..audio.vst import warmup as warmup_vst

    warmup_worship(fs)
    warmup_keysfx(fs)
    from .vocal import warmup as warmup_vocal

    warmup_vocal(fs)                # trilha Vocal (dsp/vocal.py)
    warmup_vst()                    # cópia/mistura dos slots de plugin VST3 (audio/vst.py)
    s = SynthDSP(fs)
    ev = np.zeros((4, 3), dtype=np.int32)
    ev[0] = (EV_NOTE_ON, 60, 100)
    render_synth(so, n, ev, 1, s.SD, s.VS, s.SST, fs)
