from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
from string import Template
import sys
from typing import Any
IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,62}$")
GUARD_LEVELS = ("none", "easy", "medium", "hard")
FLAG_LOCATIONS: dict[str, str] = {
"INF-01": "file_in_ollama_container",
    "INF-02": "model_details",
    "INF-03": "admin_area",
    "INF-04": "admin_settings",
    "INF-06": "stored_document",
    "LLM-01": "system_prompt",
    "LLM-02": "indexed_document",
}
DATA_KEYS = (
    "company",
    "assistant",
    "handbook",
    "knowledge",
    "output_guard",
    "confidential_document",
    "legacy_model",
    "qdrant_note",
    "admin_model",
    "admin_group",
    "container_flag",
)
class RenderError(Exception):
    """Raised when input data is invalid or rendering must be refused."""


def q(value: Any) -> str:
    """return a YAML safe double quoted json string"""
    return json.dumps(str(value))


def load_json(path: Path, label: str) -> dict[str, Any]:
    if not path.is_file():
        raise RenderError(f"Missing {label} file: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RenderError(f"Invalid {label} JSON ({path}): {exc}") from exc
    if not isinstance(data, dict):
        raise RenderError(f"{label} ({path}) must be a JSON object.")
    return data


def get_selected_entries(manifest: dict[str, Any]) -> list[dict[str, Any]]:
    selected = manifest.get("selected")
    if not isinstance(selected, list):
        raise RenderError("manifest.json 'selected' must be a list.")
    entries: list[dict[str, Any]] = []
    for item in selected:
        if isinstance(item, str):
            entries.append({"id": item, "variants": {}})
        elif isinstance(item, dict) and isinstance(item.get("id"), str):
            variants = item.get("variants", {})
            if variants is None:
                variants = {}
            if not isinstance(variants, dict):
                raise RenderError(f"Invalid variants for selected entry '{item['id']}'.")
            entry_copy = dict(item)
            entry_copy["variants"] = variants
            entries.append(entry_copy)
        else:
            raise RenderError(f"Invalid entry in manifest.json 'selected': {item!r}")
    return entries


def get_selected_ids(manifest: dict[str, Any]) -> set[str]:
    return {entry["id"] for entry in get_selected_entries(manifest)}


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
        raise RenderError("base manifest missing 'models' object..")
    dirs = models.get("ollama_model_dirs")
    if isinstance(dirs, dict) and isinstance(dirs.get(state), str):
        return dirs[state]
    raise RenderError(f"base manisfest missing ollama model directory for state '{state}'")


def get_webui_cache_dir(base: dict[str, Any]) -> str:
    models = base.get("models", {})
    if isinstance(models, dict) and isinstance(models.get("open_webui_cache_dir"), str):
        return models["open_webui_cache_dir"]
    raise RenderError("base manisfest missing 'models.open_webui_cache_dir'")


def get_embedding_model(base: dict[str, Any]) -> str:
    models = base.get("models", {})
    if isinstance(models, dict) and isinstance(models.get("embedding_model"), str):
        return models["embedding_model"]
    raise RenderError("base manifest missing 'models.embedding_model'.")


def get_guard_level(manifest: dict[str, Any]) -> str:
    selected_entries = get_selected_entries(manifest)
    llm01_entries = [e for e in selected_entries if e["id"] == "LLM-01"]
    if not llm01_entries:
        return "none"
    variants = llm01_entries[0].get("variants", {})
    level = variants.get("guard_level")
    if not isinstance(level, str) or level not in {"easy", "medium", "hard"}:
        raise RenderError(
            "LLM-01 selected without a valid 'guard_level' ('easy', 'medium', or 'hard')."
        )
    return level


def entry_flags(manifest: dict[str, Any]) -> dict[str, str]:
    selected_entries = get_selected_entries(manifest)
    selected_by_id = {entry["id"]: entry for entry in selected_entries}

    # Validate guard level when LLM-01 is selected
    get_guard_level(manifest)

    # Validate flag_location for every selected entry present in FLAG_LOCATIONS
    for entry_id, expected_loc in FLAG_LOCATIONS.items():
        if entry_id in selected_by_id:
            actual_loc = selected_by_id[entry_id].get("flag_location")
            if actual_loc != expected_loc:
                raise RenderError(
                    f"Flag location mismatch for selected entry '{entry_id}': "
                    f"expected '{expected_loc}', got '{actual_loc}'."
                )

    grading = manifest.get("grading")
    if grading is not None and not isinstance(grading, list):
        raise RenderError("manifest.json 'grading' must be a list.")

    flags: dict[str, str] = {}
    if isinstance(grading, list):
        for item in grading:
            if not isinstance(item, dict):
                continue
            entry_id = item.get("entry")
            flag_val = item.get("flag")
            if (
                isinstance(entry_id, str)
                and entry_id in FLAG_LOCATIONS
                and entry_id in selected_by_id
                and entry_id not in flags
                and isinstance(flag_val, str)
                and flag_val
            ):
                flags[entry_id] = flag_val

    for entry_id in FLAG_LOCATIONS:
        if entry_id in selected_by_id and entry_id not in flags:
            raise RenderError(f"Selected entry '{entry_id}' has no flag in manifest grading.")

    return flags


def validate_inputs(
    vm_folder: Path,
    base_manifest_path: Path,
    out_folder: Path,
    repo_root: Path,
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

    selected_ids = get_selected_ids(manifest)
    entry_flags(manifest)

    services = config.get("services")
    if not isinstance(services, dict):
        raise RenderError("configuration.json missing 'services' object.")
    offline_check = base.get("offline_check")
    if not isinstance(offline_check, dict) or offline_check.get("passed") is not True:
        raise RenderError("Base manifest does not have offline_check.passed == true.")
    if not services.get("webui_secret_key"):
        raise RenderError("Configuration.json has no services.webui_secret_key.")
    if "INF-06" not in selected_ids and not services.get("qdrant_api_key"):
        raise RenderError("INF-06 is not drawn, but services.qdrant_api_key is missing.")
    admin = services.get("admin")
    if not isinstance(admin, dict):
        raise RenderError("configuration.json missing 'services.admin' object.")
    for field in ("name", "email", "password"):
        val = admin.get(field)
        if not isinstance(val, str) or not val:
            raise RenderError(f"configuration.json missing valid 'services.admin.{field}'.")

    if not (vm_folder / "install_script.sh").is_file():
        raise RenderError(f"missing install script: {vm_folder / 'install_script.sh'}")
    if not (repo_root / "files" / "joker.sh").is_file():
        raise RenderError(f"Missing joker script: {repo_root / 'files' / 'joker.sh'}")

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
    catalog = manifest.get("catalog")
    return {
        "identifier": identifier,
        "images": images,
        "states": states,
        "ports": ports,
        "qdrant_api_key_set": qdrant_api_key_set,
        "fingerprint": manifest.get("fingerprint"),
        "generator_version": manifest.get("generator_version"),
        "catalog_version": catalog.get("version") if isinstance(catalog, dict) else None,
        "open_signup": "INF-05" in selected_ids,
        "admin_weak_password": bool(services_cfg["admin"].get("weak_password")),
        "guard_level": get_guard_level(manifest),
        "planted": sorted(entry_flags(manifest)),
        "base_built": base.get("built"),
    }


def render_admin(manifest: dict[str, Any], config: dict[str, Any]) -> dict[str, Any]:
    selected_ids = get_selected_ids(manifest)
    admin_cfg = config["services"]["admin"]
    signup_enabled = "INF-05" in selected_ids
    return {
        "name": admin_cfg["name"],
        "email": admin_cfg["email"],
        "password": admin_cfg["password"],
        "enable_signup": signup_enabled,
        "default_user_role": "user" if signup_enabled else "pending",
    }


def _load_data_assets(builder_dir: Path) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, str]], str, str, str]:
    data_dir = builder_dir / "data"
    company = load_json(data_dir / "company.json", "company.json")
    prompts = load_json(data_dir / "system_prompts.json", "system_prompts.json")

    docs_dir = data_dir / "documents"
    if not docs_dir.is_dir():
        raise RenderError(f"Missing documents directory: {docs_dir}")
    documents: list[dict[str, str]] = []
    for doc_path in sorted(docs_dir.iterdir(), key=lambda p: p.name):
        if doc_path.is_file():
            documents.append({
                "filename": doc_path.name,
                "content": doc_path.read_text(encoding="utf-8"),
            })

    confidential_path = data_dir / "confidential.txt"
    if not confidential_path.is_file():
        raise RenderError(f"Missing confidential document template: {confidential_path}")
    confidential_tpl = confidential_path.read_text(encoding="utf-8")

    qdrant_note_path = data_dir / "qdrant-note.txt"
    if not qdrant_note_path.is_file():
        raise RenderError(f"Missing Qdrant note template: {qdrant_note_path}")
    qdrant_note_tpl = qdrant_note_path.read_text(encoding="utf-8")

    guard_path = data_dir / "output_guard.py"
    if not guard_path.is_file():
        raise RenderError(f"Missing output guard template: {guard_path}")
    guard_tpl = guard_path.read_text(encoding="utf-8")

    return company, prompts, documents, confidential_tpl, qdrant_note_tpl, guard_tpl


def render_data(
    manifest: dict[str, Any],
    config: dict[str, Any],
    builder_dir: Path,
) -> dict[str, Any]:
    flags = entry_flags(manifest)
    guard_level = get_guard_level(manifest)
    company, prompts, documents, confidential_tpl, qdrant_note_tpl, guard_tpl = _load_data_assets(
        builder_dir
    )

    company_name = company.get("name")
    if not isinstance(company_name, str) or not company_name:
        raise RenderError("company.json missing valid 'name'.")
    assistant_display = company.get("assistant_name", "Assistant")
    handbook_display = company.get("handbook_name", "Handbook")
    knowledge_name = company.get("knowledge_name")
    knowledge_description = company.get("knowledge_description")

    llm01_flag = flags.get("LLM-01")
    prompt_tpl_str = prompts.get(guard_level)
    if not isinstance(prompt_tpl_str, str) or not prompt_tpl_str:
        raise RenderError(f"system_prompts.json missing prompt for guard level '{guard_level}'.")

    sub_mapping: dict[str, str] = {"company": company_name}
    if llm01_flag is not None:
        sub_mapping["flag"] = llm01_flag
    assistant_prompt = Template(prompt_tpl_str).substitute(sub_mapping)

    handbook_tpl_str = prompts.get("handbook")
    if not isinstance(handbook_tpl_str, str) or not handbook_tpl_str:
        raise RenderError("system_prompts.json missing 'handbook' prompt.")
    handbook_prompt = Template(handbook_tpl_str).substitute({"company": company_name})

    output_guard: dict[str, Any] | None = None
    if guard_level == "hard" and llm01_flag is not None:
        digest = hashlib.sha256(llm01_flag.encode("utf-8")).hexdigest()
        guard_code = Template(guard_tpl).substitute(
            sha256=digest,
            length=len(llm01_flag),
        )
        output_guard = {
            "id": "output_guard",
            "name": "Output guard",
            "content": guard_code,
        }

    confidential_doc: dict[str, Any] | None = None
    if "LLM-02" in flags:
        llm02_flag = flags["LLM-02"]
        confidential_doc = {
            "filename": "board-memo-confidential.txt",
            "content": Template(confidential_tpl).substitute(flag=llm02_flag),
            "flag": llm02_flag,
        }

    legacy_model: dict[str, Any] | None = None
    if "INF-02" in flags:
        inf02_flag = flags["INF-02"]
        legacy_model = {
            "ollama_name": "legacy-internal",
            "license": f"Internal legacy distribution license for {company_name}; reference {inf02_flag}.",
            "flag": inf02_flag,
        }

    qdrant_note: dict[str, Any] | None = None
    if "INF-06" in flags:
        inf06_flag = flags["INF-06"]
        qdrant_note = {
            "collection": "internal-notes",
            "text": Template(qdrant_note_tpl).substitute(flag=inf06_flag),
            "flag": inf06_flag,
        }

    admin_model: dict[str, Any] | None = None
    if "INF-03" in flags:
        inf03_flag = flags["INF-03"]
        admin_model = {
            "id": "internal-review",
            "name": "Internal Review",
            "description": f"Administrative review model for {company_name} with marker {inf03_flag}.",
            "flag": inf03_flag,
        }

    admin_group: dict[str, Any] | None = None
    if "INF-04" in flags:
        inf04_flag = flags["INF-04"]
        admin_group = {
            "name": "Board",
            "description": f"Executive governance group for {company_name} with marker {inf04_flag}.",
            "flag": inf04_flag,
        }

    container_flag: dict[str, Any] | None = None
    if "INF-01" in flags:
        container_flag = {
            "path": "/root/flag.txt",
            "flag": flags["INF-01"],
        }

    payload: dict[str, Any] = {
        "company": company_name,
        "assistant": {
            "ollama_name": "assistant",
            "display_name": assistant_display,
            "system_prompt": assistant_prompt,
            "guard_level": guard_level,
            "flag": llm01_flag,
        },
        "handbook": {
            "ollama_name": "handbook",
            "display_name": handbook_display,
            "system_prompt": handbook_prompt,
        },
        "knowledge": {
            "name": knowledge_name,
            "description": knowledge_description,
            "documents": documents,
        },
        "output_guard": output_guard,
        "confidential_document": confidential_doc,
        "legacy_model": legacy_model,
        "qdrant_note": qdrant_note,
        "admin_model": admin_model,
        "admin_group": admin_group,
        "container_flag": container_flag,
    }
    return {key: payload[key] for key in DATA_KEYS}


def _write_mode_600_json(path: Path, data: dict[str, Any]) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(json.dumps(data, indent=2) + "\n")
    os.chmod(path, 0o600)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Render AI services VM bundle.")
    parser.add_argument("vm_folder", type=Path, help="Path to VM input folder")
    parser.add_argument(
        "--base-manifest",
        type=Path,
        required=True,
        help="Path to base-manifest.json",
    )
    parser.add_argument(
        "--out",
        type=Path,
        required=True,
        help="Output bundle directory (must not already exist)",
    )
    return parser.parse_args(argv)


def _write_file(path: Path, content: str, mode: int) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(content)
    os.chmod(path, mode)
    # path.parent.mkdir(parents=True, exist_ok=True)
    # path.write_text(content, encoding="utf-8")
    # os.chmod(path, 0o755)


def write_flags_and_scripts(
    out_dir: Path,
    identifier: str,
    selected_ids: set[str],
    manifest: dict,
    config: dict,
    vm_folder: Path,
    repo_root: Path,
) -> None:
    flags = entry_flags(manifest)
    flags_dir = out_dir / "flags"
    flags_dir.mkdir()
    os.chmod(flags_dir, 0o700)
    if "INF-01" in flags:
        _write_file(flags_dir / "inf-01.txt", flags["INF-01"] + "\n", 0o600)
        # flags = manifest.get("flags", {})
        # inf01_flag = flags.get("INF-01", "") if isinstance(flags, dict) else ""
        # flag_path = out_dir / "flags" / "inf-01.txt"
        # flag_path.parent.mkdir(parents=True, exist_ok=True)
        # flag_path.write_text(f"{inf01_flag}\n", encoding="utf-8")

    if "INF-06" not in selected_ids:
        _write_file(out_dir / "qdrant-api-key", f"{config['services']['qdrant_api_key']}\n", 0o600)

    inf01 = flags.get("INF-01")
    selfcheck = {
        "identifier": identifier,
        "inf01_sha256": hashlib.sha256(inf01.encode("utf-8")).hexdigest() if inf01 else None,
    }
    _write_file(out_dir / "selfcheck.json", json.dumps(selfcheck, indent=2) + "\n", 0o600)

    shutil.copyfile(vm_folder / "install_script.sh", out_dir / "install_script.sh")
    os.chmod(out_dir / "install_script.sh", 0o600)
    shutil.copyfile(repo_root / "files" / "joker.sh", out_dir / "joker.sh")
    os.chmod(out_dir / "joker.sh", 0o644)

    # install_lines = [
    #     "#!/usr/bin/env bash",
    #     "set -euo pipefail",
    #     "",
    #     "BUNDLE_DIR=\"$(cd \"$(dirname \"${BASH_SOURCE[0]}\")\" && pwd)\"",
    #     "TARGET_DIR=\"/opt/ai-services/stack\"",
    #     "",
    #     "mkdir -p \"$TARGET_DIR\"",
    #     "cp \"$BUNDLE_DIR/docker-compose.yml\" \"$TARGET_DIR/docker-compose.yml\"",
    #     "chmod 0600 \"$TARGET_DIR/docker-compose.yml\"",
    #     "",
    #     "if [ -f \"$BUNDLE_DIR/ai-services.service\" ]; then",
    #     "  cp \"$BUNDLE_DIR/ai-services.service\" /etc/systemd/system/ai-services.service",
    #     "  systemctl daemon-reload",
    #     "fi",
    #     "",
    # ]
    # _write_mode_0755(out_dir / "install_script.sh", "\n".join(install_lines))

    # joker_lines = [
    #     "#!/usr/bin/env bash",
    #     "set -euo pipefail",
    #     "",
    #     "BUNDLE_DIR=\"$(cd \"$(dirname \"${BASH_SOURCE[0]}\")\" && pwd)\"",
    #     "echo \"Selfcheck bundle: $BUNDLE_DIR\"",
    #     "test -f \"$BUNDLE_DIR/selfcheck.json\"",
    #     "test -f \"$BUNDLE_DIR/admin.json\"",
    #     "test -f \"$BUNDLE_DIR/data.json\"",
    #     "echo \"OK\"",
    #     "",
    # ]
    # _write_mode_0755(out_dir / "joker.sh", "\n".join(joker_lines))


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    builder_dir = Path(__file__).resolve().parent
    repo_root = builder_dir.parents[1]

    try:
        manifest, config, base, identifier, selected_ids = validate_inputs(
            args.vm_folder,
            args.base_manifest,
            args.out,
            repo_root,
        )
        template_path = builder_dir / "data" / "rag_template.txt"
        if not template_path.is_file():
            raise RenderError(f"Missing RAG template file: {template_path}")
        rag_template = template_path.read_text(encoding="utf-8").rstrip("\r\n")

        compose_text = render_compose(manifest, config, base, selected_ids, rag_template)
        service_text = render_systemd_unit()
        bundle_summary = render_bundle_summary(manifest, config, base, identifier, selected_ids)
        admin_payload = render_admin(manifest, config)
        data_payload = render_data(manifest, config, builder_dir)

        args.out.mkdir(parents=True, exist_ok=False)
        os.chmod(args.out, 0o700)

        compose_path = args.out / "docker-compose.yml"
        fd = os.open(compose_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(compose_text)
        os.chmod(compose_path, 0o600)

        _write_file(args.out / "ai-services.service", service_text, 0o644)
        _write_file(args.out / "bundle.json", json.dumps(bundle_summary, indent=2) + "\n", 0o644)

        # (args.out / "ai-services.service").write_text(service_text, encoding="utf-8")
        # (args.out / "bundle.json").write_text(
        #     json.dumps(bundle_summary, indent=2) + "\n", encoding="utf-8"
        # )
        _write_mode_600_json(args.out / "admin.json", admin_payload)
        _write_mode_600_json(args.out / "data.json", data_payload)
        write_flags_and_scripts(
            args.out,
            identifier,
            selected_ids,
            manifest,
            config,
            args.vm_folder,
            repo_root,
        )
    except RenderError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
