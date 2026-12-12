#!/usr/bin/env python3
"""This is an independent check of one vm folder catalogs.
Usage:
    python3 scripts/programs/suasploitable/ai_services/python/check_output.py <vm folder> [--catalog <file>]

it checks the rules every correct generator must follow.
"""

import argparse
import hashlib
import json
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), *[".."] * 5))
DEFAULT_CATALOG = os.path.join(ROOT, "ai-services", "catalog", "catalog.json")
NON_GRADABLE = {None, "as_in_suas_vm", "deferred_to_attack_defence"}
VULNERABLE_IF = {"ollama": "INF-01", "open_webui": "INF-03", "qdrant": None}


def check(vm_dir, catalog_path):
    problems = []

    def need(codition, message):
        if not codition:
            problems.append(message)

    with open(catalog_path, "rb") as f:
        catalog_bytes = f.read()
    catalog = json.loads(catalog_bytes)
    with open(os.path.join(vm_dir, "manifest.json")) as f:
        manifest_text = f.read()
    manifest = json.loads(manifest_text)
    with open(os.path.join(vm_dir, "configuration.json")) as f:
        configuration = json.load(f)
    with open(os.path.join(vm_dir, "flags.txt")) as f:
        flags = f.read().split("\n")
    need(os.path.isfile(os.path.join(vm_dir, "install_script.sh")), "install_script.sh is misssing")

    entries = {e["id"]: e for e in catalog["entries"]}
    order = [e["id"] for e in catalog["entries"]]
    selected = manifest["selected"]
    ids = [s["id"] for s in selected]

    # The catalog identity
    need(manifest["catalog"]["version"] == catalog["catalog_version"], "manifest catalog version differs from the catalog")
    need(manifest["catalog"]["sha256"] == hashlib.sha256(catalog_bytes).hexdigest(), "manifest catalog sha256 differs from the catalog file")

    # The selection rules
    need(len(ids) == len(set(ids)), f"an entry is selected twice: {ids}")
    need(ids == sorted(ids, key=order.index), f"selected entries are not in catalog order: {ids}")
    need("INF-08" not in ids, "INF-08 must not be in 'selected' (it is drawn by the copied modules)")
    for item in selected:
        entry = entries.get(item["id"])
        if entry is None:
            problems.append(f"{item['id']} is not in the catalog")
            continue
        for required in entry.get("requires_selected", []):
            need(required in ids, f"{item['id']} is selected without {required}")
        need(entry["probability"] is not None and entry["probability"] > 0,
             f"{item['id']} is selected although its probability is {entry['probability']}")
        variants = entry.get("variants", {})
        need(set(item.get("variants", {})) == set(variants), f"{item['id']}: variants {item.get('variants')} "
             f"do not match the catalog's {sorted(variants)}")
        for name, value in item.get("variants", {}).items():
            need(value in variants.get(name, {}).get("weights", {}), f"{item['id']}: unknown {name} '{value}'")
        if entry["flag"] in NON_GRADABLE:
            need("flag_location" not in item, f"{item['id']} has a flag_location but no flag in the catalog")
        else:
            need(item.get("flag_location") == entry["flag"], f"{item['id']}: flag_location must be '{entry['flag']}'")
    for entry in catalog["entries"]:
        if entry["probability"] == 100 and not entry.get("requires_selected"):
            need(entry["id"] in ids, f"{entry['id']} has probability 100 but is not selected")

    # Versions follows the selection
    for service, entry_id in VULNERABLE_IF.items():
        state = "vulnerable" if entry_id in ids else "patched"
        expected = {"state": state, "version": catalog["services"][service][f"{state}_version"]}
        need(manifest["versions"].get(service) == expected, f"versions.{service} must be {expected}")

    # Service secrets
    services = configuration.get("services", {})
    need(isinstance(services.get("webui_secret_key"), str) and services["webui_secret_key"], "configuration.json has no services.webui_secret_key")
    need(isinstance(services.get("vagrant_password"), str) and services["vagrant_password"], "configuration.json has no services.vagrant_password")
    if "INF-06" in ids:
        need(services.get("qdrant_api_key") is None, "INF-06 is selected, but a Qdrant key is set")
    else:
        need(isinstance(services.get("qdrant_api_key"), str) and services["qdrant_api_key"], "INF-06 is not selected, but there is no Qdrant key")
    admin = services.get("admin", {})
    need(admin.get("weak_password") == ("INF-04" in ids), "admin.weak_password must be true exactly with INF-04")
    need(manifest["services"] == {"admin_email": admin.get("email"), "admin_weak_password": "INF-04" in ids,
                                  "qdrant_api_key_set": "INF-06" not in ids}, "manifest 'services' summary does not match configuration.json")

    # Flags: flags.txt and grading hold the same flags
    grading = manifest["grading"]
    need(sorted(flags) == sorted(g["flag"] for g in grading), "flags.txt and manifest grading hold different flags")
    for g in grading:
        need(g["flag"] != "" or g["entry"] == "joker", f"{g['entry']} has an empty flag")
    for item in selected:
        count = sum(1 for g in grading if g["entry"] == item["id"])
        expected = 0 if entries[item["id"]]["flag"] in NON_GRADABLE else 1
        if item["id"] == "INF-04":
            expected += 1  # the weak admin password is a second INF-04 flag
        need(count == expected, f"{item['id']} has {count} flags in grading, expected {expected}")
    if "INF-04" in ids:
        need({"entry": "INF-04", "flag": admin.get("password")} in grading, "INF-04: the weak admin password is not a flag")
    for g in grading:
        need(g["entry"] in ids or g["entry"] in ("INF-08", "joker"), f"grading has a flag for unselected {g['entry']}")

    # except the flags in grading, there is no secrets in the manifest. 
    grading_flags = {g["flag"] for g in grading}
    secrets = [services.get("webui_secret_key"), services.get("vagrant_password"), services.get("qdrant_api_key")]
    if not admin.get("weak_password"):
        secrets.append(admin.get("password"))
    secrets += [u.get("password") for u in configuration.get("identities", [])]
    for secret in secrets:
        if secret and secret not in grading_flags and len(secret) >= 6:
            need(json.dumps(secret) not in manifest_text, "a password or key from configuration.json is in the manifest")

    # Difficulty
    d = manifest["difficulty"]
    if d.get("score") is not None:
        c, w = d["components"], d["weights"]
        score = round(100 * sum(w[k] * c[k] for k in ("S", "P", "V", "G")), 1)
        need(abs(score - d["score"]) <= 0.1, f"difficulty {d['score']} does not follow from its components ({score})")
        for k in ("S", "P", "V", "G"):
            need(0 <= c[k] <= 1, f"difficulty component {k}={c[k]} is outside 0..1")
    return problems


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("vm_dir")
    parser.add_argument("--catalog", default=DEFAULT_CATALOG)
    args = parser.parse_args()

    try:
        problems = check(args.vm_dir, args.catalog)
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(f"PROBLEM: canniot check {args.vm_dir}: {e!r}")
        sys.exit(1)
    for problem in problems:
        print(f"PROBLEM: {problem}")
    if problems:
        sys.exit(1)
    print(f"OK: {args.vm_dir}")


if __name__ == "__main__":
    main()