"""Diff two versions, matching rows by Part No (_key)."""


def _eq(a, b):
    return str(a or "").strip() == str(b or "").strip()


def diff_versions(prev, cur):
    headers = list(cur["headers"])
    for h in prev["headers"]:
        if h not in headers:
            headers.append(h)

    p_map = {r["_key"]: r for r in prev["rows"] if r["_key"]}
    seen = set()
    added = removed = changed = cell_changes = 0
    rows = []

    for cr in cur["rows"]:
        key = cr["_key"]
        seen.add(key)
        pr = p_map.get(key) if key else None
        if not pr:
            added += 1
            rows.append({"status": "add", "key": key, "cur": cr["cells"],
                         "prev": None, "changed": []})
            continue
        cc = [h for h in headers if not _eq(pr["cells"].get(h, ""), cr["cells"].get(h, ""))]
        if cc:
            changed += 1
            cell_changes += len(cc)
            rows.append({"status": "chg", "key": key, "cur": cr["cells"],
                         "prev": pr["cells"], "changed": cc})
        else:
            rows.append({"status": "same", "key": key, "cur": cr["cells"],
                         "prev": pr["cells"], "changed": []})

    removed_rows = []
    for pr in prev["rows"]:
        if pr["_key"] and pr["_key"] not in seen:
            removed += 1
            removed_rows.append({"status": "del", "key": pr["_key"],
                                 "cur": None, "prev": pr["cells"], "changed": []})

    return {
        "headers": headers, "rows": rows, "removed_rows": removed_rows,
        "added": added, "removed": removed, "changed": changed,
        "cell_changes": cell_changes,
    }
