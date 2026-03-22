"""RFC 6238 TOTP (SHA1, 30s, 6 digits) for MFA."""

from __future__ import annotations

import base64
import datetime
import hashlib
import hmac
import struct


def totp_code(secret_b32: str, *, for_time: datetime.datetime | None = None) -> str:
    if for_time is None:
        for_time = datetime.datetime.now(datetime.timezone.utc)
    step = 30
    digits = 6
    counter = int(for_time.timestamp()) // step
    key = base64.b32decode(secret_b32 + "======")
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = (struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF) % (10**digits)
    return f"{code:0{digits}d}"


def totp_verify(secret_b32: str, code: str) -> bool:
    now = datetime.datetime.now(datetime.timezone.utc)
    expected = {
        totp_code(secret_b32, for_time=now),
        totp_code(secret_b32, for_time=now - datetime.timedelta(seconds=30)),
        totp_code(secret_b32, for_time=now + datetime.timedelta(seconds=30)),
    }
    return str(code).strip() in expected
