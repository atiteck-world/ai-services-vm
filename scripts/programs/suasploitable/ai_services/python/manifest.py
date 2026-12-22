"""Fingerprint and manifest of one drawn VM.

The manifest holds no secret except the flags in "grading".
"""
import hashlib
import json

MANIFEST_VERSION = "1"
GENERATOR_VERSION = "0.2.0"  # version of the drawing contract
SEED_METHOD = "HMAC-SHA256(key, identifier[#attempt])"


def fingerprint(drawn):
    """Hash of the weakness configuration only"""
    host = drawn["host"]
    relevant = {
        "selected": sorted((item["id"], sorted(item["variants"].items())) for item in drawn["selected"]),
        "versions": {service: value["state"] for service, value in drawn["versions"].items()},
        "host": {
            "ssh_permit_root_login": host["ssh_permit_root_login"],
            "ssh_password_auth": host["ssh_password_auth"],
            "ssh_fail2ban": host["ssh_fail2ban"],
            "docker_tcp_exposed": host["docker_tcp_exposed"],
            "unattended_upgrades": host["unattended_upgrades"],
            "has_user_with_insecure_password": host["users_with_insecure_password"] > 0,
        },
    }
    return hashlib.sha256(json.dumps(relevant, sort_keys=True).encode()).hexdigest()[:16]


def build_manifest(catalog, catalog_bytes, identifier, attempt, key_fingerprint, drawn, analysis, difficulty):
    return {
        "manifest_version": MANIFEST_VERSION,
        "generator_version": GENERATOR_VERSION,
        "catalog": {
            "version": catalog["catalog_version"],
            "sha256": hashlib.sha256(catalog_bytes).hexdigest(),
        },
        "seed": {
            "method": SEED_METHOD,
            "identifier": identifier,
            "attempt": attempt,
            "key_fingerprint": key_fingerprint,
        },
        "fingerprint": fingerprint(drawn),
        "versions": drawn["versions"],
        "selected": drawn["selected"],
        "host": drawn["host"],
        "services": drawn["services"],
        "attack_paths": {
            "per_weakness": analysis["per_weakness"],
            "per_capability": analysis["per_capability"],
            "initial_access_count": drawn["gacha_attack_paths"],
        },
        "difficulty": difficulty,
        "grading": drawn["grading"],
    }


def write_manifest(path, manifest):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, sort_keys=True)
        f.write("\n")
