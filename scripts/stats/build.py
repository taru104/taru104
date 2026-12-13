#!/usr/bin/env python3
"""Build the GitHub stats card for the profile README (Python standard library only).

Shows the last 12 months of contributions as a calendar, a few numbers and the top languages.

  python3 scripts/stats/build.py --login taru104 --out dist     # live data (needs GITHUB_TOKEN)
  python3 scripts/stats/build.py --data data.json --out dist    # from saved data (same shape as --dump)

Writes stats-dark.svg and stats-light.svg into --out.
"""
import argparse
import datetime as dt
import json
import math
import os
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, "glyphs.json"), encoding="utf-8") as _fh:
    ATLAS = json.load(_fh)

W, H = 1200, 420
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
LEVELS = (0.30, 0.52, 0.76, 1.0)          # accent opacity for activity levels 1-4

THEMES = {
    "dark": dict(bg0="#0a0f1d", bg1="#111a2f", border="#1f2a40", name="#f1f5f9", sub="#93a1b8",
                 muted="#7384a1", accent="#22d3ee", cell0="#1a2336"),
    "light": dict(bg0="#ffffff", bg1="#f4f6fa", border="#dde3ec", name="#0f172a", sub="#475569",
                  muted="#7b8798", accent="#0891b2", cell0="#e3e8ef"),
}

QUERY = """query($login: String!) {
  user(login: $login) {
    contributionsCollection {
      totalCommitContributions
      contributionCalendar { totalContributions weeks { contributionDays { date contributionCount } } }
    }
    repositories(ownerAffiliations: OWNER, privacy: PUBLIC, isFork: false, first: 100) {
      nodes { languages(first: 10, orderBy: {field: SIZE, direction: DESC}) { edges { size node { name color } } } }
    }
  }
}"""


# ----------------------------------------------------------------------------- data
def fetch(login, token):
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": QUERY, "variables": {"login": login}}).encode(),
        headers={"Authorization": f"bearer {token}", "Content-Type": "application/json", "User-Agent": "profile-stats"})
    with urllib.request.urlopen(req, timeout=30) as r:
        res = json.load(r)
    if res.get("errors") or not (res.get("data") or {}).get("user"):
        raise SystemExit(f"GitHub API error: {res.get('errors') or res}")
    u = res["data"]["user"]
    cc = u["contributionsCollection"]
    days = [dict(date=d["date"], count=d["contributionCount"])
            for w in cc["contributionCalendar"]["weeks"] for d in w["contributionDays"]]
    langs = {}
    for repo in u["repositories"]["nodes"]:
        for e in repo["languages"]["edges"]:
            name = e["node"]["name"]
            langs.setdefault(name, [0, e["node"]["color"] or "#8b949e"])
            langs[name][0] += e["size"]
    languages = [dict(name=n, size=s, color=c) for n, (s, c) in sorted(langs.items(), key=lambda kv: -kv[1][0])]
    return dict(days=days, total=cc["contributionCalendar"]["totalContributions"],
                commits=cc["totalCommitContributions"], languages=languages)


def summarize(data):
    days = sorted(data["days"], key=lambda d: d["date"])
    for d in days:
        d["d"] = dt.date.fromisoformat(d["date"])
    first_sunday = days[0]["d"] - dt.timedelta(days=(days[0]["d"].weekday() + 1) % 7)
    for d in days:
        d["wd"] = (d["d"].weekday() + 1) % 7          # Sunday = 0, like the GitHub calendar
        d["wk"] = (d["d"] - first_sunday).days // 7
    active = [d for d in days if d["count"] > 0]
    longest = run = 0
    prev = None
    for d in days:
        if d["count"] > 0:
            run = run + 1 if prev is not None and (d["d"] - prev).days == 1 and run else 1
            longest = max(longest, run)
            prev = d["d"]
        else:
            run, prev = 0, None
    busiest = max(days, key=lambda d: (d["count"], d["date"])) if active else None
    total = data.get("total")
    total = sum(d["count"] for d in days) if total is None else total
    langs = [l for l in data.get("languages", []) if l["size"] > 0]
    size_sum = sum(l["size"] for l in langs) or 1
    for l in langs:
        l["pct"] = 100.0 * l["size"] / size_sum
    return dict(days=days, active=active, longest=longest, busiest=busiest, total=total,
                commits=data.get("commits"), languages=langs, weeks=days[-1]["wk"] + 1)


# ----------------------------------------------------------------------------- text
def fmt(v):
    s = f"{v:.1f}"
    s = s[:-2] if s.endswith(".0") else s
    return "0" if s == "-0" else s


class Font:
    def __init__(self, key, used):
        f = ATLAS[key]
        self.key, self.upm, self.g, self.kern, self.used = key, f["upm"], f["glyphs"], f.get("kern", {}), used

    def _glyph(self, ch):
        return self.g.get(ch) or self.g.get("?") or {"a": self.upm // 2, "d": ""}

    def width(self, text, size, tracking=0.0):
        s, w, prev = size / self.upm, 0.0, None
        for ch in text:
            if prev:
                w += self.kern.get(prev + ch, 0) * s
            w += self._glyph(ch)["a"] * s + tracking
            prev = ch
        return w - tracking if text else 0.0

    def text(self, text, x, y, size, fill, tracking=0.0, anchor="start", cls=None):
        w = self.width(text, size, tracking)
        x -= w / 2 if anchor == "middle" else (w if anchor == "end" else 0)
        s, ux, prev, parts = size / self.upm, 0.0, None, []
        for ch in text:
            if prev:
                ux += self.kern.get(prev + ch, 0)
            g = self._glyph(ch)
            if g["d"]:
                self.used.add((self.key, ch))
                parts.append(f'<use href="#{self.key}-{ord(ch):x}" x="{ux:.0f}"/>')
            ux += g["a"] + tracking / s
            prev = ch
        c = f' class="{cls}"' if cls else ""
        return (f'<g{c} fill="{fill}" transform="translate({fmt(x)} {fmt(y)}) scale({s:.5f} {-s:.5f})">'
                f'{"".join(parts)}</g>'), w


def glyph_defs(used):
    return "".join(f'<path id="{k}-{ord(ch):x}" d="{ATLAS[k]["glyphs"][ch]["d"]}"/>' for k, ch in sorted(used))


# ----------------------------------------------------------------------------- render
def render(S, theme, today):
    c = THEMES[theme]
    used = set()
    mono4, mono5, grot = (Font(k, used) for k in ("mono4", "mono5", "grot7"))
    o = []

    # card
    o.append(f'<rect x=".75" y=".75" width="{W - 1.5}" height="{H - 1.5}" rx="23.25" fill="url(#bg)" stroke="{c["border"]}" stroke-width="1.5"/>')

    # title row
    word = "contribution" if S["total"] == 1 else "contributions"
    s, w = grot.text(f"{S['total']:,} {word}", 64, 88, 34, c["name"], tracking=0.3)
    o.append(s)
    s, _ = mono5.text("in the last year", 64 + w + 12, 88, 16, c["sub"], tracking=0.4)
    o.append(s)
    s, _ = mono4.text(f"updated {today.isoformat()}", W - 64, 88, 12.5, c["muted"], anchor="end")
    o.append(s)

    # contribution calendar
    gx0, gx1, gy0, cs = 112, 1136, 152, 15.2
    pitch = min(19.6, (gx1 - gx0 - cs) / max(1, S["weeks"] - 1))
    cmax = max([d["count"] for d in S["days"]] + [1])

    def level(n):
        return 0 if n <= 0 else min(4, max(1, math.ceil(4 * math.sqrt(n / cmax))))

    def square(x, y, lv, size=cs):
        if lv == 0:
            return f'<rect x="{fmt(x)}" y="{fmt(y)}" width="{fmt(size)}" height="{fmt(size)}" rx="3.5" fill="{c["cell0"]}"/>'
        return (f'<rect x="{fmt(x)}" y="{fmt(y)}" width="{fmt(size)}" height="{fmt(size)}" rx="3.5" fill="{c["accent"]}" '
                f'fill-opacity="{LEVELS[lv - 1]}"/>')

    for d in S["days"]:
        o.append(square(gx0 + d["wk"] * pitch, gy0 + d["wd"] * pitch, level(d["count"])))
    seen = -10
    for d in S["days"]:
        if (d["d"].day <= 7 and d["wd"] == 0) or (d is S["days"][0] and d["d"].day <= 14):
            if d["wk"] - seen >= 3 and gx0 + d["wk"] * pitch < gx1 - 24:
                s, _ = mono5.text(MONTHS[d["d"].month - 1], gx0 + d["wk"] * pitch, gy0 - 12, 13.5, c["muted"])
                o.append(s)
                seen = d["wk"]
    for wd, name in ((1, "Mon"), (3, "Wed"), (5, "Fri")):
        s, _ = mono5.text(name, 64, gy0 + wd * pitch + cs / 2 + 4.5, 13, c["muted"])
        o.append(s)

    # less / more legend, right under the calendar
    lw = 11
    s, mw = mono4.text("more", gx1, 310, 12, c["muted"], anchor="end")
    o.append(s)
    x = gx1 - mw - 8 - 5 * (lw + 4) + 4
    s, _ = mono4.text("less", x - 8, 310, 12, c["muted"], anchor="end")
    o.append(s)
    for lv in range(5):
        o.append(square(x + lv * (lw + 4), 300, lv, lw))

    # numbers
    blocks = []
    if S["commits"] is not None:
        blocks.append(("COMMITS", f"{S['commits']:,}", ""))
    blocks.append(("ACTIVE DAYS", f"{len(S['active']):,}", ""))
    blocks.append(("LONGEST STREAK", f"{S['longest']}", "day" if S["longest"] == 1 else "days"))
    if S["busiest"]:
        b = S["busiest"]["d"]
        blocks.append(("BUSIEST DAY", f"{S['busiest']['count']}", f"on {MONTHS[b.month - 1]} {b.day}"))
    x = 64
    for label, value, unit in blocks:
        s, _ = mono5.text(label, x + 2, 346, 13, c["muted"], tracking=2)
        o.append(s)
        s, w = grot.text(value, x, 386, 34, c["name"], tracking=0.3)
        o.append(s)
        if unit:
            s, _ = mono4.text(unit, x + w + 7, 386, 15, c["sub"])
            o.append(s)
        x += 158

    # languages
    LX, LW = 724, 412
    s, _ = mono5.text("TOP LANGUAGES", LX + 1, 346, 13, c["muted"], tracking=2)
    o.append(s)
    langs = S["languages"][:4]
    other = 100.0 - sum(l["pct"] for l in langs)
    o.append(f'<clipPath id="bar"><rect x="{LX}" y="358" width="{LW}" height="9" rx="4.5"/></clipPath>')
    o.append(f'<rect x="{LX}" y="358" width="{LW}" height="9" rx="4.5" fill="{c["cell0"]}"/>')
    o.append('<g clip-path="url(#bar)">')
    bx = LX
    for l in langs:
        bw = max(3.0, LW * l["pct"] / 100)
        o.append(f'<rect x="{fmt(bx)}" y="358" width="{fmt(bw + 1)}" height="9" fill="{l["color"]}"/>')
        bx += bw + 1.5
    o.append("</g>")

    def pct(v):
        return "<0.1%" if v < 0.1 else f"{v:.1f}%"

    items = [(l["name"], l["color"], pct(l["pct"])) for l in langs]
    if other >= 0.1 and len(S["languages"]) > 4:
        items.append(("Other", c["muted"], pct(other)))
    widths = []
    while items:
        widths = [16 + mono4.width(f"{n} {p}", 14, 0.2) for n, _, p in items]
        if sum(widths) + 18 * (len(items) - 1) <= LW:
            break
        items.pop()
    lx = LX
    for (n, col, p), wdt in zip(items, widths):
        o.append(f'<circle cx="{fmt(lx + 5)}" cy="386" r="5" fill="{col}"/>')
        s, _ = mono4.text(n, lx + 16, 391, 14, c["sub"], tracking=0.2)
        o.append(s)
        s, _ = mono4.text(p, lx + 16 + mono4.width(n + " ", 14, 0.2), 391, 14, c["muted"], tracking=0.2)
        o.append(s)
        lx += wdt + 18

    defs = (f'<linearGradient id="bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{c["bg0"]}"/>'
            f'<stop offset="1" stop-color="{c["bg1"]}"/></linearGradient>' + glyph_defs(used))
    head = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" aria-labelledby="t d">'
            f'<title id="t">GitHub activity of the last 12 months</title>'
            f'<desc id="d">{S["total"]} contributions, {len(S["active"])} active days, longest streak {S["longest"]} days.</desc>')
    return head + f"<defs>{defs}</defs>" + "".join(o) + "</svg>"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--login", default=os.environ.get("GITHUB_REPOSITORY_OWNER"))
    ap.add_argument("--data", help="read data from this JSON file instead of the GitHub API")
    ap.add_argument("--dump", help="also save the fetched data to this JSON file")
    ap.add_argument("--out", default="dist")
    ap.add_argument("--today", help="date to print as 'updated' (default: today in Japan time)")
    a = ap.parse_args()
    if a.data:
        with open(a.data, encoding="utf-8") as fh:
            data = json.load(fh)
    else:
        token = os.environ.get("GITHUB_TOKEN")
        if not (token and a.login):
            raise SystemExit("GITHUB_TOKEN and --login are needed (or use --data)")
        data = fetch(a.login, token)
        if a.dump:
            with open(a.dump, "w", encoding="utf-8") as fh:
                json.dump(data, fh, ensure_ascii=False, indent=1)
    today = dt.date.fromisoformat(a.today) if a.today else (dt.datetime.now(dt.timezone.utc) + dt.timedelta(hours=9)).date()
    S = summarize(data)
    os.makedirs(a.out, exist_ok=True)
    for theme in THEMES:
        path = os.path.join(a.out, f"stats-{theme}.svg")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(render(S, theme, today))
        print("wrote", path, os.path.getsize(path), "bytes")
    print(f"total={S['total']} active_days={len(S['active'])} longest={S['longest']} commits={S['commits']}")


if __name__ == "__main__":
    main()
