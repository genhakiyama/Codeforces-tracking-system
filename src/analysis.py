from collections import defaultdict

def solved_set(subs):
    return {(s["problem"].get("contestId"), s["problem"]["index"])
            for s in subs if s.get("verdict") == "OK"}

def tag_stats(subs, ignore_verdicts):
    st = defaultdict(lambda: {"attempts": 0, "wrong": 0, "last_ts": 0})
    for s in subs:
        v = s.get("verdict")
        if v in ignore_verdicts:
            continue
        for tag in s["problem"].get("tags", []):
            d = st[tag]
            d["attempts"] += 1
            d["wrong"] += (v != "OK")
            d["last_ts"] = max(d["last_ts"], s["creationTimeSeconds"])
    return st

def compute_window(rating, tier, bounds):
    lo, hi = rating + tier["min_offset"], rating + tier["max_offset"]
    if hi < bounds["min"] or lo > bounds["max"]:      # on_window_outside_bounds = use_bounds
        return bounds["min"], bounds["max"]
    return max(lo, bounds["min"]), min(hi, bounds["max"])