#!/usr/bin/env python3
"""Seeded generator for the AI Services VM.

Commands:
  new-key <path>                                  create a new instructor key
  single --key-file F --id ID --out DIR           generate one VM

Standard library only. Never runs the generated install script.
"""
import argparse
import json
import os
import secrets
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
# generate.py is in <root>/scripts/programs/suasploitable/ai_services/python/
ROOT = HERE.parents[4]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "lib"))

import manifest
import password # noqa:E402
import paths
import selection  # noqa: E402

CATALOG = ROOT / "ai-services" / "catalog" / "catalog.json"
password.LIST_OF_PASSWORDS = str(ROOT / "files")

MIN_KEY_BYTES = 32


def cmd_new_key(args):
    path = Path(args.path).expanduser()
    if path.exists():
        sys.exit(f"Refusing to overwrite {path}: the file already exists.")
    key = secrets.token_hex(32)  # 32 random bytes as 64 hex characters
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        sys.exit(f"Refusing to overwrite {path}: the file already exists.")
    with os.fdopen(fd, "w") as f:
        f.write(key)
    os.chmod(path, 0o600)
    print(f"New key written to {path} (permissions 600).")
    print("Keep it outside the repository and back it up. "
          "Whoever has it can compute every flag; whoever loses it cannot rebuild a VM.")


def read_key(key_file):
    """The key is the file's bytes without surrounding whitespace."""
    path = Path(key_file).expanduser()
    try:
        key = path.read_bytes().strip()
    except OSError as exc:
        sys.exit(f"Cannot read the key file: {exc}")
    if len(key) < MIN_KEY_BYTES:
        sys.exit(f"The key in {path} is too short: {len(key)} bytes, "
                 f"at least {MIN_KEY_BYTES} are needed.")
    try:
        path.resolve().relative_to(ROOT)
        print(f"WARNING: the key file {path} is inside the repository. "
              "Keep key files outside the repository.", file=sys.stderr)
    except ValueError:
        pass
    return key


def cmd_single(args):
    key = read_key(args.key_file)
    catalog_bytes = CATALOG.read_bytes()
    catalog = json.loads(catalog_bytes)
    seed = selection.derive_seed(key, args.id)  # noqa: F841
    conf, drawn = selection.select(catalog, seed)

    nodes = paths.build_nodes(catalog, drawn["selected"], drawn["host"])
    analysis = paths.analyse(nodes)
    difficulty = paths.difficulty(catalog, drawn["selected"], nodes, analysis)
    vm_manifest = manifest.build_manifest(
        catalog, catalog_bytes, args.id, 0, selection.key_fingerprint(key), drawn, analysis, difficulty
    )

    out_dir = Path(args.out) / args.id
    out_dir.mkdir(parents=True, exist_ok=True)
    conf.write_configuration(output_dir=str(out_dir))
    manifest.write_manifest(out_dir / "manifest.json", vm_manifest)
    print(f"{out_dir}: fingerprint {vm_manifest['fingerprint']}, difficulty {difficulty['score']}")


def main():
    ap = argparse.ArgumentParser(description="Seeded generator for the AI Services VM.")
    sub = ap.add_subparsers(dest="command", required=True)

    nk = sub.add_parser("new-key", help="create a new instructor key")
    nk.add_argument("path")
    nk.set_defaults(func=cmd_new_key)

    sg = sub.add_parser("single", help="generate one VM")
    sg.add_argument("--key-file", required=True)
    sg.add_argument("--id", required=True)
    sg.add_argument("--out", required=True)
    sg.set_defaults(func=cmd_single)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
