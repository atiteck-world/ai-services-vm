# workadventure/

This si the SUASeclab workadventure in front of our mini lab. A student sit down at a sit presses the SPACE bar and kali opens inside workadventure. From kali the student attacks our AI VM in the lab network.

SUASecLab only publishes parts of this chain, the configuration part that joins them is not published(eg. `SUASecLab/configuration` is
private). So we rebuilt that configuration from the public code. This folder holds only our part (the
configuration, two small tools and the steps). SUASecLab's code is cloned outside this repository (`~/wa-lab`) at the
commits in `commits.txt` and never copied in here.

## Files

| File | Copy to | What it does |
|---|---|---|
| `commits.txt` | | the SUASecLab commits we used |
| `env.example` | `~/wa-lab/.env`, `~/wa-lab/stage3/.env` | which variables we set (names and example values only) |
| `stack/docker-compose.override.yaml` | `~/wa-lab/stage3/` | adds admin, sidecar, extensions; Traefik on the host network, every entry point on `127.0.0.1` |
| `stack/websockify-route.yaml` | `~/wa-lab/stage3/` | Traefik route `/websockify` → `127.0.0.1:6080`, prefix stripped |
| `websockify/docker-compose.yaml` | `~/wa-lab/stage4/` | websockify-go with the sidecar and the shared key |
| `websockify/websockify.json.example` | `~/wa-lab/stage4/websockify.json` | Kali's VNC under the player's UUID; our VM restartable |
| `tools/textures.py` | | loads WorkAdventure's default avatars into the admin |
| `tools/token.py` | | signs a test token for vm-control |

## Requirements

- The mini lab, built with `../build-mini-lab.sh` (Kali's VNC on `127.0.0.1:5950`).
- Docker with Compose 2.24 or newer (the override uses `!reset`), the user in the `docker` and `libvirt` groups.
- About 0.7 GiB of memory for the containers, on top of the two VMs.

## Steps

### 0. Clones

```bash
mkdir -p ~/wa-lab 
cd ~/wa-lab
while read -r repo commit; do
  git clone -q "https://github.com/SUASecLab/$repo.git" && git -C "$repo" checkout -q "$commit"
done < ~/project/ai-services-vm/ai-services/lab/workadventure/commits.txt
```

### 1. vm-control (port 25000)

```bash
cd ~/wa-lab && umask 077 && printf 'VM_CONTROL_KEY=%s\n' "$(openssl rand -hex 32)" > .env
cd vm-control && docker run --rm -u "$(id -u):$(id -g)" -v "$PWD":/src -w /src -e CGO_ENABLED=0 \
  -e GOCACHE=/tmp/gocache -e GOPATH=/tmp/gopath golang:1.27 go build -o vm-control .
cd ~/wa-lab && . ./.env && nohup ./vm-control/vm-control -key "$VM_CONTROL_KEY" > vm-control.log 2>&1 &
python3 ~/project/ai-services-vm/ai-services/lab/workadventure/tools/token.py "$VM_CONTROL_KEY" kali50 start
curl "http://127.0.0.1:25000/?token=<token>"
```

### 2. WorkAdventure with the admin parts

```bash
mkdir -p ~/wa-lab/stage3 && cd ~/wa-lab/stage3
cp ../workadventure/contrib/docker/docker-compose.prod.yaml docker-compose.yaml
cp ../workadventure/contrib/docker/.env.prod.template .env && chmod 600 .env
cp ~/project/ai-services-vm/ai-services/lab/workadventure/stack/* .
docker run --rm -v ~/wa-lab/sidecar/rules:/r:ro alpine:3 sh -c 'apk add -q m4 >&2 && m4 /r/rules.m4' \
  > ~/wa-lab/sidecar/rules/rules.json
docker run --rm -u "$(id -u):$(id -g)" -e COMPOSER_HOME=/tmp/composer -v ~/wa-lab/workadventure-admin:/app -w /app \
  composer/composer install --no-dev --ignore-platform-req=ext-mongodb
docker compose up -d --build
ss -ltn | grep -E ':(80|443|50051|8081) '
```

### 3. The hacking map

The map script is made with `m4`. Its noVNC address needs one fix (`/websockify/index.html?path=` makes noVNC
connect to `/websockify/index.html<path>`), and map-storage accepts maps only as `.tmj`.

```bash
mkdir -p ~/wa-lab/stage4/map && cd ~/wa-lab/stage4/map
docker run --rm -v ~/wa-lab/maps:/maps:ro -w /maps alpine:3 \
  sh -c 'apk add -q m4 >&2 && m4 script_snippets/templates/hacking.m4' > script.js
sed -i 's#/websockify/index.html?path=#/websockify/?path=#g' script.js
cp ~/wa-lab/maps/hacking/*.png . && cp ~/wa-lab/maps/hacking/map.json map.tmj
zip -q hacking.zip map.tmj script.js *.png
cd ~/wa-lab/stage3 && R="--resolve workadventure.localhost:443:127.0.0.1"
curl -sk $R -u "admin:$(sed -n 's/^MAP_STORAGE_AUTHENTICATION_PASSWORD=//p' .env)" \
  -F file=@../stage4/map/hacking.zip -F directory=hacking https://workadventure.localhost/map-storage/upload
```

### 4. Admin database (map, avatars, user)

`mongosh` stores plain numbers as doubles and `map.php` compares with `!== 1`, so the policy must be `NumberInt(1)`
(policy 1 = no login). The admin's web pages are not used: with `ENABLE_SUAS_EXTENSIONS=true` they call Keycloak.

```bash
cd ~/wa-lab/stage3
ROOTPW=$(sed -n 's/^ADMIN_DB_ROOT_PASSWORD=//p' .env)
mongo() { docker compose exec -T admin-db mongosh --quiet -u root -p "$ROOTPW" --authenticationDatabase admin workadventure --eval "$1"; }
mongo 'db.maps.insertOne({wamUrl: "/~/hacking/map.wam", mapUrl: "workadventure.localhost/map-storage/hacking/map.tmj", name: "hacking", policyNumber: NumberInt(1), tags: ["hacking"]})'
mongo "$(python3 ~/project/ai-services-vm/ai-services/lab/workadventure/tools/textures.py ../workadventure/play/src/pusher/data/woka.json)"
```

Open `https://workadventure.localhost/~/hacking/map.wam` (accept the certificate warning), choose a name and an
avatar. The room stays on "Connecting": the player is not in the admin yet. Its UUID is in the admin log:

```bash
U=$(docker compose logs admin | grep -o 'userIdentifier=[0-9a-f-]*' | tail -1 | cut -d= -f2)
mongo "db.users.insertOne({uuid: \"$U\", name: \"student-1\", email: \"$U@workadventure.localhost\", tags: [\"hacking\"]})"
```

### 5. websockify

```bash
cd ~/wa-lab/stage4 && cp ~/project/ai-services-vm/ai-services/lab/workadventure/websockify/docker-compose.yaml .
sed "s/<player-uuid>/$U/" ~/project/ai-services-vm/ai-services/lab/workadventure/websockify/websockify.json.example > websockify.json
docker compose --env-file ../.env up -d --build
```

**Done when:** reload the room, sit on a seat `user-1` … `user-21`, press SPACE: Kali opens inside WorkAdventure.

## Known issues

- **The browser remembers the last room.** Open `/~/hacking/map.wam`, not `/`.
- **The UUID changes** when the site data of `workadventure.localhost` is cleared: update `users` and
  `websockify.json`.
- **"Could not restart virtual machine"** in noVNC is shown although the restart worked (vm-control log, new domain
  id): an error in SUASecLab's page after the successful reply.
- **Firewall:** websockify (6080) and vm-control (25000) listen on all interfaces; ufw blocks them from outside.
  vm-control's key is visible in the process list (`-key`), so only for a single-user laptop.
- **Memory:** with both VMs and the stack the laptop swaps; one mini lab with WorkAdventure is the limit for 14 GiB.