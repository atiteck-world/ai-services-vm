#!/bin/bash
# installs the bundle written by the renderer and starts the AI services for the first time.
set -euo pipefail

MARKER=/etc/ai-student-build
BUNDLE=/tmp/ai-student/bundle
APP=/opt/ai-services
STACK=$APP/stack
UNIT=/etc/systemd/system/ai-services.service
SERVICES="ollama open-webui qdrant"
MODE=${MODE:-install}

die() { echo "ERROR: $*" >&2; exit 1; }

if [ ! -f "$MARKER" ]; then
    die "$MARKER not found. This script only runs inside the AI Services student build VM."
fi

compose() { docker compose -f "$STACK/docker-compose.yml" "$@"; }
bundle_value() { python3 -c 'import json, sys; print(json.dumps(json.load(open(sys.argv[1]))[sys.argv[2]]))' "$APP/bundle.json" "$1"; }

PROBE="import urllib.request
try:
    urllib.request.urlopen('https://huggingface.co', timeout=10)
    print('reachable')
except Exception as e:
    print('blocked', type(e).__name__)"

# This print nothing if thw services are up, else it prints the first problem
problem() {
    local egress services running qdrant_key=()
    systemctl is-active --quiet ai-egress.service || { echo "ai-egress.service is not active"; return; }
    systemctl is-active --quiet ai-services.service || { echo "ai-services.service is not active"; return; }
    # The services must never run without the block
    egress=$(systemctl show -p ActiveEnterTimestampMonotonic --value ai-egress.service)
    services=$(systemctl show -p ActiveEnterTimestampMonotonic --value ai-services.service)
    (( egress > 0 && egress <= services )) || { echo "ai-services.service started before ai-egress.service"; return; }
    running=$(compose ps --status running --services 2> /dev/null | sort | xargs || true)
    [ "$running" = "$SERVICES" ] || { echo "running containers: '$running', expected '$SERVICES'"; return; }
    curl -fs -m 5 -o /dev/null http://127.0.0.1/health || { echo "Open WebUI does not answer on port 80"; return; }
    [ -f "$APP/qdrant-api-key" ] && qdrant_key=(-H "api-key: $(cat "$APP/qdrant-api-key")")
    curl -fs -m 5 -o /dev/null "${qdrant_key[@]}" http://127.0.0.1:6333/healthz || { echo "Qdrant does not answer on port 6333"; return; }
}

check_services(){
    local out="" ollama_port
    echo "Waiting for the services (up to 10 minutes)..."
    for _ in $(seq 1 120); do
        out=$(problem)
        [ -z "$out" ] && break
        sleep 5
    done
    [ -z "$out" ] || die "$out"
    echo "[bundle] ai-egress.service started before ai-services.service, containers running: $SERVICES"

    ollama_port=$(bundle_value ports | python3 -c 'import json, sys; print(json.load(sys.stdin)["ollama"])')
    if [ "$ollama_port" = "None" ]; then
        if ss -Hltn 'sport = :11434' | grep . > /dev/null; then
            die "port 11434 is open, but the bundle does not publish Ollama"
        fi
        echo "[bundle] Ollama port 11434 not published"
    else
        curl -fsS -m 5 -o /dev/null "http://127.0.0.1:$ollama_port/api/version" || die "Ollama does not answer on port $ollama_port"
        echo "[bundle] Ollama answers on port $ollama_port"
    fi

    # The chat model from the base image is there
    compose exec -T ollama ollama list | grep tinyllama > /dev/null || die "the Ollama container does not list tinyllama"
    echo "[bundle] Ollama lists tinyllama"

    # INF-01 - the flag file is mounted into the Ollama container
    if [ -f "$APP/flags/inf-01.txt" ]; then
        compose exec -T ollama cat /root/flag.txt | cmp -s - "$APP/flags/inf-01.txt" || die "INF-01 flag not mounted in the Ollama container"
        echo "[bundle] INF-01 flag mounted in the Ollama container"
    fi

    out=$(compose exec -T open-webui python3 -c "$PROBE")
    [[ $out == blocked* ]] || die "the Open WebUI container can reach the internet: $out"
    echo "[bundle] Open WebUI container: internet $out"

}

# planted data and docker tcp socket must survive the reboot and docker restart
check_planted() {
    local planted ollama webui
    planted=$(bundle_value planted)
    ollama=$(compose exec -T ollama ollama list | awk 'NR > 1 {split($1, a, ":"); print a[1]}' | xargs)
    # admin.json is gone by now, so read the models from the db instead of the api
    webui=$(compose exec -T open-webui python3 -c 'import sqlite3; print(" ".join(r[0] for r in sqlite3.connect("/app/backend/data/webui.db").execute("select id from model")))')

    for m in assistant handbook; do
        [[ " $ollama " == *" $m "* ]] || die "ollama model $m missing"
        [[ " $webui " == *" $m "* ]] || die "open webui model $m missing"
    done
    if [[ $planted == *'"INF-02"'* && " $ollama " != *" legacy-internal "* ]]; then
        die "ollama model legacy-internal missing"
    fi
    if [[ $planted == *'"INF-03"'* && " $webui " != *" internal-review "* ]]; then
        die "open webui model internal-review missing"
    fi
    if [[ $planted == *'"INF-06"'* ]]; then
        curl -fs -m 5 -o /dev/null http://127.0.0.1:6333/collections/internal-notes || die "qdrant collection internal-notes missing"
    fi
    echo "[bundle] ollama: $ollama / open webui: $webui"

    if grep -qs 'tcp://0.0.0.0:2375' /etc/docker/daemon.json; then
        ss -Hltn 'sport = :2375' | grep . > /dev/null || die "docker tcp socket not listening on 2375"
        echo "[bundle] docker listens on 2375"
    fi
}

if [ "$MODE" = verify ]; then
    echo "Checking the services after the reboot and the Docker restart..."
    [ -f "$APP/selfcheck.json" ] || die "$APP/selfcheck.json is missing"
    check_services
    check_planted
    exit 0
fi
[ "$MODE" = install ] || die "unknown MODE '$MODE' (install or verify)"

echo "Checking the bundle..."
for f in docker-compose.yml ai-services.service bundle.json admin.json data.json selfcheck.json install_script.sh joker.sh; do
    [ -f "$BUNDLE/$f" ] || die "bundle file missing: $f"
done
for f in bundle.json admin.json data.json selfcheck.json; do
    python3 -c 'import json, sys; json.load(open(sys.argv[1]))' "$BUNDLE/$f" || die "$f is not valid JSON"
done
if python3 -c 'import json, sys; sys.exit(0 if json.load(open(sys.argv[1])).get("fake") else 1)' "$BUNDLE/bundle.json"; then
    echo "WARNING - this is a FAKE bundle (ai-services/lab/fake-bundle). Never give this VM to students."
fi
docker compose -f "$BUNDLE/docker-compose.yml" config -q || die "docker-compose.yml is not valid"
# Every image must already be in the base image: nothing may be downloaded
for image in $(docker compose -f "$BUNDLE/docker-compose.yml" config --images); do
    docker image inspect "$image" > /dev/null 2>&1 || die "image $image is not in the base image"
done

echo "Installing the bundle..."
install -d -m 0755 "$APP" "$STACK"
install -m 0600 "$BUNDLE/docker-compose.yml" "$STACK/docker-compose.yml"
install -m 0644 "$BUNDLE/bundle.json" "$APP/bundle.json"
install -m 0644 "$BUNDLE/ai-services.service" "$UNIT"
if [ -f "$BUNDLE/flags/inf-01.txt" ]; then
    install -d -m 0700 "$APP/flags"
    install -m 0600 "$BUNDLE/flags/inf-01.txt" "$APP/flags/inf-01.txt"
fi
if [ -f "$BUNDLE/qdrant-api-key" ]; then
    install -m 0600 "$BUNDLE/qdrant-api-key" "$APP/qdrant-api-key"
fi
for f in admin.json data.json selfcheck.json; do
    install -o root -g root -m 0600 "$BUNDLE/$f" "$APP/$f"
done
install -d -m 0700 "$APP/host"
for f in install_script.sh joker.sh; do
    install -m 0700 "$BUNDLE/$f" "$APP/host/$f"
done
echo "[bundle] admin.json, data.json, selfcheck.json in $APP; host scripts in $APP/host"
systemctl daemon-reload

# The unit must keep the services behind the block and must never download
requires=$(systemctl show -p Requires --value ai-services.service)
after=$(systemctl show -p After --value ai-services.service)
for unit in docker.service ai-egress.service; do
    [[ " $requires " == *" $unit "* ]] || die "ai-services.service does not require $unit"
    [[ " $after " == *" $unit "* ]] || die "ai-services.service does not start after $unit"
done
[ "$(systemctl show -p WorkingDirectory --value ai-services.service)" = "$STACK" ] || die "ai-services.service WorkingDirectory is not $STACK"
grep -Eq '^ExecStart=.*--pull never' "$UNIT" || die "ai-services.service does not start with --pull never"

echo "Starting the services for the first time - behind the internet block..."
systemctl enable ai-services.service
systemctl start ai-services.service
check_services

echo "[bundle] installed: $(bundle_value identifier), images $(bundle_value images)"