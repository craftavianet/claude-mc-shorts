#!/usr/bin/env python3
"""The results loop: what did the finished Shorts do, and what should be made next?

  python3 tools/results.py add short/edit.json --format mechanic --title "How far to run from a creeper" --topic creeper
  python3 tools/results.py import posts.csv          -> the numbers of published posts, matched to the videos
  python3 tools/results.py report                    -> per format and per topic, against the channel's own median
  python3 tools/results.py next --count 10           -> a mix for the next batch

The ledger is one JSON line per video. It lives where --ledger or the SCENE_LEDGER variable says, else in
./results/ledger.jsonl of the folder you run this from (the one that holds your Shorts). It holds your own numbers, so
this tool won't write it into its own source folder.

A ledger line:
  {"id", "title", "format", "topic", "hook", "length", "voice", "music", "address", "date",
   "posts": [{"network", "channel", "url", "published", "views", "watch", "skip", "comments", "likes", "shares", "pulled"}]}

"import" reads a CSV with a header line, or JSON (a list, or {"rows": [...]}), one row per published post:
  network, channel, title, published, views            needed (published: 2026-03-01 or 2026-03-01T17:00)
  url, id, watch (average seconds), skip (% swiped away), comments, likes, shares, format, topic, hook, length   optional
A row finds its video by url, then id, then title; a row that finds none becomes a new video. Importing the same post
again only updates its numbers, so pull at day 3 and again at day 7.

How a post is judged: its views divided by the median of the posts the SAME channel published on the SAME network within
two weeks of it (--window). 1.0x is a normal video there. Average watch time is shown, never ranked: a short video that
everyone sees can have a low one. Left out, and counted in their own columns:
  new      younger than 3 days when the numbers were read: still collecting views
  unseen   under 5% of what the channel's better posts get (often 0-20 views): the network never showed it, which says
           nothing about the format
  repost   the same title or video again on the same network: only the first one counts
  small    the channel has under 8 other posts, or a median under 100 views: there is nothing to compare with yet
Verdicts per format:  scale = 5+ videos and a median of 2x or more;  stop = 10+ videos and a median at or below the
channel's (up to 1.1x: a format that fills its channel IS the median);  keep = 10+ videos in between;  test = the rest.
"""
import argparse
import csv
import datetime as dt
import json
import os
import re
import statistics
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO = ROOT.parent
FRESH_DAYS = 3
SCALE, SCALE_N = 2.0, 5
AT_MEDIAN, STOP_N = 1.1, 10
UNSEEN = 0.05          # of the channel's 75th percentile
MIN_POSTS = 8          # a channel median from fewer posts says nothing
MIN_VIEWS = 100        # and at 20 views a video "2x the median" is luck
FIELDS = ["title", "format", "topic", "hook", "length", "voice", "music", "address", "date"]
NUMS = ["views", "watch", "skip", "comments", "likes", "shares"]
LANG = "tr"


def t(tr, en):
    return tr if LANG == "tr" else en


def num(v, digits=0):
    s = f"{v:,.{digits}f}"
    return s.replace(",", "_").replace(".", ",").replace("_", ".") if LANG == "tr" else s


def times(r):
    return "-" if r is None else num(r, 1) + "x"


def norm(s):
    """A title as a key: no hashtags, emoji, case or punctuation (Turkish letters stay)."""
    s = re.sub(r"#\w+", " ", str(s or "")).replace("İ", "i").replace("I", "ı").lower()
    return " ".join(re.findall(r"[^\W_]+", s))


def day(s):
    return dt.datetime.fromisoformat(str(s).strip().replace("Z", "+00:00")).replace(tzinfo=None)


# ---------------------------------------------------------------- the ledger

def ledger_path(arg):
    return Path(arg or os.environ.get("SCENE_LEDGER") or Path.cwd() / "results" / "ledger.jsonl").expanduser().resolve()


def load(path):
    if not path.exists():
        return []
    rows = []
    for i, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if line.strip():
            try:
                rows.append(json.loads(line))
            except ValueError as e:
                sys.exit(f"{path} line {i} is not valid JSON: {e}")
    return rows


def stay_out(path):
    path = Path(path).resolve()
    if path.is_relative_to(REPO):
        # the repo is public: private numbers may only go where git doesn't look
        try:
            ignored = subprocess.run(["git", "-C", str(REPO), "check-ignore", "-q", str(path)], capture_output=True).returncode == 0
        except OSError:
            ignored = False
        if not ignored:
            sys.exit(t(f"Özel sayılar bu aracın kendi klasörüne yazılmaz (herkese açık depo): {path}\n--ledger, --out ya da SCENE_LEDGER "
                       "değişkeniyle dışarıda bir yer ver.",
                       f"Private numbers don't go into this tool's own folder (a public repo): {path}\nGive a place outside it with "
                       "--ledger, --out or the SCENE_LEDGER variable."))


def save(path, rows):
    stay_out(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")     # a crash half way must not cost the old ledger
    tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    os.replace(tmp, path)


def add(a, path):
    row = {}
    if a.edit:
        f = Path(a.edit).resolve()
        e = json.loads(f.read_text(encoding="utf-8-sig"))
        out = f.parent / e.get("out", "short.mp4")
        script = f.parent / e.get("script", "script.txt")
        lines = [x.strip() for x in script.read_text(encoding="utf-8-sig").splitlines() if x.strip()] if script.is_file() else []
        banner, music = e.get("banner") or {}, e.get("music") or {}
        row = {"id": f.parent.name, "hook": lines[0] if lines else "", "address": banner.get("text", ""),
               "music": Path(music["file"]).stem if music.get("file") else "none", "voice": "" if e.get("voice") else "none"}
        row["title"] = row["hook"]
        if out.is_file():
            try:
                row["length"] = round(float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                                                                     "-of", "csv=p=0", str(out)]).decode()), 1)
            except (OSError, subprocess.CalledProcessError, ValueError):
                pass
    row.update({k: getattr(a, k) for k in ["id"] + FIELDS if getattr(a, k) is not None})
    row.setdefault("date", dt.date.today().isoformat())
    if not row.get("id") or not row.get("title"):
        sys.exit(t("--id ve --title gerekli (ya da bir edit.json ver).", "Needs --id and --title (or an edit.json)."))
    rows = load(path)
    old = next((r for r in rows if r["id"] == row["id"]), None)
    if old is None:              # "import" may have met this video first: fill in its row, don't make a second one
        old = next((r for r in rows if set(a.url or []) & {p.get("url") for p in r["posts"]}), None)
    if old is None:
        old = {"id": row["id"], **{k: "" for k in FIELDS}, "posts": []}
        rows.append(old)
    old.update(row)
    old["posts"] += [{"url": u} for u in a.url or [] if u not in [p.get("url") for p in old["posts"]]]
    if not old["format"]:
        print(t("UYARI: --format yok; formatsız video raporda karşılaştırılamaz.",
                "WARNING: no --format; a video without one can't be compared in the report."))
    save(path, rows)
    print(json.dumps(old, ensure_ascii=False, indent=1))
    print(t(f"Deftere yazıldı: {path} ({len(rows)} video)", f"Written: {path} ({len(rows)} videos)"))


def read_posts(f):
    text = Path(f).read_text(encoding="utf-8-sig")
    if text.lstrip()[:1] in "[{":
        d = json.loads(text)
        return d["rows"] if isinstance(d, dict) else d
    head = text.split("\n", 1)[0]
    if head.count(";") <= head.count(","):
        return list(csv.DictReader(text.splitlines(keepends=True)))
    rows = list(csv.DictReader(text.splitlines(keepends=True), delimiter=";"))     # a Turkish or German Excel: 11,5 is a number
    return [{k: v.replace(",", ".") if k in NUMS and v else v for k, v in r.items()} for r in rows]


def import_posts(a, path):
    rows = load(path)
    by_url = {p["url"]: r for r in rows for p in r["posts"] if p.get("url")}
    by_id = {r["id"]: r for r in rows}
    by_title = {}
    for r in rows:
        by_title.setdefault(norm(r["title"]), r)
    pulled = a.pulled or dt.date.today().isoformat()
    new = updated = 0
    bad = []
    for i, src in enumerate(read_posts(a.file), 1):
        src = {k: v for k, v in src.items() if v not in (None, "")}
        post = {k: src[k] for k in ("network", "channel", "url", "published") if k in src}
        post.setdefault("network", a.network)
        post.setdefault("channel", a.channel)
        try:
            for k in NUMS:
                if k in src:
                    v = float(src[k])
                    if k not in ("watch", "skip") and not v.is_integer():     # "1.200" meant as twelve hundred
                        raise ValueError(f"{k} {src[k]}: " + t("tam sayı olmalı, nokta/virgül koyma", "must be a whole number without separators"))
                    post[k] = int(v) if v.is_integer() else v
            day(post["published"])
            if not (post["network"] and post["channel"]) or "views" not in post:
                raise KeyError("network, channel, views")
            if not (src.get("title") or src.get("id")):
                raise KeyError("title")
        except (KeyError, ValueError) as e:
            bad.append(f"{i}: {src.get('title') or src.get('url')}: {e}")
            continue
        post["pulled"] = src.get("pulled", pulled)
        key = norm(src.get("title"))
        r = by_url.get(post.get("url")) or by_id.get(src.get("id")) or (by_title.get(key) if key else None)
        if r is None:
            rid = auto = f"{post['network']}-{post['channel']}-{post['published'][:16]}".replace(":", "")
            n = 1
            while rid in by_id:      # two videos in the same minute are still two videos
                n += 1
                rid = f"{auto}-{n}"
            r = {"id": src.get("id") or rid,
                 **{k: "" for k in FIELDS}, "date": post["published"][:10], "source": "import", "posts": []}
            r["title"] = src.get("title") or r["id"]
            rows.append(r)
            by_id[r["id"]] = r
            by_title.setdefault(key, r)
            new += 1
        else:
            updated += 1
        for k in FIELDS:     # what the file says wins only over an earlier import, never over what "add" recorded
            if k in src and k not in ("title", "date") and (r.get("source") == "import" or not r.get(k)):
                r[k] = src[k]
        same = next((p for p in r["posts"] if (post.get("url") and p.get("url") == post["url"]) or
                     (p.get("network"), p.get("channel"), p.get("published")) == (post["network"], post["channel"], post["published"])), None)
        if same is None:
            r["posts"].append(post)
        else:
            same.update(post)
        if post.get("url"):
            by_url[post["url"]] = r
    save(path, rows)
    print(t(f"{new} yeni video, {updated} eşleşen gönderi, {len(bad)} okunamayan satır. Defter: {path} ({len(rows)} video)",
            f"{new} new videos, {updated} matched posts, {len(bad)} unreadable rows. Ledger: {path} ({len(rows)} videos)"))
    for b in bad[:10]:
        print("  " + b)
    if bad and not (new or updated):
        sys.exit(1)


# ---------------------------------------------------------------- judging

def judge(rows, window=14):
    """One entry per published post: {"row", "post", "state": scored/new/unseen/repost/small, "ratio", "base"}."""
    posts = [{"row": r, "post": p, "at": day(p["published"])} for r in rows for p in r["posts"]
             if p.get("published") and p.get("views") is not None]
    posts.sort(key=lambda x: x["at"])
    seen = set()
    for x in posts:
        p, r = x["post"], x["row"]
        keys = {(p["network"], "id", r["id"]), (p["network"], "title", norm(r["title"]) or r["id"])}
        x["state"] = "repost" if keys & seen else None
        seen |= keys
        if x["state"] is None and (day(p.get("pulled") or dt.date.today().isoformat()) - x["at"]).total_seconds() < FRESH_DAYS * 86400:
            x["state"] = "new"
    home = {}
    for x in posts:
        if not x["state"]:
            home.setdefault((x["post"]["network"], x["post"]["channel"]), []).append(x)
    for x in posts:
        x["ratio"] = x["base"] = None
        if x["state"]:
            continue
        same = [y for y in home[x["post"]["network"], x["post"]["channel"]] if y is not x]
        near = [y for y in same if abs((y["at"] - x["at"]).days) <= window]
        near = near if len(near) >= MIN_POSTS else same
        if len(near) < MIN_POSTS:
            x["judged"] = "small"
            continue
        v = sorted(y["post"]["views"] for y in near)
        floor = UNSEEN * v[len(v) * 3 // 4]
        x["base"] = statistics.median([n for n in v if n >= floor])
        x["judged"] = "small" if x["base"] < MIN_VIEWS else "unseen" if x["post"]["views"] < floor else "scored"
        if x["judged"] == "scored":
            x["ratio"] = x["post"]["views"] / x["base"]
            x["own"] = sum(y["row"]["format"] == x["row"]["format"] for y in near) / len(near)
    for x in posts:          # only now: judging one post must not change what the next one is compared with
        x["state"] = x["state"] or x["judged"]
    return posts


def verdict(n, ratio):
    if n >= SCALE_N and ratio >= SCALE:
        return "scale"
    if n >= STOP_N:
        return "stop" if ratio <= AT_MEDIAN else "keep"
    return "test"


def group(posts, key):
    """One line per format or topic of ONE network. A video posted on two channels counts once, by its first post."""
    out = {}
    for x in posts:
        g = out.setdefault(x["row"].get(key) or "?", {"scored": [], "new": 0, "unseen": 0, "repost": 0, "small": 0})
        if x["state"] == "scored":
            g["scored"].append(x)
        else:
            g[x["state"]] += 1
    for g in out.values():
        s = sorted(g["scored"], key=lambda x: -x["ratio"])
        g["n"] = len(s)
        g["ratio"] = statistics.median(x["ratio"] for x in s) if s else None
        g["views"] = statistics.median(x["post"]["views"] for x in s) if s else None
        g["hits"] = sum(x["ratio"] >= SCALE for x in s)
        g["best"], g["worst"] = (s[0], s[-1]) if s else (None, None)
        w = [x["post"]["watch"] for x in s if x["post"].get("watch")]
        g["watch"] = statistics.median(w) if w else None
        g["channels"] = len({x["post"]["channel"] for x in s})
        g["own"] = bool(s) and statistics.mean(x["own"] for x in s) > 0.5
        g["verdict"] = verdict(g["n"], g["ratio"] or 0)
    return dict(sorted(out.items(), key=lambda kv: (-(kv[1]["ratio"] or 0), kv[0])))


def words(v):
    return {"scale": t("BÜYÜT", "SCALE"), "stop": t("DURDUR", "STOP"), "keep": t("sürdür", "keep"), "test": t("dene", "test")}[v]


def show(x):
    title = x["row"]["title"].split("\n")[0]
    title = title if len(title) <= 48 else title[:47].rstrip() + "…"
    return f"{title.replace('|', '/')} ({num(x['post']['views'])}, {times(x['ratio'])})"


def table(head, body):
    return ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)] + ["| " + " | ".join(map(str, r)) + " |" for r in body] + [""]


def report(a, path):
    rows = load(path)
    posts = judge(rows, a.window)
    if a.channel:
        posts = [x for x in posts if x["post"]["channel"] in a.channel]
    if not posts:
        sys.exit(t(f"Defterde yayınlanmış gönderi yok: {path} (önce import)", f"No published posts in the ledger: {path} (import first)"))
    L = []
    for net in sorted({x["post"]["network"] for x in posts}, key=lambda n: -sum(x["post"]["network"] == n for x in posts)):
        if a.network and net != a.network:
            continue
        P = [x for x in posts if x["post"]["network"] == net]
        c = {s: sum(x["state"] == s for x in P) for s in ("scored", "new", "unseen", "repost", "small")}
        L += [f"## {net}", "",
              t(f"{len(P)} gönderi: {c['scored']} karşılaştırıldı, {c['new']} çok yeni (3 günden genç), {c['unseen']} hiç gösterilmemiş, "
                f"{c['repost']} tekrar, {c['small']} karşılaştırılamaz (kanalda yeterli veri yok).",
                f"{len(P)} posts: {c['scored']} compared, {c['new']} too new (under 3 days), {c['unseen']} never shown, "
                f"{c['repost']} reposts, {c['small']} not comparable (too little on that channel)."), ""]
        for key, name in (("format", t("Format", "Format")), ("topic", t("Konu", "Topic"))):
            g = group(P, key)
            body = []
            for k, v in g.items():
                if not v["n"] and not v["new"] and not v["unseen"]:
                    continue
                enough = v["n"] >= (SCALE_N if v["verdict"] == "scale" else STOP_N)
                body.append([k + (" *" if v["own"] else ""), v["n"], v["channels"], num(v["views"]) if v["n"] else "-", times(v["ratio"]), v["hits"],
                             v["new"], v["unseen"], t("evet", "yes") if enough else t("hayır", "no")]
                            + ([words(v["verdict"])] if key == "format" else []) +
                            ([show(v["best"]), show(v["worst"])] if v["n"] else ["-", "-"]))
            L += table([name, t("Video", "Videos"), t("Kanal", "Channels"), t("Orta izlenme", "Median views"), t("Kanalına göre", "Against its channel"),
                        t("2 katı geçen", "2x or more"), t("Çok yeni", "New"), t("Gösterilmemiş", "Unseen"), t("Veri yeter mi", "Enough data")] +
                       ([t("Karar", "Verdict")] if key == "format" else []) + [t("En iyi", "Best"), t("En kötü", "Worst")], body)
            if any(v["own"] for v in g.values()):
                L += [t("\\* Bu grup kendi kanalının çoğunu oluşturuyor; o yüzden 1 kat civarında çıkması kaçınılmaz.",
                        "\\* This group makes up most of its own channel, so it can't be far from 1x."), ""]
        if c["small"]:
            few = sorted((x for x in P if x["state"] == "small"), key=lambda x: -x["post"]["views"])[:10]
            L += [t(f"Karşılaştırılamayanlar (kanalda en az {MIN_POSTS} gönderi ve {MIN_VIEWS} orta izlenme gerekir), yalnız izlenme: ",
                    f"Not comparable (a channel needs {MIN_POSTS}+ other posts and a median of {MIN_VIEWS} views), views only: ") +
                  "; ".join(f"{x['row']['title'][:48]} ({num(x['post']['views'])})" for x in few), ""]
    L += [t("\"Kanalına göre\" 1,0x = o kanalın o haftalardaki sıradan videosu. BÜYÜT: en az 5 video ve 2 kat. DURDUR: en az 10 video, "
            "kanalın ortasında ya da altında. Az videolu satırlar yalnız ipucudur.",
            "\"Against its channel\" 1.0x = an ordinary video of that channel in those weeks. SCALE: 5+ videos and 2x. STOP: 10+ videos at or "
            "below the channel's middle. Lines with few videos are only a hint.")]
    text = "\n".join(L) + "\n"
    if a.out:
        stay_out(a.out)          # titles and views are as private as the ledger
        Path(a.out).write_text(text, encoding="utf-8")
    print(text)


def plan_next(rows, posts, count, network=None):
    """[(format, videos, why)] and the network it is based on. No format gets more than half of a batch: twenty versions
    of one video wear it out, and near-identical videos are what YouTube's rule on mass-produced content is about."""
    nets = {}
    for x in posts:
        nets[x["post"]["network"]] = nets.get(x["post"]["network"], 0) + (x["state"] == "scored")
    network = network or max(nets, key=nets.get, default=None)
    g = group([x for x in posts if x["post"]["network"] == network], "format")
    g.pop("?", None)
    done, young = ({id(x["row"]) for x in posts if (x["state"] == "new") == new} for new in (False, True))
    waiting = {}             # filmed but not judged yet: they already count towards a test
    for r in rows:
        if r.get("format") and id(r) not in done and (id(r) in young or not any(p.get("published") for p in r["posts"])):
            waiting[r["format"]] = waiting.get(r["format"], 0) + 1
    out, left = {}, count

    def give(k, n, why):
        nonlocal left
        n = min(n, left)
        if n > 0:
            out[k] = (k, n + (out[k][1] if k in out else 0), why)
            left -= n

    winners = [(k, v) for k, v in g.items() if v["verdict"] == "scale"]
    for k, v in winners:
        give(k, min(count // 2, round(count * 0.6) - (count - left)), t(f"kanıtlandı: {v['n']} video, kanalının {times(v['ratio'])} düzeyinde",
                                                                       f"proven: {v['n']} videos at {times(v['ratio'])} of their channel"))
    tests = [(k, v["n"], v["ratio"]) for k, v in g.items() if v["verdict"] == "test" and v["n"] < SCALE_N and (v["ratio"] or SCALE) > AT_MEDIAN]
    tests += [(k, 0, None) for k in waiting if k not in g]
    for k, n, ratio in tests:
        w = waiting.get(k, 0)
        give(k, SCALE_N - n - w, t(f"başlamış deneme: {n} video ölçüldü ({times(ratio)}), {w} sonucu bekleniyor, karar için {SCALE_N} gerekli",
                                   f"test under way: {n} videos measured ({times(ratio)}), {w} still waiting, {SCALE_N} needed to decide"))
    if not tests:            # one new idea at a time, and enough videos of it to tell luck from a format
        give(t("yeni format", "a new format"), SCALE_N, t(f"defterde olmayan tek bir format (references/topics.md): ilk {SCALE_N} videosu denemedir",
                                                          f"one format that isn't in the ledger yet (references/topics.md): its first {SCALE_N} videos are the test"))
    for k, v in g.items():
        if v["verdict"] == "keep":
            give(k, 2, t(f"kanal ortasının biraz üstünde: {v['n']} video, {times(v['ratio'])}", f"a little above the channel: {v['n']} videos, {times(v['ratio'])}"))
    if left:
        give(winners[0][0] if winners else t("yeni format", "a new format"), left, t("kalan yer", "the rest of the batch"))
    return list(out.values()), g, network


def next_batch(a, path):
    rows = load(path)
    posts = judge(rows, a.window)
    if a.channel:
        posts = [x for x in posts if x["post"]["channel"] in a.channel]
    out, g, net = plan_next(rows, posts, a.count, a.network)
    if not g:
        print(t("Karşılaştırılacak veri yok; her format bir deneme.", "Nothing to compare yet; every format is a test."))
    else:
        print(t(f"Sıradaki {a.count} video ({net} sonuçlarına göre):\n", f"The next {a.count} videos (by the {net} results):\n"))
    print("\n".join(table([t("Format", "Format"), t("Kaç video", "Videos"), t("Neden", "Why")], out)))
    for k, v in g.items():
        if v["verdict"] == "scale":
            best = sorted(v["scored"], key=lambda x: -x["ratio"])[:3]
            print(t(f"Yazmadan önce bak ({k}): ", f"Look at these before writing ({k}): ") + "; ".join(show(x) for x in best))
    stop = [f"{k} ({v['n']} video{t('', 's')}, {times(v['ratio'])})" for k, v in g.items() if v["verdict"] == "stop"]
    if stop:
        print(t("Artık yapma: ", "Don't make more: ") + ", ".join(stop))
    print(t("Bu bir öneri; az videolu satırlar tahmindir ve hiçbir format izlenme garantisi vermez.",
            "This is a proposal; lines with few videos are guesses and no format guarantees views."))


def main():
    global LANG
    p = argparse.ArgumentParser(add_help=False)
    p.add_argument("--ledger", help="the ledger file (else SCENE_LEDGER, else ./results/ledger.jsonl)")
    p.add_argument("--lang", choices=["tr", "en"], default="tr", help="language of the output (default tr)")
    judged = argparse.ArgumentParser(add_help=False)
    judged.add_argument("--network", help="only this network")
    judged.add_argument("--channel", action="append", help="only this channel; give it again for several")
    judged.add_argument("--window", type=int, default=14, help="days before and after a post that make up its channel median")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("add", parents=[p], help="write one finished video into the ledger")
    s.add_argument("edit", nargs="?", help="its edit.json")
    s.add_argument("--id", help="default: the name of the Short's folder")
    for f in FIELDS:
        s.add_argument("--" + f, type=float if f == "length" else str)
    s.add_argument("--url", action="append", help="where it was posted; give it again for each network")
    s = sub.add_parser("import", parents=[p], help="read the numbers of published posts (CSV or JSON)")
    s.add_argument("file")
    s.add_argument("--network", help="for rows that don't say")
    s.add_argument("--channel", help="for rows that don't say")
    s.add_argument("--pulled", help="the day the numbers were read (default today)")
    s = sub.add_parser("report", parents=[p, judged], help="formats and topics against the channel median")
    s.add_argument("--out", help="also write it to this Markdown file")
    s = sub.add_parser("next", parents=[p, judged], help="what to make next")
    s.add_argument("--count", type=int, default=10)
    a = ap.parse_args()
    LANG = a.lang
    {"add": add, "import": import_posts, "report": report, "next": next_batch}[a.cmd](a, ledger_path(a.ledger))


if __name__ == "__main__":
    import _pyenv
    _pyenv.reexec()   # for UTF-8 on Windows; nothing here needs more than the standard library
    main()
