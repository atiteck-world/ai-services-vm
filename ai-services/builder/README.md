# AI Services Bundle Renderer

Pure standard-library Python renderer (`render.py`) that translates VM input files and a verified base manifest into a deployment bundle folder for the AI services stack (`ollama`, `qdrant`, and `open-webui`).

## Inputs Read

- `<vm_folder>/manifest.json`: Provides `seed.identifier`, drawn service `versions` (`ollama`, `open_webui`, `qdrant`), and `selected` scenario/weakness items.
- `<vm_folder>/configuration.json`: Provides `services` settings such as `webui_secret_key` and `qdrant_api_key`.
- `--base-manifest <file>`: Provides verified `images`, `models` (`ollama_model_dirs`, `open_webui_cache_dir`, `embedding_model`), and `offline_check.passed`.
- `ai-services/builder/data/rag_template.txt`: Prompt template embedded into Open WebUI's `RAG_TEMPLATE` environment variable.

## Validation Checks

Before creating the output folder, `render.py` checks:

- `--out` does not already exist.
- `<vm_folder>`, `manifest.json`, `configuration.json`, and the base manifest exist and contain valid JSON objects.
- `seed.identifier` matches `^[A-Za-z0-9][A-Za-z0-9_-]{0,62}$`.
- `configuration.json` includes a `services` object.
- `offline_check.passed` is `true` in the base manifest.

## Outputs Written

Into `--out`:

- `docker-compose.yml` (mode `0600`): Defines the `ai-services` project with `ollama`, `qdrant`, and `open-webui` services (`pull_policy: "never"`), offline RAG/embedding settings, and named `qdrant-data` and `webui-data` volumes.
- `ai-services.service`: `systemd` `oneshot` unit (`RemainAfterExit=yes`, `WorkingDirectory=/opt/ai-services/stack`, `TimeoutStartSec=900`, `WantedBy=multi-user.target`) requiring and starting after `docker.service`, `ai-egress.service`, and `network-online.target`.
- `bundle.json`: Secret-free summary containing `identifier`, `images`, `states`, `ports` (`open_webui`: `80`, `qdrant`: `6333`, `ollama`: `11434` or `null`), and `qdrant_api_key_set` (`true`/`false`).

## Exposure Rules

- `INF-01` selected: Mounts `/opt/ai-services/flags/inf-01.txt:/root/flag.txt:ro` on `ollama`; omitted otherwise.
- `INF-02` selected: Publishes `0.0.0.0:11434:11434` on `ollama` and sets `bundle.json` `ports.ollama` to `11434`; omitted / `null` otherwise.
- `INF-06` selected: Omits `QDRANT__SERVICE__API_KEY` (on `qdrant`) and `QDRANT_API_KEY` (on `open-webui`) even if a key is present, setting `qdrant_api_key_set` to `false`. When `INF-06` is not selected and `qdrant_api_key` is non-null, both environment variables are set and `qdrant_api_key_set` is `true`.

## Running the Renderer

    python3 ai-services/builder/render.py <vm_folder> --base-manifest <file> --out <bundle_folder>

## Running the Tests

    python3 -m unittest discover -s ai-services/builder/tests -v
