"""Configuração comum dos testes."""
import gc
import os

import pytest

# a janela não procura atualização no GitHub durante os testes
os.environ["AMPSIM_NO_UPDATE"] = "1"


@pytest.fixture(autouse=True)
def _no_real_midi(monkeypatch):
    """Nenhum teste enxerga o teclado MIDI de verdade: a janela de teste conecta sozinha no teclado que
    houver (como o AmpSim de verdade) e o Windows deixa um programa só usar cada entrada MIDI, então ela
    tiraria o teclado do AmpSim que o usuário está tocando. Quem testa MIDI troca a lista de novo."""
    monkeypatch.setattr("ampsim.midi.winmm.list_inputs", lambda: [])
    # nem as saídas de áudio do Windows: uma placa ligada/desligada durante a bateria fazia a janela de
    # teste perguntar "usar esta saída?" e a bateria parava esperando a resposta
    monkeypatch.setattr("ampsim.audio.hotplug.audio_outputs", lambda: [])
    # nem a placa padrão do PC: com o ASIO4ALL (8 entradas) a aba Palco abria 8 trilhas e o resultado dependia
    # de qual computador roda a bateria
    from ampsim.audio import devices
    monkeypatch.setattr(devices, "default_config", devices.AudioConfig)


@pytest.fixture(autouse=True)
def _no_real_update_log(monkeypatch):
    """Nenhum teste escreve no atualizacao.log da pasta de verdade do usuário."""
    monkeypatch.setattr("ampsim.updater.log", lambda text: None)


@pytest.fixture(autouse=True)
def _free_closed_windows():
    """Depois de cada teste: apaga de verdade as janelas fechadas com deleteLater() (fora de um laço de
    eventos o Qt só as apaga quando os eventos adiados são entregues) e recolhe os ciclos. Sem isto cada
    janela principal (com o motor de áudio e os timbres) ficava na memória até o fim da bateria: ~60 MB
    por teste de interface, 8 GB no teste ~370 e o processo caía (Aborted / access violation)."""
    yield
    try:
        from PySide6.QtCore import QCoreApplication, QEvent
    except ImportError:
        return
    app = QCoreApplication.instance()
    if app is not None:
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    gc.collect()


@pytest.fixture(autouse=True, scope="module")
def _plugins_idle_between_files():
    """Nenhum plugin VST3 trocado fica vivo de um arquivo de teste para o outro: fecha o painel aberto e
    destrói os plugins aposentados na thread dos plugins (a thread continua: o JUCE fica preso à primeira
    thread que carregou um plugin, então ela não pode ser trocada no meio do processo)."""
    yield
    import sys
    vst = sys.modules.get("ampsim.audio.vst")
    if vst is not None and vst.host()._thread is not None:
        gc.collect()
        vst.host().shutdown()
