"""Encrypted files for projects (.redact) and recovery files: ALWAYS encrypted, AES-256-GCM (cryptography).

A key comes either from the user's password (scrypt, standard library hashlib: n = 2^17, r = 8, p = 1, a random
16-byte salt per project; about half a second, 128 MB) or, for recovery files of unsaved work, is 32 random bytes
protected by the operating system for this user only (Windows DPAPI, macOS Keychain: studio/platform; the vault only
gets functions to call). No password, password hint or password check value is stored anywhere.

File layout (nothing else, no names, dates or paths outside the encrypted part):
    MAGIC (6) | format (1) | key kind (1) | key part | nonce (12) | AES-GCM(zlib(JSON of the model)) with its tag
    key part: password = log2(n) (1), r (1), p (1), salt (16); os = length (2, big-endian) + the protected key
The whole header is authenticated (GCM associated data): changing any byte makes the file unreadable."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import struct
import zlib
from dataclasses import dataclass, field
from pathlib import Path

from engine.common import os_path

MAGIC = b"RSPROJ"
FORMAT = 1
PASSWORD, OS = 1, 2  # key kinds
SCRYPT = (17, 8, 1)  # log2(n), r, p
SCRYPT_LIMITS = (18, 16, 2)  # log2(n), r, p: a file asking for more is refused (a crafted file could ask for gigabytes)
SCRYPT_WORK = 1 << 21  # and at most this n * r * p: 256 MiB of memory, ~2x the time of SCRYPT (n * r * p = 2^20)
MAX_PLAIN = 256 << 20  # the unpacked model may be at most 256 MiB (a crafted file could unpack to gigabytes)
# a sealed file is at most the model's cap plus 1 MiB (zlib's and the header's few bytes): bigger is refused unread
MAX_FILE = MAX_PLAIN + (1 << 20)
SALT_BYTES = 16
NONCE_BYTES = 12
SUFFIX = ".redact"


class VaultError(ValueError):
    """kind: "password" (wrong password, or the file was changed), "notproject", "damaged", "locked" (the operating
    system would not give back the key: another user, another computer), "toobig" (seal: the model is bigger than
    MAX_PLAIN, so the file could never be opened again)."""

    def __init__(self, kind):
        super().__init__(kind)
        self.kind = kind


@dataclass
class Key:
    raw: bytes = field(repr=False)  # 32 bytes, memory only (never in a printed Key or a crash report)
    head: bytes  # the key part of the header (kind + parameters + salt, or the protected key)

    @property
    def kind(self):
        return self.head[0]


def _scrypt(password: str, salt: bytes, log_n: int, r: int, p: int) -> bytes:
    n = 1 << log_n
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, maxmem=256 * n * r + (1 << 20), dklen=32)


def password_key(password: str, salt: bytes | None = None, params=SCRYPT) -> Key:
    """A new key from a password (a new random salt unless one is given). Takes about half a second."""
    salt = secrets.token_bytes(SALT_BYTES) if salt is None else salt
    log_n, r, p = params
    return Key(_scrypt(password, salt, log_n, r, p), bytes([PASSWORD, log_n, r, p]) + salt)


def os_key(protect) -> Key:
    """A random key, kept in the file protected by the operating system (protect(bytes) -> bytes)."""
    raw = secrets.token_bytes(32)
    blob = protect(raw)
    return Key(raw, bytes([OS]) + struct.pack(">H", len(blob)) + blob)


def _split(data: bytes):
    """(header, key part, nonce, ciphertext) of a sealed file, or VaultError."""
    if len(data) < len(MAGIC) + 2 or not data.startswith(MAGIC):
        raise VaultError("notproject")
    if len(data) > MAX_FILE:  # (a bigger file is never a project: refused before any work is done on it)
        raise VaultError("damaged")
    at = len(MAGIC)
    if data[at] != FORMAT:
        raise VaultError("damaged")
    at += 1
    kind = data[at]
    if kind == PASSWORD:
        end = at + 4 + SALT_BYTES
    elif kind == OS:
        if len(data) < at + 3:
            raise VaultError("damaged")
        end = at + 3 + struct.unpack(">H", data[at + 1 : at + 3])[0]
    else:
        raise VaultError("damaged")
    if len(data) < end + NONCE_BYTES + 16:
        raise VaultError("damaged")
    return data[:end], data[at:end], data[end : end + NONCE_BYTES], data[end + NONCE_BYTES :]


def kind_of(data: bytes) -> int:
    """PASSWORD or OS: what opening this file needs."""
    return _split(data)[1][0]


def seal(model: dict, key: Key) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    head = MAGIC + bytes([FORMAT]) + key.head
    nonce = secrets.token_bytes(NONCE_BYTES)  # new for every save, also with the same key
    raw = json.dumps(model, separators=(",", ":")).encode("utf-8")
    if len(raw) > MAX_PLAIN:  # unseal refuses it: never write a file that can't be opened again
        raise VaultError("toobig")
    plain = zlib.compress(raw, 6)
    return head + nonce + AESGCM(key.raw).encrypt(nonce, plain, head)


def unseal(data: bytes, password: str | None = None, unprotect=None, key: Key | None = None) -> tuple[dict, Key]:
    """The model, and the key that opened it (kept in memory, so autosave can use it without the password)."""
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    head, part, nonce, body = _split(data)
    if key is not None and key.head == part:
        pass
    elif part[0] == PASSWORD:
        log_n, r, p = part[1], part[2], part[3]
        if not (10 <= log_n <= SCRYPT_LIMITS[0] and 1 <= r <= SCRYPT_LIMITS[1] and 1 <= p <= SCRYPT_LIMITS[2]):
            raise VaultError("damaged")
        if (1 << log_n) * r * p > SCRYPT_WORK:
            raise VaultError("damaged")
        if password is None:
            raise VaultError("password")
        try:
            key = Key(_scrypt(password, part[4:], log_n, r, p), part)
        except (ValueError, MemoryError, OverflowError) as e:  # (asked for more memory than allowed, or none left)
            raise VaultError("damaged") from e
    else:
        if unprotect is None:
            raise VaultError("locked")
        try:
            raw = unprotect(part[3:])
        except Exception as e:
            raise VaultError("locked") from e
        if not raw or len(raw) != 32:
            raise VaultError("locked")
        key = Key(raw, part)
    try:
        plain = AESGCM(key.raw).decrypt(nonce, body, head)
    except InvalidTag as e:
        raise VaultError("password" if part[0] == PASSWORD else "damaged") from e
    try:
        unpack = zlib.decompressobj()
        raw = unpack.decompress(plain, MAX_PLAIN)
        if unpack.unconsumed_tail or not unpack.eof:  # (bigger than MAX_PLAIN, or cut short)
            raise VaultError("damaged")
        return json.loads(raw.decode("utf-8")), key
    except (ValueError, zlib.error, RecursionError, MemoryError) as e:
        raise VaultError("damaged") from e


def write(path, model: dict, key: Key) -> None:
    """Save sealed: written to a temporary name next to it and renamed only when complete (never half a file).
    The temporary file is readable by this user only (mode 0o600 where the system has modes)."""
    from engine.names import finish, temp_name

    path = Path(path)
    data = seal(model, key)
    temp = temp_name(path)
    try:
        flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0)
        with os.fdopen(os.open(os_path(temp), flags, 0o600), "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        finish(temp, path)
    except BaseException:
        Path(os_path(temp)).unlink(missing_ok=True)
        raise


def read_sealed(path) -> bytes:
    """The bytes of a sealed file, read at most MAX_FILE + 1 bytes (a bigger file is refused by _split, never read
    whole). Use this for every project or recovery file, so a crafted file can't fill the memory."""
    with open(os_path(path), "rb") as f:
        return f.read(MAX_FILE + 1)


def read(path, password: str | None = None, unprotect=None, key: Key | None = None) -> tuple[dict, Key]:
    return unseal(read_sealed(path), password, unprotect, key)
