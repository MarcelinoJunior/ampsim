"""Um AmpSim aberto por vez: abrir de novo (atalho clicado duas vezes, abertura demorada na 1ª vez
depois de atualizar) só traz para a frente a janela que já está aberta.

Dois AmpSim abertos brigam pelo teclado MIDI (o Windows deixa um programa só usar cada entrada MIDI) e
pela placa de som: o segundo ficava sem teclado, as teclas "não funcionavam" nele e, ao fechar, ele
gravava a sessão sem teclado.
"""
import getpass
import sys

from PySide6.QtNetwork import QLocalServer, QLocalSocket


def server_name():
    try:
        user = getpass.getuser()
    except Exception:  # noqa: BLE001 - sem nome de usuário: um nome só para a máquina
        user = "usuario"
    return f"AmpSim-instancia-{user}"


def ask_running_to_show(name=None, timeout_ms=700):
    """Já tem um AmpSim aberto? Pede para ele aparecer. -> True se tinha (este deve fechar)."""
    s = QLocalSocket()
    s.connectToServer(name or server_name())
    if not s.waitForConnected(timeout_ms):
        return False
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.AllowSetForegroundWindow(-1)     # o aberto pode vir para a frente
    s.write(b"mostrar\n")
    s.flush()
    s.waitForBytesWritten(timeout_ms)
    s.disconnectFromServer()
    return True


class InstanceServer(QLocalServer):
    """Fica escutando enquanto o AmpSim está aberto; cada AmpSim novo que tenta abrir chama `on_show`."""

    def __init__(self, on_show, name=None, parent=None):
        super().__init__(parent)
        self._on_show = on_show
        self._name = name or server_name()
        QLocalServer.removeServer(self._name)       # sobra de um AmpSim que fechou sem limpar
        self.listen(self._name)
        self.newConnection.connect(self._accept)

    def _accept(self):
        while self.hasPendingConnections():
            c = self.nextPendingConnection()
            c.disconnected.connect(c.deleteLater)
        self._on_show()
