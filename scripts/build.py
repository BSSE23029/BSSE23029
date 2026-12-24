"""Rebuilds README.md and every card in assets/ from public GitHub data.

Run: GITHUB_TOKEN=... python3 scripts/build.py
"""
import collections
import datetime as dt
import glob
import hashlib
import json
import math
import os
import re
import time
import urllib.request
from html import escape

LOGIN = "BSSE23029"
TZ = dt.timezone(dt.timedelta(hours=5))
FONT = "font-family=\"ui-monospace,SFMono-Regular,Menlo,Consolas,'Liberation Mono',monospace\""
THEMES = {
    "dark": dict(bg="#161b22", ink="#e6edf3", mut="#9198a1", dot="#484f58", acc="#7ee787", bar="#2ea043", bd="#30363d", kw="#ff7b72", fn="#d2a8ff", num="#79c0ff",
                 sky=("#262c36", "#0e4429", "#006d32", "#26a641", "#39d353")),
    "light": dict(bg="#f6f8fa", ink="#1f2328", mut="#59636e", dot="#b7bfc8", acc="#1a7f37", bar="#2da44e", bd="#d1d9e0", kw="#cf222e", fn="#8250df", num="#0550ae",
                  sky=("#dfe4ea", "#aceebb", "#4ac26b", "#2da44e", "#116329")),
}
# Motion runs once on load, except the cursor, and is off for people who prefer reduced motion.
CSS = ("@keyframes on{from{opacity:0}}@keyframes wipe{from{transform:scaleX(1)}}@keyframes grow{from{transform:scaleY(0)}}@keyframes blink{50%{opacity:0}}"
       ".on{animation:on .01s both}.wipe{transform-box:fill-box;transform-origin:100% 50%;transform:scaleX(0);animation:wipe both}"
       ".grow{transform-box:fill-box;transform-origin:50% 100%;animation:grow .7s cubic-bezier(.2,.8,.2,1) both}.blink{animation:blink 1.1s steps(1) infinite}"
       "@media(prefers-reduced-motion:reduce){*{animation:none!important}}")
# Hand-written: words and facts about me that no API knows. Everything that can change by itself is fetched.
MOTTO = "Dreamed. Coded. Shipped."
FIRST_COMMIT = dt.date(2023, 10, 30)  # first commit on GitHub, in PF-Project_Real-Estate
LINE = "Low-level enough to understand memory, high-level enough to ship products,<br>curious enough to do both at once."
LINKS = [
    ("LinkedIn", "https://www.linkedin.com/in/mukarram-raza"),
    ("Email", "mailto:contact.raza.dev@gmail.com"),
    ("Google Scholar", "https://scholar.google.com/citations?user=0gtxh8EAAAAJ&hl=en"),
    ("Portfolio", "https://razadev.pages.dev"),
    ("Discord", "https://discord.com/users/764126578971246612"),  # mukarram.raza
]
MARKUP = {"HTML", "CSS"}  # not counted as languages
# What I build: (area, claim, always shown first, languages, tools). The rest of the tech is read from the repos.
CRAFT = [
    ("Systems", "Engines and protocols in", (), ("Go", "Rust", "C++", "C", "Assembly"), ()),
    ("Databases", "Schema to query in", ("SQL",), (), ("PostgreSQL", "MySQL", "MongoDB", "SQLite", "Redis")),
    ("Web", "Front to back in", (), ("TypeScript", "JavaScript"), ("React", "Node.js", "NestJS", "Next.js")),
    ("Mobile", "Screen to server in", (), (), ("Flutter", "React Native")),
    ("AI", "Models on real data with", (), ("Python", "Jupyter Notebook"), ("TensorFlow", "PyTorch", "LangChain")),
    ("Cloud", "Containers to serverless on", (), (), ("Docker", "AWS", "Kubernetes")),
]
# tool: (npm packages, root files, words in the repo name, description or Python requirements)
TOOLS = {
    "Flutter": ((), ("pubspec.yaml",), "flutter"), "React Native": (("react-native",), (), "react native"), "React": (("react",), (), "react(?! native)"), "Node.js": (("express", "@nestjs/core"), (), "node"),
    "NestJS": (("@nestjs/core",), (), "nestjs"), "Next.js": (("next",), (), "nextjs"),
    "Docker": ((), ("Dockerfile", "docker-compose.yml"), "docker"), "Kubernetes": ((), ("k8s",), "kubernetes|k8s"),
    "AWS": (("aws-sdk",), (), "aws"), "Redis": (("redis", "ioredis"), (), "redis"), "PostgreSQL": (("pg",), (), "postgres?|postgresql"),
    "MySQL": (("mysql", "mysql2"), (), "mysql"), "SQLite": (("sqlite3", "better-sqlite3"), (), "sqlite"),
    "MongoDB": (("mongodb", "mongoose"), (), "mongo(db)?"), "TensorFlow": ((), (), "tensorflow|keras"),
    "PyTorch": ((), (), "torch|pytorch"), "LangChain": ((), (), "langchain"),
}

def gql(query, **variables):
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        json.dumps({"query": query, "variables": variables}).encode(),
        {"Authorization": "Bearer " + os.environ["GITHUB_TOKEN"], "Content-Type": "application/json"},
    )
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=60) as res:
                body = json.load(res)
            break
        except OSError:
            if attempt == 3:
                raise
            time.sleep(2 ** attempt)
    if body.get("errors"):
        raise SystemExit(body["errors"])
    return body["data"]


HISTORY = "history(first:100,since:$s,author:{id:$id},after:$c){pageInfo{hasNextPage endCursor} nodes{authoredDate}}"


def fetch_repos(user_id, since):
    repos, cursor = [], None
    while True:
        page = gql("""query($l:String!,$id:ID!,$s:GitTimestamp!,$r:String,$c:String){user(login:$l){repositories(first:20,after:$r,privacy:PUBLIC,isFork:false,ownerAffiliations:OWNER){
          pageInfo{hasNextPage endCursor} nodes{name description primaryLanguage{name}
          root:object(expression:"HEAD:"){... on Tree{entries{name}}} pkg:object(expression:"HEAD:package.json"){... on Blob{text}} req:object(expression:"HEAD:requirements.txt"){... on Blob{text}}
          defaultBranchRef{target{... on Commit{%s}}}}}}}""" % HISTORY, l=LOGIN, id=user_id, s=since, r=cursor, c=None)["user"]["repositories"]
        repos += page["nodes"]
        cursor = page["pageInfo"]["endCursor"]
        if not page["pageInfo"]["hasNextPage"]:
            break
    for repo in repos:
        repo["times"] = []
        history = ((repo["defaultBranchRef"] or {}).get("target") or {}).get("history")
        while history:
            repo["times"] += [dt.datetime.fromisoformat(n["authoredDate"].replace("Z", "+00:00")).astimezone(TZ) for n in history["nodes"]]
            if not history["pageInfo"]["hasNextPage"]:
                break
            history = gql("query($l:String!,$n:String!,$id:ID!,$s:GitTimestamp!,$c:String){repository(owner:$l,name:$n){defaultBranchRef{target{... on Commit{%s}}}}}" % HISTORY,
                          l=LOGIN, n=repo["name"], id=user_id, s=since, c=history["pageInfo"]["endCursor"])["repository"]["defaultBranchRef"]["target"]["history"]
    return repos


def tools_in(repo):
    files = {e["name"] for e in (repo["root"] or {}).get("entries", [])}
    try:
        pkg = json.loads((repo["pkg"] or {}).get("text") or "{}")
    except ValueError:
        pkg = {}
    deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
    words = re.sub(r"[_-]", " ", f'{repo["name"]} {repo["description"] or ""} {(repo["req"] or {}).get("text") or ""}').lower()
    return {t for t, (npm, names, pattern) in TOOLS.items() if deps.keys() & set(npm) or files & set(names) or re.search(rf"\b({pattern})\b", words)}


def pick_craft(repos):
    out = []
    for area, claim, first, langs, tools in CRAFT:
        used = collections.Counter()
        for r in repos:
            lang = (r["primaryLanguage"] or {}).get("name")
            hits = (tools_in(r) & set(tools)) | ({lang} & set(langs))
            used.update(h.replace("Jupyter Notebook", "Python") for h in hits)
        tech = (list(first) + sorted(used, key=lambda k: (-used[k], k)))[:3]
        out.append((area, claim, ", ".join(tech)))
    return out


def fetch():
    user = gql("""query($l:String!){user(login:$l){id name bio createdAt
      contributionsCollection{contributionCalendar{totalContributions weeks{contributionDays{date contributionCount}}}}}}""", l=LOGIN)["user"]
    since = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=365)).strftime("%Y-%m-%dT%H:%M:%SZ")
    repos = fetch_repos(user["id"], since)
    calendar = user["contributionsCollection"]["contributionCalendar"]
    days = [(d["date"], d["contributionCount"]) for w in calendar["weeks"] for d in w["contributionDays"]]
    streak = longest = 0
    for _, n in days:
        streak = streak + 1 if n else 0
        longest = max(longest, streak)
    commits, counts, grid = collections.Counter(), collections.Counter(), [[0] * 24 for _ in range(7)]
    for r in repos:
        lang = (r["primaryLanguage"] or {}).get("name")
        if lang and lang not in MARKUP:
            commits[lang] += len(r["times"])
            counts[lang] += 1
        for t in r["times"]:
            grid[t.weekday()][t.hour] += 1
    return dict(name=user["name"] or LOGIN, role=user["bio"] or "Software Engineer", craft=pick_craft(repos),
                total=calendar["totalContributions"], active=sum(1 for _, n in days if n), longest=longest, best=max(n for _, n in days),
                days=days, grid=grid, langs=[(k, n, counts[k]) for k, n in commits.most_common(6)])


def text(x, y, s, fill, size=16, anchor="start", extra=""):
    return f'<text x="{x:.1f}" y="{y:.1f}" fill="{fill}" font-size="{size}" text-anchor="{anchor}" {extra}>{escape(str(s))}</text>'


def heading(x, y, width, s, c):
    start = x + len(s) * 9.9 + 12
    return text(x, y, s, c["ink"], extra='font-weight="700"') + f'<path d="M{start:.0f} {y-5}H{x+width}" stroke="{c["dot"]}"/>'


def leader(x, y, key, value, c, width):
    """Key on the left, value on the right, dots between. Sized for the widest common monospace font."""
    value = str(value)
    start, end = x + (len(key) + 2) * 9.9, x + width - (len(value) + 1) * 9.9
    dots = f'<path d="M{start:.0f} {y-1}H{end:.0f}" stroke="{c["dot"]}" stroke-width="2" stroke-linecap="round" stroke-dasharray="0 9.6"/>' if end > start else ""
    return text(x, y, key + ":", c["acc"]) + dots + text(x + width, y, value, c["ink"], anchor="end")


def languages(x, y, width, data, c):
    top = max(n for _, n, _ in data) or 1
    out = text(x + width - 44, y - 24, "commits", c["mut"], 12, "end") + text(x + width, y - 24, "repos", c["mut"], 12, "end")
    for i, (name, n, repos) in enumerate(data):
        yy = y + i * 24
        out += text(x, yy, name.replace(" Notebook", ""), c["ink"], 14) + f'<rect x="{x+92}" y="{yy-10}" width="{max(n/top*(width-172), 3):.1f}" height="11" rx="3" fill="{c["bar"]}"/>'
        out += text(x + width - 44, yy, n, c["ink"], 13, "end") + text(x + width, yy, repos, c["mut"], 13, "end")
    return out


def heatmap(x, y, width, grid, c):
    seen = sorted(n for row in grid for n in row if n)
    step, out = (width - 42) / 24, ""
    shade = [0.0, 0.3, 0.5, 0.75, 1.0]
    for r, row in enumerate(grid):
        out += text(x, y + r * 19 + 12, "Mon Tue Wed Thu Fri Sat Sun".split()[r], c["mut"], 13)
        for h, n in enumerate(row):
            level = 1 + sum(n > seen[int(len(seen) * q)] for q in (.4, .7, .9)) if n else 0
            fill = f'fill="{c["bar"]}" fill-opacity="{shade[level]}"' if n else f'fill="{c["dot"]}" fill-opacity=".22"'
            out += f'<rect x="{x+42+h*step:.1f}" y="{y+r*19}" width="{step-3:.1f}" height="16" rx="3" {fill}/>'
    for h in (0, 6, 12, 18, 23):
        out += text(x + 42 + h * step + (step - 3) / 2, y + 7 * 19 + 14, f"{h:02}", c["mut"], 13, "middle")
    return out


def card(height, label, body, c, width=1000):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" aria-label="{escape(label)}">'
            f'<rect x="1" y="1" width="{width-2}" height="{height-2}" rx="12" fill="{c["bg"]}" stroke="{c["bd"]}" stroke-width="1.5"/>'
            f'<style>{CSS}</style><g {FONT}>{body}</g></svg>\n')


def facts(d):
    return [(d["active"], "days active"), (d["longest"], "day streak"), (d["best"], "in one day")]


def skyline(x, y, days, c, week, day, peak, label_size=13):
    """The year as towers, one per day. week and day are the screen steps of the two ground axes."""
    top = max(n for _, n in days) or 1
    busy = sorted(n for _, n in days if n) or [1]
    marks = [busy[int(len(busy) * q)] for q in (.35, .65, .88)]
    out, last = "", None

    def point(w, d, h=0):
        return f"{x+w*week[0]+d*day[0]:.1f} {y+w*week[1]+d*day[1]-h:.1f}"

    def face(points, fill, shade=0):
        path = f'd="M{"L".join(points)}z"'
        return f'<path {path} fill="{fill}"/>' + (f'<path {path} fill-opacity="{shade}"/>' if shade else "")
    for i, (date, n) in enumerate(days):
        w, d = divmod(i, 7)
        w1, d1 = w + .86, d + .86
        color = c["sky"][1 + sum(n > m for m in marks)] if n else c["sky"][0]
        h = 3 + math.sqrt(n / top) * peak if n else 0
        roof = face([point(w, d, h), point(w1, d, h), point(w1, d1, h), point(w, d1, h)], color)
        if n:
            left = face([point(w, d1, h), point(w1, d1, h), point(w1, d1), point(w, d1)], color, .18)
            right = face([point(w1, d, h), point(w1, d1, h), point(w1, d1), point(w1, d)], color, .38)
            out += f'<g class="grow" style="animation-delay:{w*.028+d*.015:.2f}s">{left}{right}{roof}</g>'
        else:
            out += roof
        if d == 0:
            month = date[5:7]
            if last and month != last and w < 51 and (label_size > 12 or int(month) % 2):
                lx, ly = point(w, 7.9).split()
                out += text(float(lx), float(ly) + 12, dt.date.fromisoformat(date).strftime("%b"), c["mut"], label_size)
            last = month
    return out


def activity(d, c):
    bold = 'font-weight="700"'
    out = heading(40, 46, 920, "The past year", c) + skyline(108, 196, d["days"], c, (15.4, 2.5), (-7, 6.6), 128)
    out += text(40, 104, f'{d["total"]:,}', c["ink"], 46, extra=bold) + text(42, 128, "contributions", c["mut"], 15)
    for i, (value, label) in enumerate(facts(d)):
        out += text(250 + i * 130, 104, value, c["acc"], 28, extra=bold) + text(250 + i * 130, 128, label, c["mut"], 14)
    out += heading(40, 440, 290, "Public languages", c) + languages(40, 486, 290, d["langs"], c)
    out += heading(370, 440, 590, "When I commit (public repos)", c) + heatmap(370, 462, 590, d["grid"], c)
    label = f'{d["total"]} contributions in the past year. Commits by language: ' + ", ".join(f"{k} {n}" for k, n, _ in d["langs"])
    return card(630, label, out, c)


def sql(line, c):
    """Splits a line of SQL into (words, color) parts."""
    return [(w, c["kw"] if w in ("SELECT", "FROM") else c["fn"] if w == "count" else c["ink"]) for w in re.findall(r"SELECT|FROM|count(?=\()|(?:(?!SELECT|FROM|count\().)+", line)]


class Session:
    """Lays out a psql session and times it so the queries type themselves."""

    def __init__(self, c, size, advance):
        self.c, self.size, self.advance, self.t, self.out = c, size, advance, .4, ""

    def type(self, x, y, line):
        n = len(line)
        spans = "".join(f'<tspan fill="{color}">{escape(words)}</tspan>' for words, color in sql(line, self.c))
        self.out += f'<text x="{x}" y="{y}" font-size="{self.size}" xml:space="preserve">{spans}</text>'
        self.out += (f'<rect class="wipe" x="{x-1}" y="{y-self.size+1}" width="{n*self.advance+6:.0f}" height="{self.size+4}" fill="{self.c["bg"]}" '
                     f'style="animation-duration:{n*.055:.2f}s;animation-delay:{self.t:.2f}s;animation-timing-function:steps({n})"/>')
        self.t += n * .055 + .12

    def show(self, body, pause=.09):
        self.out += f'<g class="on" style="animation-delay:{self.t:.2f}s">{body}</g>'
        self.t += pause

    def prompt(self, x, y):
        self.show(text(x, y, "raza=#", self.c["acc"], self.size, extra='font-weight="700"'), .25)


def art(c, x=40):
    bold, y, s = 'font-weight="700"', 46, Session(c, 16, 9.8)
    session = [(("SELECT motto", "FROM me;"), [" motto", "----------", *MOTTO.split(), "(3 rows)"]),
               (("SELECT count(bugs)", "FROM prod;"), [" count", "-------", "0", "(1 row, on Fridays)"]),
               (("SELECT sleep", "FROM week;"), ["(0 rows)"])]
    for query, result in session:
        s.prompt(x, y)
        for line in query:
            s.type(x + 74, y, line)
            y += 22
        s.t += .25
        for line in result:
            if line in MOTTO.split():
                s.show(text(x + 10, y, line, c["ink"], 18, extra=bold), .28)
            elif line == "0":
                s.show(text(x + 39, y, line, c["num"], 18, extra=bold), .28)
            else:
                s.show(text(x + (10 if line[0] == " " else 0), y, line.strip(), c["mut"]))
            y += 24
        y += 14
        s.t += .45
    s.prompt(x, y)
    s.show(f'<rect class="blink" x="{x+76}" y="{y-14}" width="10" height="18" fill="{c["acc"]}"/>')
    return s.out


def uptime(today):
    """Years, months and days since the first commit."""
    months = (today.year - FIRST_COMMIT.year) * 12 + today.month - FIRST_COMMIT.month
    def anniversary(n):
        y, m = divmod(FIRST_COMMIT.month - 1 + n, 12)
        last = (dt.date(FIRST_COMMIT.year + y + (m == 11), (m + 1) % 12 + 1, 1) - dt.timedelta(days=1)).day
        return dt.date(FIRST_COMMIT.year + y, m + 1, min(FIRST_COMMIT.day, last))
    if anniversary(months) > today:
        months -= 1
    parts = [(months // 12, "year"), (months % 12, "month"), ((today - anniversary(months)).days, "day")]
    return ", ".join(f"{n} {unit}{'' if n == 1 else 's'}" for n, unit in parts)


def about(d):
    return [("Role", d["role"]), ("Focus", "Learning systems, backend and ML"), ("OS", "macOS, Linux"),
            ("Uptime", uptime(dt.datetime.now(TZ).date())), ("IDE", " ".join(["VS Code", d["vscode"]]).strip()),
            ("Hobbies.Software", "Losing to my own chess engine")]


def profile(d, c):
    x, out = 365, art(c)
    out += heading(x, 46, 595, d["name"], c)
    for i, (k, v) in enumerate(about(d)):
        out += leader(x, 77 + i * 30, k, v, c, 595)
    out += heading(x, 277, 595, "What I build", c)
    for i, (area, claim, tech) in enumerate(d["craft"]):
        out += leader(x, 308 + i * 30, area, f"{claim} {tech}", c, 595).replace(f"{tech}</text>", f'<tspan fill="{c["num"]}">{tech}</tspan></text>')
    return card(514, d["name"], out, c)


# Phone cards: 360 wide with 13px type, so nothing shrinks on a small screen.
def phone_heading(y, s, c):
    return text(16, y, s, c["ink"], 15, extra='font-weight="700"') + f'<path d="M{26+len(s)*9.3:.0f} {y-5}H344" stroke="{c["dot"]}"/>'


def phone_leader(y, key, value, c):
    value = str(value)
    start, end = 16 + (len(key) + 2) * 8, 344 - (len(value) + 1) * 8
    dots = f'<path d="M{start} {y-1}H{end}" stroke="{c["dot"]}" stroke-width="2" stroke-linecap="round" stroke-dasharray="0 8"/>' if end > start else ""
    return text(16, y, key + ":", c["acc"], 13) + dots + text(344, y, value, c["ink"], 13, "end")


def phone_profile(d, c):
    bold = 'font-weight="700"'
    s = Session(c, 14, 8.6)
    s.prompt(16, 34)
    s.type(74, 34, "SELECT motto FROM me;")
    for i, word in enumerate(MOTTO.split()):
        s.show(text(16 + i * 92, 60, word, c["ink"], 15, extra=bold), .28)
    s.show(text(16, 82, "(1 row)", c["mut"], 13), .45)
    s.prompt(16, 114)
    s.type(74, 114, "SELECT count(bugs) FROM prod;")
    s.show(text(16, 140, "0", c["num"], 15, extra=bold), .28)
    s.show(text(16, 162, "(1 row, on Fridays)", c["mut"], 13), .45)
    s.prompt(16, 194)
    s.type(74, 194, "SELECT sleep FROM week;")
    s.show(text(16, 218, "(0 rows)", c["mut"], 13))
    out = s.out
    y = 256
    out += phone_heading(y, d["name"], c)
    for k, v in about(d):
        y += 22
        out += phone_leader(y, k.split(".")[0], v, c)
    y += 36
    out += phone_heading(y, "What I build", c)
    for area, _, tech in d["craft"]:
        y += 22
        out += phone_leader(y, area, tech, c).replace(f'fill="{c["ink"]}"', f'fill="{c["num"]}"')
    return card(y + 22, d["name"], out, c, 360)


def phone_activity(d, c):
    bold = 'font-weight="700"'
    out = phone_heading(34, "The past year", c)
    out += text(16, 78, f'{d["total"]:,}', c["ink"], 34, extra=bold) + text(16, 98, "contributions", c["mut"], 13)
    for i, (value, label) in enumerate(facts(d)):
        out += text(16 + i * 112, 132, value, c["acc"], 22, extra=bold) + text(16 + i * 112, 150, label, c["mut"], 13)
    out += skyline(42, 206, d["days"], c, (5.55, 1.0), (-3.4, 3.6), 62, 12)
    out += phone_heading(326, "Public languages", c) + languages(16, 372, 328, d["langs"], c)
    y = 372 + len(d["langs"]) * 24 + 14
    out += phone_heading(y, "When I commit (public)", c) + heatmap(16, y + 16, 328, d["grid"], c)
    return card(y + 184, f'{d["total"]:,} contributions in the past year', out, c, 360)


def readme(d):
    def picture(kind, alt):
        return (f'<p align="center"><picture>\n'
                f'  <source media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="assets/{kind}-phone-dark.svg">\n'
                f'  <source media="(max-width: 600px)" srcset="assets/{kind}-phone-light.svg">\n'
                f'  <source media="(prefers-color-scheme: dark)" srcset="assets/{kind}-dark.svg">\n'
                f'  <img src="assets/{kind}-light.svg" alt="{escape(alt)}" width="100%">\n</picture></p>\n')
    def row(items):
        return " \u00b7\n  ".join(f'<a href="{escape(url)}">{escape(label)}</a>' for label, url in items)
    alt = ". ".join([d["name"]] + [f"{k}: {v}" for k, v in about(d)] + ["I build: " + "; ".join(f"{k}, {claim} {tech}" for k, claim, tech in d["craft"])])
    return "\n".join([
        "<!-- Generated by scripts/build.py. Edit that file, not this one. -->",
        picture("profile", alt),
        f'<p align="center">\n  <b>Find me:</b>\n  {row(LINKS)}\n</p>\n',
        f'<p align="center"><i>{LINE}</i></p>\n',
        picture("activity", f'{d["total"]:,} GitHub contributions in the past year, by week, language and hour'),
    ])


def fetch_vscode():
    """Latest stable VS Code version, which auto-update keeps installed."""
    try:
        with urllib.request.urlopen("https://update.code.visualstudio.com/api/releases/stable", timeout=15) as res:
            version = json.load(res)[0]
        return version if re.fullmatch(r"[\d.]+", version) else ""
    except (OSError, ValueError, LookupError, TypeError):
        return ""


if __name__ == "__main__":
    # Everything is fetched before anything is written, so a failed run keeps the old cards.
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
    data = fetch()
    data["vscode"] = fetch_vscode()
    page, files = readme(data), {}
    for name, colors in THEMES.items():
        for kind, draw in {"profile": profile, "activity": activity, "profile-phone": phone_profile, "activity-phone": phone_activity}.items():
            body = draw(data, colors)
            # GitHub caches images by address and ignores ?v=, so a changed card gets a new file name.
            path = f"assets/{kind}-{name}.{hashlib.sha256(body.encode()).hexdigest()[:8]}.svg"
            files[path] = body
            page = page.replace(f"assets/{kind}-{name}.svg", path)
    # GitHub can serve an older copy of the page for a while, so the cards of the last five versions stay.
    versions_path = os.path.join(root, "assets", "versions.json")
    with open(versions_path, encoding="utf-8") as f:
        versions = json.load(f)
    if versions[:1] != [sorted(files)]:
        versions = [sorted(files)] + versions[:4]
    files["README.md"] = page
    files["assets/versions.json"] = json.dumps(versions, indent=1) + "\n"
    for path, body in files.items():
        with open(os.path.join(root, path), "w", encoding="utf-8") as f:
            f.write(body)
    kept = {path for version in versions for path in version}
    for old in glob.glob(os.path.join(root, "assets", "*.svg")):
        if "assets/" + os.path.basename(old) not in kept:
            os.remove(old)
    print(json.dumps({"craft": data["craft"]}, indent=1))
