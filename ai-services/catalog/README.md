# Vulnerability catalog

`catalog.json` lists every weakness the generator can put into a student VM: infrastructure weaknesses
(old versions with known CVEs, insecure settings) and LLM weaknesses (OWASP Top 10 for LLM Applications 2025).
For each weakness it says how likely it is drawn, what an attacker needs before using it, what it gives the
attacker, and where its flag is.

It is read by three parts of the project:

- the **generator**, which draws the weaknesses for a VM,
- the **renderer**, which builds the VM and places the flags,
- the **RQ2 analysis**, which uses the attack paths, steps and severity values.

`validate.py` checks that the file is consistent.

## Entries (catalog 0.6.0)

| ID | Weakness | OWASP LLM category | Probability | Initial access | Flag |
|---|---|---|---|---|---|
| INF-02 | Ollama API without authentication | none | 40 | yes | `model_details` |
| INF-01 | Path traversal in the Ollama API (only with INF-02) | none | 40 | no | `file_in_ollama_container` |
| INF-03 | Open WebUI: chat user reaches the admin area | none | 30 | no | `admin_area` |
| INF-04 | Open WebUI: weak admin settings | none | 30 | yes | `admin_settings` |
| INF-05 | Open WebUI: open account creation | none | 40 | yes | none |
| INF-06 | Qdrant without API key | none | 40 | yes | `stored_document` |
| INF-08 | Shared host weaknesses from SUASecLab (6 sub-entries) | none | per sub-entry | yes | `as_in_suas_vm` |
| LLM-01 | System prompt leakage | LLM01, LLM07 | 100 | no | `system_prompt` |
| LLM-02 | Disclosure of indexed documents | LLM02, LLM08 | 60 | no | `indexed_document` |
| LLM-03 | Poisoning of the vector store (deferred) | LLM04, LLM08 | 40 | no | `deferred_to_attack_defence` |

## Fields

### Top level

| Field | Meaning |
|---|---|
| `catalog_version` | Version of the catalog, `X.Y.Z` |
| `status` | One sentence: draft, values marked as estimates still need checking |
| `services` | `ollama`, `open_webui`, `qdrant`: `role`, `vulnerable_version`, `patched_version`, optional `notes` |
| `capabilities` | Name and one-sentence meaning of `chat_access`, `admin_access`, `model_api`, `document_store_access`, `host_access` |
| `runtime` | `chat_model`, `embedding_engine`, `tested` |
| `entries` | The weaknesses, in a fixed order |

### Entry

| Field | Meaning |
|---|---|
| `id` | Stable ID, never reused |
| `class` | `infrastructure` or `llm` |
| `service` | `ollama`, `open_webui`, `qdrant` or `host` |
| `title` | One sentence describing the weakness |
| `owasp_llm` | OWASP LLM 2025 categories, or `null` |
| `cve` | `null`, one object, or a list of objects with `id`, `published` (`YYYY` or `YYYY-MM`), `fixed_in`, `cvss` |
| `probability` | Percent (0 to 100) that the weakness is drawn; `null` only for INF-08 |
| `initial_access` | `true` if the weakness is a way into the VM |
| `prerequisites` | `{"any_of": [capabilities]}`; an empty list means reachable from the lab network |
| `provides` | Capabilities the attacker gains |
| `requires_selected` | IDs that must already be drawn; they must come earlier in the list |
| `attack_steps` | Estimated number of steps; `null` only for INF-08 |
| `severity` | `{"value": 0 to 10, "source": "cvss" or "estimate"}`; `null` only for INF-08 |
| `flag` | Where the flag is, or `null` for no flag |
| `references` | Optional list of URLs |
| `notes` | Optional text |
| `variants` | Optional (LLM-01): `weights`, `extra_steps` and `difficulty_value` per level; the weights add up to 100 |
| `sub_entries` | Only INF-08: weaknesses drawn by the copied SUASecLab modules, with `title`, `probability`, `initial_access`, `source` and an optional `node` for the attack paths |

## Rules for changing the catalog

1. Raise `catalog_version`.
2. Run `validate.py` (with `--images`) and fix every problem.
3. Check every CVE against the 4-year rule of the lab: it must be published at most 4 years ago.
4. A new software version also needs a new image in `files/ai_services/images.json` and a new base image.
   Agree it with Developer B first.
5. Never reuse an ID. Keep new entries after the ones they require.

## Running the validator

The validator uses only the Python standard library and only reads files.

```bash
# catalog only
python3 ai-services/catalog/validate.py ai-services/catalog/catalog.json

# also compare versions and chat model with the base image
python3 ai-services/catalog/validate.py ai-services/catalog/catalog.json --images files/ai_services/images.json
```

On success it prints `OK: <n> entries, catalog <version>` and exits with 0.
Otherwise it prints every problem and exits with 1.
