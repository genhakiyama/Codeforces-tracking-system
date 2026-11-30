def norm(s):
    return " ".join(s.lower().split())

def suggested_keys(state):
    keys = set()
    for item in state["suggested"]:
        keys.add(norm(item["canonical_name"]))
        keys.update(norm(a) for a in item.get("aliases", []))
    return keys

def candidates(catalog, state, lo, hi):
    used = suggested_keys(state)
    out = []
    for e in catalog:
        names = [e["name"]] + e["aliases"]
        if any(norm(n) in used for n in names):
            continue                                   # trùng, bỏ
        if e["level_min"] <= hi and e["level_max"] >= lo:
            out.append(e)                              # level giao với cửa sổ
    return out