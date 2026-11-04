"""Autotune, Harmonia, afinador e modo fala da trilha Vocal (dsp/vocal.py).

A voz de teste é sintética, mas parecida com voz: pulso rico em harmônicos passando por três formantes, com vibrato
e consoantes quando o teste pede. A afinação da saída é medida por autocorrelação, sem usar o detector do app."""
import time

import numpy as np
import pytest
from scipy.signal import lfilter

from ampsim.dsp import vocal as V
from ampsim.dsp.vocal import HARMONY_VOICES, TUNE_KEYS, VOCAL_EFFECTS, VocalChain, clean_values, default_values, note_name
from ampsim.vocal_presets import VOCAL_FACTORY

FS = 48000.0
KEY_C = TUNE_KEYS.index("C")
KEY_G = TUNE_KEYS.index("G")


@pytest.fixture(scope="module", autouse=True)
def compiled():
    V.warmup(FS)


def hz(midi):
    return 440.0 * 2 ** ((midi - 69.0) / 12.0)


def vowel(f0, seconds=1.0, amp=0.25, fs=FS):
    """f0: número ou array (Hz por amostra)."""
    track = np.full(int(fs * seconds), float(f0)) if np.isscalar(f0) else np.asarray(f0, float)
    phase = np.cumsum(track / fs)
    src = np.zeros(len(track))
    for k in range(1, 41):
        src += (k * track < fs * 0.45) * np.sin(2 * np.pi * k * phase + 0.3 * k) / k
    y = np.zeros(len(src))
    for f, bw in ((700, 90), (1200, 110), (2600, 160)):
        r = np.exp(-np.pi * bw / fs)
        y += lfilter([1 - r], [1, -2 * r * np.cos(2 * np.pi * f / fs), r * r], src)
    return amp * y / np.abs(y).max()


def noise(seconds, amp=0.05, seed=1):
    return np.random.default_rng(seed).standard_normal(int(FS * seconds)) * amp


def pitch_of(y, fs=FS):
    """f0 por autocorrelação (janela longa): independente do detector do app."""
    y = y - y.mean()
    ac = np.fft.irfft(np.abs(np.fft.rfft(y * np.hanning(len(y)), 4 * len(y))) ** 2)
    lo, hi = int(fs / 1200), int(fs / 55)
    k = lo + int(np.argmax(ac[lo:hi]))
    for j in range(lo, k):                     # o primeiro pico quase tão alto: não pega múltiplos do período
        if ac[j] > 0.9 * ac[k] and ac[j] >= ac[j - 1] and ac[j] >= ac[j + 1]:
            k = j
            break
    a, b, c = ac[k - 1], ac[k], ac[k + 1]
    return fs / (k + 0.5 * (a - c) / (a - 2 * b + c))


def midi_of(y):
    return 69.0 + 12.0 * np.log2(pitch_of(y) / 440.0)


def chain(fs=FS, tune_on=True, **tune):
    v = VocalChain(fs)
    v.set_switch("on", True)
    for k, x in tune.items():
        v.set_param("tune", k, x)
    if tune_on:
        v.set_on("tune", True)
    v._snap_gains()
    return v


def tail(y, start=0.4, fs=FS):
    return y[int(start * fs):, 0]


# ---------------------------------------------------------------------------- padrões e bypass
def test_new_effects_are_off_by_default_and_old_sessions_load():
    v = VocalChain(FS)
    assert not v.values["tune"]["on"] and not v.values["harmony"]["on"] and v.values["track"]["talk"] is False
    assert v.values["tune"]["key"] == 0                 # sem tom
    old = {"values": {"comp": {"amount": 70, "on": True}, "track": {"on": True}}}      # sessão da 1.7
    v.load_state(old)
    assert v.values["comp"]["amount"] == 70 and not v.values["tune"]["on"]


@pytest.mark.parametrize("block", [64, 256, 37])
def test_detector_running_does_not_touch_the_voice_with_pedals_off(block):
    x = vowel(220.0, 0.3).astype(np.float32)
    v = chain(tune_on=False)
    y = v.render(x, block=block)
    assert np.array_equal(y[:, 0], x.astype(np.float64))
    assert np.array_equal(y[:, 1], x.astype(np.float64))
    assert v.tuner() is not None                        # e o afinador funciona assim mesmo


def test_clean_values_tune_range_and_garbage():
    d = clean_values({"tune": {"key": 99, "scale": -3, "speed": "rápido", "on": 1},
                      "harmony": {"voices": 1e9, "mix": float("nan")}, "track": {"talk": "sim"}})
    assert d["tune"]["key"] == len(TUNE_KEYS) - 1 and d["tune"]["scale"] == 0
    assert d["tune"]["speed"] == default_values()["tune"]["speed"] and d["tune"]["on"] is False
    assert d["harmony"]["voices"] == len(HARMONY_VOICES) - 1 and d["harmony"]["mix"] == 45
    assert d["track"]["talk"] is False


# ---------------------------------------------------------------------------- corrige a nota
@pytest.mark.parametrize("midi,off", [(45, 35), (57, 30), (57, -40), (69, 25), (81, -30), (60, 20), (40, 30), (64, -25)])
def test_chromatic_pulls_to_the_nearest_note(midi, off):
    x = vowel(hz(midi + off / 100.0))
    v = chain(speed=45)
    y = v.render(x, block=256)
    assert abs(midi_of(tail(y)) - midi) * 100 < 3.0, (midi, off)


@pytest.mark.parametrize("fs", [44100.0, 48000.0, 96000.0])
def test_works_at_every_sample_rate(fs):
    x = vowel(hz(57.3), fs=fs)
    v = chain(fs=fs, speed=45)
    y = v.render(x, block=256)
    assert abs(69.0 + 12.0 * np.log2(pitch_of(y[int(0.4 * fs):, 0], fs) / 440.0) - 57) * 100 < 3.0


@pytest.mark.parametrize("block", [32, 64, 128, 256, 1024])
def test_any_block_size_corrects_the_same(block):
    v = chain(speed=45)
    y = v.render(vowel(hz(57.3)), block=block)
    assert abs(midi_of(tail(y)) - 57) * 100 < 3.0


@pytest.mark.parametrize("sung,key,scale,want", [
    (61.1, KEY_C, 0, 62),            # C#4 não está em C maior: vai para D
    (66.1, KEY_C, 0, 67),            # F#4 vai para G
    (63.2, KEY_C, 1, 63),            # em C menor o D# existe
    (63.2, KEY_C, 0, 64),            # em C maior não existe: vai para E
    (66.2, KEY_G, 0, 66),            # em G maior o F# existe
    (60.8, KEY_G, 0, 60),            # C#4 em G maior: C é mais perto que D
])
def test_key_and_scale_choose_the_target(sung, key, scale, want):
    v = chain(speed=60, key=key, scale=scale)
    y = v.render(vowel(hz(sung)), block=256)
    assert abs(midi_of(tail(y)) - want) * 100 < 5.0, (sung, want)
    assert v.tuner()["target"] == note_name(want)


def test_no_key_lets_every_note_through():
    v = chain(speed=60)                                 # sem tom
    y = v.render(vowel(hz(61.1)), block=256)
    assert abs(midi_of(tail(y)) - 61) * 100 < 3.0


def test_amount_and_tolerance():
    x = vowel(hz(57.4))
    half = chain(speed=60, amount=50, tolerance=0).render(x, block=256)
    assert abs(midi_of(tail(half)) - 57.2) * 100 < 5.0          # corrige metade do erro
    x = vowel(hz(57.08))
    near = chain(speed=60, tolerance=20).render(x, block=256)
    assert abs(midi_of(tail(near)) - 57.08) * 100 < 3.0         # dentro da tolerância: não mexe
    far = chain(speed=60, tolerance=0).render(x, block=256)
    assert abs(midi_of(tail(far)) - 57.0) * 100 < 3.0


def _pitch_track(y, hop=480, win=2400):
    return np.array([midi_of(y[i:i + win]) for i in range(0, len(y) - win, hop)])


def test_speed_low_keeps_vibrato_high_flattens_it():
    t = np.arange(int(2 * FS)) / FS
    x = vowel(220 * 2 ** (40 * np.sin(2 * np.pi * 5.5 * t) / 1200))
    natural = _pitch_track(chain(speed=10).render(x, block=256)[int(0.5 * FS):, 0])
    robotic = _pitch_track(chain(speed=100).render(x, block=256)[int(0.5 * FS):, 0])
    sung = _pitch_track(x[int(0.5 * FS):])
    assert natural.std() > 0.8 * sung.std()
    assert robotic.std() < 0.4 * sung.std()
    assert abs(natural.mean() - 57) * 100 < 3 and abs(robotic.mean() - 57) * 100 < 3


def test_melody_follows_each_note_with_consonants_between():
    """Três notas desafinadas separadas por um "S": cada uma chega na nota certa, e o S passa."""
    parts = []
    notes = [(57, 25), (60, -30), (64, 20)]
    for midi, off in notes:
        parts += [vowel(hz(midi + off / 100.0), 0.6), noise(0.08)]
    x = np.concatenate(parts)
    y = chain(speed=60, key=KEY_C).render(x, block=256)[:, 0]
    pos = 0.0
    for midi, _off in notes:
        seg = y[int((pos + 0.3) * FS):int((pos + 0.6) * FS)]
        assert abs(midi_of(seg) - midi) * 100 < 5.0, midi
        pos += 0.68


def test_note_near_the_boundary_does_not_flip_flop():
    """Afinação entre duas notas, com vibrato atravessando a fronteira: o alvo não fica pulando."""
    t = np.arange(int(2 * FS)) / FS
    x = vowel(hz(57.5) * 2 ** (10 * np.sin(2 * np.pi * 5.0 * t) / 1200))
    v = chain(speed=60)
    src = x.astype(np.float32).reshape(-1, 1)
    mix = np.zeros((256, 2))
    targets = []
    for i in range(0, len(x) - 256, 256):
        v.process(src[i:i + 256], 0, 256, mix)
        targets.append(int(v.VS[V.S_AT_NOTE]))
    targets = np.array(targets[60:])
    assert np.count_nonzero(np.diff(targets)) <= 1


# ---------------------------------------------------------------------------- som limpo e atraso
def test_splices_do_not_click():
    """A correção mais pesada (quase meio tom) sem estalo: nada de salto maior que na entrada."""
    x = vowel(hz(57.45), 2.0)
    y = chain(speed=100).render(x, block=256)[int(0.3 * FS):, 0]
    assert np.abs(np.diff(y)).max() < 1.5 * np.abs(np.diff(x)).max()
    # o volume não pisca nas emendas: média por períodos de 20 ms quase constante
    frame = 960
    rms = np.sqrt(np.convolve(y ** 2, np.ones(frame) / frame, "valid"))
    assert 20 * np.log10(rms.max() / rms.min()) < 1.5


@pytest.mark.parametrize("midi", [45, 57, 69, 81])
def test_latency_stays_low_for_live_monitoring(midi):
    """O atraso é o que importa ao vivo: nunca passa de ~1 período + 2 ms, na voz grave ou aguda."""
    x = vowel(hz(midi + 0.3), 1.5)
    v = chain(speed=60)
    src = x.astype(np.float32).reshape(-1, 1)
    mix = np.zeros((256, 2))
    worst = 0.0
    for i in range(0, int(0.2 * FS), 256):
        v.process(src[i:i + 256], 0, 256, mix)
    for i in range(int(0.2 * FS), len(x) - 256, 256):
        v.process(src[i:i + 256], 0, 256, mix)
        worst = max(worst, v.tune_latency_ms())
    assert worst < 1000.0 / hz(midi) * 1.25 + 2.0, worst
    assert worst > 0.0


def test_latency_measured_on_the_output():
    """Medido na saída, com um estalo depois da voz: bate com o que a tela informa."""
    x = np.concatenate([vowel(hz(57), 0.5), np.zeros(4800)])
    x[-2400] = 0.8
    v = chain(speed=60)
    y = v.render(x, block=256)[:, 0]
    found = np.argmax(np.abs(y[-2400:]))
    assert abs(found / FS * 1000.0 - v.tune_latency_ms()) < 1.0
    assert found / FS * 1000.0 < 8.0


def test_consonant_and_noise_pass_at_same_level():
    x = noise(0.5)
    y = chain(speed=100).render(x, block=256)[int(0.1 * FS):, 0]
    ratio = 20 * np.log10(np.std(y) / np.std(x[int(0.1 * FS):]))
    assert abs(ratio) < 0.5
    assert chain(speed=100).VS[V.S_AT_F0] == 0.0


def test_silence_and_quiet_room_noise_have_no_note():
    v = chain()
    v.render(np.zeros(int(0.5 * FS)))
    assert v.tuner() is None
    v.render(noise(0.5, amp=10 ** (-70 / 20)))
    assert v.tuner() is None
    assert v.VS[V.S_AT_CORR] == 0.0


def test_toggle_is_click_free_and_returns_to_exact_bypass():
    x = vowel(hz(57.3), 1.0).astype(np.float32)
    v = chain(speed=60)
    src = x.reshape(-1, 1)
    mix = np.zeros((256, 2))
    out = []

    def run(a, b):
        for i in range(a, b, 256):
            mix[:] = 0
            v.process(src[i:i + 256], 0, 256, mix)
            out.append(mix[:256, 0].copy())

    run(0, 19200)
    v.set_on("tune", False)                             # desliga cantando
    run(19200, 28800)
    y = np.concatenate(out)
    assert np.abs(np.diff(y)).max() < 1.5 * np.abs(np.diff(x)).max()
    # depois da rampa, é a entrada bit a bit
    assert np.array_equal(y[24000:28800], x[24000:28800].astype(np.float64))
    assert v.tune_latency_ms() == 0.0
    v.set_on("tune", True)                              # liga cantando
    out.clear()
    run(28800, 38400)
    y = np.concatenate(out)
    assert np.abs(np.diff(y)).max() < 1.5 * np.abs(np.diff(x)).max()
    assert v.tune_latency_ms() > 0.0


def test_extreme_input_stays_finite():
    for x in (np.sign(np.sin(np.arange(24000) * 0.03)) * 0.99,    # onda quadrada no máximo
              noise(0.5, amp=0.9),
              np.zeros(4800)):
        v = chain(speed=100)
        v.set_on("harmony", True)
        y = v.render(np.clip(x, -1, 1))
        assert np.all(np.isfinite(y)) and np.abs(y).max() < 4.0


def test_sweep_up_and_down_through_the_whole_range():
    """Deslizando de 80 Hz a 1 kHz e de volta: sem travar, sem estourar, sem NaN."""
    n = int(3 * FS)
    f = 80 * (1000 / 80) ** (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(n) / n))
    v = chain(speed=100)
    v.set_on("harmony", True)
    y = v.render(vowel(f))
    assert np.all(np.isfinite(y)) and np.abs(y).max() < 3.0


# ---------------------------------------------------------------------------- afinador
@pytest.mark.parametrize("midi", [40, 48, 57, 69, 76, 81, 84])
def test_tuner_reads_the_sung_note(midi):
    v = chain(tune_on=False)
    v.render(vowel(hz(midi + 0.12), 0.4))
    t = v.tuner()
    assert t["note"] == note_name(midi)
    assert abs(t["cents"] - 12) < 3.0, t


def test_tuner_ignores_a_low_octave_harmonic_heavy_voice():
    """Voz com o segundo harmônico mais forte que a fundamental: continua lendo a nota, não a oitava."""
    t = np.arange(int(0.5 * FS)) / FS
    x = 0.1 * np.sin(2 * np.pi * 150 * t) + 0.2 * np.sin(2 * np.pi * 300 * t) + 0.05 * np.sin(2 * np.pi * 450 * t)
    v = chain(tune_on=False)
    v.render(x)
    assert abs(v.VS[V.S_AT_F0] - 150) < 2


def test_tuner_goes_blank_after_singing():
    v = chain(tune_on=False)
    v.render(vowel(220.0, 0.3))
    assert v.tuner() is not None
    v.render(np.zeros(int(0.3 * FS)))
    assert v.tuner() is None


def test_note_names():
    assert note_name(69) == "A4" and note_name(60) == "C4" and note_name(57) == "A3" and note_name(61) == "C#4"


# ---------------------------------------------------------------------------- seguir o tom do pad
def test_follow_pad_key():
    v = chain(speed=60, key=V.KEY_FOLLOW_PAD)
    assert v.tune_key_text() == "qualquer nota"         # sem pad: como "sem tom"
    y = v.render(vowel(hz(61.1)), block=256)
    assert abs(midi_of(tail(y)) - 61) * 100 < 3.0
    v = chain(speed=60, key=V.KEY_FOLLOW_PAD)
    v.set_pad_root(0)                                   # pad em C
    assert v.tune_key_text() == "C maior"
    y = v.render(vowel(hz(61.1)), block=256)
    assert abs(midi_of(tail(y)) - 62) * 100 < 5.0
    # a escala vem do seletor; a escolha manual ignora o pad
    v.set_param("tune", "scale", 1)
    assert v.tune_key_text() == "C menor"
    v.set_param("tune", "key", KEY_G)
    v.set_pad_root(4)
    assert v.tune_key_text() == "G menor"


def test_pad_tells_the_vocal_track_its_key():
    from ampsim.audio.engine import AudioEngine
    from ampsim.instruments import PAD_FOLLOW
    e = AudioEngine(FS)
    v, inst = e.tracks["vocal"], e.instruments
    inst.cont_key = "D"
    inst._sync_vocal_key()
    assert v.pad_root == 2
    inst.set_pad_follow(PAD_FOLLOW[1])                  # seguindo os acordes: o tom do pad não é o da música
    assert v.pad_root is None
    inst.set_pad_follow(PAD_FOLLOW[0])
    assert v.pad_root == 2
    inst.stop_cont_pad()
    assert v.pad_root is None
    inst.cont_key = "A"
    inst._sync_vocal_key()
    e._rebuild(44100)                                   # mudou a taxa da placa: o pad para, e o tom dele some junto
    assert inst.cont_key is None and e.tracks["vocal"].pad_root is None and e.tracks["vocal"].fs == 44100


# ---------------------------------------------------------------------------- presets
def test_preset_never_changes_the_key():
    v = chain(key=KEY_G, scale=1)
    for name, preset in VOCAL_FACTORY.items():
        v.apply_preset(preset)
        assert v.values["tune"]["key"] == KEY_G and v.values["tune"]["scale"] == 1, name
    assert v.tune_key_text() == "G menor"
    v.apply_preset({"values": {"tune": {"key": 3, "on": True, "speed": 77}}})
    assert v.values["tune"]["key"] == KEY_G and v.values["tune"]["on"] and v.values["tune"]["speed"] == 77


def test_old_presets_leave_tune_off_new_ones_turn_it_on():
    assert "tune" not in VOCAL_FACTORY["Voz limpa (culto)"]["values"]
    v = chain()
    v.apply_preset(VOCAL_FACTORY["Voz limpa (culto)"])
    assert not v.values["tune"]["on"]
    v.apply_preset(VOCAL_FACTORY["Afinação natural (culto)"])
    assert v.values["tune"]["on"]
    v.apply_preset(VOCAL_FACTORY["Harmonia em terças"])
    assert v.values["tune"]["on"] and v.values["harmony"]["on"]


# ---------------------------------------------------------------------------- harmonia
def harmony_chain(voices, key=KEY_C, **kw):
    v = VocalChain(FS)
    v.set_switch("on", True)
    v.set_param("tune", "key", key)
    v.set_param("harmony", "voices", voices)
    v.set_param("harmony", "mix", 100)
    for k, x in kw.items():
        v.set_param("harmony", k, x)
    v.set_on("harmony", True)
    v._snap_gains()
    return v


def wet_of(v, x, start=0.4):
    """Só as vozes geradas: como a voz principal passa intacta, é a saída menos a entrada."""
    y = v.render(x, block=256)
    return (y - x[:, None])[int(start * FS):]


@pytest.mark.parametrize("sung,voices,want", [
    (57, 0, 60),     # A3, terça acima em C maior: C4 (terça menor, a nota da escala)
    (60, 0, 64),     # C4, terça acima: E4 (terça maior)
    (57, 1, 53),     # A3, terça abaixo: F3
    (57, 2, 64),     # A3, quinta acima: E4
    (59, 2, 65),     # B3, quinta acima em C maior: F4 (quinta diminuta, a nota da escala)
    (57, 3, 52),     # A3, quarta abaixo: E3
    (57, 4, 45),     # A3, oitava abaixo: A2
])
def test_harmony_lands_on_the_notes_of_the_key(sung, voices, want):
    wet = wet_of(harmony_chain(voices), vowel(hz(sung)))
    assert abs(midi_of(wet.mean(axis=1)) - want) * 100 < 8.0, (sung, voices, want)


def test_harmony_without_key_uses_fixed_intervals():
    wet = wet_of(harmony_chain(0, key=0), vowel(hz(57)))     # terça maior: 4 semitons
    assert abs(midi_of(wet.mean(axis=1)) - 61) * 100 < 8.0


@pytest.mark.parametrize("voices,low,high", [(5, 60, 64), (6, 53, 60)])
def test_two_voices_spread_across_the_stereo(voices, low, high):
    v = harmony_chain(voices, width=100)
    wet = wet_of(v, vowel(hz(57)))
    left, right = wet[:, 0], wet[:, 1]
    assert abs(midi_of(left) - low if voices == 5 else midi_of(left) - high) * 100 < 12.0
    assert np.std(left - right) > 0.3 * np.std(left)
    v0 = harmony_chain(voices, width=0)
    wet0 = wet_of(v0, vowel(hz(57)))
    assert np.allclose(wet0[:, 0], wet0[:, 1])


def test_one_harmony_voice_stays_in_the_center():
    wet = wet_of(harmony_chain(0, width=100), vowel(hz(57)))
    assert np.allclose(wet[:, 0], wet[:, 1])


def test_harmony_keeps_the_formants_of_the_voice():
    """PSOLA: a nota sobe, as ressonâncias da voz ficam no lugar (sem voz de esquilo)."""
    x = vowel(hz(57))
    wet = wet_of(harmony_chain(2), x).mean(axis=1)
    def centroid(s):
        p = np.abs(np.fft.rfft(s * np.hanning(len(s)))) ** 2
        f = np.fft.rfftfreq(len(s), 1 / FS)
        band = (f > 300) & (f < 4000)
        return (p[band] * f[band]).sum() / p[band].sum()
    dry = centroid(x[int(0.4 * FS):])
    assert abs(centroid(wet) - dry) / dry < 0.2         # quinta acima deslocaria 50% se fosse leitura acelerada


def test_harmony_is_silent_on_consonants_and_silence():
    x = noise(0.5)
    wet = wet_of(harmony_chain(0), x, start=0.1)
    assert np.abs(wet).max() < 1e-7                     # só o arredondamento de float32 da entrada
    x = np.concatenate([vowel(hz(57), 0.3), np.zeros(int(0.3 * FS))])
    v = harmony_chain(0)
    y = v.render(x, block=256)
    assert np.abs(y[-2400:]).max() < 1e-6


def test_harmony_level_is_balanced_across_intervals():
    x = vowel(hz(57))
    ref = np.std(x[int(0.4 * FS):])
    for i in range(5):                                  # uma voz, em mix 100%
        wet = wet_of(harmony_chain(i), x).mean(axis=1)
        assert -7.0 < 20 * np.log10(np.std(wet) / ref) < 2.0, HARMONY_VOICES[i][0]


def test_harmony_follows_the_corrected_note():
    """Com Autotune e Harmonia juntos, as duas vozes ficam certas mesmo com a pessoa desafinada."""
    x = vowel(hz(57.35))
    v = harmony_chain(0)
    v.set_param("tune", "speed", 60)
    v.set_on("tune", True)
    y = v.render(x, block=256)
    assert v.tuner()["target"] == "A3"
    # só a harmonia, comparando com a mesma cadeia sem ela
    w = chain(speed=60, key=KEY_C)
    dry = w.render(x, block=256)
    n = int(0.45 * FS)
    assert abs(midi_of(dry[n:, 0]) - 57) * 100 < 3.0
    spec = np.abs(np.fft.rfft(y[n:, 0] * np.hanning(len(y) - n)))
    f = np.fft.rfftfreq(len(y) - n, 1 / FS)
    target = hz(60)
    band = (f > target - 8) & (f < target + 8)
    off = (f > target * 1.02) & (f < target * 1.04)
    assert spec[band].max() > 5 * spec[off].max()       # o C4 da harmonia está lá, limpo


def test_harmony_off_fades_and_returns_to_bypass():
    x = vowel(hz(57), 0.8).astype(np.float32)
    v = harmony_chain(0)
    src = x.reshape(-1, 1)
    mix = np.zeros((256, 2))
    for i in range(0, 19200, 256):
        v.process(src[i:i + 256], 0, 256, mix)
    v.set_on("harmony", False)
    out = []
    for i in range(19200, 38400, 256):
        mix[:] = 0
        v.process(src[i:i + 256], 0, 256, mix)
        out.append(mix[:256, 0].copy())
    y = np.concatenate(out)
    tail_in = x[19200:19200 + len(y)].astype(np.float64)
    assert np.array_equal(y[-4800:], tail_in[-4800:])


# ---------------------------------------------------------------------------- modo fala
def talk_chain():
    v = chain(speed=60)
    for k in ("harmony", "double", "delay", "reverb"):
        v.set_on(k, True)
    return v


def test_talk_mode_gives_the_dry_voice_and_keeps_the_settings():
    x = vowel(hz(57.3), 2.0).astype(np.float32)
    v = talk_chain()
    before = {k: dict(v.values[k]) for k in ("tune", "harmony", "double", "delay", "reverb")}
    v.render(x[:48000])
    v.set_switch("talk", True)
    assert not v.tune_active()
    v.render(np.zeros(int(3 * FS)))                     # as caudas terminam
    y = v.render(x[48000:])
    assert np.allclose(y[:, 0], x[48000:].astype(np.float64), atol=1e-3)
    assert {k: {p: q for p, q in v.values[k].items()} for k in before} == before     # nada foi perdido
    v.set_switch("talk", False)
    assert v.tune_active()
    y = v.render(x[48000:])
    assert not np.allclose(y[:, 0], x[48000:].astype(np.float64), atol=1e-3)         # os efeitos voltaram


def test_talk_mode_lets_tails_ring_out_instead_of_cutting():
    x = vowel(hz(57), 0.5).astype(np.float32)
    v = chain(tune_on=False)
    v.set_param("reverb", "mix", 100)
    v.set_on("reverb", True)
    v.render(x)
    v.set_switch("talk", True)
    y = v.render(np.zeros(int(0.3 * FS)))
    assert np.abs(y[:4800]).max() > 1e-3                # o reverb que estava no ar continua
    assert np.abs(np.diff(y[:, 0])).max() < 0.05        # sem estalo
    # e a voz nova não entra nele
    v.render(np.zeros(int(4 * FS)))
    w = v.render(x)
    assert np.allclose(w[:, 0] - w[:, 1], 0.0, atol=1e-6)
    assert abs(np.std(w[:, 0]) - np.std(x)) < 1e-3


def test_talk_mode_survives_state_roundtrip():
    v = chain()
    v.set_switch("talk", True)
    w = VocalChain(FS)
    w.load_state(v.get_state())
    assert w.values["track"]["talk"] and w.VP[V.P_TALK] == 0.0 and w.VP[V.P_AT_ON] == 0.0


# ---------------------------------------------------------------------------- integração
def test_plugin_nan_recovers_with_tune_and_harmony_on():
    class Bad:
        active = True
        slots = (1,)
        bad = True

        def process(self, KB, n):
            if self.bad:
                KB[0, 0] = np.nan

    v = chain(speed=60)
    v.set_on("harmony", True)
    v.fx_chain = Bad()
    x = vowel(hz(57), 0.3)
    y = v.render(x)
    assert np.all(np.isfinite(y))
    v.fx_chain.bad = False
    y = v.render(x)
    assert np.all(np.isfinite(y)) and np.abs(y).max() > 0.01
    assert np.all(np.isfinite(v.VS)) and np.all(np.isfinite(v.HB)) and np.all(np.isfinite(v.OB))


def test_engine_rate_change_keeps_key_and_correction():
    from ampsim.audio.engine import AudioEngine
    e = AudioEngine(FS)
    v = e.tracks["vocal"]
    v.set_param("tune", "key", KEY_G)
    v.set_on("tune", True)
    v.set_switch("on", True)
    e._rebuild(44100)
    w = e.tracks["vocal"]
    assert w.values["tune"]["key"] == KEY_G and w.values["tune"]["on"] and w.tune_key_text() == "G maior"
    x = vowel(hz(66.2), fs=44100.0).astype(np.float32).reshape(-1, 1)
    w._snap_gains()
    y = w.render(x[:, 0], block=256)
    assert abs(69 + 12 * np.log2(pitch_of(y[int(0.4 * 44100):, 0], 44100.0) / 440) - 66) * 100 < 5.0


def test_cpu_with_everything_on():
    v = chain(speed=60)
    for e in VOCAL_EFFECTS:
        v.set_on(e.key, True)
    v.set_param("harmony", "voices", 5)
    x = vowel(hz(57), 1.0).astype(np.float32).reshape(-1, 1)
    mix = np.zeros((256, 2))
    for i in range(0, 48000 - 256, 256):
        v.process(x[i:i + 256], 0, 256, mix)
    total = 0.0
    blocks = 0
    for _ in range(3):
        for i in range(0, 48000 - 256, 256):
            t0 = time.perf_counter()
            v.process(x[i:i + 256], 0, 256, mix)
            total += time.perf_counter() - t0
            blocks += 1
    per = total / blocks
    budget = 256 / FS
    print(f"\nvocal completa com afinação: {per * 1e6:.1f} us por bloco de 256 ({100 * per / budget:.1f}% do prazo)")
    assert per < 0.15 * budget


def test_rough_real_world_voice_jitter_breath_and_room_noise():
    """Voz menos perfeita: afinação tremendo um pouco, volume oscilando e chiado por baixo."""
    rng = np.random.default_rng(11)
    n = int(1.5 * FS)
    jitter = np.convolve(rng.standard_normal(n), np.ones(480) / 480, "same") * 60       # alguns cents
    x = vowel(hz(57.25) * 2 ** (jitter / 1200))
    x = x * (1 + 0.2 * np.sin(2 * np.pi * 4.0 * np.arange(n) / FS)) + rng.standard_normal(n) * 10 ** (-40 / 20)
    v = chain(speed=45)
    y = v.render(np.clip(x, -1, 1), block=256)
    assert abs(midi_of(y[int(0.4 * FS):, 0]) - 57) * 100 < 5.0
    assert v.tuner()["note"] == "A3"
