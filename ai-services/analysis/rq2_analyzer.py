import argparse
import itertools
import json
import os
import statistics
from collections import Counter

CATALOG_ORDER = ["INF-02", "INF-01", "INF-03", "INF-04", "INF-05",
                 "INF-06", "LLM-01", "LLM-02", "LLM-03"]

HOST_TOKENS = {
    "INF-08/docker-tcp": lambda h: bool(h.get("docker_tcp_exposed")),
    "INF-08/ssh-password": lambda h: bool(h.get("ssh_password_auth")),
    "INF-08/no-fail2ban": lambda h: h.get("ssh_fail2ban") is False,
    "INF-08/root-login": lambda h: h.get("ssh_permit_root_login") == "yes",
    "INF-08/weak-user-pw": lambda h: (h.get("users_with_insecure_password") or 0) > 0,
    "INF-08/sudo-user": lambda h: (h.get("users_with_sudo") or 0) > 0,
}


def load_manifests(vm_dir):
    rows = []
    for name in sorted(os.listdir(vm_dir)):
        path = os.path.join(vm_dir, name, "manifest.json")
        if os.path.isfile(path):
            with open(path) as f:
                rows.append((name, json.load(f)))
    return rows


def signature(m):
    host = m.get("host", {})
    tokens = set(e["id"] for e in m.get("selected", []))
    tokens |= set(tok for tok, test in HOST_TOKENS.items() if test(host))
    return tuple(sorted(tokens))


def paths_info(m):
    ap = m.get("attack_paths", {})
    per = ap.get("per_weakness", {})
    total = sum(v.get("paths", 0) for v in per.values())
    return total, len(per), ap.get("initial_access_count", 0)


def jaccard(a, b):
    union = a | b
    return len(a & b) / len(union) if union else 1.0


def check_reproducible(main_dir, repro_dir):
    same = 0
    total = 0
    for name in sorted(os.listdir(main_dir)):
        a_dir = os.path.join(main_dir, name)
        b_dir = os.path.join(repro_dir, name)
        if not os.path.isdir(a_dir) or not os.path.isdir(b_dir):
            continue
        total += 1
        ok = True
        for part in ("manifest.json", "configuration.json"):
            a = os.path.join(a_dir, part)
            b = os.path.join(b_dir, part)
            if not (os.path.isfile(a) and os.path.isfile(b)):
                ok = False
                break
            if open(a, "rb").read() != open(b, "rb").read():
                ok = False
                break
        if ok:
            same += 1
    return same, total


def svg_header(w, h, title):
    return [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" font-family="sans-serif">',
        f'<rect width="{w}" height="{h}" fill="white"/>',
        f'<text x="20" y="28" font-size="16" font-weight="bold" fill="#222">{title}</text>',
    ]


def bar_chart(path, title, labels, values, note=None):
    n = len(labels)
    row, top, left, right, w = 26, 50, 160, 50, 780
    h = top + n * row + (40 if note else 20)
    plot = w - left - right
    mx = max(values) if values else 1
    out = svg_header(w, h, title)
    for i, (lab, val) in enumerate(zip(labels, values)):
        y = top + i * row
        bw = (val / mx) * plot if mx else 0
        out.append(f'<text x="{left - 8}" y="{y + 16}" font-size="12" '
                   f'text-anchor="end" fill="#222">{lab}</text>')
        out.append(f'<rect x="{left}" y="{y + 4}" width="{bw:.1f}" height="16" fill="#3366cc"/>')
        out.append(f'<text x="{left + bw + 5:.1f}" y="{y + 16}" font-size="11" fill="#222">{val}</text>')
    if note:
        out.append(f'<text x="20" y="{h - 12}" font-size="11" fill="#666">{note}</text>')
    out.append("</svg>")
    with open(path, "w") as f:
        f.write("\n".join(out))


def histogram(path, title, data, bins, xlabel):
    w, h, left, bottom, top, right = 780, 360, 60, 50, 50, 30
    lo, hi = min(data), max(data)
    if hi == lo:
        hi = lo + 1
    width = (hi - lo) / bins
    counts = [0] * bins
    for v in data:
        k = int((v - lo) / width)
        counts[k if k < bins else bins - 1] += 1
    plot_w = w - left - right
    plot_h = h - top - bottom
    mx = max(counts) if counts else 1
    bw = plot_w / bins
    out = svg_header(w, h, title)
    out.append(f'<line x1="{left}" y1="{h - bottom}" x2="{w - right}" y2="{h - bottom}" stroke="#222"/>')
    out.append(f'<line x1="{left}" y1="{top}" x2="{left}" y2="{h - bottom}" stroke="#222"/>')
    for i, c in enumerate(counts):
        bh = (c / mx) * plot_h if mx else 0
        x = left + i * bw
        y = h - bottom - bh
        out.append(f'<rect x="{x + 1:.1f}" y="{y:.1f}" width="{bw - 2:.1f}" height="{bh:.1f}" fill="#3366cc"/>')
        if c:
            out.append(f'<text x="{x + bw / 2:.1f}" y="{y - 3:.1f}" font-size="10" '
                       f'text-anchor="middle" fill="#222">{c}</text>')
    out.append(f'<text x="{left:.1f}" y="{h - bottom + 16}" font-size="10" fill="#222">{lo:.2f}</text>')
    out.append(f'<text x="{w - right:.1f}" y="{h - bottom + 16}" font-size="10" '
               f'text-anchor="end" fill="#222">{hi:.2f}</text>')
    out.append(f'<text x="{(left + w - right) / 2:.1f}" y="{h - 10}" font-size="12" '
               f'text-anchor="middle" fill="#222">{xlabel}</text>')
    out.append("</svg>")
    with open(path, "w") as f:
        f.write("\n".join(out))


def main():
    ap = argparse.ArgumentParser(description="RQ2 analysis of generated AI Services VM configurations")
    ap.add_argument("vm_dir", help="folder with one subfolder per generated VM")
    ap.add_argument("--out", required=True, help="output folder for charts and results")
    ap.add_argument("--repro-dir", help="a second generation of the same ids, to check determinism")
    args = ap.parse_args()

    rows = load_manifests(args.vm_dir)
    n = len(rows)
    if n == 0:
        raise SystemExit("no manifests found in " + args.vm_dir)
    os.makedirs(args.out, exist_ok=True)

    freq = Counter()
    for _, m in rows:
        for tok in signature(m):
            freq[tok] += 1

    sigs = [set(signature(m)) for _, m in rows]
    sig_tuples = [tuple(sorted(s)) for s in sigs]
    distinct_by_weakness = len(set(sig_tuples))

    sims = [jaccard(sigs[i], sigs[j]) for i, j in itertools.combinations(range(n), 2)]

    fps = [m.get("fingerprint") for _, m in rows]
    fp_group = Counter(fps)
    distinct_fp = len(fp_group)
    colliding = sum(c for c in fp_group.values() if c > 1)
    largest = max(fp_group.values())

    diffs = [m["difficulty"].get("score") for _, m in rows
             if m.get("difficulty", {}).get("score") is not None]

    totals, reach, entrypts = [], [], []
    for _, m in rows:
        t, r, e = paths_info(m)
        totals.append(t)
        reach.append(r)
        entrypts.append(e)

    repro = None
    if args.repro_dir:
        repro = check_reproducible(args.vm_dir, args.repro_dir)

    order = [x for x in CATALOG_ORDER if x in freq] + \
            [x for x in HOST_TOKENS if x in freq]
    bar_chart(os.path.join(args.out, "freq_weaknesses.svg"),
              f"Weakness frequency across {n} configurations",
              order, [freq[x] for x in order],
              note="count out of %d; host weaknesses are the INF-08 sub-entries" % n)
    histogram(os.path.join(args.out, "difficulty_hist.svg"),
              "Difficulty score distribution", diffs, 12, "difficulty score")
    histogram(os.path.join(args.out, "attack_paths_hist.svg"),
              "Valid attack paths per configuration", totals, max(1, max(totals) - min(totals) + 1),
              "total paths to gradable flags")
    histogram(os.path.join(args.out, "similarity_hist.svg"),
              "Pairwise configuration similarity (Jaccard)", sims, 10, "Jaccard similarity")

    results = {
        "configurations": n,
        "weakness_frequency": {x: freq[x] for x in order},
        "uniqueness": {
            "distinct_configurations": distinct_fp,
            "duplicate_rate": round(colliding / n, 4),
            "colliding_configurations": colliding,
            "largest_identical_group": largest,
            "distinct_by_weakness_set": distinct_by_weakness,
        },
        "similarity": {
            "mean": round(statistics.mean(sims), 4),
            "median": round(statistics.median(sims), 4),
            "min": round(min(sims), 4),
            "max": round(max(sims), 4),
            "pairs": len(sims),
        },
        "difficulty": {
            "count": len(diffs),
            "mean": round(statistics.mean(diffs), 2),
            "median": round(statistics.median(diffs), 2),
            "stdev": round(statistics.pstdev(diffs), 2),
            "min": min(diffs),
            "max": max(diffs),
        },
        "attack_paths": {
            "mean_total_paths": round(statistics.mean(totals), 2),
            "mean_reachable_weaknesses": round(statistics.mean(reach), 2),
            "mean_entry_points": round(statistics.mean(entrypts), 2),
            "min_total_paths": min(totals),
            "max_total_paths": max(totals),
        },
        "reproducibility": None if repro is None else {
            "identical": repro[0], "checked": repro[1],
        },
    }
    with open(os.path.join(args.out, "results.json"), "w") as f:
        json.dump(results, f, indent=2)

    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
