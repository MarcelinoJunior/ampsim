"""Verificação ao ligar o computador: AmpSim.exe --verificar-atualizacao, pela entrada "Run" do Windows.

Roda sem janela e sem áudio. Sem novidade, fecha sem aparecer; com versão nova, pergunta, baixa com barra
de progresso e aplica o pacote leve ou roda o instalador (os dois abrem o AmpSim no fim). A internet costuma
demorar a voltar depois de ligar o computador, então uma falha de rede só adia a próxima tentativa.
"""
import os
import subprocess
import sys
import threading
import time

from . import storage, updater

RETRY_S = (20, 30, 60, 120, 300, 600)      # espera antes de cada tentativa (segundos)


def enabled():
    """A opção "Atualizar ao ligar o PC e ao abrir" da barra de baixo."""
    st = storage.load_state()
    ui = st.get("ui") if isinstance(st, dict) else None
    return not isinstance(ui, dict) or ui.get("auto_update", True) is not False


def find_update(check=None, sleep=time.sleep):
    """-> UpdateInfo, ou None se a rede não respondeu em nenhuma tentativa."""
    for wait in RETRY_S:
        sleep(wait)
        try:
            return (check or updater.check)()
        except Exception as exc:  # noqa: BLE001 - rede/GitHub: tenta de novo mais tarde
            updater.log(f"ao ligar: sem resposta ({exc})")
    return None


def ask(info):
    """-> True para atualizar agora."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QMessageBox

    box = QMessageBox(QMessageBox.Information, "Atualização do AmpSim",
                      f"A versão {info.version} do AmpSim já está disponível.\n"
                      f"Este computador está com a {info.local}.")
    now = box.addButton("Atualizar agora", QMessageBox.AcceptRole)
    box.addButton("Depois", QMessageBox.RejectRole)
    box.setWindowFlag(Qt.WindowStaysOnTopHint)      # logo depois de ligar, outros programas abrem por cima
    box.exec()
    return box.clickedButton() == now


def download(app, info):
    """Baixa a versão nova com barra de progresso. -> True quando está pronta para aplicar."""
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QMessageBox, QProgressDialog

    bar = QProgressDialog(f"Baixando o AmpSim {info.version}…", "Cancelar", 0, 100)
    bar.setWindowTitle("Atualização do AmpSim")
    bar.setWindowFlag(Qt.WindowStaysOnTopHint)
    bar.setMinimumDuration(0)
    bar.setAutoClose(False)
    bar.setAutoReset(False)
    bar.show()
    st = dict(pct=0, done=False, error="")

    def progress(done, total):
        st["pct"] = int(done * 100 / total) if total else 0

    def work():
        try:
            updater.apply(info, progress=progress)
        except Exception as exc:  # noqa: BLE001 - rede/disco: avisa na tela
            st["error"] = str(exc) or "erro desconhecido"
        st["done"] = True
    threading.Thread(target=work, daemon=True).start()
    while not st["done"]:
        bar.setValue(st["pct"])
        app.processEvents()
        if bar.wasCanceled():
            updater.log("ao ligar: download cancelado")
            return False
        time.sleep(0.05)
    bar.close()
    if st["error"]:
        updater.log(f"ao ligar: download falhou ({st['error']})")
        QMessageBox.warning(None, "Atualização do AmpSim",
                            "Não foi possível baixar a atualização agora.\n"
                            "O AmpSim tenta de novo na próxima vez.")
        return False
    return True


def start_update():
    cmd, cwd = updater.restart_command()
    subprocess.Popen(cmd, cwd=cwd, creationflags=0x00000008, close_fds=True)     # DETACHED_PROCESS


def run(sleep=time.sleep):
    """-> código de saída do processo."""
    if not enabled():
        updater.log("ao ligar: opção desligada")
        return 0
    info = find_update(sleep=sleep)
    if info is None:
        updater.log("ao ligar: sem internet em todas as tentativas")
        return 0
    if not info.available:
        updater.log(f"ao ligar: nada novo ({info.reason or 'já está na versão mais nova'})")
        return 0
    updater.log(f"ao ligar: versão {info.version} disponível")
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication, QMessageBox

    from .single_instance import is_running
    from .ui.i18n import install_translator

    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName("AmpSim")
    install_translator(app)
    icon = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "ampsim.ico")
    if os.path.exists(icon):
        app.setWindowIcon(QIcon(icon))
    if is_running():                        # o AmpSim aberto já faz a conferência dele
        updater.log("ao ligar: AmpSim aberto, ele mesmo atualiza")
        return 0
    if not ask(info):
        updater.log("ao ligar: usuário escolheu depois")
        return 0
    if is_running():                        # abriu enquanto a pergunta estava na tela: não fecha no meio do uso
        QMessageBox.information(None, "Atualização do AmpSim",
                                "O AmpSim está aberto: ele mesmo baixa a atualização e mostra o botão "
                                "“Reiniciar para atualizar” na barra de cima.")
        return 0
    if download(app, info):
        updater.log("ao ligar: aplicando a atualização")
        start_update()
    return 0
