"""Read-only family share links.

The instance share token opens the same views the signed-in owner sees.
These constants keep path prefixes, token checks, and account scoping in one
place so share pages and APIs stay aligned.
"""

from __future__ import annotations

SHARE_PATH_ROOT = "/share"
SHARE_TOKEN_MIN_LENGTH = 20
DISCONNECTED_ACCOUNT_STATUS = "disconnected"
SHARE_MODE_BODY_CLASS = "share-mode"

# Signed-in app pages that share links must keep under /share/{token}.
SHARE_APP_PAGE_PATHS = ("/", "/night", "/rhythms", "/data")


def share_base_path(token: str) -> str:
    return f"{SHARE_PATH_ROOT}/{token}"


def share_page_href(share_base: str, path: str) -> str:
    """Prefix an app page path when rendering a share view."""
    if not share_base:
        return path
    if path == "/":
        return share_base
    if path.startswith("/"):
        return f"{share_base}{path}"
    return path
