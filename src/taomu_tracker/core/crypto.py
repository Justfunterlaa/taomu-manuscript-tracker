"""Local AES-256-GCM secret vault protected by Windows DPAPI, plus encrypted backup."""

from __future__ import annotations

import base64
import ctypes
import ctypes.wintypes
import json
import os
import pathlib
import sys
from typing import Any

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

BACKUP_FORMAT_VERSION = 1
PBKDF2_ITERATIONS = 310_000


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", ctypes.wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def _dpapi_protect(raw: bytes) -> bytes:
    """Protect bytes using Windows CryptProtectData bound to the current Windows user."""
    if sys.platform != "win32":
        return raw
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_buf = ctypes.create_string_buffer(raw, len(raw))
    in_blob = _DataBlob(len(raw), in_buf)
    out_blob = _DataBlob()
    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "TaomuManuscriptTrackerMasterKey",
        None,
        None,
        None,
        0,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise OSError("Windows DPAPI CryptProtectData failed")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _dpapi_unprotect(protected: bytes) -> bytes:
    """Unprotect Windows DPAPI ciphertext."""
    if sys.platform != "win32":
        return protected
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    in_buf = ctypes.create_string_buffer(protected, len(protected))
    in_blob = _DataBlob(len(protected), in_buf)
    out_blob = _DataBlob()
    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        None,
        None,
        None,
        0,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise OSError("Windows DPAPI CryptUnprotectData failed")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


class SecretVault:
    """Encrypts and decrypts local portal credentials using a DPAPI-wrapped AES-256-GCM key."""

    def __init__(self, key_file: pathlib.Path) -> None:
        self._key_file = key_file
        self._key: bytes | None = None

    def _load_or_create_key(self) -> bytes:
        if self._key is not None:
            return self._key
        self._key_file.parent.mkdir(parents=True, exist_ok=True)
        if self._key_file.exists():
            wrapped = self._key_file.read_bytes()
            key = _dpapi_unprotect(wrapped)
            if len(key) != 32:
                raise ValueError("Invalid vault master key length")
            self._key = key
            return key
        key = os.urandom(32)
        wrapped = _dpapi_protect(key)
        self._key_file.write_bytes(wrapped)
        if sys.platform != "win32":
            try:
                os.chmod(self._key_file, 0o600)
            except OSError:
                pass
        self._key = key
        return key

    def encrypt_str(self, plaintext: str) -> str:
        """Encrypt a string into a compact base64 JSON envelope."""
        if not plaintext:
            return ""
        key = self._load_or_create_key()
        nonce = os.urandom(12)
        ct = AESGCM(key).encrypt(nonce, plaintext.encode("utf-8"), None)
        envelope = {
            "v": 1,
            "n": base64.b64encode(nonce).decode("ascii"),
            "c": base64.b64encode(ct).decode("ascii"),
        }
        return json.dumps(envelope, separators=(",", ":"))

    def decrypt_str(self, token: str) -> str:
        """Decrypt an envelope created by encrypt_str."""
        if not token:
            return ""
        data = json.loads(token)
        nonce = base64.b64decode(data["n"])
        ct = base64.b64decode(data["c"])
        key = self._load_or_create_key()
        raw = AESGCM(key).decrypt(nonce, ct, None)
        return raw.decode("utf-8")


def _derive_backup_key(password: str, salt: bytes) -> bytes:
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=PBKDF2_ITERATIONS,
    )
    return kdf.derive(password.encode("utf-8"))


def seal_backup(payload: dict[str, Any], password: str) -> str:
    """Encrypt an export dictionary with a user-chosen password."""
    if len(password) < 6:
        raise ValueError("Backup password must be at least 6 characters")
    salt = os.urandom(16)
    nonce = os.urandom(12)
    key = _derive_backup_key(password, salt)
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    ct = AESGCM(key).encrypt(nonce, raw, b"taomu-backup-v1")
    envelope = {
        "app": "taomu-manuscript-tracker",
        "format": BACKUP_FORMAT_VERSION,
        "kdf": "pbkdf2-sha256",
        "iter": PBKDF2_ITERATIONS,
        "salt": base64.b64encode(salt).decode("ascii"),
        "nonce": base64.b64encode(nonce).decode("ascii"),
        "ciphertext": base64.b64encode(ct).decode("ascii"),
    }
    return json.dumps(envelope, ensure_ascii=False, indent=2)


def open_backup(text: str, password: str) -> dict[str, Any]:
    """Decrypt a backup envelope created by seal_backup."""
    envelope = json.loads(text)
    if envelope.get("app") != "taomu-manuscript-tracker":
        raise ValueError("Unrecognized backup file format")
    salt = base64.b64decode(envelope["salt"])
    nonce = base64.b64decode(envelope["nonce"])
    ct = base64.b64decode(envelope["ciphertext"])
    iters = int(envelope.get("iter", PBKDF2_ITERATIONS))
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=iters,
    )
    key = kdf.derive(password.encode("utf-8"))
    raw = AESGCM(key).decrypt(nonce, ct, b"taomu-backup-v1")
    return json.loads(raw.decode("utf-8"))
