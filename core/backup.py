from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path

from core.paths import BACKUP_DIR, DB_PATH


def criar_backup_db(manter_ultimos: int = 30) -> Path | None:
    if not DB_PATH.exists():
        return None
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    destino = BACKUP_DIR / f"banca_da_familia_{stamp}.db"
    shutil.copy2(DB_PATH, destino)

    backups = sorted(BACKUP_DIR.glob("banca_da_familia_*.db"))
    if len(backups) > manter_ultimos:
        for antigo in backups[:-manter_ultimos]:
            antigo.unlink(missing_ok=True)
    return destino