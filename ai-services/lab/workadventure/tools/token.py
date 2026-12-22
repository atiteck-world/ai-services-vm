#!/usr/bin/env python3
"""Usage: token.py <key> <vm> <operation>: prints an HS256 JWT {"vm": ..., "operation": ...} for vm-control."""
import base64, hashlib, hmac, json, sys
def b64(data): return base64.urlsafe_b64encode(data).rstrip(b"=").decode()
key, vm, operation = sys.argv[1:4]
header = b64(b'{"alg":"HS256","typ":"JWT"}')
payload = b64(json.dumps({"vm": vm, "operation": operation}, separators=(",", ":")).encode())
signature = b64(hmac.new(key.encode(), f"{header}.{payload}".encode(), hashlib.sha256).digest())
print(f"{header}.{payload}.{signature}")
