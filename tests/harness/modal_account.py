"""Which Modal account a live test reaches, checked and said before it creates anything.

The key in `.env` decides the account, so moving to another one is a matter of changing that key. Without it Modal would
take the active profile of `~/.modal.toml`, which may be some other account, so that is refused.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys


def require_the_env_account() -> None:
    """Fail unless the Modal key comes from the environment and works, and say whose it is. `RAG_TEST_MODAL_WORKSPACE`,
    when set, is the only workspace allowed."""
    if not (os.environ.get("MODAL_TOKEN_ID") and os.environ.get("MODAL_TOKEN_SECRET")):
        raise RuntimeError("MODAL_TOKEN_ID and MODAL_TOKEN_SECRET are not set, so Modal would use ~/.modal.toml; run with "
                           "`uv run --env-file .env`; nothing was created")
    told = subprocess.run([sys.executable, "-m", "modal", "token", "info"], capture_output=True, text=True, timeout=60,
                          check=False)
    found = re.search(r"Workspace:\s*(\S+)", told.stdout)
    if found is None:
        raise RuntimeError("Modal does not say whose key this is; nothing was created")
    wanted = os.environ.get("RAG_TEST_MODAL_WORKSPACE")
    if wanted and found.group(1) != wanted:
        raise RuntimeError(f"the Modal key belongs to {found.group(1)}, not {wanted}; nothing was created")
    print(f"[modal] workspace {found.group(1)}", flush=True)
