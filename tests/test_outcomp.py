"""Compressor da saída (fader Comp. da mesa): o detector fica antes do Master, a redução aparece no medidor
e o caráter (janela "Compressor da saída", dsp/outcomp.py) chega ao kernel. Também os ajustes novos dos
efeitos das teclas (Tom do drive e do delay, caráter do reverb do FluidSynth)."""
import math

import numpy as np
import pytest

from ampsim.audio.soundfont import available
from ampsim.dsp import outcomp
from ampsim.dsp.kernels import limiter_state, write_output_lim

FS = 48000
BLOCK = 256
MASTERS = {pct: (pct / 100) ** 2 * 2.0 for pct in (30, 58, 100)}     # mesma curva do knob/fader Master
needs_sf = pytest.mark.skipif(not available(), reason="timbres (FluidSynth) não instalados")


def pink(n, seed=1):
    rng = np.random.default_rng(seed)
    f = np.fft.rfft(rng.standard_normal(n))
    k = np.arange(len(f), dtype=float)
    k[0] = 1.0
    return np.fft.irfft(f / np.sqrt(k), n)


def pedal(rms_db, seconds=4.0, seed=1):
    """Ruído rosa com o envelope de acordes segurados no pedal (um por segundo, somando), no RMS pedido."""
    n = int(FS * seconds)
    t = np.arange(n) / FS
    env = np.zeros(n)
    for c0 in np.arange(0.0, seconds, 1.0):
        m = t >= c0
        env[m] += np.exp(-(t[m] - c0) / 1.5)
    x = pink(n, seed) * env
    return x * 10 ** (rms_db / 20) / np.sqrt(np.mean(x[FS:] ** 2))


def run(sig, amount, master=1.0, lim=None, settings=None):
    """-> (saída, [redução do compressor por bloco em dB], [redução da mesa por bloco], lim)."""
    lim = limiter_state(FS) if lim is None else lim
    if settings is not None:
        outcomp.apply(lim, outcomp.clean(settings), FS)
    lim[3] = amount
    sig = np.asarray(sig, float)
    if sig.ndim == 1:
        sig = np.stack([sig, sig], axis=1)
    out = np.zeros((len(sig), 2), np.float32)
    comp_gr, desk_gr = [], []
    for i in range(0, len(sig), BLOCK):
        mix = sig[i:i + BLOCK].copy()
        write_output_lim(mix, len(mix), out[i:i + BLOCK], 0, master, lim)
        comp_gr.append(-20 * math.log10(lim[19]))
        desk_gr.append(-20 * math.log10(lim[10]))
        lim[19] = lim[10] = 1.0
    return out, np.array(comp_gr), np.array(desk_gr), lim


def rms_db(x):
    x = np.asarray(x, float)
    return 20 * np.log10(np.sqrt(np.mean(x ** 2)) + 1e-12)


# ------------------------------------------------------------------ compressor (kernel)
def test_comp_zero_is_bit_identical_at_any_master():
    """Comp. em 0 (o padrão): a saída é a mixagem x Master, bit a bit (o limitador não age abaixo do teto)."""
    sig = pedal(-24.0, 2.0)
    for master in MASTERS.values():
        out, gr, desk, lim = run(sig, 0.0, master)
        assert np.array_equal(out[:, 0], (sig * master).astype(np.float32))
        assert gr.max() == 0.0 and desk.max() == 0.0 and lim[17] == 0.0 and lim[16] == 0.0 and lim[5] == 1.0


@pytest.mark.parametrize("level", (-20.0, -30.0))
def test_comp_reduction_is_the_same_at_any_master_and_shows(level):
    """Com o Comp. em 100 a redução é a mesma com o Master em 30%, 58% e 100% (o detector está antes do
    Master) e passa de 6 dB nos picos do pedal; o medidor da mesa (compressor x limitador) mostra."""
    sig = pedal(level)
    peaks = {}
    for pct, master in MASTERS.items():
        _, gr, desk, _ = run(sig, 1.0, master)
        peaks[pct] = gr.max()
        assert desk.max() >= gr.max() - 1e-9                # a mesa mostra pelo menos o que o compressor tira
    assert max(peaks.values()) - min(peaks.values()) < 1e-9, peaks
    assert peaks[58] >= 6.0, peaks


def test_comp_amount_is_how_much():
    """O fader é "quanto comprimir": a redução cresce com ele; em 50% já é audível, sem esmagar."""
    sig = pedal(-25.0)
    grs = [np.median(run(sig, a, 0.67)[1][40:]) for a in (0.0, 0.25, 0.5, 0.75, 1.0)]
    assert grs == sorted(grs) and grs[0] == 0.0
    assert 2.0 <= np.max(run(sig, 0.5, 0.67)[1]) <= 12.0
    assert grs[-1] >= 6.0


def chords_on_pedal(rms, seconds=6.0, seed=3):
    """Ruído rosa com ataque e cauda de acordes no pedal (um a cada 1,5 s, somando), no RMS pedido."""
    n = int(FS * seconds)
    t = np.arange(n) / FS
    env = np.zeros(n)
    for c0 in np.arange(0.0, seconds, 1.5):
        m = t >= c0
        env[m] += np.exp(-(t[m] - c0) / 2.0) * (1 - np.exp(-(t[m] - c0) / 0.005))
    x = pink(n, seed) * env
    return x * 10 ** (rms / 20) / np.sqrt(np.mean(x ** 2))


def short_rms(x, w=int(0.3 * FS)):
    x = np.asarray(x, float)
    return np.array([rms_db(x[i:i + w]) for i in range(0, len(x) - w, w)])


def loudness_change(sig, preset, master=MASTERS[58]):
    """Mediana da diferença de volume percebido (RMS de 300 ms) entre Comp. 100 e Comp. 0."""
    on = run(sig, 1.0, master, settings=preset)[0][:, 0]
    off = run(sig, 0.0, master, settings=preset)[0][:, 0]
    return float(np.median(short_rms(on) - short_rms(off))), float(np.abs(on).max())


@pytest.mark.parametrize("preset", list(outcomp.PRESETS))
def test_comp_auto_makeup_keeps_the_volume_with_every_preset(preset):
    """Compensação automática (acompanha a redução média do caráter configurado): com o Comp. em 100 e o
    Master em 58% o volume percebido fica a +-4 dB em pads tocados a -20, -25 e -30 dBFS, sem passar do
    teto; e a redução nos picos continua >= 6 dB (Suave: >= 3 dB)."""
    from ampsim.dsp.kernels import LIM_CEIL
    p = outcomp.PRESETS[preset]
    for level in (-20.0, -25.0, -30.0):
        sig = chords_on_pedal(level)
        d, peak = loudness_change(sig, p)
        assert abs(d) <= 4.0 and peak <= LIM_CEIL + 1e-6, (preset, level, d)
        # e continua comprimindo de verdade (o Suave, de propósito, menos)
        assert run(sig, 1.0, MASTERS[58], settings=p)[1].max() >= (3.0 if preset == "Suave" else 6.0)


def test_comp_manual_makeup():
    """Sem a compensação automática (ganho manual 0) o volume cai bem mais; o ganho manual soma o que pedir."""
    sig = chords_on_pedal(-25.0)
    d0, _ = loudness_change(sig, dict(auto=False, makeup=0.0))
    d6, _ = loudness_change(sig, dict(auto=False, makeup=6.0))
    assert d0 < -6.0 and abs(d6 - d0 - 6.0) < 0.5


def test_comp_holds_the_pedal_and_releases_smoothly():
    """+10 dB de notas presas viram bem menos; ao soltar o pedal o volume volta aos poucos (release)."""
    t = np.arange(2 * FS) / FS
    up = np.where(t < 1.0, 0.03, 0.03 * 10 ** (10 / 20)) * np.sin(2 * np.pi * 220 * t)
    out = run(up, 1.0)[0][:, 0]
    assert rms_db(out[int(1.5 * FS):]) - rms_db(out[int(0.5 * FS):FS]) < 5.0
    down = np.where(t < 1.0, 0.03 * 10 ** (10 / 20), 0.03) * np.sin(2 * np.pi * 220 * t)
    out = run(down, 1.0)[0][:, 0]
    w = int(0.02 * FS)
    assert rms_db(out[int(1.8 * FS):]) - rms_db(out[FS + w:FS + 2 * w]) > 3.0


def test_comp_settings_change_the_character():
    """Forte comprime mais que Suave; o ataque mais lento deixa passar mais do começo de um estalo."""
    sig = pedal(-25.0)
    soft = run(sig, 1.0, settings=outcomp.PRESETS["Suave"])[1]
    hard = run(sig, 1.0, settings=outcomp.PRESETS["Forte"])[1]
    assert np.median(hard[40:]) > np.median(soft[40:]) + 3.0
    t = np.arange(FS // 2) / FS
    burst = np.where((t > 0.2) & (t < 0.21), 0.5, 0.005) * np.sin(2 * np.pi * 220 * t)
    fast = run(burst, 1.0, settings=dict(attack=1.0))[1].max()
    slow = run(burst, 1.0, settings=dict(attack=100.0))[1].max()
    assert fast > slow + 3.0


def test_comp_is_nan_safe_and_turns_off_cleanly():
    sig = 0.5 * np.sin(2 * np.pi * 110 * np.arange(FS) / FS)
    sig[1000:1010] = np.nan
    sig[2000] = np.inf
    out, _, _, lim = run(sig, 1.0)
    assert np.isfinite(out).all() and np.isfinite(lim).all()
    out, _, _, lim = run(np.full(5 * FS, 0.3), 0.0, lim=lim)
    assert lim[5] == 1.0 and lim[17] == 0.0 and lim[16] == 0.0 and np.allclose(out[-100:, 0], 0.3)


def test_outcomp_clean_and_presets():
    s = outcomp.clean({"threshold": -999, "ratio": float("nan"), "attack": True, "knee": "x", "auto": 1,
                       "makeup": 30, "hack": 3})
    assert s["threshold"] == -50.0 and s["ratio"] == outcomp.DEFAULTS["ratio"] and s["attack"] == 10.0
    assert s["auto"] is True and s["makeup"] == 18.0 and "hack" not in s
    assert outcomp.preset_name(outcomp.DEFAULTS) == "Segurar o pedal"
    assert outcomp.preset_name(dict(outcomp.PRESETS["Forte"])) == "Forte"
    assert outcomp.preset_name(dict(outcomp.DEFAULTS, threshold=-20)) == ""


# ------------------------------------------------------------------ motor
def test_engine_comp_settings_meters_and_rebuild():
    from ampsim.audio.engine import AudioEngine
    e = AudioEngine()
    s = e.set_comp_settings(threshold=-20, ratio=2, attack=50, release=1000, knee=0, auto=False, makeup=6)
    lim = e._lim
    assert (lim[12], lim[13], lim[14], lim[15]) == (-20.0, 2.0, 0.0, 6.0) and s["auto"] is False
    assert abs(lim[6] - (1 - math.exp(-1 / (0.05 * e.fs)))) < 1e-12
    assert abs(lim[7] - (1 - math.exp(-1 / (1.0 * e.fs)))) < 1e-12
    e.set_comp_settings({"ratio": "x", "nada": 1})                  # lixo não muda nada
    assert e.comp_settings == s
    e.set_comp_settings(auto=True)
    assert lim[15] == -1.0
    lim[18], lim[19], lim[20] = 0.5, 10 ** (-9 / 20), 0.25
    pin, gr, pout = e.read_comp_meter()
    assert pin == 0.5 and abs(gr - 9.0) < 1e-9 and pout == 0.25
    assert e.read_comp_meter() == (0.0, 0.0, 0.0)                    # leu e zerou
    e._rebuild(44100)                                               # outra taxa: os ajustes continuam
    assert e._lim[12] == -20.0 and abs(e._lim[7] - (1 - math.exp(-1 / 44100.0))) < 1e-12
    e.instruments.sf = None


def _render_chord(e, seconds=6.0):
    """Acorde de Rhodes + pad com o pedal, gerado pelo próprio motor; -> a mixagem antes da saída."""
    import ampsim.audio.engine as EM
    inst = e.instruments
    inst.set_ready("Rhodes + Pad")
    e.tracks["pads"].set_param("track", "use_amp", False)
    pre = []
    orig = EM.write_output_lim

    def spy(mix, n, out, off, master, lim):
        pre.append(mix[:n].copy())
        orig(mix, n, out, off, master, lim)
    EM.write_output_lim = spy
    try:
        inst.sustain = True
        out = np.zeros((BLOCK, 2), np.float32)
        chords = (((48, 60, 64, 67, 72), 70), ((53, 57, 60, 65, 69), 90), ((55, 59, 62, 67, 71), 110),
                  ((48, 55, 64, 67, 76), 60))                     # forças diferentes, como tocado de verdade
        for chord, vel in chords:
            for nn in chord:
                inst.key_on(nn, vel)
            for _ in range(int(seconds / len(chords) * FS / BLOCK)):
                e._render(None, out, BLOCK)
    finally:
        EM.write_output_lim = orig
    return np.concatenate(pre)


@needs_sf
def test_rhodes_chords_on_the_pedal_compress_the_same_at_any_master():
    """Acordes de Rhodes + pad com o pedal (do próprio motor): Comp. 100 tira >= 6 dB nos picos com o Master
    em 30%, 58% e 100%, a mesma redução nos três; e o caminho do motor (fader -> levels["comp"] -> lim[3] ->
    read_output_meter / read_comp_meter) acende os medidores."""
    from ampsim.audio.engine import AudioEngine
    e = AudioEngine()
    mix = _render_chord(e)
    assert -40.0 < rms_db(mix[FS:]) < -10.0                         # nível realista (sem Master)
    peaks = {pct: run(mix, 1.0, m)[1].max() for pct, m in MASTERS.items()}
    assert max(peaks.values()) - min(peaks.values()) < 1e-9 and peaks[58] >= 6.0, peaks
    # compensação automática: com os 3 presets o volume percebido (RMS de 300 ms, mediana) fica a +-3 dB
    for name, p in outcomp.PRESETS.items():
        d, _ = loudness_change(mix, p)
        assert abs(d) <= 3.0, (name, d)
    # pelo motor: fader Comp. em 100 e Master em 58%
    e2 = AudioEngine()
    e2.master = MASTERS[58]
    e2.instruments.levels["comp"] = 100
    import ampsim.audio.engine as EM
    seen, comp_seen = [], []
    orig = EM.write_output_lim

    def tap(m, n, out, off, master, lim):
        orig(m, n, out, off, master, lim)
        seen.append(e2.read_output_meter()[1])
        comp_seen.append(e2.read_comp_meter()[1])
    EM.write_output_lim = tap
    try:
        _render_chord(e2)
    finally:
        EM.write_output_lim = orig
    assert e2._lim[3] == 1.0
    assert max(comp_seen) >= 6.0 and max(seen) >= max(comp_seen) - 1e-9
    e.instruments.sf = None
    e2.instruments.sf = None


# ------------------------------------------------------------------ efeitos das teclas
def test_drive_and_delay_tone():
    from ampsim.dsp.keysfx import K_DL_DAMP, K_DRV_TONE, KeysFX
    from ampsim.instruments import DEFAULT_FX
    t = np.arange(4096) / FS
    x = 0.3 * np.sin(2 * np.pi * 3000 * t)

    def drive(tone):
        k = KeysFX(FS, 4096)
        k.configure(dict(DEFAULT_FX, drive_on=True, drive=50, drive_tone=tone), 100)
        k.KB[:, 0] = x
        k.KB[:, 1] = x
        k.process(4096)
        return k.KB[:, 0].copy(), k
    open_, k = drive(DEFAULT_FX["drive_tone"])
    assert k.KP[K_DRV_TONE] == 0.0                                   # padrão: aberto (o som de antes)
    g = 1.0 + 0.5 * 14.0
    assert np.allclose(open_, np.tanh(x * g) / math.sqrt(g))
    dark, k = drive(1500)
    assert k.KP[K_DRV_TONE] > 0.0 and rms_db(dark[1000:]) < rms_db(open_[1000:]) - 3.0
    k = KeysFX(FS, 64)
    k.configure(dict(DEFAULT_FX), 100)
    assert abs(k.KP[K_DL_DAMP] - (1 - math.exp(-2 * math.pi * 4500 / FS))) < 1e-12     # padrão de antes
    k.configure(dict(DEFAULT_FX, delay_tone=1500), 100)
    assert abs(k.KP[K_DL_DAMP] - (1 - math.exp(-2 * math.pi * 1500 / FS))) < 1e-12


@needs_sf
def test_keys_reverb_character_goes_to_the_layer_groups_only():
    from ampsim.audio.engine import AudioEngine
    e = AudioEngine()
    inst = e.instruments
    pad_before = inst.sf.get_reverb(4)
    assert inst.sf.get_reverb(0) == pytest.approx((0.5, 0.2, 0.8), abs=1e-6)   # padrão do FluidSynth
    inst.set_reverb_char(rv_size=85, rv_damp=60, rv_width=30, hack=3)
    for g in range(4):
        assert inst.sf.get_reverb(g) == pytest.approx((0.85, 0.6, 0.3), abs=1e-6)
    assert inst.sf.get_reverb(4) == pad_before                        # o pad contínuo tem o dele
    inst.set_reverb_char(rv_size=500)
    assert inst.levels["rv_size"] == 100
    st = inst.get_state()
    inst.set_reverb_char(rv_size=10)
    inst.load_state(st)                                               # vai junto com o timbre
    assert inst.levels["rv_size"] == 100 and inst.sf.get_reverb(1)[0] == pytest.approx(1.0)
    inst.sf = None


# ------------------------------------------------------------------ MIDI
def test_midi_map_output_comp():
    from ampsim import midi_map as MM
    from ampsim.audio.engine import AudioEngine
    info = MM.target_info("out/comp/threshold")
    assert info["kind"] == "knob" and info["group"] == "Saída" and "Limiar" in info["label"]
    assert MM.target_info("out/comp/auto")["kind"] == "switch"
    assert MM.target_info("out/comp/nada") is None and MM.target_info("out/x/threshold") is None
    m = MM.clean_ctl_map({"out/comp/ratio": {"key": ["cc", 0, 21]}, "out/comp/auto": {"key": ["note", 0, 40]}})
    assert set(m) == {"out/comp/ratio", "out/comp/auto"}
    e = AudioEngine()
    c = MM.ControlMap(e)
    c.post("out/comp/threshold", {"key": ["cc", 0, 21]}, "cc", 127)
    assert e.comp_settings["threshold"] == -10.0 and e._lim[12] == -10.0
    c.post("out/comp/auto", {"key": ["note", 0, 40]}, "note", 100)
    assert e.comp_settings["auto"] is False and e._lim[15] == e.comp_settings["makeup"]
    e.instruments.sf = None
