from __future__ import annotations

import os
import socket
import sys
import threading
import time
import webbrowser

from streamlit.web import cli as stcli

from core.paths import RESOURCE_DIR

HOST = "127.0.0.1"
PORT = 8501
URL = f"http://{HOST}:{PORT}"


def _porta_aberta(host: str, port: int, timeout: float = 0.5) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        return sock.connect_ex((host, port)) == 0


def _aguardar_e_abrir(ja_estava_ativo: bool) -> None:
    if ja_estava_ativo:
        webbrowser.open(URL)
        return

    limite = time.monotonic() + 35.0
    while time.monotonic() < limite:
        if _porta_aberta(HOST, PORT):
            webbrowser.open(URL)
            return
        time.sleep(0.35)


def _imprimir_aviso_console() -> None:
    print("=" * 56)
    print("  BANCA DA FAMILIA - SERVIDOR LOCAL ATIVO")
    print(f"  Endereco: {URL}")
    print("  NAO FECHE esta janela enquanto estiver usando o sistema.")
    print("  Para encerrar: feche a aba do navegador e depois aqui.")
    print("=" * 56)


def main() -> None:
    app_path = RESOURCE_DIR / "app.py"
    ja_estava_ativo = _porta_aberta(HOST, PORT)

    _imprimir_aviso_console()

    if ja_estava_ativo:
        print("Uma instancia ja esta rodando. Abrindo no navegador...")
        webbrowser.open(URL)
        return

    threading.Thread(
        target=_aguardar_e_abrir,
        args=(False,),
        daemon=True,
    ).start()

    os.environ["STREAMLIT_GLOBAL_DEVELOPMENT_MODE"] = "false"
    sys.argv = [
        "streamlit",
        "run",
        str(app_path),
        "--server.headless=true",
        f"--server.address={HOST}",
        f"--server.port={PORT}",
        "--browser.gatherUsageStats=false",
    ]
    sys.exit(stcli.main())


if __name__ == "__main__":
    main()