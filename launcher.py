from __future__ import annotations

import os
import sys
import threading
import time
import webbrowser

from streamlit.web import cli as stcli

from core.paths import RESOURCE_DIR


def _abrir_navegador(url: str, delay: float = 2.0) -> None:
    time.sleep(delay)
    webbrowser.open(url)


def main() -> None:
    app_path = RESOURCE_DIR / "app.py"
    url = "http://127.0.0.1:8501"
    threading.Thread(target=_abrir_navegador, args=(url,), daemon=True).start()

    os.environ["STREAMLIT_GLOBAL_DEVELOPMENT_MODE"] = "false"
    sys.argv = [
        "streamlit",
        "run",
        str(app_path),
        "--server.headless=true",
        "--server.address=127.0.0.1",
        "--server.port=8501",
        "--browser.gatherUsageStats=false",
    ]
    sys.exit(stcli.main())


if __name__ == "__main__":
    main()