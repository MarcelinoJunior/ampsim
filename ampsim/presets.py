"""Presets de fábrica. Só é preciso listar o que difere do padrão."""
from .vocal_presets import DEFAULT_VOCAL_PRESET, VOCAL_FACTORY


def _p(on, **values):
    """on = efeitos ligados; values = {efeito: {param: valor}}."""
    vals = {k: dict(v) for k, v in values.items()}
    for eff in on:
        vals.setdefault(eff, {})["on"] = True
    return {"values": vals}


def _nam(capture, cab, extra=(), treble_cut=False, eq=None, **values):
    """Timbre com captura NAM no lugar do amplificador interno (as capturas são só o amp,
    sem falante, então o gabinete do AmpSim fica ligado)."""
    on = ("nam", "cab") + tuple(extra)
    values.setdefault("cab", {})["model"] = cab
    values["nam"] = dict(file=capture)
    if treble_cut:      # captura muito brilhante: segura os agudos no EQ
        values["eq"] = dict(b3=-2, b4=-5)
        on += ("eq",)
    return _p(on, **values)


FACTORY = {
    "guitar": {
        "Crunch Clássico": _p(("gate", "amp", "cab", "reverb"),
                              amp=dict(model=1, gain=5.5, bass=5, mid=6, treble=6, presence=5, master=6),
                              cab=dict(model=0), reverb=dict(mix=15)),
        "Limpo com Chorus": _p(("comp", "amp", "cab", "chorus", "reverb"),
                               comp=dict(threshold=-24, ratio=3, makeup=5),
                               amp=dict(model=0, gain=3, bass=5, mid=4, treble=6.5, presence=6),
                               cab=dict(model=2), chorus=dict(rate=0.7, depth=55, mix=45),
                               reverb=dict(size=60, mix=25)),
        "Solo com Delay": _p(("gate", "overdrive", "amp", "cab", "delay", "reverb"),
                             overdrive=dict(drive=3, tone=6, level=7),
                             amp=dict(model=5, gain=7, bass=5, mid=7, treble=5.5, presence=6, master=6),
                             cab=dict(model=0), delay=dict(time=420, feedback=35, mix=25, tone=5),
                             reverb=dict(mix=18)),
        "Hi-Gain Rítmico": _p(("gate", "overdrive", "amp", "cab", "eq"),
                              gate=dict(threshold=-55, release=40),
                              overdrive=dict(drive=0.5, tone=6, level=7),
                              amp=dict(model=2, gain=7.5, bass=6, mid=4, treble=6.5, presence=6.5, master=6),
                              cab=dict(model=0), eq=dict(b0=-2, b1=-2, b4=1)),
        "Brit 800 Rock": _p(("gate", "amp", "cab", "reverb"),
                            amp=dict(model=5, gain=6, bass=5.5, mid=6.5, treble=6, presence=6, master=6),
                            cab=dict(model=0), reverb=dict(mix=12)),
        "AC Top Boost Jangle": _p(("comp", "amp", "cab", "delay", "reverb"),
                                  comp=dict(threshold=-26, ratio=3, makeup=5),
                                  amp=dict(model=6, gain=4.5, bass=4.5, mid=5, treble=6.5, presence=5,
                                           master=6),
                                  cab=dict(model=1), delay=dict(time=360, feedback=25, mix=18),
                                  reverb=dict(size=55, mix=22)),
        "NAM · Fender Twin Limpo": _nam("Fender Twin Reverb (limpo)", cab=1, extra=("chorus", "reverb"),
                                        eq=None, reverb=dict(size=60, mix=25),
                                        chorus=dict(rate=0.6, depth=40, mix=35), treble_cut=True),
        "NAM · Vox AC15 Top Boost": _nam("Vox AC15 Top Boost", cab=1, extra=("reverb",),
                                         reverb=dict(size=50, mix=20)),
        "NAM · JCM2000 Crunch": _nam("Marshall JCM2000 Crunch", cab=0, extra=("reverb",),
                                     reverb=dict(mix=12)),
        "NAM · JCM900 Lead": _nam("Marshall JCM900 Lead", cab=0, extra=("delay", "reverb"),
                                  delay=dict(time=420, feedback=30, mix=22, tone=5),
                                  reverb=dict(mix=15)),
        "NAM · Mesa Mark IV": _nam("Mesa Boogie Mark IV", cab=0, extra=("reverb",), reverb=dict(mix=12)),
        "NAM · 5150 Metal": _nam("EVH 5150 Block Letter (boost)", cab=0, extra=()),
        "NAM · Soldano Crunch": _nam("Soldano SLO pedal (crunch)", cab=0, extra=("reverb",),
                                     reverb=dict(mix=12)),
        "NAM · Orange Rockerverb": _nam("Orange Rockerverb", cab=0, extra=("reverb",),
                                        reverb=dict(mix=15)),
        # receitas das pedaleiras: amp (ou captura de amp famoso) + comp/drive antes + delay e reverb depois
        "Worship · Delay Pontuado": _nam("Vox AC15 Top Boost", cab=1, extra=("comp", "delay", "reverb"),
                                         comp=dict(threshold=-24, ratio=3, makeup=4),
                                         delay=dict(time=450, feedback=38, mix=32, tone=6),
                                         reverb=dict(size=70, damping=40, mix=28)),
        "Worship · Ambiente Infinito": _nam("Magnatone Super 59 (limpo)", cab=1, extra=("comp", "chorus", "delay", "reverb"),
                                            comp=dict(threshold=-26, ratio=3, makeup=4),
                                            chorus=dict(rate=0.35, depth=45, mix=30),
                                            delay=dict(time=600, feedback=58, mix=36, tone=4, ping=1),
                                            reverb=dict(size=92, damping=55, mix=46)),
        "Worship · Crunch Aberto": _nam("Friedman Dirty Shirley (crunch)", cab=1, extra=("delay", "reverb"),
                                        delay=dict(time=450, feedback=30, mix=20, tone=5),
                                        reverb=dict(size=70, mix=24)),
        "Limpo · JC Chorus": _p(("comp", "amp", "cab", "chorus", "reverb"),
                                comp=dict(threshold=-24, ratio=3, makeup=4),
                                amp=dict(model=8, gain=4, bass=5, mid=5, treble=6, presence=5.5, master=6),
                                cab=dict(model=1), chorus=dict(rate=0.9, depth=60, mix=50),
                                reverb=dict(size=50, mix=16)),
        "Limpo · Magnatone": _nam("Magnatone Super 59 (limpo)", cab=1, extra=("reverb",),
                                  reverb=dict(size=55, mix=18)),
        "Limpo · Dirty Shirley": _nam("Friedman Dirty Shirley (limpo)", cab=1, extra=("comp", "reverb"),
                                      comp=dict(threshold=-24, ratio=3, makeup=3),
                                      reverb=dict(size=55, mix=18)),
        "Limpo · JVM": _nam("Marshall JVM Clean", cab=0, extra=("chorus", "reverb"),
                            chorus=dict(rate=0.6, depth=35, mix=25), reverb=dict(size=55, mix=18)),
        "Limpo · Funk Seco": _p(("comp", "amp", "cab", "eq"),
                                comp=dict(threshold=-30, ratio=5, attack=3, release=80, makeup=7),
                                amp=dict(model=0, gain=3, bass=4, mid=5, treble=6.5, presence=6, master=6),
                                cab=dict(model=2), eq=dict(b0=-2, b2=1, b3=2)),
        "Limpo · Jazz Quente": _p(("amp", "cab", "reverb"),
                                  amp=dict(model=0, gain=3, bass=6.5, mid=5, treble=3, presence=3, master=6),
                                  cab=dict(model=2), reverb=dict(size=45, damping=60, mix=12)),
        "Country · Twang Slapback": _p(("comp", "amp", "cab", "delay", "reverb"),
                                       comp=dict(threshold=-26, ratio=4, attack=4, makeup=5),
                                       amp=dict(model=0, gain=3.5, bass=4.5, mid=4.5, treble=7, presence=6.5, master=6),
                                       cab=dict(model=1), delay=dict(time=110, feedback=8, mix=28, tone=6),
                                       reverb=dict(size=40, mix=10)),
        "Blues · Overdrive no Plexi": _p(("gate", "overdrive", "amp", "cab", "reverb"),
                                         overdrive=dict(drive=4, tone=5.5, level=7),
                                         amp=dict(model=1, gain=4.5, bass=5, mid=6.5, treble=5.5, presence=5, master=6),
                                         cab=dict(model=0), reverb=dict(size=50, mix=15)),
        "Blues · Tweed Quente": _p(("amp", "cab", "reverb"),
                                   amp=dict(model=7, gain=6, bass=5, mid=5.5, treble=5.5, presence=5, master=6),
                                   cab=dict(model=2), reverb=dict(size=45, mix=16)),
        "Blues · Magnatone Pushed": _nam("Magnatone Super 59 (pushed)", cab=1, extra=("delay", "reverb"),
                                         delay=dict(time=320, feedback=20, mix=14, tone=5),
                                         reverb=dict(size=50, mix=15)),
        "Crunch · Plexi 68": _p(("gate", "amp", "cab", "reverb"),
                                amp=dict(model=1, gain=7.5, bass=4.5, mid=6.5, treble=6, presence=5.5, master=6),
                                cab=dict(model=0), reverb=dict(size=45, mix=10)),
        "Crunch · AC15 Britpop": _nam("Vox AC15 Crunch", cab=1, extra=("delay", "reverb"),
                                      delay=dict(time=360, feedback=22, mix=15, tone=5),
                                      reverb=dict(size=55, mix=18)),
        "Crunch · JVM Classic Rock": _nam("Marshall JVM Crunch", cab=0, extra=("reverb",), reverb=dict(mix=10)),
        "Crunch · Dirty Shirley": _nam("Friedman Dirty Shirley (crunch)", cab=0, extra=("reverb",), reverb=dict(mix=12)),
        "Rock · JCM2000 Clean Boost": _nam("Marshall JCM2000 Clean", cab=0, extra=("overdrive", "reverb"),
                                           overdrive=dict(drive=5, tone=6, level=7), reverb=dict(mix=12)),
        "Rock · Splawn Pro Mod": _nam("Splawn Pro Mod (rock)", cab=0, extra=("reverb",), reverb=dict(mix=10)),
        "Rock · Laney Anos 70": _nam("Laney GH100 Crunch", cab=0, extra=("reverb",), reverb=dict(mix=10)),
        "Lead · JVM Solo": _nam("Marshall JVM Lead", cab=0, extra=("delay", "reverb"),
                                delay=dict(time=420, feedback=32, mix=22, tone=5), reverb=dict(size=60, mix=18)),
        "Lead · JCM2000 Solo": _nam("Marshall JCM2000 Lead", cab=0, extra=("delay", "reverb"),
                                    delay=dict(time=480, feedback=30, mix=20, tone=5), reverb=dict(mix=16)),
        "Lead · Sustain Cremoso": _p(("gate", "comp", "overdrive", "amp", "cab", "delay", "reverb"),
                                     comp=dict(threshold=-22, ratio=4, attack=15, release=200, makeup=3),
                                     overdrive=dict(drive=5, tone=4.5, level=6),
                                     amp=dict(model=5, gain=6.5, bass=5, mid=7, treble=4.5, presence=5, master=6),
                                     cab=dict(model=0), delay=dict(time=520, feedback=35, mix=24, tone=4),
                                     reverb=dict(size=70, mix=24)),
        "Metal · 5150 Sem Boost": _nam("EVH 5150 Block Letter", cab=0),
        "Metal · 6505+ Red": _nam("Peavey 6505+ Red", cab=0, extra=("overdrive",),
                                  overdrive=dict(drive=0.5, tone=6, level=7)),
        "Metal · JSX Ultra": _nam("Peavey JSX Ultra", cab=0),
        "Metal · Engl Savage": _nam("Engl Savage", cab=0),
        "Metal · Recto Moderno": _p(("gate", "overdrive", "amp", "cab", "eq"),
                                    overdrive=dict(drive=0.5, tone=6.5, level=7),
                                    amp=dict(model=2, gain=8, bass=6, mid=3.5, treble=6.5, presence=6.5, master=6),
                                    cab=dict(model=0), eq=dict(b1=-3, b3=1)),
        "DI (sem efeitos)": _p(()),
    },
    "bass": {
        "Baixo Limpo": _p(("comp", "amp", "cab"),
                          comp=dict(threshold=-22, ratio=4, attack=10, release=150, makeup=5),
                          amp=dict(model=3, gain=3.5, bass=6, mid=5, treble=5, presence=4, blend=30),
                          cab=dict(model=3)),
        "Baixo Rock": _p(("comp", "amp", "cab", "eq"),
                         comp=dict(threshold=-20, ratio=5, makeup=5),
                         amp=dict(model=4, gain=4.5, bass=6, mid=6.5, treble=5.5, blend=45),
                         cab=dict(model=4), eq=dict(b1=-2, b3=2)),
        "Baixo Fuzz": _p(("overdrive", "amp", "cab"),
                         overdrive=dict(drive=8, tone=4, level=6),
                         amp=dict(model=4, gain=6, bass=6, mid=6, blend=50), cab=dict(model=3)),
        "Baixo Dub": _p(("comp", "amp", "cab"),
                        comp=dict(threshold=-25, ratio=6, makeup=6),
                        amp=dict(model=3, gain=2.5, bass=8, mid=4, treble=2.5, presence=2, blend=20),
                        cab=dict(model=5)),
        "NAM · dUg DP3X Drive": _nam("Baixo - Tech21 dUg DP3X (drive)", cab=4, extra=("comp",),
                                     comp=dict(threshold=-20, ratio=4, makeup=4)),
        "Baixo · Motown Flip-Top": _p(("comp", "amp", "cab"),
                                      comp=dict(threshold=-20, ratio=3, attack=15, release=200, makeup=4),
                                      amp=dict(model=9, gain=3.5, bass=6, mid=5, treble=3.5, presence=3, blend=20),
                                      cab=dict(model=5)),
        "Baixo · Worship Redondo": _p(("comp", "amp", "cab"),
                                      comp=dict(threshold=-24, ratio=4, attack=12, release=160, makeup=6),
                                      amp=dict(model=3, gain=3, bass=6.5, mid=4.5, treble=4.5, presence=4, blend=40),
                                      cab=dict(model=3)),
        "Baixo · SVT Rock Clássico": _p(("comp", "amp", "cab"),
                                        comp=dict(threshold=-20, ratio=4, makeup=4),
                                        amp=dict(model=3, gain=6.5, bass=5.5, mid=6, treble=5.5, presence=5, blend=25),
                                        cab=dict(model=3)),
        "Baixo · Tweed 59": _p(("amp", "cab"),
                               amp=dict(model=10, gain=5.5, bass=5.5, mid=6, treble=5, presence=4.5, blend=25),
                               cab=dict(model=4)),
        "Baixo · Slap Hi-Fi": _p(("comp", "amp", "cab", "eq"),
                                 comp=dict(threshold=-26, ratio=6, attack=3, release=100, makeup=7),
                                 amp=dict(model=11, gain=4, bass=6.5, mid=4, treble=6.5, presence=6.5, blend=70),
                                 cab=dict(model=4), eq=dict(b0=2, b2=-3, b4=3)),
        "Baixo · Pop Limpo (DI)": _p(("comp", "amp", "cab"),
                                     comp=dict(threshold=-22, ratio=4, attack=10, release=150, makeup=5),
                                     amp=dict(model=11, gain=3, bass=5.5, mid=5, treble=5.5, presence=5, blend=85),
                                     cab=dict(model=4)),
        "Baixo · Fretless Chorus": _p(("comp", "amp", "cab", "chorus", "reverb"),
                                      comp=dict(threshold=-24, ratio=3, attack=15, makeup=5),
                                      amp=dict(model=11, gain=3.5, bass=5.5, mid=6, treble=5, presence=4, blend=60),
                                      cab=dict(model=4), chorus=dict(rate=0.6, depth=45, mix=35),
                                      reverb=dict(size=45, mix=10)),
        "Baixo · Palheta Brilhante": _p(("comp", "amp", "cab", "eq"),
                                        comp=dict(threshold=-20, ratio=4, attack=8, makeup=4),
                                        amp=dict(model=4, gain=3.5, bass=5, mid=6, treble=7, presence=6, blend=55),
                                        cab=dict(model=4), eq=dict(b1=-2, b3=2)),
        "Baixo · Moderno Distorcido": _p(("gate", "comp", "amp", "cab"),
                                         comp=dict(threshold=-22, ratio=4, makeup=3),
                                         amp=dict(model=4, gain=7, bass=6, mid=6.5, treble=6, presence=5.5, blend=40),
                                         cab=dict(model=4)),
        "Baixo · Reggae Profundo": _p(("comp", "amp", "cab"),
                                      comp=dict(threshold=-22, ratio=4, attack=20, makeup=5),
                                      amp=dict(model=9, gain=2.5, bass=8, mid=4, treble=2, presence=2, blend=15),
                                      cab=dict(model=5)),
        "Baixo · Tech 21 Grave": _nam("Baixo - Tech21 dUg DP3X (drive)", cab=3, extra=("comp", "eq"),
                                      comp=dict(threshold=-22, ratio=4, makeup=3), eq=dict(b0=2, b4=-2)),
        "DI (sem efeitos)": _p(()),
    },
    "pads": {
        "Pad Ambiente": _p(("chorus", "delay", "reverb"),
                           chorus=dict(rate=0.35, depth=60, mix=50),
                           delay=dict(time=480, feedback=40, mix=20, tone=4, ping=1),
                           reverb=dict(size=85, damping=40, mix=40)),
        "Pad Seco": _p(("chorus",), chorus=dict(rate=0.5, depth=40, mix=35)),
        "Pad no Amp": _p(("amp", "cab", "reverb"),
                         amp=dict(model=0, gain=2, bass=5, mid=5, treble=5),
                         cab=dict(model=1), reverb=dict(mix=30)),
    },
}

# aba Vocal: presets de voz em vocal_presets.py (cadeia própria, dsp/vocal.py)
FACTORY["vocal"] = VOCAL_FACTORY

DEFAULT_PRESET = {"guitar": "Crunch Clássico", "bass": "Baixo Limpo", "pads": "Pad Ambiente",
                  "vocal": DEFAULT_VOCAL_PRESET}
# volume igual entre os presets (medido com a mesma palhetada; ver tests/test_presets_level.py)
LEVEL_TARGET_DB = {"guitar": -22.0, "bass": -20.0}
# dB que cada preset sobe ou desce para chegar lá: na saída da captura e, o que passar disso, no nível do gabinete
_LEVEL_DB = {
    "guitar": {
        "Crunch Clássico": -6, "Limpo com Chorus": 7.5, "Solo com Delay": -10.5, "Hi-Gain Rítmico": -8.5,
        "Brit 800 Rock": -8.5, "AC Top Boost Jangle": -2.5, "NAM · Fender Twin Limpo": 28,
        "NAM · Vox AC15 Top Boost": 3.5, "NAM · JCM2000 Crunch": 4, "NAM · JCM900 Lead": 4.5,
        "NAM · Mesa Mark IV": -2, "NAM · 5150 Metal": 6, "NAM · Soldano Crunch": -0.5,
        "NAM · Orange Rockerverb": 2, "Worship · Delay Pontuado": 2.5, "Worship · Ambiente Infinito": 23.5,
        "Worship · Crunch Aberto": 2, "Limpo · JC Chorus": 7.5, "Limpo · Magnatone": 23.5,
        "Limpo · Dirty Shirley": 8, "Limpo · JVM": 14.5, "Limpo · Funk Seco": 6, "Limpo · Jazz Quente": 7,
        "Country · Twang Slapback": 3.5, "Blues · Overdrive no Plexi": -9, "Blues · Tweed Quente": -6,
        "Blues · Magnatone Pushed": 2, "Crunch · Plexi 68": -9, "Crunch · AC15 Britpop": 11.5,
        "Crunch · JVM Classic Rock": 5.5, "Crunch · Dirty Shirley": 1.5, "Rock · JCM2000 Clean Boost": 1.5,
        "Rock · Splawn Pro Mod": 2, "Rock · Laney Anos 70": 3, "Lead · JVM Solo": 3, "Lead · JCM2000 Solo": 0,
        "Lead · Sustain Cremoso": -11, "Metal · 5150 Sem Boost": 5, "Metal · 6505+ Red": 3,
        "Metal · JSX Ultra": 2, "Metal · Engl Savage": 5, "Metal · Recto Moderno": -8.5,
    },
    "bass": {
        "Baixo Limpo": -3, "Baixo Rock": -6.5, "Baixo Fuzz": -6, "Baixo Dub": -3, "NAM · dUg DP3X Drive": 2,
        "Baixo · Motown Flip-Top": -3, "Baixo · Worship Redondo": -2, "Baixo · SVT Rock Clássico": -7.5,
        "Baixo · Tweed 59": -5, "Baixo · Slap Hi-Fi": 1, "Baixo · Pop Limpo (DI)": 2,
        "Baixo · Fretless Chorus": 5, "Baixo · Palheta Brilhante": -4, "Baixo · Moderno Distorcido": -8,
        "Baixo · Reggae Profundo": -4, "Baixo · Tech 21 Grave": 2,
    },
}
for _kind, _table in _LEVEL_DB.items():
    for _name, _db in _table.items():
        _v = FACTORY[_kind][_name]["values"]
        if _v.get("nam", {}).get("on"):
            _out = max(-24.0, min(24.0, _db))
            _v["nam"]["output"] = _out
            _db -= _out
        if _db:
            _v.setdefault("cab", {})["level"] = max(-12.0, min(12.0, _db))

# Redutor de ruído ligado em todos os presets de guitarra e baixo (menos o DI puro), e gate
# mais alto nos timbres com distorção, onde o chiado da entrada é amplificado.
_DENOISE = {
    "guitar": dict(on=True, hum=2, hiss=50, sens=-45, lowcut=40, highcut=9000),
    "bass": dict(on=True, hum=2, hiss=40, sens=-45, lowcut=25, highcut=7000),
}
_GATE = {"Crunch Clássico": -50, "Solo com Delay": -50, "Hi-Gain Rítmico": -48, "Baixo Fuzz": -50,
         "Brit 800 Rock": -50, "NAM · JCM2000 Crunch": -50, "NAM · JCM900 Lead": -48,
         "NAM · Mesa Mark IV": -48, "NAM · 5150 Metal": -46, "NAM · Soldano Crunch": -50,
         "NAM · Orange Rockerverb": -48, "NAM · dUg DP3X Drive": -50,
         "Worship · Crunch Aberto": -52, "Blues · Overdrive no Plexi": -52, "Blues · Magnatone Pushed": -54,
         "Crunch · Plexi 68": -50, "Crunch · AC15 Britpop": -52, "Crunch · JVM Classic Rock": -50,
         "Crunch · Dirty Shirley": -50, "Rock · JCM2000 Clean Boost": -50, "Rock · Splawn Pro Mod": -48,
         "Rock · Laney Anos 70": -50, "Lead · JVM Solo": -48, "Lead · JCM2000 Solo": -48,
         "Lead · Sustain Cremoso": -48, "Metal · 5150 Sem Boost": -46, "Metal · 6505+ Red": -45,
         "Metal · JSX Ultra": -46, "Metal · Engl Savage": -46, "Metal · Recto Moderno": -45,
         "Baixo · Moderno Distorcido": -50, "Baixo · Tech 21 Grave": -50}
for _kind, _cfg in _DENOISE.items():
    for _name, _preset in FACTORY[_kind].items():
        if _name.startswith("DI"):
            continue
        _preset["values"]["denoise"] = dict(_cfg)
        if _name in _GATE:
            _g = _preset["values"].setdefault("gate", {})
            _g.update(on=True, threshold=_GATE[_name])
