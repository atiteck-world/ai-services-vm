# Provenance of copied files

Files copied from the SUASecLab VM repository (virtual-machines), licensed under GPLv3, on 2026.11.25. This project
keeps the GPLv3 licence (see license.txt). The SHA-256 checksums identify the exact copied version of each file.
Files changed after copying are listed under "Modifications".

| File in this project | Source in virtual-machines | SHA-256 |
|---|---|---|
| generator/lib/gacha.py | scripts/programs/suasploitable/data_center/python/gacha.py | `b27f335273efc8bff9f97445e70c47a353b3f8e45512bea9e25af5bb1cf62796` |
| generator/lib/configuration.py | scripts/programs/suasploitable/data_center/python/configuration.py | `83ffc2671411b8fbc20a4578874ae7da00b60838e08eba241a17680c25e99875` |
| generator/lib/password.py | scripts/programs/suasploitable/data_center/python/password.py | `c8e449d487292a6aa651504475a3086907e1ea0572c470f311a0f877c6122417` |
| generator/lib/identities.py | scripts/programs/suasploitable/data_center/python/identities.py | `cf16b62576a9a2c036ae0c256c8a5d9c5a34bc9afb0cfa730f293e0012c37262` |
| generator/lib/environment.py | scripts/programs/suasploitable/data_center/python/environment.py | `e3bf370d0424b828db57020a64ec3cd9a6ae2aa9a864f215d7cc2d4704df5cdb` |
| files/joker.sh | files/joker.sh | `c6b9a9618532482b0b7149a895b8631bf86d32f121af4bbb7727748b749c6402` |
| files/500-worst-passwords.txt | files/500-worst-passwords.txt | `70f81fdb741872dc1c58ce6825c224272f767aec7d3e905f42ff939651c54b0b` |
| files/ssh-betterdefaultpasslist.txt | files/ssh-betterdefaultpasslist.txt | `774952c118d8939037329d3dda78dbac793de4007a25dc3719918dc1a4936d91` |
| packer/http/suasploitable-exam-preseed.cfg | http/suasploitable-exam-preseed.cfg | `88ba054c96e4592eb18e7bfb0ce47bed007eb3f70dcdcb546b8310afbf585c2a` |
| packer/qemu-plugin.pkr.hcl | qemu-plugin.pkr.hcl | `afd5262e7874cb55a9dfac424cf9844dcccdc8b6bbb2701c5bd7bdbb398ffd00` |
| scripts/platform/autostart.sh | scripts/autostart.sh | `18d405ad2967ff638b68183b9df8574e42bacc54eb5f2c0c483ead7294572a75` |
| scripts/platform/permissions.sh | scripts/permissions.sh | `e57468cb39e3586071bf7a5171954eb0adfbf6870e540a64bc601dd7a0d4113f` |
| scripts/platform/base-environment.sh | scripts/programs/suasploitable/environment.sh | `65c327a8ea17daedfd991eb2243146245390d969c2c969aa9c48a428806aa3f1` |


## Modifications

| File | Date | Change | Reason |
|---|---|---|---|
| generator/lib/configuration.py | 2026-11-27 | `write_configuration()` takes an `output_dir` parameter (default `/tmp`) | This generate configurations outside the VM (batch generation for RQ2) |
| generator/lib/password.py | 2026-11-27 | Variable `LIST_OF_PASSWORDS` (default `/tmp`) replaces the hard-coded password list paths | Same as above |