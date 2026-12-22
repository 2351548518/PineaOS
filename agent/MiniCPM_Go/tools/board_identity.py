"""Local SSH configuration shared by the workbench, installer and host manager."""

import os
import re


HOST = os.getenv("PINEA_SSH_HOST", "").strip()
HOST_KEY = os.getenv("PINEA_SSH_FINGERPRINT", "").strip()
USER = os.getenv("PINEA_SSH_USER", "root").strip()
IDENTITY = os.getenv("PINEA_SSH_KEY", "").strip()


def require_board(host=HOST, fingerprint=HOST_KEY):
    if not host or not USER or not re.fullmatch(r"SHA256:[A-Za-z0-9+/]{43}", fingerprint):
        raise ValueError("请设置 PINEA_SSH_HOST 与已核验的 PINEA_SSH_FINGERPRINT（SHA256 格式）。")
