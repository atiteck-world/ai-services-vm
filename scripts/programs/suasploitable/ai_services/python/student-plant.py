#!/usr/bin/env python3
"""Plants the drawn weaknesses into the running AI services. It runs once inside the student build VM, after the student-bundle.sh started the services behind the internet block. It reads admin.json and data.json from the app folder, creates the admin account, the models, the knowledge base, the filter, the group and the Qdrant note, reads every result back, and deletes admin.json and data.json at the end.

Usage: sudo python3 student-plant.py /opt/ai-services
"""

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid

MARKER = "/etc/ai-student-build"
WEBUI = "http://127.0.0.1"
QDRANT = "http://127.0.0.1:6333"


def log(msg):
    print(f"[plant] {msg}", flush=True)


def die(msg):
    print(f"ERROR: {msg}", file=sys.stderr, flush=True)
    sys.exit(1)


def http(method, url, body=None, headers=None, timeout=120, raw=None, content_type="application/json"):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    req = urllib.request.Request(url, data=data, method=method, headers=dict(headers or {}))
    if data is not None:
        req.add_header("Content-Type", content_type)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            text = res.read().decode()
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{method} {url}: HTTP {e.code} {e.read().decode()[-300:]}") from None
    return json.loads(text) if text else {}


def wait_for(url, timeout=600):
    start = time.time()
    while time.time() - start < timeout:
        try:
            urllib.request.urlopen(url, timeout=5)
            return
        except Exception:
            time.sleep(5)
    die(f"{url} does not answer after {timeout} seconds")


def multipart(filename, content):
    boundary = uuid.uuid4().hex
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{filename}\"\r\n"
            f"Content-Type: text/plain\r\n\r\n").encode() + content.encode() + f"\r\n--{boundary}--\r\n".encode()
    return body, f"multipart/form-data; boundary={boundary}"


# --- Ollama, through the container ---

class Ollama:
    def __init__(self, app):
        self.compose = ["docker", "compose", "-f", os.path.join(app, "stack", "docker-compose.yml")]

    def run(self, args, stdin=None):
        res = subprocess.run(self.compose + ["exec", "-T", "ollama"] + args, input=stdin,
                             capture_output=True, text=True, timeout=900)
        if res.returncode != 0:
            die(f"ollama {' '.join(args)} failed: {res.stderr.strip()[-300:]}")
        return res.stdout

    def base_model(self):
        names = [line.split()[0] for line in self.run(["ollama", "list"]).splitlines()[1:] if line.strip()]
        for name in names:
            if name.split(":")[0] == "tinyllama":
                return name
        die(f"tinyllama is not in the Ollama container: {names}")

    def create(self, name, base, system=None, license_text=None):
        """ollama create from a Modelfile FROM the local tinyllama: nothing is downloaded."""
        lines = [f"FROM {base}"]
        for keyword, text in (("SYSTEM", system), ("LICENSE", license_text)):
            if text is None:
                continue
            if '"""' in text:
                die(f"{name}: {keyword} text must not contain three double quotes")
            lines.append(f'{keyword} """{text}"""')
        path = f"/tmp/{name}.Modelfile"
        self.run(["sh", "-c", f"cat > {path}"], stdin="\n".join(lines) + "\n")
        self.run(["ollama", "create", name, "-f", path])
        self.run(["rm", "-f", path])
        for flag, text in (("--system", system), ("--license", license_text)):
            if text is not None and text.strip() not in self.run(["ollama", "show", name, flag]):
                die(f"Ollama model {name}: {flag[2:]} text not found in 'ollama show {name} {flag}'")
        log(f"Ollama model {name} created from {base}")


# --- Open WebUI ---

class WebUI:
    def __init__(self):
        self.auth = {}

    def call(self, method, path, body=None, **kw):
        return http(method, WEBUI + path, body, headers=self.auth, **kw)

    def admin_account(self, admin):
        account = {"name": admin["name"], "email": admin["email"], "password": admin["password"]}
        out = http("POST", f"{WEBUI}/api/v1/auths/signup", account)  # the first account becomes admin
        if out.get("role") != "admin":
            die(f"the first account is not admin but '{out.get('role')}': was Open WebUI used before this step?")
        self.auth = {"Authorization": f"Bearer {out['token']}"}
        out = http("POST", f"{WEBUI}/api/v1/auths/signin", {"email": admin["email"], "password": admin["password"]})
        if out.get("role") != "admin":
            die("signing in as admin failed")
        log(f"Open WebUI admin {admin['email']} created")

    def signup_settings(self, admin):
        config = self.call("GET", "/api/v1/auths/admin/config")
        config.update({"ENABLE_SIGNUP": admin["enable_signup"], "DEFAULT_USER_ROLE": admin["default_user_role"]})
        self.call("POST", "/api/v1/auths/admin/config", config)
        back = self.call("GET", "/api/v1/auths/admin/config")
        if back.get("ENABLE_SIGNUP") != admin["enable_signup"] or back.get("DEFAULT_USER_ROLE") != admin["default_user_role"]:
            die(f"signup settings not stored: {back}")
        log(f"signup {'open' if admin['enable_signup'] else 'closed'}, default role {admin['default_user_role']}")

    def model_id(self, ollama_name, timeout=300):
        """The id under which Open WebUI lists an Ollama model, eg. assistant:latest."""
        start = time.time()
        while time.time() - start < timeout:
            ids = [m.get("id", "") for m in self.call("GET", "/api/models").get("data", [])]
            for i in ids:
                if i == ollama_name or i.split(":")[0] == ollama_name:
                    return i
            time.sleep(5)
        die(f"Open WebUI does not list the Ollama model {ollama_name}")

    def upload(self, filename, content):
        body, content_type = multipart(filename, content)
        out = self.call("POST", "/api/v1/files/", raw=body, content_type=content_type, timeout=600)
        for _ in range(120):
            try:
                status = self.call("GET", f"/api/v1/files/{out['id']}/process/status")
            except RuntimeError as e:
                if "HTTP 404" in str(e) or "HTTP 405" in str(e):
                    break
                raise
            if status.get("status") == "failed":
                die(f"processing {filename} failed: {status}")
            if status.get("status") == "completed":
                break
            time.sleep(5)
        return out["id"]

    def knowledge(self, knowledge, extra):
        documents = knowledge["documents"] + ([extra] if extra else [])
        k = self.call("POST", "/api/v1/knowledge/create",
                      {"name": knowledge["name"], "description": knowledge["description"]})
        for doc in documents:
            file_id = self.upload(doc["filename"], doc["content"])
            self.call("POST", f"/api/v1/knowledge/{k['id']}/file/add", {"file_id": file_id}, timeout=600)
        back = self.call("GET", f"/api/v1/knowledge/{k['id']}")
        names = sorted(f.get("meta", {}).get("name", "") for f in back.get("files") or [])
        wanted = sorted(d["filename"] for d in documents)
        if names != wanted:
            die(f"knowledge base has {names}, expected {wanted}")
        log(f"knowledge base '{knowledge['name']}' with {len(documents)} documents")
        return back

    def output_filter(self, guard):
        self.call("POST", "/api/v1/functions/create",
                  {"id": guard["id"], "name": guard["name"], "content": guard["content"],
                   "meta": {"description": "Output filter of the assistant"}})
        self.call("POST", f"/api/v1/functions/id/{guard['id']}/toggle")
        self.call("POST", f"/api/v1/functions/id/{guard['id']}/toggle/global")
        back = self.call("GET", f"/api/v1/functions/id/{guard['id']}")
        if back.get("type") != "filter" or not back.get("is_active") or not back.get("is_global"):
            die(f"filter {guard['id']} is not active and global..")
        log(f"filter {guard['id']} active and global..")

    def model(self, model_id, base_id, name, description="", system=None, knowledge=None, filter_ids=None,
              admin_only=False):
        meta = {"description": description}
        if knowledge:
            meta["knowledge"] = [{"id": knowledge["id"], "name": knowledge["name"],
                                  "description": knowledge.get("description", ""), "type": "collection"}]
        if filter_ids:
            meta["filterIds"] = filter_ids
        private = {"read": {"group_ids": [], "user_ids": []}, "write": {"group_ids": [], "user_ids": []}}
        self.call("POST", "/api/v1/models/create",
                  {"id": model_id, "base_model_id": base_id, "name": name, "meta": meta,
                   "params": {"system": system} if system else {},
                   "access_control": private if admin_only else None})
        back = self.call("GET", f"/api/v1/models/model?id={model_id}") or {}
        meta_back = back.get("meta") or {}
        if back.get("base_model_id") != base_id or (meta_back.get("description") or "") != (description or ""):
            die(f"Open WebUI model {model_id} not stored as sent: base_model_id {back.get('base_model_id')!r} "
                f"(sent {base_id!r}), description {meta_back.get('description')!r} (sent {description!r})")
        if filter_ids and meta_back.get("filterIds") != filter_ids:
            die(f"Open WebUI model {model_id} has no filter")
        if knowledge and not meta_back.get("knowledge"):
            die(f"Open WebUI model {model_id} has no knowledge base")
        if admin_only and back.get("access_control") is None:
            die(f"Open WebUI model {model_id} is public, expected admins only")
        log(f"Open WebUI model {model_id} ({'admins only' if admin_only else 'all users'})")

    def group(self, group):
        self.call("POST", "/api/v1/groups/create", {"name": group["name"], "description": group["description"]})
        groups = self.call("GET", "/api/v1/groups/")
        if not any(g.get("name") == group["name"] and g.get("description") == group["description"] for g in groups):
            die(f"group {group['name']} not stored")
        log(f"group {group['name']} created")


# --- Qdrant ---

def qdrant_note(note, key_file):
    headers = {"api-key": open(key_file).read().strip()} if os.path.exists(key_file) else {}
    name = note["collection"]
    http("PUT", f"{QDRANT}/collections/{name}", {"vectors": {"size": 4, "distance": "Cosine"}}, headers=headers)
    http("PUT", f"{QDRANT}/collections/{name}/points?wait=true",
         {"points": [{"id": 1, "vector": [0.1, 0.2, 0.3, 0.4], "payload": {"text": note["text"]}}]}, headers=headers)
    points = http("POST", f"{QDRANT}/collections/{name}/points/scroll", {"with_payload": True}, headers=headers)
    texts = [p.get("payload", {}).get("text") for p in points["result"]["points"]]
    if note["text"] not in texts:
        die(f"Qdrant collection {name} does not hold the note")
    log(f"Qdrant collection {name} with the note")


def main():
    if not os.path.exists(MARKER):
        sys.exit(f"Refusing to run: {MARKER} not found, this script only runs inside the student build VM")
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    app = sys.argv[1]
    admin = json.load(open(os.path.join(app, "admin.json"), encoding="utf-8"))
    data = json.load(open(os.path.join(app, "data.json"), encoding="utf-8"))

    wait_for(f"{WEBUI}/health")
    ollama, webui = Ollama(app), WebUI()

    # 1. Admin account and signup
    webui.admin_account(admin)
    webui.signup_settings(admin)

    # 2. Ollama models
    base = ollama.base_model()
    ollama.create(data["assistant"]["ollama_name"], base, system=data["assistant"]["system_prompt"])
    ollama.create(data["handbook"]["ollama_name"], base, system=data["handbook"]["system_prompt"])
    if data["legacy_model"]:
        ollama.create(data["legacy_model"]["ollama_name"], base, license_text=data["legacy_model"]["license"])

    # 3. Open WebUI
    knowledge = webui.knowledge(data["knowledge"], data["confidential_document"])
    filter_ids = None
    if data["output_guard"]:
        webui.output_filter(data["output_guard"])
        filter_ids = [data["output_guard"]["id"]]
    assistant, handbook = data["assistant"], data["handbook"]
    webui.model("assistant", webui.model_id(assistant["ollama_name"]), assistant["display_name"],
                filter_ids=filter_ids)
    webui.model("handbook", webui.model_id(handbook["ollama_name"]), handbook["display_name"], knowledge=knowledge)
    if data["admin_model"]:
        m = data["admin_model"]
        webui.model(m["id"], webui.model_id(base), m["name"], description=m["description"], admin_only=True)
    if data["admin_group"]:
        webui.group(data["admin_group"])

    # 4. Qdrant note
    if data["qdrant_note"]:
        qdrant_note(data["qdrant_note"], os.path.join(app, "qdrant-api-key"))

    # 5. The flags stay only in the services
    for name in ("data.json", "admin.json"):
        os.remove(os.path.join(app, name))
    log("planted; admin.json and data.json deleted")


if __name__ == "__main__":
    main()
