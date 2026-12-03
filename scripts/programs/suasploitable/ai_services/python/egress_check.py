#!/usr/bin/env python3
"""This script checks the internet block of the AI Services student VM.


It runs only inside the Sudent VM build, called by student-egress.sh and student-egress-verify.sh.

Usage:
    sudo python3 egress_check.py before    thee VM reaches the internet
    sudo python3 egress_check.py after     public addresses and DNS blocked
    sudo python3 egress_check.py containers public addresses blocked from containers
"""

import sys
import json
import subprocess
import os

MARKER = "/etc/ai-student-build"
LOCK = "/opt/ai-services/images.lock"
PUBLIC = [("1.1.1.1", 443), ("9.9.9.9", 443)]
LOOKUP = "example.org"
PROBE_NETWORK = "ai-egress-probe"
PROBES = {"ai-egress-probe-bridge": None, "ai-egress-probe-network": PROBE_NETWORK}

PROBE = r'''
import socket, sys
s = socket.socket()
s.settimeout(5)
try:
    s.connect((sys.argv[1], int(sys.argv[2])))
    print("open")
except ConnectionRefusedError:
    print("refused")
except (socket.timeout, TimeoutError):
    print("timeout")
except OSError as e:
    print("error-%s" % e.errno)
finally:
    s.close()
'''

REACHABLE = ("open", "refused")


def run(args, timeout=60):
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout)


def probe(host, port, container=None):
    prefix = ["docker", "exec", container] if container else []
    result = run(prefix + ["python3", "-c", PROBE, host, str(port)])
    if result.returncode != 0:
        sys.exit(f"[egress] probe could not run{' in ' + container if container else ''}: "
                 f"{result.stderr.strip()[-300:]}")
    return result.stdout.strip()


def probe_public(container=None):
    return {f"{host}:{port}": probe(host, port, container) for host, port in PUBLIC}


def reached(results):
    return [target for target, result in results.items() if result in REACHABLE]


def dns_work():
    try:
        return run(["getent", "hosts", LOOKUP]).returncode == 0
    except subprocess.TimeoutExpired:
        return False


def gateway():
    words = run(["ip", "route", "show", "default"]).stdout.split()
    return words[words.index("via") + 1] if "via" in words else None


def remove_probes():
    for name in PROBES:
        run(["docker", "rm", "-f", name])
    run(["docker", "network", "rm", PROBE_NETWORK])


def check_before(errors):
    results = probe_public()
    if not reached(results):
        errors.append(f"the VM cannot reach the internet before the block: {results}")
    print(f"[egress] before the block: {results}, DNS {'works' if dns_work() else 'fails'}")


def check_after(errors):
    results = probe_public()
    if reached(results):
        errors.append(f"the VM still reaches {reached(results)}")
    dns = dns_work()
    if dns:
        errors.append(f"DNS lookup of {LOOKUP} still works after the block")
    gw = gateway()
    gw_result = probe(gw, 22) if gw else "no default route"
    if gw_result not in REACHABLE:
        errors.append(f"default gateway {gw} is not reachable ({gw_result})")
    print(f"[egress] VM: {results}, DNS blocked: {not dns}, gateway {gw}: {gw_result}")


def check_containers(errors):
    with open(LOCK) as f:
        image = json.load(f)["open_webui"]["patched"]["image"]
    remove_probes()
    try:
        created = run(["docker", "network", "create", PROBE_NETWORK])
        if created.returncode != 0:
            sys.exit(f"[egress] could not create probe network: {created.stderr.strip()[-300:]}")
        for name, network in PROBES.items():
            args = ["docker", "run", "-d", "--name", name, "--pull", "never", "--entrypoint", "sleep"]
            if network:
                args += ["--network", network]
            started = run(args + [image, "infinity"], timeout=300)
            if started.returncode != 0:
                sys.exit(f"[egress] could not start probe {name}: {started.stderr.strip()[-300:]}")
        for name, network in PROBES.items():
            results = probe_public(name)
            if reached(results):
                errors.append(f"container {name} still reaches {reached(results)}")
            print(f"[egress] container {name} ({network or 'default bridge'}): {results}")
    finally:
        remove_probes()


CHECKS = {"before": check_before, "after": check_after, "containers": check_containers}


def main():
    if not os.path.exists(MARKER):
        sys.exit(f"Refusing to run: {MARKER} not found. This script only runs inside the student VM build.")
    if len(sys.argv) != 2 or sys.argv[1] not in CHECKS:
        sys.exit(__doc__)
    errors = []
    CHECKS[sys.argv[1]](errors)
    if errors:
        sys.exit("[egress] FAILED: " + "; ".join(errors))


if __name__ == "__main__":
    main()