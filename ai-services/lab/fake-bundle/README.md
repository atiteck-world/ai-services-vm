# fake-bundle/

Two bundles with fake values for the student build and the mini lab. `render-fake.sh` renders them with the real renderer (`ai-services/builder/render.py`) from its test fixtures, so they have exactly the files and shape of a real bundle.

| Bundle | Fixture | So the bundle has |
|---|---|---|
| `none` | `tests/fixtures/none`: all versions patched, LLM-01 easy only | no Ollama port, no flag file, `qdrant-api-key` |
| `all` | `tests/fixtures/all`: Ollama and Open WebUI vulnerable, every entry drawn | Ollama port 11434, `flags/inf-01.txt`, no Qdrant key |

Render them again after the renderer change:

```bash
ai-services/lab/fake-bundle/render-fake.sh
```

Use them as a real bundle

```bash
packer build -var bundle_dir=ai-services/lab/fake-bundle/none suasploitable-ai.pkr.hcl
ai-services/lab/build-mini-lab.sh ~/mini-lab 50 5950 <VNC password> ~/mini-lab/share ai-services/lab/fake-bundle/all
```