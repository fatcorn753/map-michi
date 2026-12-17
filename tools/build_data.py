#!/usr/bin/env python3
"""data/*.json を data/data.js にまとめる。

fetch を使わず <script> で読めるようにして、file:// でも開けるようにするため。
実行: python3 -I tools/build_data.py
"""
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA = ROOT / "data"

def main() -> None:
    regions = json.loads((DATA / "regions.json").read_text(encoding="utf-8"))
    data = {}
    for r in regions:
        p = DATA / f"{r['id']}.json"
        if p.exists():
            data[r["id"]] = json.loads(p.read_text(encoding="utf-8"))
    meta = [{"id": r["id"], "label": r["label"], "group": r.get("group", ""), "ready": r["id"] in data} for r in regions]
    out = "window.QUIZ_META = " + json.dumps(meta, ensure_ascii=False) + ";\n"
    out += "window.QUIZ_DATA = " + json.dumps(data, ensure_ascii=False) + ";\n"
    (DATA / "data.js").write_text(out, encoding="utf-8")
    print("data.js:", ", ".join(data) or "(なし)")


if __name__ == "__main__":
    main()
