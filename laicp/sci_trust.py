"""Offline Ed25519 signing for the Sci SDK. No imports from the host application.

Verification authenticates bytes against a key. The host must independently
authorize the fingerprint, including when a package changes publisher.
Keep the author's unencrypted seed file in a private directory outside the
plugin. The application receives only the public key and signed documents.
"""
import base64
import ctypes as ct
from datetime import date, datetime, timezone
from functools import lru_cache
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys


LICENSE_TYPES = ("free", "academic", "commercial", "node-locked", "laboratory",
                 "trial", "perpetual", "subscription")
_PACKAGE = b"SCI/1/package\0"
_LICENSE = b"SCI/1/license\0"


def _require(condition, message):
    if not condition:
        raise ValueError(message)


@lru_cache(maxsize=1)
def _openssl():
    """Bind the OpenSSL 3 EVP API linked by CPython, never a DLL in a plugin."""
    import _hashlib
    resources = Path(__file__).resolve().parent.parent
    if (sys.platform == "darwin" and resources.name == "Resources" and resources.parent.name == "Contents"
            and resources.parent.parent.suffix == ".app"):
        # A shared Sci interpreter may have a static _hashlib. Use only the
        # library bundled with the signed application, never a search path.
        path = resources.parent / "Frameworks" / "libcrypto.3.dylib"
    else:
        path = Path(_hashlib.__file__).resolve()
    if os.name == "nt":
        path = path.with_name("libcrypto-3.dll")
        # Conda's Windows CPython keeps its OpenSSL DLL in the base environment.
        base = Path(sys.base_prefix).resolve()
        if not path.is_file() and (base / "conda-meta").is_dir():
            candidate = base / "Library/bin/libcrypto-3-x64.dll"
            if candidate.is_file() and candidate.resolve() == candidate:
                path = candidate
    lib = ct.CDLL(str(path))
    ptr, size, number = ct.c_void_p, ct.c_size_t, ct.c_int
    lengths = ct.POINTER(size)

    def bind(name, result, *args):
        fn = getattr(lib, "EVP_" + name)
        fn.restype = result
        fn.argtypes = args

    for kind in ("private", "public"):
        bind(f"PKEY_new_raw_{kind}_key_ex", ptr, ptr, ct.c_char_p, ptr, ptr, size)
    bind("PKEY_get_raw_public_key", number, ptr, ptr, lengths)
    bind("PKEY_free", None, ptr)
    bind("MD_CTX_new", ptr)
    bind("MD_CTX_free", None, ptr)
    bind("DigestSignInit", number, ptr, ptr, ptr, ptr, ptr)
    bind("DigestVerifyInit", number, ptr, ptr, ptr, ptr, ptr)
    bind("DigestSign", number, ptr, ptr, lengths, ptr, size)
    bind("DigestVerify", number, ptr, ptr, size, ptr, size)
    return lib


def _portable(key, data, signature):
    """Fallback for Python distributions with a statically linked libcrypto."""
    try:
        from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    except (ImportError, OSError) as exc:
        raise ValueError("Для подписи Ed25519 требуется OpenSSL 3 или cryptography.") from exc
    try:
        if signature is not None:
            return Ed25519PublicKey.from_public_bytes(key).verify(signature, data)
        private = Ed25519PrivateKey.from_private_bytes(key)
        if data is None:
            return private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        return private.sign(data)
    except (InvalidSignature, UnsupportedAlgorithm) as exc:
        raise ValueError("Проверка Ed25519 не пройдена.") from exc


def _ed25519(key, data=None, signature=None):
    """Derive a public key, sign a message or verify a detached signature."""
    _require(isinstance(key, bytes) and len(key) == 32, "Неверная длина ключа Ed25519.")
    verifying = signature is not None
    if verifying:
        _require(isinstance(signature, bytes) and len(signature) == 64 and data is not None,
                 "Неверная подпись Ed25519.")
    try:
        lib = _openssl()
    except (ImportError, OSError, AttributeError):
        return _portable(key, data, signature)
    create = lib.EVP_PKEY_new_raw_public_key_ex if verifying else lib.EVP_PKEY_new_raw_private_key_ex
    pkey = create(None, b"ED25519", None, key, len(key))
    _require(pkey, "Не удалось загрузить ключ Ed25519.")
    ctx = None
    try:
        if data is None:
            out, size = ct.create_string_buffer(32), ct.c_size_t(32)
            _require(lib.EVP_PKEY_get_raw_public_key(pkey, out, ct.byref(size)) == 1 and size.value == 32,
                     "Не удалось получить открытый ключ.")
            return out.raw
        # Pure Ed25519 uses one-shot EVP operations and a null external digest.
        ctx = lib.EVP_MD_CTX_new()
        init = lib.EVP_DigestVerifyInit if verifying else lib.EVP_DigestSignInit
        _require(ctx and init(ctx, None, None, None, pkey) == 1, "Не удалось запустить Ed25519.")
        if verifying:
            _require(lib.EVP_DigestVerify(ctx, signature, len(signature), data, len(data)) == 1,
                     "Подпись Ed25519 не соответствует данным.")
            return
        out, size = ct.create_string_buffer(64), ct.c_size_t(64)
        _require(lib.EVP_DigestSign(ctx, out, ct.byref(size), data, len(data)) == 1 and size.value == 64,
                 "Не удалось подписать данные.")
        return out.raw
    finally:
        if ctx:
            lib.EVP_MD_CTX_free(ctx)
        lib.EVP_PKEY_free(pkey)


def _encode(raw):
    return base64.b64encode(raw).decode("ascii")


def _decode(value, length):
    _require(isinstance(value, str) and len(value) <= 88, "Неверный формат ключа или подписи.")
    raw = base64.b64decode(value, validate=True)
    _require(len(raw) == length and _encode(raw) == value, "Неверный формат ключа или подписи.")
    return raw


def _dump(fields):
    return json.dumps(fields, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def _load(blob, limit=2048):
    def unique(pairs):
        values = dict(pairs)
        _require(len(values) == len(pairs), "Повтор поля в документе.")
        return values

    _require(isinstance(blob, bytes) and 0 < len(blob) <= limit, "Неверный размер документа.")
    try:
        document = json.loads(blob.decode("utf-8"), object_pairs_hook=unique)
    except (ValueError, RecursionError) as exc:
        raise ValueError("Неверный документ подписи или лицензии.") from exc
    _require(type(document) is dict, "Ожидается объект JSON.")
    return document


def generate(private_path: Path) -> str:
    """Create a new author key. The file is unencrypted and never overwritten."""
    seed = secrets.token_bytes(32)
    public = _encode(_ed25519(seed))
    payload = _dump(dict(algorithm="Ed25519", public=public, seed=_encode(seed)))
    with open(private_path, "xb", opener=lambda path, flags: os.open(path, flags, 0o600)) as stream:
        stream.write(payload)
    return public


def fingerprint(public: str) -> str:
    return hashlib.sha256(_decode(public, 32)).hexdigest()


def _sign(message, private_path):
    with Path(private_path).open("rb") as stream:
        key = _load(stream.read(2049))
    _require(key.keys() == {"algorithm", "public", "seed"} and key["algorithm"] == "Ed25519",
             "Нужен закрытый ключ автора Ed25519.")
    seed = _decode(key["seed"], 32)
    _require(_ed25519(seed) == _decode(key["public"], 32), "Повреждён закрытый ключ автора.")
    return dict(algorithm="Ed25519", public=key["public"], signature=_encode(_ed25519(seed, message)))


def _verify(message, envelope):
    _require(isinstance(envelope, dict) and envelope.keys() == {"algorithm", "public", "signature"}
             and envelope["algorithm"] == "Ed25519", "Неверный формат подписи Ed25519.")
    _ed25519(_decode(envelope["public"], 32), message, _decode(envelope["signature"], 64))
    return envelope["public"]


def sign(data: bytes, private_path: Path) -> bytes:
    return _dump(_sign(_PACKAGE + data, private_path))


def verify(data: bytes, signature: bytes) -> str:
    """Verify the package signature and return the signer's base64 public key."""
    return _verify(_PACKAGE + data, _load(signature))


def machine_id() -> str:
    """Compute an application-specific fingerprint without exposing the OS ID."""
    try:
        if sys.platform == "win32":
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Cryptography",
                                0, winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
                identity = winreg.QueryValueEx(key, "MachineGuid")[0]
        elif sys.platform == "darwin":
            result = subprocess.run(["/usr/sbin/ioreg", "-rd1", "-c", "IOPlatformExpertDevice"],
                                    stdin=subprocess.DEVNULL, capture_output=True, timeout=5, check=True)
            match = re.search(rb'"IOPlatformUUID"\s*=\s*"([a-fA-F0-9-]+)"', result.stdout)
            identity = match[1].decode() if match else ""
        else:
            identity = Path("/etc/machine-id").read_text(encoding="ascii").strip()
        identity = identity.replace("-", "")
        _require(re.fullmatch(r"[a-fA-F0-9]{32}", identity) and int(identity, 16),
                 "Неверный идентификатор компьютера.")
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise ValueError("Не удалось определить идентификатор компьютера.") from exc
    return hmac.digest(b"SCI/1/license-device", bytes.fromhex(identity), "sha256").hex()


def _validate(fields):
    _require(isinstance(fields, dict) and fields.keys() == {"id", "type", "holder", "expires", "machine"}
             and all(type(value) is str for value in fields.values()), "Неверные поля лицензии.")
    kind, expires, machine = fields["type"], fields["expires"], fields["machine"]
    _require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}", fields["id"]), "Неверный ID плагина.")
    _require(kind in LICENSE_TYPES, "Неизвестный тип лицензии.")
    holder = fields["holder"]
    _require(holder.strip() and holder.isprintable() and len(holder) <= 256, "Укажите владельца лицензии.")
    if expires:
        _require(kind != "perpetual", "У бессрочной лицензии не может быть даты окончания.")
        try:
            _require(date.fromisoformat(expires).isoformat() == expires, "Дата окончания.")
        except ValueError as exc:
            raise ValueError("Укажите дату окончания в формате ГГГГ-ММ-ДД.") from exc
    else:
        _require(kind not in ("trial", "subscription"), "Для этой лицензии нужна дата окончания.")
    if machine or kind == "node-locked":
        _require(re.fullmatch(r"[0-9a-f]{64}", machine), "Нужен идентификатор компьютера из Ablate.")


def issue_license(private_path: Path, identifier: str, license_type: str, holder: str,
                  expires: str = "", machine: str = "") -> bytes:
    """Issue a signed entitlement for one plugin and license type, independent of version."""
    fields = dict(id=identifier, type=license_type, holder=holder, expires=expires, machine=machine)
    _validate(fields)
    return _dump(dict(license=fields, signature=_sign(_LICENSE + _dump(fields), private_path)))


def check_license(blob: bytes, public: str, identifier: str, license_type: str) -> dict:
    """Check issuer, product, entitlement, inclusive UTC expiry and optional device binding."""
    document = _load(blob, 8192)
    _require(document.keys() == {"license", "signature"}, "Неверный документ лицензии.")
    fields = document["license"]
    _validate(fields)
    issuer = _verify(_LICENSE + _dump(fields), document["signature"])
    _require(issuer == public, "Лицензия подписана другим ключом.")
    _require(fields["id"] == identifier and fields["type"] == license_type,
             "Лицензия не подходит для выбранного плагина.")
    if fields["expires"]:
        _require(fields["expires"] >= datetime.now(timezone.utc).date().isoformat(),
                 "Срок действия лицензии истёк.")
    if fields["machine"]:
        _require(fields["machine"] == machine_id(), "Лицензия выдана для другого компьютера.")
    return fields
