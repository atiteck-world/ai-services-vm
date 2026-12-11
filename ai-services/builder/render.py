#!/usr/bin/env python3
"""Render VM deployment bundle files from manifest, configuration, and base manifest."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,62}$")


class RenderError(Exception):
    """Raised when input validation or rendering preconditions fail."""


def q(value: Any) -> str:
    """Return a YAML-safe double-quoted JSON string."""
    return json.dumps(str(value))


def load_json(path: Path, label: str) -> dict[str, Any]:
    if not path.is_file():
        raise RenderError(f"Missing {label} file: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RenderError(f"Invalid JSON in {label} ({path}): {exc}") from exc
    if not isinstance(data, dict):
        raise RenderError(f"{label} ({path}) must contain a JSON object.")
    return data


def extract_selected_ids(manifest: dict[str, Any]) -> set[str]:
    selected = manifest.get("selected", [])
    if not isinstance(selected, list):
        raise RenderError("manifest.json 'selected' must be a list.")
    ids: set[str] = set()
    for item in selected:
        if isinstance(item, str):
            ids.add(item)
        elif isinstance(item, dict) and isinstance(item.get("id"), str):
            ids.add(item["id"])
        else:
            raise RenderError(f"Invalid entry in manifest.json 'selected': {item!r}")
    return ids


def get_service_state(manifest: dict[str, Any], service: str) -> str:
    versions = manifest.get("versions")
    if not isinstance(versions, dict):
        raise RenderError("manifest.json missing 'versions' object.")
    entry = versions.get(service)
    if not isinstance(entry, dict) or not isinstance(entry.get("state"), str):
        raise RenderError(f"manifest.json missing valid state for '{service}'.")
    return entry["state"]


def get_base_image(base: dict[str, Any], service: str, state: str) -> str:
    images = base.get("images")
    if not isinstance(images, dict):
        raise RenderError("base manifest missing 'images' object.")
    svc_images = images.get(service)
    if not isinstance(svc_images, dict):
        raise RenderError(f"base manifest missing images for '{service}'.")
    state_entry = svc_images.get(state)
    if not isinstance(state_entry, dict) or not isinstance(state_entry.get("image"), str):
        raise RenderError(f"base manifest missing image for '{service}' state '{state}'.")
    return state_entry["image"]


def get_ollama_model_dir(base: dict[str, Any], state: str) -> str:
    models = base.get("models")
    if not isinstance(models, dict):
        raise RenderError("base manifest missing 'models' object.")
    dirs = models.get("ollama_model_dirs")
    if isinstance(dirs, dict) and isinstance(dirs.get(state), str):
        return dirs[state]
    raise RenderError(f"base manifest missing ollama model directory for state '{state}'.")


def get_webui_cache_dir(base: dict[str, Any]) -> str:
    models = base.get("models", {})
    if isinstance(models, dict) and isinstance(models.get("open_webui_cache_dir"), str):
        return models["open_webui_cache_dir"]
    raise RenderError("base manifest missing 'models.open_webui_cache_dir'.")


def get_embedding_model(base: dict[str, Any]) -> str:
    models = base.get("models", {})
    if isinstance(models, dict) and isinstance(models.get("embedding_model"), str):
        return models["embedding_model"]
    raise RenderError("base manifest missing 'models.embedding_model'.")


def validate_inputs(
    vm_folder: Path,
    base_manifest_path: Path,
    out_folder: Path,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any], str, set[str]]:
    if out_folder.exists():
        raise RenderError(f"Output folder already exists: {out_folder}")

    if not vm_folder.is_dir():
        raise RenderError(f"VM folder does not exist: {vm_folder}")

    manifest = load_json(vm_folder / "manifest.json", "manifest.json")
    config = load_json(vm_folder / "configuration.json", "configuration.json")
    base = load_json(base_manifest_path, "base manifest")

    seed = manifest.get("seed")
    identifier = seed.get("identifier") if isinstance(seed, dict) else None
    if not isinstance(identifier, str) or not IDENTIFIER_RE.fullmatch(identifier):
        raise RenderError(
            f"Invalid seed.identifier {identifier!r}; must match {IDENTIFIER_RE.pattern}"
        )

    services_cfg = config.get("services")
    if not isinstance(services_cfg, dict):
        raise RenderError("configuration.json must contain a 'services' object.")

    offline_check = base.get("offline_check")
    if not isinstance(offline_check, dict) or offline_check.get("passed") is not True:
        raise RenderError("Base manifest does not have offline_check.passed == true.")

    selected_ids = extract_selected_ids(manifest)
    if not services_cfg.get("webui_secret_key"):
        raise RenderError("Configuration.json has no services.webui_secret_key.")
    if "INF-06" not in selected_ids and not services_cfg.get("qdrant_api_key"):
        raise RenderError("INF-06 is not drawn, but services.qdrant_api_key is missing.")
    return manifest, config, base, identifier, selected_ids


def render_compose(
    manifest: dict[str, Any],
    config: dict[str, Any],
    base: dict[str, Any],
    selected_ids: set[str],
    rag_template: str,
) -> str:
    services_cfg = config["services"]
    webui_secret = services_cfg.get("webui_secret_key", "")
    qdrant_key = services_cfg.get("qdrant_api_key")

    has_inf_01 = "INF-01" in selected_ids
    has_inf_02 = "INF-02" in selected_ids
    has_inf_06 = "INF-06" in selected_ids
    include_qdrant_key = (not has_inf_06) and (qdrant_key is not None)

    ollama_state = get_service_state(manifest, "ollama")
    qdrant_state = get_service_state(manifest, "qdrant")
    webui_state = get_service_state(manifest, "open_webui")

    ollama_image = get_base_image(base, "ollama", ollama_state)
    qdrant_image = get_base_image(base, "qdrant", qdrant_state)
    webui_image = get_base_image(base, "open_webui", webui_state)

    ollama_model_dir = get_ollama_model_dir(base, ollama_state)
    webui_cache_dir = get_webui_cache_dir(base)
    embedding_model = get_embedding_model(base)

    lines: list[str] = [
        "# Generated by ai-services/builder/render.py — do not edit manually.",
        f"name: {q('ai-services')}",
        "services:",
        "  ollama:",
        f"    image: {q(ollama_image)}",
        f"    pull_policy: {q('never')}",
    ]

    if has_inf_02:
        lines.extend([
            "    ports:",
            f"      - {q('0.0.0.0:11434:11434')}",
        ])

    lines.extend([
        "    volumes:",
        f"      - {q(f'{ollama_model_dir}:/root/.ollama')}",
    ])
    if has_inf_01:
        lines.append(f"      - {q('/opt/ai-services/flags/inf-01.txt:/root/flag.txt:ro')}")

    lines.extend([
        "  qdrant:",
        f"    image: {q(qdrant_image)}",
        f"    pull_policy: {q('never')}",
        "    ports:",
        f"      - {q('0.0.0.0:6333:6333')}",
        "    volumes:",
        f"      - {q('qdrant-data:/qdrant/storage')}",
    ])
    if include_qdrant_key:
        lines.extend([
            "    environment:",
            f"      QDRANT__SERVICE__API_KEY: {q(qdrant_key)}",
        ])

    webui_env: list[tuple[str, str]] = [
        ("WEBUI_AUTH", "True"),
        ("ENABLE_SIGNUP", "True"),
        ("DEFAULT_USER_ROLE", "pending"),
        ("WEBUI_SECRET_KEY", str(webui_secret)),
        ("OLLAMA_BASE_URL", "http://ollama:11434"),
        ("VECTOR_DB", "qdrant"),
        ("QDRANT_URI", "http://qdrant:6333"),
    ]
    if include_qdrant_key:
        webui_env.append(("QDRANT_API_KEY", str(qdrant_key)))
    webui_env.extend([
        ("RAG_EMBEDDING_ENGINE", ""),
        ("RAG_EMBEDDING_MODEL", embedding_model),
        ("RAG_TEMPLATE", rag_template),
        ("RAG_TOP_K", "2"),
        ("OFFLINE_MODE", "True"),
        ("HF_HUB_OFFLINE", "1"),
    ])

    lines.extend([
        "  open-webui:",
        f"    image: {q(webui_image)}",
        f"    pull_policy: {q('never')}",
        "    ports:",
        f"      - {q('0.0.0.0:80:8080')}",
        "    volumes:",
        f"      - {q('webui-data:/app/backend/data')}",
        f"      - {q(f'{webui_cache_dir}:/app/backend/data/cache')}",
        "    depends_on:",
        "      - ollama",
        "      - qdrant",
        "    environment:",
    ])
    for key, val in webui_env:
        lines.append(f"      {key}: {q(val)}")

    lines.extend([
        "volumes:",
        "  qdrant-data: {}",
        "  webui-data: {}",
        "",
    ])
    return "\n".join(lines)


def render_systemd_unit() -> str:
    return "\n".join([
        "[Unit]",
        "Description=AI Services Docker Compose Stack",
        "Requires=docker.service ai-egress.service",
        "After=docker.service ai-egress.service network-online.target",
        "Wants=network-online.target",
        "",
        "[Service]",
        "Type=oneshot",
        "RemainAfterExit=yes",
        "WorkingDirectory=/opt/ai-services/stack",
        "ExecStart=/usr/bin/docker compose up -d --pull never",
        "ExecStop=/usr/bin/docker compose stop",
        "TimeoutStartSec=900",
        "",
        "[Install]",
        "WantedBy=multi-user.target",
        "",
    ])


def render_bundle_summary(
    manifest: dict[str, Any],
    config: dict[str, Any],
    base: dict[str, Any],
    identifier: str,
    selected_ids: set[str],
) -> dict[str, Any]:
    services_cfg = config["services"]
    qdrant_key = services_cfg.get("qdrant_api_key")
    has_inf_02 = "INF-02" in selected_ids
    has_inf_06 = "INF-06" in selected_ids
    qdrant_api_key_set = (not has_inf_06) and (qdrant_key is not None)

    states = {
        "ollama": get_service_state(manifest, "ollama"),
        "open_webui": get_service_state(manifest, "open_webui"),
        "qdrant": get_service_state(manifest, "qdrant"),
    }
    images = {
        "ollama": get_base_image(base, "ollama", states["ollama"]),
        "open_webui": get_base_image(base, "open_webui", states["open_webui"]),
        "qdrant": get_base_image(base, "qdrant", states["qdrant"]),
    }
    ports = {
        "open_webui": 80,
        "qdrant": 6333,
        "ollama": 11434 if has_inf_02 else None,
    }

    return {
        "identifier": identifier,
        "images": images,
        "states": states,
        "ports": ports,
        "qdrant_api_key_set": qdrant_api_key_set,
    }


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Render AI services VM bundle from manifest and configuration."
    )
    parser.add_argument("vm_folder", type=Path, help="Path to VM input folder")
    parser.add_argument(
        "--base-manifest",
        required=True,
        type=Path,
        help="Path to verified base manifest JSON file",
    )
    parser.add_argument(
        "--out",
        required=True,
        type=Path,
        help="Output bundle directory (must not already exist)",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    template_path = Path(__file__).resolve().parent / "data" / "rag_template.txt"

    try:
        manifest, config, base, identifier, selected_ids = validate_inputs(
            args.vm_folder, args.base_manifest, args.out
        )
        if not template_path.is_file():
            raise RenderError(f"Missing RAG template file: {template_path}")
        rag_template = template_path.read_text(encoding="utf-8").rstrip("\r\n")
        compose_text = render_compose(manifest, config, base, selected_ids, rag_template)
        service_text = render_systemd_unit()
        bundle_summary = render_bundle_summary(
            manifest, config, base, identifier, selected_ids
        )

        args.out.mkdir(parents=True, exist_ok=False)

        compose_path = args.out / "docker-compose.yml"
        fd = os.open(compose_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(compose_text)
        os.chmod(compose_path, 0o600)

        (args.out / "ai-services.service").write_text(service_text, encoding="utf-8")
        (args.out / "bundle.json").write_text(
            json.dumps(bundle_summary, indent=2) + "\n", encoding="utf-8"
        )
    except RenderError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
