"""Seed derivation and (in later commits) the drawing of one VM.

The order of every random draw is the reproducibility contract: do not
change it once the golden sample is merged.
"""
import hashlib
import hmac


def derive_seed(key, identifier, attempt=0):
    """Seed = HMAC-SHA256(key, identifier) as a big integer.

    attempt 0 uses the identifier as it is; later attempts (batch mode
    regenerating duplicates) use "identifier#attempt".
    """
    message = identifier if attempt == 0 else f"{identifier}#{attempt}"
    digest = hmac.new(key, message.encode("utf-8"), hashlib.sha256).digest()
    return int.from_bytes(digest, "big")


def key_fingerprint(key):
    """Short fingerprint of the key; safe to store in the manifest."""
    return hashlib.sha256(b"fingerprint:" + key).hexdigest()[:16]
