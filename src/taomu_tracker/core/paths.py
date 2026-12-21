"""Portable and frozen-executable path resolution for Windows and macOS."""

from __future__ import annotations

import os
import pathlib
import sys


def project_root() -> pathlib.Path:
    """Return the runtime root directory (folder containing the exe when frozen)."""
    if getattr(sys, "frozen", False):
        return pathlib.Path(sys.executable).resolve().parent
    return pathlib.Path(__file__).resolve().parents[3]


def resource_root() -> pathlib.Path:
    """Return the directory containing bundled static assets."""
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return pathlib.Path(meipass)
        return pathlib.Path(sys.executable).resolve().parent
    return project_root()


def asset_path(name: str) -> pathlib.Path:
    """Resolve an asset file inside assets/ across Windows, macOS .app, and source checkouts."""
    candidates = [
        resource_root() / "assets" / name,
        project_root() / "assets" / name,
    ]
    if getattr(sys, "frozen", False):
        # macOS .app bundles may expose bundled data under Contents/Resources/assets
        candidates.append(pathlib.Path(sys.executable).resolve().parent.parent / "Resources" / "assets" / name)
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0]


def publisher_logo_path(adapter_id: str) -> pathlib.Path:
    """Resolve a publisher logo PNG inside assets/publishers/."""
    return asset_path(f"publishers/{adapter_id}.png")


def data_dir() -> pathlib.Path:
    """
    Return the writable data directory, overridable via TAOMU_DATA_DIR.
    - Windows: portable data/ folder beside the executable (or repo root).
    - macOS: ~/Library/Application Support/TaomuManuscriptTracker (safe inside read-only /Applications .app).
    - Other POSIX: ~/.local/share/TaomuManuscriptTracker.
    """
    override = os.environ.get("TAOMU_DATA_DIR", "").strip()
    if override:
        path = pathlib.Path(override).expanduser().resolve()
    elif sys.platform == "darwin":
        path = pathlib.Path.home() / "Library" / "Application Support" / "TaomuManuscriptTracker"
    elif sys.platform != "win32":
        path = pathlib.Path.home() / ".local" / "share" / "TaomuManuscriptTracker"
    else:
        path = project_root() / "data"
    path.mkdir(parents=True, exist_ok=True)
    return path


def db_path() -> pathlib.Path:
    return data_dir() / "taomu_tracker.db"


def vault_key_path() -> pathlib.Path:
    return data_dir() / "vault.key"


def browser_profile_dir() -> pathlib.Path:
    path = data_dir() / "browser_profile"
    path.mkdir(parents=True, exist_ok=True)
    return path
