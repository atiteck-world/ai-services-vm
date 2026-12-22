# AI Services VM generator

It turns an **instructor key** and a **student ID** into one VM configuration: which weaknesses from the catalog the VM gets, the host weaknesses of the copied SUASecLab modules, every flag and every password. The same key and ID always give the same VM, byte for byte.

The generator reads the catalog (`ai-services/catalog/catalog.json`) and the password lists (`files/`), and writes only below `--out`. It never runs the generated `install_script.sh`, and it runs no commands and opens no network connections.

## Commands

```bash
G=scripts/programs/suasploitable/ai_services/python/generate.py
python3 $G new-key ~/ai-keys/instructor.key
python3 $G single --key-file ~/ai-keys/instructor.key --id <id> --out output/vms
```

`single` writes four files into `output/vms/<id>/`:

| File | Content |
|---|---|
| `manifest.json` | what was drawn: versions, selected entries, host summary, attack paths, difficulty, `grading` (every flag and its entry); no other secret |
| `configuration.json` | everything the VM build needs, including the service secrets and the `vagrant` password |
| `flags.txt` | one flag per line, as in suas-vm |
| `install_script.sh` | the host weaknesses; runs only inside the VM build. **Never run it on your own machine** |

`output/` and key files never go into git.

## Key and seed

```
seed = HMAC-SHA256(key, identifier)
key_fingerprint = sha256("fingerprint:" + key)[:16]
```

The key is the key file's text without surrounding whitespace (at least 32 bytes). The manifest stores only the fingerprint.

Keep the instructor key **outside the repository and backed up**. Whoever has it can compute every flag of every student. Whoever loses it cannot rebuild a VM with the same flags.

## The order of the draws

`random.seed(seed)` once, then:

1. **Host (INF-08)** with the copied modules: `environment.unattended`, `environment.ssh`, `identities.generate_identities`, `environment.docker`.
2. **Catalog entries** in catalog order: skip INF-08 and entries whose `requires_selected` are not selected; `gacha.pull(probability, initial_access)`; the variants in sorted order; a flag (`password.secure_password()`) for every gradable entry.
3. **Joker** (`password.joker`).
4. **Service secrets**: admin password (weak with INF-04, then also a flag), `webui_secret_key`, Qdrant key (always drawn, stored as `null` with INF-06), `vagrant_password`.

## Difficulty

```
D = 100 * (0.35*S + 0.25*P + 0.25*V + 0.15*G)
```

| | |
|---|---|
| S | mean fewest steps to the reachable gradable flags / `s_max` (6), at most 1 |
| P | 1 / mean number of attack paths to them |
| V | 1 − highest severity among the initial access nodes / 10 |
| G | LLM-01 guard level: easy 0, medium 0.5, hard 1 |

`paths.py` builds the attack-path graph from the catalog's `prerequisites`, `provides` and `attack_steps`. If no gradable flag is reachable, the score is `null`.

## Check the reproduction

```bash
rm -rf output/vms/sample-090
python3 $G single --key-file ~/ai-keys/test.key --id sample-090 --out output/vms
diff -r output/vms/sample-090 ai-services/catalog/examples/sample-090 && echo "golden sample reproduced"
python3 scripts/programs/suasploitable/ai_services/python/check_output.py output/vms/sample-090
```

The test key is public: 64 zeros (`printf '%064d' 0 > ~/ai-keys/test.key`). `check_output.py` is an independent checker that does not know how the generator works.

## Files

| File | Content |
|---|---|
| `generate.py` | command line (`new-key`, `single`) |
| `selection.py` | seed, key fingerprint, drawing |
| `paths.py` | attack-path graph and difficulty |
| `manifest.py` | fingerprint and manifest |
| `difficulty.json` | weights of the difficulty formula |
| `check_output.py` | independent output checker |
| `lib/` | the copied SUASecLab modules, unchanged (see `ai-services/PROVENANCE.md`) |

## Build scripts in this folder

- `offline_check.py`: run by the base build; proves the services work without internet.
- `egress_check.py`: run by the student build; proves the internet block holds.