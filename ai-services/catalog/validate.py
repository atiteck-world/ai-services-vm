#!/usr/bin/env python3
"""Validate a catalog file. Standard library only; only reads files."""
import argparse
import json
import re
import sys
from datetime import date

TOP_FIELDS = ["catalog_version", "status", "services", "capabilities", "runtime", "entries"]
ENTRY_FIELDS = ["id", "class", "service", "title", "owasp_llm", "cve", "probability",
                "initial_access", "prerequisites", "provides", "requires_selected",
                "attack_steps", "severity", "flag"]
CLASSES = {"infrastructure", "llm"}
SERVICES = {"ollama", "open_webui", "qdrant", "host"}
SOURCES = {"cvss", "estimate"}
MAX_CVE_AGE = 4


def is_num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def find_key(obj, key):
    """Find the first non-null value for key anywhere in nested data."""
    if isinstance(obj, dict):
        if obj.get(key) is not None:
            return obj[key]
        for v in obj.values():
            r = find_key(v, key)
            if r is not None:
                return r
    elif isinstance(obj, list):
        for v in obj:
            r = find_key(v, key)
            if r is not None:
                return r
    return None


def find_service(obj, name):
    """Find the dict that describes one service in images.json."""
    if isinstance(obj, dict):
        if isinstance(obj.get(name), dict):
            return obj[name]
        for v in obj.values():
            r = find_service(v, name)
            if r is not None:
                return r
    elif isinstance(obj, list):
        for v in obj:
            if isinstance(v, dict) and name in (v.get("name"), v.get("service")):
                return v
            r = find_service(v, name)
            if r is not None:
                return r
    return None


def tag_of(value):
    if value is None:
        return None
    return str(value).rsplit(":", 1)[-1]


def check_caps(where, caps, defined, err):
    if not isinstance(caps, list):
        err(f"{where}: must be a list")
        return
    for c in caps:
        if c not in defined:
            err(f"{where}: capability '{c}' is not defined under capabilities")


def check_prereq(where, pre, defined, err):
    if not isinstance(pre, dict) or not isinstance(pre.get("any_of"), list):
        err(f'{where}: prerequisites must look like {{"any_of": [...]}}')
        return
    check_caps(f"{where} prerequisites.any_of", pre["any_of"], defined, err)


def check_severity(where, sev, err):
    if not isinstance(sev, dict):
        err(f"{where}: severity must be an object")
        return
    v = sev.get("value")
    if not is_num(v) or not 0 <= v <= 10:
        err(f"{where}: severity.value must be a number from 0 to 10")
    if sev.get("source") not in SOURCES:
        err(f"{where}: severity.source must be one of {sorted(SOURCES)}")


def check_node(where, node, defined, err):
    if not isinstance(node, dict):
        err(f"{where}: node must be an object")
        return
    for f in ("id", "prerequisites", "provides", "attack_steps", "severity"):
        if f not in node:
            err(f"{where}: node is missing '{f}'")
    if "prerequisites" in node:
        check_prereq(f"{where} node", node["prerequisites"], defined, err)
    if "provides" in node:
        check_caps(f"{where} node provides", node["provides"], defined, err)
    if "provides_if_ssh_password_auth" in node:
        check_caps(f"{where} node provides_if_ssh_password_auth",
                   node["provides_if_ssh_password_auth"], defined, err)
    if "attack_steps" in node and not is_num(node["attack_steps"]):
        err(f"{where}: node attack_steps must be a number")
    if "severity" in node:
        check_severity(f"{where} node", node["severity"], err)


def check_variants(where, variants, err):
    if not isinstance(variants, dict):
        err(f"{where}: variants must be an object")
        return
    for name, v in variants.items():
        w = f"{where} variants.{name}"
        weights = v.get("weights") if isinstance(v, dict) else None
        if not isinstance(weights, dict) or not weights:
            err(f"{w}: weights are missing")
            continue
        if not all(is_num(x) for x in weights.values()) or abs(sum(weights.values()) - 100) > 1e-9:
            err(f"{w}: weights must be numbers that add up to 100")
        for k in ("extra_steps", "difficulty_value"):
            if not isinstance(v.get(k), dict) or set(v[k]) != set(weights):
                err(f"{w}: {k} must have the same keys as weights")


def check_cves(where, cve, today_year, err):
    if cve is None:
        return
    items = cve if isinstance(cve, list) else [cve]
    for c in items:
        if not isinstance(c, dict):
            err(f"{where}: cve must be null, an object or a list of objects")
            continue
        for f in ("id", "published", "fixed_in", "cvss"):
            if f not in c:
                err(f"{where}: cve is missing '{f}'")
        pub = c.get("published")
        m = re.fullmatch(r"(\d{4})(-\d{2})?", pub) if isinstance(pub, str) else None
        if not m:
            err(f"{where}: cve {c.get('id')} published must be YYYY or YYYY-MM")
        elif today_year - int(m.group(1)) > MAX_CVE_AGE:
            err(f"{where}: cve {c.get('id')} was published in {pub}, "
                f"older than {MAX_CVE_AGE} years (4-year rule)")
        if c.get("cvss") is not None and not is_num(c["cvss"]):
            err(f"{where}: cve {c.get('id')} cvss must be a number or null")


def check_images(cat, images, err):
    for name, svc in cat.get("services", {}).items():
        info = find_service(images, name)
        if info is None:
            err(f"images: service '{name}' not found in the images file")
            continue
        for key in ("vulnerable", "patched"):
            want = tag_of(info.get(key))
            have = tag_of(svc.get(f"{key}_version"))
            if want != have:
                err(f"images: {name} {key}_version is {have!r} in the catalog "
                    f"but {want!r} in the images file")
    want = find_key(images, "chat_model")
    have = cat.get("runtime", {}).get("chat_model")
    if want != have:
        err(f"images: runtime.chat_model is {have!r} in the catalog but {want!r} in the images file")


def validate(cat, images, err):
    if not isinstance(cat, dict):
        err("catalog must be a JSON object")
        return
    for f in TOP_FIELDS:
        if f not in cat:
            err(f"missing top-level field '{f}'")
    version = cat.get("catalog_version")
    if not isinstance(version, str) or not re.fullmatch(r"\d+\.\d+\.\d+", version):
        err("catalog_version must look like X.Y.Z")

    services = cat.get("services") if isinstance(cat.get("services"), dict) else {}
    for name, s in services.items():
        if not isinstance(s, dict):
            err(f"service {name}: must be an object")
            continue
        for f in ("role", "vulnerable_version", "patched_version"):
            if f not in s:
                err(f"service {name}: missing '{f}'")
        if not s.get("patched_version"):
            err(f"service {name}: patched_version is missing or empty")

    capabilities = cat.get("capabilities") if isinstance(cat.get("capabilities"), dict) else {}
    runtime = cat.get("runtime") if isinstance(cat.get("runtime"), dict) else {}
    for f in ("chat_model", "embedding_engine", "tested"):
        if f not in runtime:
            err(f"runtime: missing '{f}'")

    entries = cat.get("entries") if isinstance(cat.get("entries"), list) else []
    position = {}
    for i, e in enumerate(entries):
        if isinstance(e, dict) and e.get("id") not in position:
            position[e.get("id")] = i
    today_year = date.today().year

    seen = set()
    for i, e in enumerate(entries):
        if not isinstance(e, dict):
            err(f"entry #{i}: must be an object")
            continue
        eid = e.get("id", f"#{i}")
        where = f"entry {eid}"
        for f in ENTRY_FIELDS:
            if f not in e:
                err(f"{where}: missing field '{f}'")
        if eid in seen:
            err(f"{where}: duplicate id")
        seen.add(eid)
        if e.get("class") not in CLASSES:
            err(f"{where}: class must be one of {sorted(CLASSES)}")
        if e.get("service") not in SERVICES:
            err(f"{where}: service must be one of {sorted(SERVICES)}")

        has_sub = bool(e.get("sub_entries"))
        for f in ("probability", "attack_steps", "severity"):
            v = e.get(f)
            if v is None:
                if f in e and not has_sub:
                    err(f"{where}: {f} may be null only with sub_entries")
            elif f == "probability":
                if not is_num(v) or not 0 <= v <= 100:
                    err(f"{where}: probability must be a number from 0 to 100")
            elif f == "attack_steps":
                if not is_num(v) or v < 0:
                    err(f"{where}: attack_steps must be a number >= 0")
            else:
                check_severity(where, v, err)

        if "prerequisites" in e:
            check_prereq(where, e["prerequisites"], capabilities, err)
        if "provides" in e:
            check_caps(f"{where} provides", e["provides"], capabilities, err)

        req = e.get("requires_selected", [])
        if not isinstance(req, list):
            err(f"{where}: requires_selected must be a list")
            req = []
        for r in req:
            if r not in position:
                err(f"{where}: requires_selected '{r}' does not exist")
            elif position[r] >= i:
                err(f"{where}: requires_selected '{r}' does not come earlier in the list")

        if "variants" in e:
            check_variants(where, e["variants"], err)
        check_cves(where, e.get("cve"), today_year, err)

        for j, sub in enumerate(e.get("sub_entries") or []):
            if isinstance(sub, dict) and "node" in sub:
                check_node(f"{where} sub_entries[{j}]", sub["node"], capabilities, err)

    if images is not None:
        check_images(cat, images, err)


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def main():
    ap = argparse.ArgumentParser(description="Validate the vulnerability catalog.")
    ap.add_argument("catalog")
    ap.add_argument("--images", help="images.json; also compare versions and chat model")
    args = ap.parse_args()

    try:
        cat = load(args.catalog)
        images = load(args.images) if args.images else None
    except (OSError, json.JSONDecodeError) as exc:
        print(f"PROBLEM: cannot read file: {exc}")
        sys.exit(1)

    problems = []
    validate(cat, images, problems.append)
    if problems:
        for p in problems:
            print(f"PROBLEM: {p}")
        sys.exit(1)
    print(f"OK: {len(cat['entries'])} entries, catalog {cat['catalog_version']}")


if __name__ == "__main__":
    main()
