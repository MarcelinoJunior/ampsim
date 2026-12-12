"""Motor de áudio: abre o stream PortAudio e roda o DSP no callback."""
import math
from collections import deque
from threading import get_ident
from time import perf_counter

import numpy as np

from . import devices as dev
from .devices import promote_audio_thread, sd
from .metronome import Metronome
from .sampler import Recorder, Sampler
from .vst import PluginChain, mono_to_stereo, stereo_to_mono
from ..dsp import layout as Ly
from ..dsp.channeleq import ChannelEQ
from ..dsp.kernels import (
    mix_soundfont, peak_inputs, peak_stereo, process_post, process_post_fx, process_post_out, process_pre,
    process_track, render_synth, sum_inputs, write_output_lim, limiter_state,
)
from ..dsp import outcomp
from ..dsp.synth import SynthDSP
from ..dsp.track import TrackDSP
from ..dsp.vocal import VocalChain
from ..dsp.keysfx import KeysFX, add_stereo
from ..dsp.padeq import PadEQ
from ..dsp.worship import DrumSynth, ShimmerDSP, render_drums
from ..instruments import MAX_LAYERS, Instruments, channel_routes

TRACKS = ("guitar", "bass", "pads", "vocal")    # todas as trilhas (engine.tracks)
DSP_TRACKS = ("guitar", "bass", "pads")          # as que são TrackDSP (a Vocal é dsp/vocal.py)
INPUT_TRACKS = ("guitar", "bass")                # TrackDSP com entrada da placa
INPUT_CHANNEL_TRACKS = ("guitar", "bass", "vocal")   # cada uma escolhe o seu canal de entrada
INPUT_SUM = -1                   # canal "1+2": média das entradas 1 e 2 (mesinhas tipo Q-12 com o pan no meio)
MAX_IN_METERS = 8                # medidores das entradas da placa (aba Palco)
# canais de saída com plugins, EQ e medidores próprios (antes do Master): Pad contínuo e Pads (bateria)
BUSES = ("pad", "drums")
TUNER_RING = 1 << 16             # entrada guardada para o afinador (340 ms a 192 kHz)
RTA_N = 8192                    # amostras guardadas para o analisador (ui/analyzer.py)
LAYER_RTA = {f"L{k + 1}": k for k in range(MAX_LAYERS)}


class RtaTap:
    """Anéis do analisador de uma trilha (entrada seca e saída), lidos pela interface enquanto `on`."""

    def __init__(self):
        self.on = False
        self.inp = np.zeros(RTA_N)
        self.out = np.zeros(RTA_N)
        self.pos_in = self.pos_out = 0


class AudioEngine:
    def __init__(self, fs=48000):
        self.fs = float(fs)
        self.tracks = {name: TrackDSP(self.fs) for name in DSP_TRACKS}
        # trilha Vocal (microfone): desligada até alguém ligar, para não abrir o microfone sem querer
        self.tracks["vocal"] = VocalChain(self.fs)
        self.synth = SynthDSP(self.fs)
        self.input_channel = {"guitar": 0, "bass": 1, "vocal": 2}
        self.master = 1.0
        self.muted = False              # mute geral (Alt+Espaço): silencia a saída sem mexer no master
        self.config = dev.AudioConfig()
        self.stream = None
        self.n_in = 0
        self.xruns = 0
        self.overloads = 0              # blocos que demoraram mais que o prazo (a CPU não deu conta)
        self.events = deque(maxlen=400)  # (instante perf_counter, "falha" | "lento"): histórico de falhas
        self._rt_thread = None          # thread do driver já registrada no MMCSS
        self.last_error = None
        self._events = deque()
        self._mix = np.zeros((Ly.MAX_BLOCK, 2))
        self._synth_out = np.zeros((Ly.MAX_BLOCK, 1), dtype=np.float32)
        self._synth_gain = 1.0          # volume da camada que usa o synth (rampa quando muda)
        self._gains = {}                # ganhos da bateria e do pad contínuo, mudando aos poucos
        self._ev = np.zeros((256, 3), dtype=np.int32)
        self.sf_peak = 0.0
        self.out_offset = 0
        self._shim_send = np.zeros(Ly.MAX_BLOCK)
        self._drum_send = np.zeros(Ly.MAX_BLOCK)
        self._drum_ev = np.zeros((64, 2), dtype=np.int64)
        self.start_notes = []           # avisos do último start (taxa ajustada, entrada desligada)
        self.recorder = Recorder()      # REC da aba Faders / Pads
        self.sampler = Sampler()        # gravações tocadas pelos pads
        self.metronome = Metronome(self.fs, Ly.MAX_BLOCK)
        self._lim = limiter_state(self.fs)  # compressor + limitador da saída (ver write_output_lim)
        # caráter do compressor da saída (janela "Compressor da saída", dsp/outcomp.py): fica na sessão
        self.comp_settings = dict(outcomp.DEFAULTS)
        # cópia dos medidores do compressor para a aba Palco (a janela "Compressor da saída" zera os dela)
        self.comp_mon = np.array([0.0, 1.0, 0.0])
        self.click_offset = -2          # saída do click aberta agora (-2 nenhuma, -1 principal, n par n)
        self.sampler.set_fs(self.fs)
        self._route = channel_routes()
        # RTA da aba aberta: entrada seca e saída só desta trilha (anéis lidos pela UI)
        # (aba Equalizador: também "L1"-"L4", "pad" e "master"; rta_claim = ela está usando os anéis)
        self.rta_track = None
        self.rta_claim = None
        self.rta_in = np.zeros(RTA_N)
        self.rta_out = np.zeros(RTA_N)
        self.rta_pos_in = self.rta_pos_out = 0
        # analisador da aba Guitarra/Baixo (no lugar ou em janela): um por trilha, independente da aba Equalizador
        self.track_taps = {name: RtaTap() for name in INPUT_TRACKS}
        # afinador (dsp/tuner.py): só guarda a entrada da trilha escolhida, a análise é na thread da interface
        self.tuner_track = None
        self.tuner_ring = np.zeros(TUNER_RING)
        self.tuner_pos = 0
        self._rta_mix = np.zeros((Ly.MAX_BLOCK, 2))
        self._rta_tmp = np.zeros(Ly.MAX_BLOCK)
        # cadeias FX de plugins VST3 (audio/vst.py): uma por camada das teclas (depois de drive/rotação/
        # delay), uma no Master (antes do compressor/limitador, que continuam protegendo a saída) e uma em
        # cada trilha (TrackDSP.fx_chain: depois do reverb, antes do volume da trilha)
        self.layer_chains = [PluginChain(self.fs, Ly.MAX_BLOCK, f"L{k + 1}") for k in range(MAX_LAYERS)]
        self.master_chain = PluginChain(self.fs, Ly.MAX_BLOCK, "Master")
        self._tap = np.zeros(MAX_LAYERS)          # camadas com FX ligada quando as teclas vão pelo amp
        self._synth_kb = np.zeros((Ly.MAX_BLOCK, 2))   # o synth AmpSim (mono) passando pela FX da camada
        self._pad_tap = np.zeros((Ly.MAX_BLOCK, 2))    # pad contínuo antes/depois do EQ (RTA)
        # canais Pad contínuo e Pads: o som de cada um num buffer próprio, com plugins (cadeia FX) e medidores de
        # entrada (antes dos plugins) e saída (o que vai para o Master); os Pads têm também um EQ de pista
        self.bus_buf = {b: np.zeros((Ly.MAX_BLOCK, 2)) for b in BUSES}
        self.bus_chains = {"pad": PluginChain(self.fs, Ly.MAX_BLOCK, "Pad contínuo"),
                           "drums": PluginChain(self.fs, Ly.MAX_BLOCK, "Pads")}
        self.bus_peaks = {b: np.zeros(2) for b in BUSES}       # [entrada, saída], o maior desde a última leitura
        # entradas da placa: pico de cada canal (medidores com CLIP) e o buffer da entrada "1+2"
        self.in_peaks = np.zeros(MAX_IN_METERS)
        self._in_sum = np.zeros((Ly.MAX_BLOCK, 1), dtype=np.float32)
        self._make_worship()
        self.instruments = Instruments(self)
        self.instruments.start(self.fs, Ly.MAX_BLOCK)
        self.tracks["vocal"].set_bpm(self.instruments.bpm)

    # ------------------------------------------------------------------ eventos do synth
    def send_event(self, kind, a=0, b=0):
        """Thread-safe: chamado pela UI (teclado/mouse) e pela thread de MIDI."""
        self._events.append((kind, a, b))

    def note_on(self, note, velocity=100):
        self.send_event(Ly.EV_NOTE_ON, note, velocity)

    def note_off(self, note):
        self.send_event(Ly.EV_NOTE_OFF, note, 0)

    def all_notes_off(self):
        self.send_event(Ly.EV_ALL_OFF)

    # ------------------------------------------------------------------ stream
    @property
    def running(self):
        return self.stream is not None and self.stream.active

    def start(self, config):
        """Abre o stream com a configuração dada. Lança exceção com mensagem legível se falhar."""
        self.stop()
        self.config = config
        out_dev = dev.find_device(config.hostapi, config.output_device, "output")
        if out_dev is None:
            raise RuntimeError(f"Dispositivo de saída não encontrado: {config.output_device!r}")
        in_dev = None
        if config.input_device:
            in_dev = dev.find_device(config.hostapi, config.input_device, "input")
            if in_dev is None:
                raise RuntimeError(f"Dispositivo de entrada não encontrado: {config.input_device!r}")
        if config.blocksize > Ly.MAX_BLOCK:
            raise RuntimeError(f"Buffer máximo suportado: {Ly.MAX_BLOCK}")
        config, in_dev = self._fit_rate(config, out_dev, in_dev)
        self.config = config

        self._rebuild(config.samplerate)
        click = config.click_offset
        want = max(config.output_offset, click) + 2 if click >= 0 else config.output_offset + 2
        n_out = min(out_dev.max_out, want)
        self.out_offset = min(config.output_offset, max(n_out - 2, 0))
        # click num par próprio (fones da banda) só se a placa tem esse par e não é o principal
        self.click_offset = click if click == -1 or (click >= 0 and click + 2 <= n_out
                                                      and click != self.out_offset) else -2
        lat = config.blocksize / config.samplerate
        extra = None
        if config.hostapi == "Windows WASAPI" and config.wasapi_exclusive:
            extra = sd.WasapiSettings(exclusive=True)
        common = dict(samplerate=config.samplerate, blocksize=config.blocksize, dtype="float32",
                      dither_off=True, clip_off=True)
        if in_dev is not None:
            want = max(2 if self.input_channel[t] == INPUT_SUM else self.input_channel[t] + 1
                       for t in INPUT_CHANNEL_TRACKS)
            self.n_in = max(1, min(in_dev.max_in, want))
            stream = sd.Stream(device=(in_dev.index, out_dev.index), channels=(self.n_in, n_out),
                               latency=(lat, lat), extra_settings=(extra, extra),
                               callback=self._duplex_cb, **common)
        else:
            self.n_in = 0
            stream = sd.OutputStream(device=out_dev.index, channels=n_out, latency=lat,
                                     extra_settings=extra, callback=self._output_cb, **common)
        self.xruns = 0
        self.stream = stream
        stream.start()

    def _fit_rate(self, config, out_dev, in_dev):
        """Ajusta a taxa ao que a placa aceita (ex.: teclado USB só em 44,1 kHz). Se entrada e
        saída não tiverem taxa em comum, abre só a saída. Os avisos ficam em start_notes."""
        import dataclasses

        from .hotplug import is_keyboard_audio

        self.start_notes = []
        if in_dev is not None and is_keyboard_audio(in_dev.name):
            self.start_notes.append(
                f"A entrada “{in_dev.name}” é o som do próprio teclado, que devolve pelo USB o que o "
                "AmpSim toca: usada como guitarra/baixo, ela faz microfonia. O áudio abriu só com a saída.")
            config = dataclasses.replace(config, input_device="")
            in_dev = None
        excl = config.hostapi == "Windows WASAPI" and config.wasapi_exclusive
        in_index = in_dev.index if in_dev is not None else None
        both = dev.supported_rates(out_dev.index, in_index, exclusive=excl)
        if config.samplerate in both:
            return config, in_dev
        if not both and in_dev is not None:
            outs = dev.supported_rates(out_dev.index, None, exclusive=excl)
            if outs:
                self.start_notes.append(
                    f"A entrada “{in_dev.name}” e a saída “{out_dev.name}” não funcionam na mesma taxa: "
                    "o áudio abriu só com a saída (sem guitarra/baixo). Para usar a entrada, escolha uma "
                    "entrada da mesma placa ou um driver ASIO.")
                config = dataclasses.replace(config, input_device="")
                in_dev, both = None, outs
        rate = dev.best_rate(both, config.samplerate)
        if rate is None:
            return config, in_dev                     # deixa o PortAudio explicar o erro
        if rate != config.samplerate:
            self.start_notes.append(f"Taxa ajustada para {rate:,} Hz: “{out_dev.name}” não aceita "
                                    f"{config.samplerate:,} Hz.".replace(",", "."))
            config = dataclasses.replace(config, samplerate=rate)
        return config, in_dev

    def stop(self):
        s, self.stream = self.stream, None
        if s is not None:
            try:
                s.stop()
            finally:
                s.close()

    def latency_ms(self):
        """(entrada, saída, total) em ms, segundo o driver."""
        s = self.stream
        if s is None:
            return 0.0, 0.0, 0.0
        if isinstance(s.latency, tuple):
            li, lo = s.latency
        else:
            li, lo = 0.0, s.latency
        return li * 1000, lo * 1000, (li + lo) * 1000

    def cpu_load(self):
        s = self.stream
        return s.cpu_load if s is not None else 0.0

    def read_output_meter(self):
        """(pico da saída, redução nos picos em dB) desde a última leitura, e zera (interface, ~30x/s).

        O pico é o que vai para as caixas (depois do master, do compressor e do limitador). A redução é a
        total nos picos: compressor (ganho aplicado, sem a compensação) vezes limitador, porque para quem
        toca as duas são "compressão nos picos" (com o Compressor em 0 aparece o que o limitador segura).
        O callback grava em self._lim (sem alocar)."""
        lim = self._lim
        peak, cmin = float(lim[9]), float(lim[10])
        lim[9] = 0.0
        lim[10] = 1.0
        gr = -20.0 * math.log10(cmin) if 0.0 < cmin < 1.0 else 0.0
        return peak, gr

    def read_comp_meter(self):
        """(pico da entrada, redução do compressor em dB, pico da saída) desde a última leitura, e zera: os
        medidores da janela "Compressor da saída" (a entrada é a mixagem antes do compressor e do Master; a
        redução é só a do compressor, sem a compensação e sem o limitador)."""
        lim = self._lim
        pin, cmin, pout = float(lim[18]), float(lim[19]), float(lim[20])
        lim[18] = 0.0
        lim[19] = 1.0
        lim[20] = 0.0
        gr = -20.0 * math.log10(cmin) if 0.0 < cmin < 1.0 else 0.0
        return pin, gr, pout

    def read_comp_monitor(self):
        """Como read_comp_meter, para a aba Palco: (entrada, redução em dB, saída) desde a última leitura."""
        cm = self.comp_mon
        pin, cmin, pout = float(cm[0]), float(cm[1]), float(cm[2])
        cm[0], cm[1], cm[2] = 0.0, 1.0, 0.0
        gr = -20.0 * math.log10(cmin) if 0.0 < cmin < 1.0 else 0.0
        return pin, gr, pout

    def set_comp_settings(self, values=None, **kw):
        """Muda o caráter do compressor da saída (limiar, razão, ataque, release, joelho, compensação).
        Valores fora da faixa são limitados; chaves desconhecidas são ignoradas. -> os ajustes atuais."""
        d = dict(values or {}, **kw)
        self.comp_settings = outcomp.clean(d, self.comp_settings)
        outcomp.apply(self._lim, self.comp_settings, self.fs)
        return self.comp_settings

    def _rebuild(self, fs):
        """Recria os buffers de DSP se a taxa mudou; senão só zera o estado."""
        if float(fs) != self.fs:
            self.fs = float(fs)
            self.sampler.set_fs(self.fs)
            self.metronome.set_fs(self.fs, Ly.MAX_BLOCK)
            self._lim = limiter_state(self.fs)
            outcomp.apply(self._lim, self.comp_settings, self.fs)
            for name in TRACKS:
                old = self.tracks[name]
                t = VocalChain(self.fs) if name == "vocal" else TrackDSP(self.fs)
                t.fx_chain = old.fx_chain          # os plugins continuam carregados (só trocam a taxa)
                t.fx_chain.set_fs(self.fs)
                if name == "vocal":
                    t.bpm = old.bpm
                t.load_state(old.get_state())
                self.tracks[name] = t
            s = SynthDSP(self.fs)
            s.bpm = self.synth.bpm
            s.load_state(self.synth.get_state())
            self.synth = s
            self.instruments.start(self.fs, Ly.MAX_BLOCK)
            self._make_worship()
            for chain in self.layer_chains + [self.master_chain] + list(self.bus_chains.values()):
                chain.set_fs(self.fs)
        else:
            for t in self.tracks.values():
                t.reset_dsp_state()
            self.synth.reset_voices()
        self._events.clear()

    def _make_worship(self):
        self.drums = DrumSynth(self.fs)
        self.shimmer = ShimmerDSP(self.fs, room=0.93, damp=0.25)
        self.drumverb = ShimmerDSP(self.fs, room=0.84, damp=0.35)
        # uma cadeia de efeitos (drive, rotação, delay) por camada das teclas
        self._kbs = np.zeros((MAX_LAYERS, Ly.MAX_BLOCK, 2))
        self.keys_fx = [KeysFX(self.fs, Ly.MAX_BLOCK, self._kbs[k]) for k in range(MAX_LAYERS)]
        self.pad_eq = PadEQ(self.fs)
        # EQ de pista (aba Equalizador): um por camada das teclas (depois dos efeitos e plugins) e o Master
        self.layer_eq = [ChannelEQ(self.fs) for _ in range(MAX_LAYERS)]
        self.master_eq = ChannelEQ(self.fs)
        self.drums_eq = ChannelEQ(self.fs)          # EQ do canal Pads (bateria, sala e gravações)
        if hasattr(self, "instruments"):
            self.instruments.apply_fx()
            self.instruments.apply_pad_eq()
            self.instruments.apply_channel_eq()

    # ------------------------------------------------------------------ callbacks (tempo real)
    def _drain_events(self):
        q = self._events
        ev = self._ev
        n = 0
        while q and n < len(ev):
            k, a, b = q.popleft()
            ev[n, 0] = k
            ev[n, 1] = a
            ev[n, 2] = b
            n += 1
        return n

    def _render(self, indata, outdata, frames):
        mix = self._mix
        tracks = self.tracks
        rec = self.recorder
        if rec.active and rec.source != "out" and indata is not None and rec.source < indata.shape[1]:
            rec.feed(indata[:frames, rec.source:rec.source + 1])
        if indata is not None:
            n_in = indata.shape[1]
            peak_inputs(indata, frames, self.in_peaks)
            for name in INPUT_TRACKS:
                t = tracks[name]
                if t.D[Ly.T_ON] > 0.5:
                    src, ch = self._source(name, indata, n_in, frames)
                    if src is None:
                        continue
                    if name == self.rta_track or self.track_taps[name].on:
                        self._run_track_rta(t, src, ch, frames, mix, name)
                    else:
                        self._run_track(t, src, ch, frames, mix)
            tt = self.tuner_track
            if tt is not None:                          # com a trilha desligada também: só lê a entrada
                src, ch = self._source(tt, indata, n_in, frames)
                if src is not None:
                    self.tuner_pos = _ring_write(self.tuner_ring, self.tuner_pos, src[:frames, ch])
            v = tracks["vocal"]
            if v.running:                               # microfone: cadeia de voz (dsp/vocal.py)
                src, ch = self._source("vocal", indata, n_in, frames)
                if src is not None and self.rta_track == "vocal":
                    self._run_vocal_rta(v, src, ch, frames, mix)
                elif src is not None:
                    v.process(src, ch, frames, mix)
        s = self.synth
        render_synth(self._synth_out, frames, self._ev, self._drain_events(), s.SD, s.VS, s.SST,
                     self.fs)
        t = tracks["pads"]
        inst = self.instruments
        g0 = self._synth_gain
        g = inst.synth_layer_gain()
        if g is None:
            g = g0
        if g != 1.0 or g0 != 1.0:
            buf = self._synth_out[:frames, 0]
            buf *= g if g == g0 else np.linspace(g0, g, frames, dtype=np.float32)
        self._synth_gain = g
        lch = self.layer_chains
        syn = inst.synth_layer_index()              # camada (0-3) que toca o synth AmpSim, ou -1
        leq = self.layer_eq
        rta = self.rta_track
        rta_layer = LAYER_RTA.get(rta, -1)
        if syn >= 0:
            ch = lch[syn]
            fx_on = ch.slots and ch.active
            if fx_on or leq[syn].active or rta_layer == syn:    # FX e EQ da camada no synth (mono): antes da trilha
                kb = self._synth_kb
                mono_to_stereo(self._synth_out, kb, frames)
                if fx_on:
                    ch.process(kb, frames)
                self._layer_eq(syn, kb, frames, rta_layer)
                stereo_to_mono(kb, self._synth_out, frames, False)
        drums_g = self._glide("drums", inst.drums_gain())
        pad_g = self._glide("pad", inst.pad_gain())
        sf = inst.sf
        shim = self._shim_send
        shimmer = inst.shimmer_amount()
        bus_pad, bus_drums = self.bus_buf["pad"], self.bus_buf["drums"]
        bus_pad[:frames] = 0.0
        bus_drums[:frames] = 0.0
        if sf is not None:
            sf.render(frames)
            to_chain = t.D[Ly.T_AMP] > 0.5 and t.D[Ly.T_ON] > 0.5
            tap = self._tap
            for k in range(len(tap)):
                ch = lch[k]
                tap[k] = 1.0 if (to_chain and k != syn and ((ch.slots and ch.active) or leq[k].active
                                                            or rta_layer == k)) else 0.0
            eq = self.pad_eq
            pk = mix_soundfont(sf.buf, frames, bus_pad, bus_drums, self._synth_out, shim, self._kbs, self._route,
                               to_chain,
                               inst.keys_gain(), drums_g, pad_g, shimmer,
                               inst.pad_eq["shimmer"] / 100.0, eq.BQ, eq.Z, eq.P, tap, self._pad_tap)
            if rta == "pad":
                self.rta_pos_in = _ring_write(self.rta_in, self.rta_pos_in, self._pad_tap[:frames, 0])
                self.rta_pos_out = _ring_write(self.rta_out, self.rta_pos_out, self._pad_tap[:frames, 1])
            if to_chain:
                # teclas pelo amplificador: FX e EQ da camada entram antes do amp (o caminho do amp é mono)
                for k in range(len(tap)):
                    if tap[k] > 0.5:
                        kb = self._kbs[k]
                        if lch[k].slots and lch[k].active:
                            lch[k].process(kb, frames)
                        self._layer_eq(k, kb, frames, rta_layer)
                        stereo_to_mono(kb, self._synth_out, frames, True)
            else:
                for k, kfx in enumerate(self.keys_fx):
                    kfx.process(frames)
                    ch = lch[k]
                    if ch.slots and k != syn:
                        ch.process(kfx.KB, frames)
                    if k != syn:
                        self._layer_eq(k, kfx.KB, frames, rta_layer)
                    pk = max(pk, add_stereo(mix, kfx.KB, frames))
            if pk > self.sf_peak:
                self.sf_peak = pk
            if shimmer > 0.0 or inst.cont_key is not None or inst._cp:
                self.shimmer.process(shim, frames, mix, 0.5 + 0.5 * shimmer, 0.3 + 0.6 * shimmer)
        # bateria worship sintetizada + sala da bateria
        q = inst.drum_events
        ev = self._drum_ev
        nev = 0
        while q and nev < len(ev):
            ev[nev, 0], ev[nev, 1] = q.popleft()
            nev += 1
        d = self.drums
        send = self._drum_send
        send[:frames] = 0.0
        render_drums(bus_drums, send, frames, ev, nev, d.DV, d.DT, self.fs, drums_g, d.DS)
        self.drumverb.process(send, frames, bus_drums, 0.25 + inst.levels["drumverb"] / 127.0, 0.0)
        self.sampler.render(bus_drums, frames, drums_g)  # gravações nos pads: volume/mute dos pads
        self._run_bus("pad", frames, mix, rta)          # canais Pad contínuo e Pads: EQ, plugins e medidores
        self._run_bus("drums", frames, mix, rta)
        if t.D[Ly.T_ON] > 0.5:
            self._run_track(t, self._synth_out, 0, frames, mix)
        mc = self.master_chain
        if rta == "master":
            self.rta_pos_in = self._ring_stereo(self.rta_in, self.rta_pos_in, mix, frames)
        if self.master_eq.active:
            self.master_eq.process(mix, frames)             # EQ do Master (aba Equalizador)
        if mc.slots:
            mc.process(mix, frames)                         # FX do Master, antes do compressor/limitador
        if rta == "master":
            self.rta_pos_out = self._ring_stereo(self.rta_out, self.rta_pos_out, mix, frames)
        # compressor da saída (fader Comp.): age na mixagem ANTES do Master (write_output_lim)
        self._lim[3] = inst.levels.get("comp", 0) / 100.0
        write_output_lim(mix, frames, outdata, self.out_offset,
                         self._glide("master", 0.0 if self.muted else self.master), self._lim)
        lim, cm = self._lim, self.comp_mon
        cm[0] = max(cm[0], lim[18])
        cm[1] = min(cm[1], lim[19])
        cm[2] = max(cm[2], lim[20])
        if rec.active and rec.source == "out":
            rec.feed(outdata[:frames, self.out_offset:self.out_offset + 2])
        m = self.metronome
        if m.on and m.render(frames, inst.bpm) and self.click_offset != -2:
            off = self.out_offset if self.click_offset == -1 else self.click_offset
            if off + 2 <= outdata.shape[1] and not (self.muted and self.click_offset == -1):
                outdata[:frames, off] += m.buf[:frames]
                outdata[:frames, off + 1] += m.buf[:frames]

    def _source(self, name, indata, n_in, frames):
        """(buffer, canal) de onde a trilha `name` lê a placa, ou (None, -1) se o canal não existe na entrada
        aberta. Placa de uma entrada só (Guitar Link e parecidas): toda trilha lê a entrada 1. Canal "1+2"
        (INPUT_SUM): a média das entradas 1 e 2."""
        ch = self.input_channel[name]
        if ch == INPUT_SUM:
            if n_in >= 2:
                sum_inputs(indata, frames, self._in_sum)
                return self._in_sum, 0
            ch = 0
        if ch < n_in:
            return indata, ch
        if n_in == 1:
            return indata, 0
        return None, -1

    def effective_channel(self, name):
        """O que a trilha `name` está ouvindo com a placa aberta agora: (texto curto, ok)."""
        ch = self.input_channel[name]
        n = self.n_in
        if n <= 0:
            return "sem entrada", False
        if ch == INPUT_SUM:
            return ("entradas 1+2", True) if n >= 2 else ("entrada 1 (a placa tem uma só)", True)
        if ch < n:
            return f"entrada {ch + 1}", True
        if n == 1:
            return "entrada 1 (a placa tem uma só)", True
        return f"entrada {ch + 1} não existe nesta placa", False

    def _run_bus(self, b, frames, mix, rta):
        """Canal Pad contínuo ou Pads: medidor de entrada, EQ (Pads), plugins e medidor de saída; soma na mixagem."""
        buf = self.bus_buf[b]
        pk = self.bus_peaks[b]
        p = peak_stereo(buf, frames)
        if p > pk[0]:
            pk[0] = p
        if b == "drums":
            if rta == "drums":
                self.rta_pos_in = self._ring_stereo(self.rta_in, self.rta_pos_in, buf, frames)
            if self.drums_eq.active:
                self.drums_eq.process(buf, frames)
        chain = self.bus_chains[b]
        if chain.slots and chain.active:
            chain.process(buf, frames)
        if rta == "drums" and b == "drums":
            self.rta_pos_out = self._ring_stereo(self.rta_out, self.rta_pos_out, buf, frames)
        p = add_stereo(mix, buf, frames)
        if p > pk[1]:
            pk[1] = p

    def read_bus_meters(self):
        """{"pad": (entrada, saída), "drums": (entrada, saída)}: picos desde a última leitura, e zera."""
        out = {}
        for b, pk in self.bus_peaks.items():
            out[b] = (float(pk[0]), float(pk[1]))
            pk[0] = pk[1] = 0.0
        return out

    def read_input_meters(self):
        """Pico de cada entrada da placa aberta desde a última leitura (lista com n_in valores), e zera."""
        n = min(self.n_in, MAX_IN_METERS)
        out = [float(x) for x in self.in_peaks[:n]]
        self.in_peaks[:] = 0.0
        return out

    def _layer_eq(self, k, kb, frames, rta_layer):
        """EQ da camada k no buffer estéreo dela (com o RTA da aba Equalizador, se ela estiver escolhida)."""
        if rta_layer == k:
            self.rta_pos_in = self._ring_stereo(self.rta_in, self.rta_pos_in, kb, frames)
        eq = self.layer_eq[k]
        if eq.active:
            eq.process(kb, frames)
        if rta_layer == k:
            self.rta_pos_out = self._ring_stereo(self.rta_out, self.rta_pos_out, kb, frames)

    def _ring_stereo(self, ring, pos, buf, frames):
        """Guarda no anel do RTA a média dos dois canais de `buf`."""
        tmp = self._rta_tmp[:frames]
        np.add(buf[:frames, 0], buf[:frames, 1], out=tmp)
        tmp *= 0.5
        return _ring_write(ring, pos, tmp)

    def rta_clear(self):
        """Trocou a pista do analisador: não mostra o resto do som da pista anterior."""
        self.rta_in[:] = 0.0
        self.rta_out[:] = 0.0

    def _glide(self, key, target):
        """Ganho que anda ~35% do caminho por bloco (mute e fader sem estalo, ~13 ms)."""
        g = self._gains.get(key, target)
        g = target if abs(target - g) < 1e-3 else g + (target - g) * 0.35
        self._gains[key] = g
        return g

    def _run_track_rta(self, t, indata, ch, frames, mix, name):
        """Como _run_track, guardando entrada e saída da trilha para quem está olhando: a aba Equalizador (rta_track)
        e o analisador da própria trilha."""
        tm = self._rta_mix
        tm[:frames] = 0.0
        self._run_track(t, indata, ch, frames, tm)
        mix[:frames] += tm[:frames]
        tmp = self._rta_tmp[:frames]
        np.add(tm[:frames, 0], tm[:frames, 1], out=tmp)
        tmp *= 0.5
        src = indata[:frames, ch]
        if name == self.rta_track:
            self.rta_pos_out = _ring_write(self.rta_out, self.rta_pos_out, tmp)
            self.rta_pos_in = _ring_write(self.rta_in, self.rta_pos_in, src)
        tap = self.track_taps[name]
        if tap.on:
            tap.pos_out = _ring_write(tap.out, tap.pos_out, tmp)
            tap.pos_in = _ring_write(tap.inp, tap.pos_in, src)

    def tuner_read(self, n):
        """As últimas n amostras da entrada do afinador."""
        ring, pos = self.tuner_ring, self.tuner_pos
        n = min(n, len(ring))
        return ring[pos - n:pos].copy() if pos >= n else np.concatenate((ring[pos - n:], ring[:pos]))

    def _run_vocal_rta(self, v, indata, ch, frames, mix):
        tm = self._rta_mix
        tm[:frames] = 0.0
        v.process(indata, ch, frames, tm)
        mix[:frames] += tm[:frames]
        tmp = self._rta_tmp[:frames]
        np.add(tm[:frames, 0], tm[:frames, 1], out=tmp)
        tmp *= 0.5
        self.rta_pos_out = _ring_write(self.rta_out, self.rta_pos_out, tmp)
        self.rta_pos_in = _ring_write(self.rta_in, self.rta_pos_in, indata[:frames, ch])

    def vocal_channel_ok(self):
        """O canal escolhido para o microfone existe na entrada aberta agora?"""
        return self.effective_channel("vocal")[1]

    @staticmethod
    def _run_track(t, src, ch, frames, mix):
        chain = t.fx_chain
        if chain.slots and chain.active:
            # FX da trilha (plugins VST3): depois do reverb, antes do volume/pan da trilha
            process_pre(src, ch, frames, *t.pre_arrays)
            if t.external_active():
                t.run_external(t.W[0], frames)
            process_post_fx(frames, *t.post_arrays)
            chain.process_lr(t.W[3], t.W[4], frames)
            process_post_out(frames, mix, t.D, t.Z, t.ST, t.W)
        elif t.external_active():
            process_pre(src, ch, frames, *t.pre_arrays)
            t.run_external(t.W[0], frames)
            process_post(frames, mix, *t.post_arrays)
        else:
            process_track(src, ch, frames, mix, *t.arrays)

    def _duplex_cb(self, indata, outdata, frames, time_info, status):
        if self._rt_thread != get_ident():
            self._rt_thread = promote_audio_thread()
        t0 = perf_counter()
        if status:
            self._note_xrun(t0)
        self._render(indata, outdata, frames)
        self._note_time(t0, frames)

    def _output_cb(self, outdata, frames, time_info, status):
        if self._rt_thread != get_ident():
            self._rt_thread = promote_audio_thread()
        t0 = perf_counter()
        if status:
            self._note_xrun(t0)
        self._render(None, outdata, frames)
        self._note_time(t0, frames)

    # ------------------------------------------------------------------ saúde do áudio
    def _note_xrun(self, t):
        """O driver avisou que faltou (ou sobrou) som: um estalo/picote que dá para ouvir."""
        self.xruns += 1
        self.events.append((t, "falha"))

    def _note_time(self, t0, frames):
        if perf_counter() - t0 > frames / self.fs:
            self.overloads += 1
            self.events.append((t0, "lento"))

    @property
    def lost(self):
        """O stream parou sozinho (placa desconectada, driver travou) sem ninguém mandar parar."""
        s = self.stream
        return s is not None and not s.active

    def recent_events(self, seconds=60.0, now=None):
        now = perf_counter() if now is None else now
        return [(t, k) for t, k in list(self.events) if now - t <= seconds]

    def reset_health(self):
        self.xruns = 0
        self.overloads = 0
        self.events.clear()


def _ring_write(buf, pos, x):
    n = len(x)
    end = pos + n
    if end <= len(buf):
        buf[pos:end] = x
    else:
        k = len(buf) - pos
        buf[pos:] = x[:k]
        buf[:n - k] = x[k:]
    return end % len(buf)
