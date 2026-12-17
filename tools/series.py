#!/usr/bin/env python3
"""シリーズ(範囲)の問題データを Gemini(agxs 経由)で作る、共通の手順。

流れ(新しい範囲 <id> を data/regions.json に足し、build_maps.py で地図を作ってから):
  1. python3 -I tools/series.py gen-prep <id>     プロンプトと実行スクリプトを data/raw/ に作る
  2. bash data/raw/run-gen-<id>.sh               agxs で Gemini に作らせる(数分。背景実行向き)
  3. python3 -I tools/series.py gen-merge <id>    検証して data/<id>.json を作る。問題は一覧で出る
  4. python3 -I tools/series.py rate-prep <id>    各ヒントの「あいまいさ」を見積もらせる準備
  5. bash data/raw/run-rate-<id>.sh
  6. python3 -I tools/series.py rate-apply <id>   あいまいな順にヒントを並べ替える
  7. python3 -I tools/build_data.py

出力に含まれる事実の確認は人が行う。ここでは形式・名前の漏れ・隣接の整合だけを検証する。
"""
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
RAW = DATA / "raw"
BATCH = 15
MAX_HINT_LEN = 45


def load_region(rid):
    regions = json.loads((DATA / "regions.json").read_text(encoding="utf-8"))
    r = next((x for x in regions if x["id"] == rid), None)
    if not r:
        sys.exit(f"regions.json に {rid} がない")
    return r


def map_names(rid):
    """地図に載っている (id, 名前) の一覧。出題の範囲はこれに揃える。"""
    t = (DATA / "maps.js").read_text(encoding="utf-8")
    maps = json.loads(t[t.index("=") + 1:].rstrip().rstrip(";"))
    if rid not in maps:
        sys.exit("data/maps.js にその範囲がない。先に tools/build_maps.py を実行する")
    skip = set(load_region(rid).get("quiz_exclude", []))  # 地図には描くが出題しないもの(属領など)
    return [(s["id"], s["name"]) for s in maps[rid]["shapes"] if s["id"] not in skip]


def parse_array(path):
    """Gemini の出力の先頭にはステータス行が付くので、JSON 配列だけを切り出す。"""
    t = pathlib.Path(path).read_text(encoding="utf-8")
    i = t.find("[{") if "[{" in t else t.find("[\n")
    j = t.rfind("]")
    return json.loads(t[i:j + 1])


def chunks(seq, per):
    n = -(-len(seq) // per)
    return [seq[i::n] for i in range(n)]  # 飛ばし取りで、地理的な偏りを避ける


def write_runner(name, lines):
    sh = "#!/usr/bin/env bash\ncd " + str(RAW) + " || exit 1\n" + "\n".join(lines) + "\necho done\n"
    p = RAW / name
    p.write_text(sh, encoding="utf-8")
    p.chmod(0o755)
    print("実行:", p)


def agx_line(prompt, out):
    return (f'[ -s {out} ] || {{ agxs chat -m pro -e low --feature-mode chat --no-stream '
            f'< {prompt} > {out} 2> {out}.err; echo "{out} rc=$?"; sleep 25; }}')


def gen_prep(rid):
    r = load_region(rid)
    items = map_names(rid)
    prefecture = r["kind"] == "prefecture"
    unit = "都道府県" if prefecture else "国"
    ref = "\n".join(f"{i} = {n}" for i, n in items)
    lines = []
    for k, ch in enumerate(chunks(items, BATCH), 1):
        target = "\n".join(f"{i} = {n}" for i, n in ch)
        ex = ('{"id":"tha","name":"タイ王国","aliases":["タイ","Thailand"],"capital":"バンコク",'
              '"hints":["...","...","...","...","..."],"neighbors":["mmr","lao","khm","mys"]}')
        pr = f"""「{r['label']}」の{unit}について、「箇条書きのヒントから名前を当てる」クイズの問題データを作ってください。

【出題する{unit}(今回の担当)】
{target}

【参照用: 出題範囲の全 ID と名前(neighbors はこの中の id だけ使う)】
{ref}

出力は JSON 配列のみ。前置き・説明・コードフェンスは一切付けないこと。要素は次の形式:
{ex}

条件:
- 担当のものすべてを 1 回ずつ。id と name は上の表の表記をそのまま使う。
- hints は必ず 5 個。1 個目は出題範囲の多くの候補に当てはまる広い事実(位置・気候・言語・宗教・産業など)、5 個目はほぼ決定的な事実、の順にする。1 個目だけで答えが絞れてはいけない。
- 各ヒントは 40 字以内。事実のみ。確実でない情報は書かない。数字は概数にとどめる。政治的に争いのある事項は断定せず、事実の範囲で書く。
- ヒントの中に答えの名前そのもの(略称・別名・「〇〇語」「〇〇人」のように名前を含む語を含む)を入れない。中心都市・首都の名前は 4 個目以降なら使ってよい。
- neighbors は陸続きで接する{unit}のうち、上の参照表にある id だけ。島は空配列にする。
- aliases は英語名・通称・短い呼び名など、入力欄で受け付けたい別名。
- capital は{'県庁所在地' if prefecture else '首都(争いがある場合は行政上の中心)'}。"""
        f = f"prompt-gen-{rid}-{k}.txt"
        (RAW / f).write_text(pr, encoding="utf-8")
        lines.append(agx_line(f, f"gen-{rid}-{k}.out"))
    write_runner(f"run-gen-{rid}.sh", lines)


def gen_merge(rid):
    items = map_names(rid)
    ids = dict(items)
    got = {}
    for p in sorted(RAW.glob(f"gen-{rid}-*.out")):
        try:
            for x in parse_array(p):
                got[x["id"]] = x
        except Exception as e:  # noqa: BLE001
            print("解析失敗", p.name, e)
    prob = []
    missing = sorted(set(ids) - set(got))
    if missing:
        prob.append(("全体", "不足", missing))
    for i, x in got.items():
        if i not in ids:
            prob.append((i, "範囲外の id"))
            continue
        if x.get("name") != ids[i]:
            prob.append((i, "名前が違う", x.get("name"), ids[i]))
        hs = x.get("hints", [])
        if len(hs) != 5:
            prob.append((i, "ヒントの数", len(hs)))
        for n, s in enumerate(hs, 1):
            if len(s) > MAX_HINT_LEN:
                prob.append((i, f"ヒント{n}が長い", len(s)))
            leaks = [w for w in [x["name"]] + x.get("aliases", []) if len(w) >= 2 and w in s]
            if leaks and n < 5:  # 5 個目は決定的でよいので、名前(県庁所在地など)が出ても許す
                prob.append((i, f"ヒント{n}に名前が漏れ", leaks, s))
        x["neighbors"] = [n for n in x.get("neighbors", []) if n in ids]
    byid = {i: got[i] for i, _ in items if i in got}
    for i, x in byid.items():  # 隣接を双方向にそろえる
        for n in x["neighbors"]:
            if n in byid and i not in byid[n]["neighbors"]:
                byid[n]["neighbors"].append(i)
    r = load_region(rid)
    out = {"region": rid, "label": r["label"], "kind": r["kind"], "items": list(byid.values())}
    (RAW / f"{rid}-merged.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    for p in prob:
        print(p)
    print(f"{len(byid)}/{len(ids)} 件、問題 {len(prob)} 件")
    if not prob:
        (DATA / f"{rid}.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        print("data/%s.json を書いた" % rid)
    else:
        print(f"問題を直してから data/raw/{rid}-merged.json を data/{rid}.json に置く")


def rate_prep(rid):
    d = json.loads((DATA / f"{rid}.json").read_text(encoding="utf-8"))
    items = d["items"]
    names = "、".join(x["name"] for x in items)
    lines = []
    for k, ch in enumerate(chunks(items, BATCH), 1):
        body = "\n".join(f"{x['id']} {x['name']}\n" + "\n".join(f"  [{j}] {h}" for j, h in enumerate(x["hints"])) for x in ch)
        pr = f"""クイズの「ヒントのあいまいさ」を見積もってください。

【候補の全体(出題範囲)】{len(items)} 件
{names}

【対象】各項目は答え(id と名前)と、番号付きのヒント 5 個。
{body}

各ヒントについて、「そのヒント 1 つだけを読んだとき、上の候補全体のうち、内容が当てはまる(矛盾しない)候補は何件か」を整数で見積もってください。答え自身を含めます。1 なら、そのヒントだけで答えが 1 つに決まります。多いほどあいまいです。
- 事実として当てはまるかで数える。名前や他のヒントは使わない。
- 迷ったら少なめでなく、実際に当てはまりそうな件数で答える。

出力は JSON 配列のみ。前置き・説明・コードフェンスは付けない。形式:
[{{"id":"{ch[0]['id']}","fit":[0番の件数,1番の件数,2番の件数,3番の件数,4番の件数]}}, ...]
対象の全項目を 1 回ずつ。"""
        f = f"prompt-order-{rid}-{k}.txt"
        (RAW / f).write_text(pr, encoding="utf-8")
        lines.append(agx_line(f, f"order-{rid}-{k}.out"))
    write_runner(f"run-rate-{rid}.sh", lines)


def rate_apply(rid):
    p = DATA / f"{rid}.json"
    d = json.loads(p.read_text(encoding="utf-8"))
    (RAW / f"{rid}.before-order.json").write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    fit = {}
    for f in sorted(RAW.glob(f"order-{rid}-*.out")):
        try:
            for x in parse_array(f):
                fit[x["id"]] = x["fit"]
        except Exception as e:  # noqa: BLE001
            print("解析失敗", f.name, e)
    n = len(d["items"])
    narrow = []
    changed = 0
    for x in d["items"]:
        f = fit.get(x["id"])
        if not f or len(f) != 5 or not all(isinstance(v, (int, float)) for v in f):
            print("見積もりなし:", x["id"])
            continue
        order = sorted(range(5), key=lambda j: (-f[j], j))  # あいまいな(多くに当てはまる)順。同値は元の順
        if order != list(range(5)):
            changed += 1
        x["hints"] = [x["hints"][j] for j in order]
        top = f[order[0]]
        if top < max(3, round(n * 0.08)):  # 最もあいまいなヒントでも狭い = 1 個目で絞れてしまう
            narrow.append((x["id"], x["name"], top, x["hints"][0]))
    p.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{rid}: {n} 件中 {changed} 件で並べ替え。1 個目が狭すぎるもの {len(narrow)} 件")
    for t in narrow:
        print("  ", t)


COMMANDS = {"gen-prep": gen_prep, "gen-merge": gen_merge, "rate-prep": rate_prep, "rate-apply": rate_apply}

if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in COMMANDS:
        sys.exit(__doc__)
    COMMANDS[sys.argv[1]](sys.argv[2])
