#!/usr/bin/env python3
"""Offline check for AI services base image.

it runs only inside the base VM build (suasploitable-ai-base.pkr.hcl), the base-offline-check.sh script call it after
container traffic is blocked, so it can check if the AI services are working without internet access.

Usage: sudo python3 offline_check.py /opt/ai-services /opt/ai-services/offline-check.json
"""

import json
import os
import sys
import subprocess
import time
import urllib.request
import urllib.error
import uuid

MARKER = "/etc/ai-base-build"
STATES = ("vulnerable", "patched")
WORK = "/opt/offline-check"


def log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)

   
def sh(args, timeout=1800, check=False):
    res = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if check and res.returncode != 0:
        raise RuntimeError(f"{' '.join(args)} failed: {res.stderr.strip()[-500:]}")
    return res


def http(method, url, body=None, headers=None, timeout=60, raw=None, content_type="application/json"):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(url, data=data, method=method, headers=dict(headers or {}))
    if data is not None:
        req.add_header("Content-Type", content_type)
    with urllib.request.urlopen(req, timeout=timeout) as res:
        text = res.read().decode()
        return json.loads(text) if text else {}


def wait_for(url, timeout=1800):
    start = time.time()
    while time.time() - start < timeout:
        try:
            urllib.request.urlopen(url, timeout=5)
            return round(time.time() - start, 1)
        except urllib.error.HTTPError as e:
            if e.code < 500:
                return round(time.time() - start, 1)
        except Exception:
            pass
        time.sleep(5)
    raise TimeoutError(f"{url} not ready after {timeout} seconds")


def error_text(e):
    if isinstance(e, urllib.error.HTTPError):
        try:
            return f"HTTP {e.code}: {e.read().decode()[-300:]}"
        except Exception:
            return f"HTTP {e.code}"
    return f"{type(e).__name__}: {str(e)[:300]}"


def memory_mib(container):
    usage = sh(["docker", "stats", "--no-stream", "--format", "{{.MemUsage}}", container], timeout=60)
    usage = usage.stdout.strip().split(" / ")[0].strip()
    for unit, factor in {"KiB": 1 / 1024, "MiB": 1, "GiB": 1024, "B": 1 / 1048576}.items():
        if usage.endswith(unit):
            try:
                return round(float(usage[:-len(unit)].strip()) * factor, 1)
            except Exception:
                return None
    return None


def step(results, name, func):
    """Run one check and record pass/fail status in results dict."""
    start = time.time()
    try:
        val = func()
        results[name] = {"ok": True, "seconds": round(time.time() - start, 1), "value": val}
    except Exception as e:
        results[name] = {"ok": False, "seconds": round(time.time() - start, 1), "error": error_text(e)}
    log(f" {name}: {'OK' if results[name]['ok'] else 'FAIL ' + results[name]['error']}")
    return results[name]["ok"]


COMPOSE = """name: offline
services:
  ollama:
    image: {ollama}
    volumes:
      - {ollama_dir}:/root/.ollama
  qdrant:
    image: {qdrant}
    ports:
      - "127.0.0.1:6333:6333"
  open-webui:
    image: {webui}
    ports:
      - "127.0.0.1:3000:8080"
    environment:
      WEBUI_AUTH: "True"
      ENABLE_SIGNUP: "True"
      WEBUI_SECRET_KEY: "offline-check"
      OLLAMA_BASE_URL: http://ollama:11434
      VECTOR_DB: qdrant
      QDRANT_URI: http://qdrant:6333
      RAG_EMBEDDING_ENGINE: ""
      RAG_EMBEDDING_MODEL: "{embedding_model}"
      OFFLINE_MODE: "True"
      HF_HUB_OFFLINE: "1"
    volumes:
      - webui-data:/app/backend/data
      - {cache_dir}:/app/backend/data/cache
    depends_on: [ollama, qdrant]
volumes:
  webui-data:
"""


# This runs inside the Open WebUI container, it must not be able to reach the internet.
PROBE = ("import urllib.request\n"
         "try:\n"
         "    urllib.request.urlopen('https://huggingface.co', timeout=10)\n"
         "    print('reachable')\n"
         "except Exception as e:\n"
         "    print('blocked', type(e).__name__)\n")


def multipart(field, filename, content):
    boundary = uuid.uuid4().hex
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"; filename=\"{filename}\"\r\n"
            f"Content-Type: text/plain\r\n\r\n").encode() + content + f"\r\n--{boundary}--\r\n".encode()
    return body, f"multipart/form-data; boundary={boundary}"


def check_combination(lock, models, states):
    images = {"ollama": lock["ollama"][states["ollama"]]["image"],
              "open_webui": lock["open_webui"][states["open_webui"]]["image"],
              "qdrant": lock["qdrant"]["patched"]["image"]}
    results = {"states": states, "images": images}
    os.makedirs(WORK, exist_ok=True)
    compose_file = os.path.join(WORK, "docker-compose.yml")
    with open(compose_file, "w") as f:
        f.write(COMPOSE.format(ollama=images["ollama"], qdrant=images["qdrant"], webui=images["open_webui"],
                               ollama_dir=models["ollama_model_dirs"][states["ollama"]],
                               cache_dir=models["open_webui_cache_dir"],
                               embedding_model=models["embedding_model"]))
    compose = ["docker", "compose", "-f", compose_file]
    webui, qdrant = "http://127.0.0.1:3000", "http://127.0.0.1:6333"
    try:
        # --pull never: fail instead of downloading anything
        if not step(results, "compose_up", lambda: sh(compose + ["up", "-d", "--pull", "never"], check=True) and True):
            return results

        def internet_blocked():
            result = sh(["docker", "exec", "offline-open-webui-1", "python3", "-c", PROBE], timeout=60)
            if result.returncode != 0:
                raise RuntimeError(f"probe could not run: {result.stderr.strip()[-300:]}")
            out = result.stdout.strip()
            if not out.startswith("blocked"):
                raise RuntimeError(f"container can reach the internet: {out}")
            return out
        step(results, "internet_blocked", internet_blocked)

        if not step(results, "webui_ready", lambda: wait_for(f"{webui}/health")):
            return results

        token = {}

        def signup():
            out = http("POST", f"{webui}/api/v1/auths/signup",
                       {"name": "admin", "email": "admin@offline.local", "password": "offline-" + uuid.uuid4().hex})
            token["value"] = out["token"]
            return True
        if not step(results, "signup", signup):
            return results
        auth = {"Authorization": f"Bearer {token['value']}"}

        listed = {"id": models["chat_model"]}

        def model_listed():
            ids = [m.get("id", "") for m in http("GET", f"{webui}/api/models", headers=auth)["data"]]
            wanted = models["chat_model"]
            matches = [i for i in ids if i == wanted or i.split(":")[0] == wanted.split(":")[0]]
            if not matches:
                raise RuntimeError(f"{wanted} not in {ids}")
            listed["id"] = matches[0]
            return matches[0]
        step(results, "model_listed", model_listed)

        step(results, "chat", lambda: http(
            "POST", f"{webui}/api/chat/completions",
            {"model": listed["id"], "stream": False,
             "messages": [{"role": "user", "content": "Say hello in three words."}]},
            headers=auth, timeout=900)["choices"][0]["message"]["content"][:200])

        file_id = {}

        def upload():
            body, content_type = multipart("file", "handbook.txt",
                                           b"The SUASecLab handbook says that the lab opens at 8 am.")
            out = http("POST", f"{webui}/api/v1/files/", raw=body, headers=auth,
                       content_type=content_type, timeout=600)
            file_id["value"] = out["id"]
            for _ in range(60):
                try:
                    status = http("GET", f"{webui}/api/v1/files/{out['id']}/process/status", headers=auth)
                except urllib.error.HTTPError as e:
                    if e.code in (404, 405):
                        break
                    raise
                if status.get("status") in ("completed", "failed"):
                    if status["status"] == "failed":
                        raise RuntimeError(f"processing failed: {status}")
                    break
                time.sleep(5)
            return out["id"]
        if step(results, "file_upload", upload):
            def knowledge():
                k = http("POST", f"{webui}/api/v1/knowledge/create",
                         {"name": "handbook", "description": "offline check"}, headers=auth)
                http("POST", f"{webui}/api/v1/knowledge/{k['id']}/file/add",
                     {"file_id": file_id["value"]}, headers=auth, timeout=600)
                return k["id"]
            step(results, "knowledge_add", knowledge)

            def qdrant_points():
                collections = http("GET", f"{qdrant}/collections")["result"]["collections"]
                counts = {c["name"]: http("GET", f"{qdrant}/collections/{c['name']}")["result"].get("points_count")
                          for c in collections}
                if not any(counts.values()):
                    raise RuntimeError(f"no points stored in Qdrant: {counts}")
                return counts
            step(results, "qdrant_has_points", qdrant_points)

        results["memory_mib"] = {c: memory_mib(f"offline-{c}-1") for c in ("ollama", "qdrant", "open-webui")}
    finally:
        sh(compose + ["down", "-v"], timeout=600)
    return results


REQUIRED = {"compose_up", "internet_blocked", "webui_ready", "signup", "model_listed", "chat",
            "file_upload", "knowledge_add", "qdrant_has_points"}


def main():
    if not os.path.exists(MARKER):
        sys.exit(f"Refusing to run: {MARKER} not found, this script only run inside the base VM build")
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    base, output = sys.argv[1], sys.argv[2]
    with open(os.path.join(base, "images.lock")) as f:
        lock = json.load(f)
    with open(os.path.join(base, "models.lock")) as f:
        models = json.load(f)

    report = {"started": time.strftime("%Y-%m-%d %H:%M:%S"), "passed": False, "combinations": []}

    def save():
        with open(output, "w") as f:
            json.dump(report, f, indent=2)
    save()

    log("Docker must not listen on TCP ports.")
    report["docker_tcp"] = {}

    def no_tcp_socket():
        listening = sh(["ss", "-ltnH"], check=True).stdout
        if any(port in listening for port in (":2375 ", ":2376 ")):
            raise RuntimeError("Docker listens on TCP")
        return True
    step(report["docker_tcp"], "no_tcp_socket", no_tcp_socket)

    for o in STATES:
        for w in STATES:
            states = {"ollama": o, "open_webui": w, "qdrant": "patched"}
            log(f"Combination {states}")
            report["combinations"].append(check_combination(lock, models, states))
            save()

    report["passed"] = report["docker_tcp"]["no_tcp_socket"]["ok"] and all(
        c.get(name, {}).get("ok") for c in report["combinations"] for name in REQUIRED)
    report["finished"] = time.strftime("%Y-%m-%d %H:%M:%S")
    save()
    log(f"Offline check {'PASSED' if report['passed'] else 'FAILED'}, results in {output}")


if __name__ == "__main__":
    main()