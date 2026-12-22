# fake-bundle/

There are two hand written bundles that stands in for the renderer's output until the generator and the renderer produce real bundles. They allow the student build install and start the services now, with the realbundle ready only 'bundle_dir' changes.

| Bundle | Versions | Drawn | So the bundle has |
|---|---|---|---|
| `none` | all patched (Ollama 0.17.1, Open WebUI v0.6.41, Qdrant v1.15.0) | LLM-01 only | no Ollama port, no flag mount, Qdrant API key (`qdrant-api-key`) |
| `all` | Ollama 0.1.33 and Open WebUI v0.6.34 vulnerable, Qdrant v1.15.0 | INF-01, INF-02, INF-06 among others | Ollama port 11434, INF-01 flag mounted, no Qdrant key |

```bash
packer build -var bundle_dir=ai-services/lab/fake-bundle/none suasploitable-ai.pkr.hcl
ai-services/lab/build-mini-lab.sh ~/mini-lab 50 5950 <VNC password> ~/mini-lab/share ai-services/lab/fake-bundle/all
```