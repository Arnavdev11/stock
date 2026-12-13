"""
news_admin/vault.py - the encrypted file that holds the private database, and its backups.

Format (one JSON object, UTF-8):
  {
    "format": "stocklens-news-admin", "version": 1, "kind": "database" | "backup", "created_at": "...+05:30",
    "kdf": {"name": "scrypt", "n": 32768, "r": 8, "p": 1, "salt": b64},
    "key": {"nonce": b64, "wrapped": b64},          # the random 256-bit data key, encrypted with the password key (AES-256-GCM)
    "data": {"nonce": b64, "ciphertext": b64}         # zlib(SQLite database bytes), encrypted with the data key (AES-256-GCM)
  }

  * The password key comes from the admin password with scrypt (Python's hashlib); it is never stored.
  * Every field outside "data" is bound to the ciphertext as authenticated data: changing the header, the wrapped key or a single
    ciphertext byte makes opening fail. A wrong password fails the same way ("cannot open"), without telling which part was wrong.
  * The decrypted database exists only in memory; nothing unencrypted is written to disk.
  * Writes are atomic: a temporary file in the same folder, flushed to disk, then renamed over the old file; the previous file is
    kept as <name>.prev.
  * A backup is the same format with kind "backup". It opens with the password that was set when it was made.

Encryption uses the `cryptography` package (AES-GCM); it is the panel's only dependency outside the standard library.
"""
import base64
import datetime as dt
import hashlib
import hmac
import json
import os
import secrets
import zlib

try:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.exceptions import InvalidTag
except ImportError:  # pragma: no cover - reported clearly at start-up and by the tests
    AESGCM = None

    class InvalidTag(Exception):
        pass

FORMAT, VERSION = "stocklens-news-admin", 1
KDF = {"name": "scrypt", "n": 2 ** 15, "r": 8, "p": 1}
KDF_MAXMEM = 128 * 1024 * 1024
KEY_AAD = b"stocklens-news-admin data key v1"
MIN_PASSWORD = 12
MAX_PASSWORD = 256
MAX_FILE_BYTES = 200 * 1024 * 1024
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


class VaultError(Exception):
    """Cannot open or write the encrypted file. The message never contains private data."""


def require_crypto():
    if AESGCM is None:
        raise VaultError("the 'cryptography' package is not installed; run the installer again (it installs it into the app's own folder)")


def _b64(b):
    return base64.b64encode(b).decode("ascii")


def _unb64(s):
    try:
        return base64.b64decode(s.encode("ascii"), validate=True)
    except Exception:
        raise VaultError("cannot open: the file is damaged")


def password_problems(password, confirm=None):
    p = []
    if not isinstance(password, str) or len(password) < MIN_PASSWORD:
        p.append("The password must be at least %d characters." % MIN_PASSWORD)
    elif len(password) > MAX_PASSWORD:
        p.append("The password must be at most %d characters." % MAX_PASSWORD)
    elif len(set(password)) < 5:
        p.append("The password needs more variety (at least 5 different characters).")
    if confirm is not None and password != confirm:
        p.append("The two passwords do not match.")
    return p


def derive(password, salt, kdf=KDF):
    if kdf.get("name") != "scrypt" or not (2 ** 14 <= kdf.get("n", 0) <= 2 ** 20) or kdf.get("r") != 8 or kdf.get("p") != 1:
        raise VaultError("cannot open: unsupported key settings")
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=kdf["n"], r=kdf["r"], p=kdf["p"], maxmem=KDF_MAXMEM, dklen=32)


class Key:
    """The unwrapped data key plus what is needed to write it back (salt, wrapped form). Kept in memory only while unlocked."""

    def __init__(self, data_key, salt, key_nonce, wrapped, kdf=None):
        self.data_key, self.salt, self.key_nonce, self.wrapped, self.kdf = data_key, salt, key_nonce, wrapped, dict(kdf or KDF)

    @classmethod
    def create(cls, password):
        require_crypto()
        if password_problems(password):
            raise VaultError(password_problems(password)[0])
        salt, nonce, data_key = secrets.token_bytes(16), secrets.token_bytes(12), AESGCM.generate_key(bit_length=256)
        wrapped = AESGCM(derive(password, salt)).encrypt(nonce, data_key, KEY_AAD)
        return cls(data_key, salt, nonce, wrapped)

    def rewrap(self, new_password):
        """Same data key, new password (old backups keep opening with the old password)."""
        if password_problems(new_password):
            raise VaultError(password_problems(new_password)[0])
        salt, nonce = secrets.token_bytes(16), secrets.token_bytes(12)
        wrapped = AESGCM(derive(new_password, salt)).encrypt(nonce, self.data_key, KEY_AAD)
        return Key(self.data_key, salt, nonce, wrapped)

    def forget(self):
        self.data_key = None


def _header(key, kind, created_at):
    return {
        "format": FORMAT, "version": VERSION, "kind": kind, "created_at": created_at,
        "kdf": dict(key.kdf, salt=_b64(key.salt)),
        "key": {"nonce": _b64(key.key_nonce), "wrapped": _b64(key.wrapped)},
    }


def _aad(header):
    return json.dumps(header, sort_keys=True, separators=(",", ":")).encode("utf-8")


def seal(key, plaintext, kind="database", created_at=None):
    """-> bytes of the encrypted file."""
    require_crypto()
    if key.data_key is None:
        raise VaultError("locked")
    created_at = created_at or dt.datetime.now(IST).replace(microsecond=0, tzinfo=None).isoformat() + "+05:30"
    header = _header(key, kind, created_at)
    nonce = secrets.token_bytes(12)
    ct = AESGCM(key.data_key).encrypt(nonce, zlib.compress(plaintext, 6), _aad(header))
    doc = dict(header, data={"nonce": _b64(nonce), "ciphertext": _b64(ct)})
    return json.dumps(doc, separators=(",", ":")).encode("utf-8")


def open_sealed(blob, password, expect_kind=None):
    """bytes + password -> (Key, plaintext, header). Raises VaultError('cannot open ...') on a wrong password or any tampering."""
    require_crypto()
    if len(blob) > MAX_FILE_BYTES:
        raise VaultError("cannot open: the file is too large")
    try:
        doc = json.loads(blob.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise VaultError("cannot open: not a News Admin file")
    if not isinstance(doc, dict) or doc.get("format") != FORMAT:
        raise VaultError("cannot open: not a News Admin file")
    if doc.get("version") != VERSION:
        raise VaultError("cannot open: made by a newer version of the panel")
    if expect_kind and doc.get("kind") != expect_kind:
        raise VaultError("cannot open: this is a %s file, not a %s file" % (doc.get("kind"), expect_kind))
    try:
        kdf = {k: doc["kdf"][k] for k in ("name", "n", "r", "p")}
        salt = _unb64(doc["kdf"]["salt"])
        key_nonce, wrapped = _unb64(doc["key"]["nonce"]), _unb64(doc["key"]["wrapped"])
        nonce, ct = _unb64(doc["data"]["nonce"]), _unb64(doc["data"]["ciphertext"])
        header = {k: doc[k] for k in ("format", "version", "kind", "created_at", "kdf", "key")}
    except (KeyError, TypeError):
        raise VaultError("cannot open: the file is damaged")
    if not isinstance(password, str) or not password:
        raise VaultError("cannot open: wrong password or damaged file")
    try:
        data_key = AESGCM(derive(password, salt, kdf)).decrypt(key_nonce, wrapped, KEY_AAD)
        plaintext = zlib.decompress(AESGCM(data_key).decrypt(nonce, ct, _aad(header)))
    except (InvalidTag, ValueError, zlib.error):
        raise VaultError("cannot open: wrong password or damaged file")
    return Key(data_key, salt, key_nonce, wrapped, kdf), plaintext, header


def open_with_key(blob, key):
    """Re-open a file sealed with `key` (used to verify a write and to read back a backup made in this session)."""
    require_crypto()
    doc = json.loads(blob.decode("utf-8"))
    header = {k: doc[k] for k in ("format", "version", "kind", "created_at", "kdf", "key")}
    if not hmac.compare_digest(_unb64(doc["key"]["wrapped"]), key.wrapped):
        raise VaultError("cannot open: made with a different password")
    try:
        return zlib.decompress(AESGCM(key.data_key).decrypt(_unb64(doc["data"]["nonce"]), _unb64(doc["data"]["ciphertext"]), _aad(header)))
    except (InvalidTag, zlib.error):
        raise VaultError("cannot open: damaged file")


def atomic_write(path, blob):
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    tmp = os.path.join(folder, ".%s.%s.tmp" % (os.path.basename(path), secrets.token_hex(4)))
    try:
        with open(tmp, "wb") as f:
            f.write(blob)
            f.flush()
            os.fsync(f.fileno())
        if os.path.exists(path):
            prev = path + ".prev"
            try:
                if os.path.exists(prev):
                    os.remove(prev)
                os.replace(path, prev)
            except OSError:
                pass
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError:
                pass


def read_file(path):
    with open(path, "rb") as f:
        return f.read(MAX_FILE_BYTES + 1)
