"""デモ用ブラウザが管理者操作を通すための補助。トークンは標準出力に出さない。"""

from __future__ import annotations

import os
import secrets

ENV = "NURSE_SHIFT_ADMIN_TOKEN"


def ensure_admin_token() -> None:
    if os.environ.get(ENV, "").strip():
        return
    os.environ[ENV] = secrets.token_urlsafe(32)


def fill_admin_token(page, action_css: str) -> None:
    token = os.environ.get(ENV, "").strip()
    if not token:
        raise RuntimeError("NURSE_SHIFT_ADMIN_TOKEN is empty")
    page.locator(action_css).locator("input[name=admin_token]").fill(token)
