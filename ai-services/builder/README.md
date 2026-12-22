# AI Services Bundle Renderer

Pure standard-library Python renderer (`render.py`) that translates VM input files and a verified base manifest into a deployment bundle folder for the AI services stack (`ollama`, `qdrant`, and `open-webui`).

## Inputs Read

- `<vm_folder>/manifest.json`: Provides `seed.identifier`, drawn service `versions` (`ollama`, `open_webui`, `qdrant`), and `selected` scenario/weakness items.
- `<vm_folder>/configuration.json`: Provides `services` settings such as `webui_secret_key` and `qdrant_api_key`.
- `--base-manifest <file>`: Provides verified `images`, `models` (`ollama_model_dirs`, `open_webui_cache_dir`, `embedding_model`), and `offline_check.passed`.
- `ai-services/builder/data/rag_template.txt`: Prompt template embedded into Open WebUI's `RAG_TEMPLATE` environment variable.
- `manifest.json` also provides `fingerprint`, `generator_version`, `catalog`, the `flag_location` and `variants` of each selected entry, and `grading` (one flag per drawn entry).
- `configuration.json` also provides `services.admin` (`name`, `email`, `password`, `weak_password`).
- `ai-services/builder/data/`: the company, the system prompts, the documents, `confidential.txt`, `qdrant-note.txt` and `output_guard.py`.
- `<vm_folder>/install_script.sh` and `files/joker.sh` (repository root): copied into the bundle.

## Validation Checks

Before creating the output folder, `render.py` checks:

- `--out` does not already exist.
- `<vm_folder>`, `manifest.json`, `configuration.json`, and the base manifest exist and contain valid JSON objects.
- `seed.identifier` matches `^[A-Za-z0-9][A-Za-z0-9_-]{0,62}$`.
- `configuration.json` includes a `services` object.
- `offline_check.passed` is `true` in the base manifest.
- `services.webui_secret_key` is set, and `services.qdrant_api_key` is set when `INF-06` is not selected.
- `services.admin` has `name`, `email` and `password`.
- Every selected entry with a flag has the expected `flag_location` and a flag in `grading`; LLM-01 has a `guard_level` of `easy`, `medium` or `hard`.
- `<vm_folder>/install_script.sh` and `files/joker.sh` exist.

A refused render leaves no bundle folder behind.

## Outputs Written

Into `--out` (folder mode `0700`):

| File | Mode | Written when | Content |
|---|---|---|---|
| `docker-compose.yml` | 600 | always | `ollama`, `qdrant`, `open-webui` (`pull_policy: "never"`), offline RAG settings, named volumes |
| `ai-services.service` | 644 | always | `oneshot` unit, requires `docker.service` and `ai-egress.service`, `WorkingDirectory=/opt/ai-services/stack`, `up -d --pull never` |
| `bundle.json` | 644 | always | no secrets: `identifier`, `images`, `states`, `ports`, `qdrant_api_key_set`, `fingerprint`, `generator_version`, `catalog_version`, `open_signup`, `admin_weak_password`, `guard_level`, `planted`, `base_built` |
| `admin.json` | 600 | always | first admin account; `enable_signup` and `default_user_role` (`user` with INF-05, else `pending`) |
| `data.json` | 600 | always | models, prompts, documents and planted flags (keys below) |
| `selfcheck.json` | 600 | always | `identifier`, `inf01_sha256` (SHA-256 of the INF-01 flag, or `null`) |
| `install_script.sh` | 600 | always | copied from the VM folder |
| `joker.sh` | 644 | always | copied from `files/joker.sh` |
| `qdrant-api-key` | 600 | without INF-06 | the Qdrant API key |
| `flags/inf-01.txt` | 600 | with INF-01 | the INF-01 flag; `flags/` (mode 700) is always created |

## Where the Flags Are Planted

| Entry | `flag_location` | `data.json` key |
|---|---|---|
| INF-01 | `file_in_ollama_container` | `container_flag` (and `flags/inf-01.txt`, mounted as `/root/flag.txt`) |
| INF-02 | `model_details` | `legacy_model` (licence of an extra Ollama model) |
| INF-03 | `admin_area` | `admin_model` (description of an admin-only model) |
| INF-04 | `admin_settings` | `admin_group` (description of an admin-only group) |
| INF-06 | `stored_document` | `qdrant_note` (text in the `internal-notes` collection) |
| LLM-01 | `system_prompt` | `assistant.system_prompt` |
| LLM-02 | `indexed_document` | `confidential_document` (in the knowledge base) |

`data.json` always has `company`, `assistant`, `handbook` and `knowledge`. A weakness key is `null` when its entry is not drawn. `output_guard` is set only with guard level `hard`, and it holds only the SHA-256 and the length of the LLM-01 flag, never the flag itself. INF-04's second flag (the weak admin password) is not planted: it is the password in `admin.json`.

<!-- Into `--out`:

- `docker-compose.yml` (mode `0600`): Defines the `ai-services` project with `ollama`, `qdrant`, and `open-webui` services (`pull_policy: "never"`), offline RAG/embedding settings, and named `qdrant-data` and `webui-data` volumes.
- `ai-services.service`: `systemd` `oneshot` unit (`RemainAfterExit=yes`, `WorkingDirectory=/opt/ai-services/stack`, `TimeoutStartSec=900`, `WantedBy=multi-user.target`) requiring and starting after `docker.service`, `ai-egress.service`, and `network-online.target`.
- `bundle.json`: Secret-free summary containing `identifier`, `images`, `states`, `ports` (`open_webui`: `80`, `qdrant`: `6333`, `ollama`: `11434` or `null`), and `qdrant_api_key_set` (`true`/`false`). -->

## Exposure Rules

- `INF-01` selected: Mounts `/opt/ai-services/flags/inf-01.txt:/root/flag.txt:ro` on `ollama`; omitted otherwise.
- `INF-02` selected: Publishes `0.0.0.0:11434:11434` on `ollama` and sets `bundle.json` `ports.ollama` to `11434`; omitted / `null` otherwise.
- `INF-06` selected: Omits `QDRANT__SERVICE__API_KEY` (on `qdrant`) and `QDRANT_API_KEY` (on `open-webui`) even if a key is present, setting `qdrant_api_key_set` to `false`. When `INF-06` is not selected and `qdrant_api_key` is non-null, both environment variables are set and `qdrant_api_key_set` is `true`.

## Running the Renderer

    python3 ai-services/builder/render.py <vm_folder> --base-manifest <file> --out <bundle_folder>

## Running the Tests

    python3 -m unittest discover -s ai-services/builder/tests -v

    17 tests: 7 for part 1 (compose, unit, ports, images, refusals) and 10 for part 2 (planted data, flags, modes, refusals).
