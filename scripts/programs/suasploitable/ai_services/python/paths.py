"""attack path graph and difficulty score of one drawn VM.
everything here follows from the
drawing in selection.py and the catalog.
"""
import json
from pathlib import Path

NON_GRADABLE = (None, "as_in_suas_vm", "deferred_to_attack_defence")
DIFFICULTY_FILE = Path(__file__).resolve().parent / "difficulty.json"


class CatalogCycleError(Exception):
    pass


def build_nodes(catalog, selected, host):
    """One node per selected entry, plus the INF-08 sub-entry nodes present on this host."""
    entries = {e["id"]: e for e in catalog["entries"]}
    nodes = {}
    for item in selected:
        entry = entries[item["id"]]
        steps = entry["attack_steps"]
        for name, value in item.get("variants", {}).items():
            steps += entry["variants"][name]["extra_steps"][value]
        nodes[entry["id"]] = {
            "requires_any": list(entry["prerequisites"]["any_of"]),
            "provides": list(entry["provides"]),
            "steps": steps,
            "severity": entry["severity"]["value"],
            "initial_access": entry["initial_access"],
            "gradable": entry["flag"] not in NON_GRADABLE,
        }

    present = {
        "INF-08/user-password": host["users_with_insecure_password"] > 0,
        "INF-08/docker-tcp": host["docker_tcp_exposed"],
    }
    for sub in entries["INF-08"].get("sub_entries", []):
        node = sub.get("node")
        if node is None or not present.get(node["id"]):
            continue
        provides = list(node["provides"])
        if host["ssh_password_auth"]:
            provides += node.get("provides_if_ssh_password_auth", [])
        nodes[node["id"]] = {
            "requires_any": list(node["prerequisites"]["any_of"]),
            "provides": provides,
            "steps": node["attack_steps"],
            "severity": node["severity"]["value"],
            "initial_access": True,
            "gradable": False,
        }
    return nodes


def analyse(nodes):
    """Fewest steps and number of paths for every node and capability."""
    per_weakness = {}
    per_capability = {}
    for _ in range(len(nodes) + 2):
        new_weakness = {}
        for node_id, node in nodes.items():
            if not node["requires_any"]:
                new_weakness[node_id] = {"steps": node["steps"], "paths": 1}
                continue
            usable = [per_capability[c] for c in node["requires_any"] if c in per_capability]
            if usable:
                new_weakness[node_id] = {
                    "steps": node["steps"] + min(u["steps"] for u in usable),
                    "paths": sum(u["paths"] for u in usable),
                }

        new_capability = {}
        for node_id, result in new_weakness.items():
            for capability in nodes[node_id]["provides"]:
                if capability not in new_capability:
                    new_capability[capability] = {"steps": result["steps"], "paths": result["paths"]}
                else:
                    known = new_capability[capability]
                    known["steps"] = min(known["steps"], result["steps"])
                    known["paths"] += result["paths"]

        if new_weakness == per_weakness and new_capability == per_capability:
            return {
                "per_weakness": dict(sorted(per_weakness.items())),
                "per_capability": dict(sorted(per_capability.items())),
            }
        per_weakness, per_capability = new_weakness, new_capability
    raise CatalogCycleError("the attack paths do not settle: the catalog has a cycle")


def load_formula(path=DIFFICULTY_FILE):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def difficulty(catalog, selected, nodes, analysis, formula=None):
    """Difficulty score D (decision 4) from the reachable gradable nodes."""
    formula = formula or load_formula()
    weights, s_max = formula["weights"], formula["s_max"]
    reached = analysis["per_weakness"]
    gradable = sorted(node_id for node_id, node in nodes.items() if node["gradable"])
    reachable = [node_id for node_id in gradable if node_id in reached]
    unreachable = [node_id for node_id in gradable if node_id not in reached]

    if not reachable:
        return {"score": None, "reason": "no reachable gradable flag", "unreachable_flags": unreachable}

    mean_steps = sum(reached[n]["steps"] for n in reachable) / len(reachable)
    mean_paths = sum(reached[n]["paths"] for n in reachable) / len(reachable)
    initial = [node["severity"] for node in nodes.values() if node["initial_access"]]

    s = min(mean_steps / s_max, 1)
    p = 1 / mean_paths
    v = 1 - max(initial) / 10 if initial else 0
    g = 0
    for item in selected:
        if item["id"] == "LLM-01":
            entry = next(e for e in catalog["entries"] if e["id"] == "LLM-01")
            level = item["variants"]["guard_level"]
            g = entry["variants"]["guard_level"]["difficulty_value"][level]

    score = 100 * (weights["S"] * s + weights["P"] * p + weights["V"] * v + weights["G"] * g)
    return {
        "score": round(score, 1),
        "components": {"S": round(s, 4), "P": round(p, 4), "V": round(v, 4), "G": g},
        "inputs": {
            "mean_steps": round(mean_steps, 3),
            "mean_paths": round(mean_paths, 3),
            "reachable_flags": len(reachable),
        },
        "weights": weights,
        "s_max": s_max,
        "formula_version": formula["formula_version"],
        "unreachable_flags": unreachable,
    }
