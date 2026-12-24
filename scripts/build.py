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
import random
import re
import time
import urllib.request
from html import escape

LOGIN = "BSSE23029"
TZ = dt.timezone(dt.timedelta(hours=5))
FONT = "font-family=\"ui-monospace,SFMono-Regular,Menlo,Consolas,'Liberation Mono',monospace\""
THEMES = {
    "dark": dict(bg="#161b22", ink="#e6edf3", mut="#9198a1", dot="#484f58", acc="#7ee787", bar="#2ea043", bd="#30363d", kw="#ff7b72", fn="#d2a8ff", num="#79c0ff",
                 sky=("#262c36", "#0e4429", "#006d32", "#26a641", "#39d353"), glow="#f2ffe9", shade=(.32, .52), moon="#e6edd8"),
    "light": dict(bg="#f6f8fa", ink="#1f2328", mut="#59636e", dot="#b7bfc8", acc="#1a7f37", bar="#2da44e", bd="#d1d9e0", kw="#cf222e", fn="#8250df", num="#0550ae",
                  sky=("#dfe4ea", "#aceebb", "#4ac26b", "#2da44e", "#116329"), glow="#f4fff2", shade=(.18, .38), moon="#9aa4af"),
}
# Motion runs once on load, except the cursor, and is off for people who prefer reduced motion.
CSS = ("@keyframes on{from{opacity:0}}@keyframes wipe{from{transform:scaleX(1)}}@keyframes grow{from{transform:scaleY(0)}}@keyframes blink{50%{opacity:0}}"
       ".on{animation:on .01s both}.wipe{transform-box:fill-box;transform-origin:100% 50%;transform:scaleX(0);animation:wipe both}"
       ".grow{transform-box:fill-box;transform-origin:50% 100%;animation:grow .7s cubic-bezier(.2,.8,.2,1) both}.blink{animation:blink 1.1s steps(1) infinite}"
       "@keyframes off{from{opacity:1}}.off{opacity:0;animation:off .01s both}"
       ".twinkle{animation:twinkle 4s ease-in-out infinite}@keyframes twinkle{50%{opacity:.15}}"
       "@media(prefers-reduced-motion:reduce){*{animation:none!important}}")
# Hand-written: words and facts about me that no API knows. Everything that can change by itself is fetched.
MOTTO = "Dreamed. Coded. Shipped."
FIRST_COMMIT = dt.date(2023, 10, 30)  # first commit on GitHub, in PF-Project_Real-Estate
LINE = "Low-level enough to understand memory, high-level enough to ship products,<br>curious enough to do both at once."
LINKS = [
    ("LinkedIn", "https://www.linkedin.com/in/mukarram-raza"),
    ("Email", "mailto:contact.raza.dev@gmail.com"),
    ("Google Scholar", "https://scholar.google.com/citations?user=0gtxh8EAAAAJ&hl=en"),
    ("ORCID", "https://orcid.org/0009-0004-1955-8458"),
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
    """Query rows with bars made of terminal blocks."""
    top, blocks, out = max(n for _, n, _ in data) or 1, int((width - 178) // 9), text(x + width - 42, y - 20, "commits", c["mut"], 12, "end") + text(x + width, y - 20, "repos", c["mut"], 12, "end")
    for i, (name, n, repos) in enumerate(data):
        yy, full = y + i * 22, max(round(n / top * blocks), 1)
        out += text(x, yy, name.replace(" Notebook", ""), c["ink"], 14) + text(x + width - 42, yy, n, c["ink"], 14, "end") + text(x + width, yy, repos, c["mut"], 14, "end")
        out += f'<path d="M{x+98} {yy-5}h{full*9-1.5}" stroke="{c["bar"]}" stroke-width="12" stroke-dasharray="7.5 1.5"/>'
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
            out += f'<rect x="{x+42+h*step:.1f}" y="{y+r*19}" width="{step-3:.1f}" height="16" {fill}/>'
    for h in (0, 6, 12, 18, 23):
        out += text(x + 42 + h * step + (step - 3) / 2, y + 7 * 19 + 14, f"{h:02}", c["mut"], 13, "middle")
    return out


def card(height, label, body, c, width=1000):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" aria-label="{escape(label)}">'
            f'<rect x="1" y="1" width="{width-2}" height="{height-2}" rx="12" fill="{c["bg"]}" stroke="{c["bd"]}" stroke-width="1.5"/>'
            f'<style>{CSS}</style><g {FONT}>{body}</g></svg>\n')


def facts(d):
    return [(d["active"], "days active"), (d["longest"], "day streak"), (d["best"], "in one day")]


def night(c, box, moon, pixel, busy, count):
    """Stars typed as characters and a moon made of terminal blocks. busy(x, y) says where not to put a star."""
    r, out, (x0, y0, x1, y1), (mx, my) = random.Random(11), "", box, moon
    for row in range(11):
        cells = [k for k in range(11) if math.hypot(k - 5, row - 5) < 5.4 and math.hypot(k - 2.2, row - 3.4) > 4.7]
        if cells:
            out += f'<rect x="{mx+cells[0]*pixel}" y="{my+row*pixel}" width="{len(cells)*pixel}" height="{pixel}" shape-rendering="crispEdges" fill="{c["moon"]}"/>'
    stars = []
    while count:
        x, y = r.uniform(x0, x1), r.uniform(y0, y1)
        if busy(x, y) or (mx - 14 < x < mx + pixel * 11 + 8 and my - 8 < y < my + pixel * 11 + 14) or any(math.hypot(x - a, y - b) < 26 for a, b in stars):
            continue
        stars.append((x, y))
        twinkle = f'class="twinkle" style="animation-delay:-{count%7*.6:.1f}s"' if count % 3 == 0 else ""
        out += text(round(x), round(y), r.choice("...+*"), c["mut"], 12, extra=twinkle)
        count -= 1
    return out


def skyline(x, y, days, c, week, day, peak, label_size=13, start=0):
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

    def windows(w, d, h, date):
        """Two columns of windows on the front of a tower, most of them lit."""
        r, path, step = random.Random(date), "", week[0] * .44
        for row in range(int((h - step * .5) / step)):
            for a in (.14, .49):
                if r.random() < .68:
                    wx, wy = map(float, point(w + a, d, h - step * .6 - row * step).split())
                    path += f"M{wx:.1f} {wy:.1f}l{week[0]*.21:.1f} {week[1]*.21:.1f}v{step*.55:.1f}l{-week[0]*.21:.1f} {-week[1]*.21:.1f}z"
        return f'<path d="{path}" fill="{c["glow"]}" fill-opacity=".9"/>' if path else ""
    for i, (date, n) in enumerate(days):
        w, d = divmod(i, 7)
        w1, d1 = w + .86, d + .86
        color = c["sky"][1 + sum(n > m for m in marks)] if n else c["sky"][0]
        h = 3 + math.sqrt(n / top) * peak if n else 0
        roof = face([point(w, d, h), point(w1, d, h), point(w1, d1, h), point(w, d1, h)], color)
        if n:
            left = face([point(w, d1, h), point(w1, d1, h), point(w1, d1), point(w, d1)], color, c["shade"][0]) + windows(w, d1, h, date)
            right = face([point(w1, d, h), point(w1, d1, h), point(w1, d1), point(w1, d)], color, c["shade"][1])
            out += f'<g class="grow" style="animation-delay:{start+w*.028+d*.015:.2f}s">{left}{right}{roof}</g>'
        else:
            out += roof
        if d == 0:
            month = date[5:7]
            if last and month != last and w < 51 and (label_size > 12 or int(month) % 2):
                lx, ly = point(w, 7.9).split()
                out += text(float(lx), float(ly) + 12, dt.date.fromisoformat(date).strftime("%b"), c["mut"], label_size)
            last = month
    return out


def result(s, x, y, d, columns, sizes, gap):
    """One psql result row: headers, a dashed rule, then the numbers."""
    c, bold = s.c, 'font-weight="700"'
    rows = [(f'{d["total"]:,}', "contributions")] + facts(d)
    end = columns[-1] + len(rows[-1][1]) * sizes[0] * .61
    head = f'<path d="M{x} {y+11}H{end:.0f}" stroke="{c["mut"]}" stroke-dasharray="{sizes[0]*.5:.1f} {sizes[0]*.12:.1f}"/>'
    head += "".join(text(at, y, label, c["mut"], sizes[0]) for at, (_, label) in zip(columns, rows))
    head += "".join(f'<path d="M{at-gap} {y-12}V{y+gap*.6+sizes[1]:.0f}" stroke="{c["dot"]}"/>' for at in columns[1:])
    s.show(head, .15)
    for i, (at, (value, _)) in enumerate(zip(columns, rows)):
        s.show(text(at, y + 14 + sizes[1], value, c["acc"] if i else c["ink"], sizes[1], extra=bold), .12)


def activity(d, c):
    s = Session(c, 16, 9.8, .03)
    s.prompt(40, 46)
    s.type(114, 46, "SELECT * FROM past_year;")
    result(s, 40, 76, d, (48, 212, 356, 490), (15, 34), 16)
    s.show(text(40, 154, "(1 row)", c["mut"], 15))
    grow = s.t
    back = lambda x, y: (x < 640 and y < 172) or y > 222 + (x - 108) / 15.4 * 2.5
    sky = night(c, (44, 40, 950, 380), (888, 32), 5, back, 44) + skyline(108, 236, d["days"], c, (15.4, 2.5), (-7, 6.6), 124, 13, grow)
    s.t += 1.6
    for x, line, source, body, foot in ((40, "SELECT languages", "FROM public.repos;", languages(40, 522, 290, d["langs"], c), f'({len(d["langs"])} rows)'),
                                (370, "SELECT hours", "FROM public.commits;", heatmap(370, 510, 590, d["grid"], c), "")):
        s.prompt(x, 464)
        s.type(x + 74, 464, line)
        s.type(x + 74, 486, source)
        s.show(body + text(x, 522 + len(d["langs"]) * 22, foot, c["mut"], 15))
    label = f'{d["total"]} contributions in the past year. Commits by language: ' + ", ".join(f"{k} {n}" for k, n, _ in d["langs"])
    return card(684, label, sky + s.out, c)


def sql(line, c):
    """Splits a line of SQL into (words, color) parts."""
    return [(w, c["kw"] if w in ("SELECT", "FROM") else c["fn"] if w == "count" else c["ink"]) for w in re.findall(r"SELECT|FROM|count(?=\()|(?:(?!SELECT|FROM|count\().)+", line)]


TURN = 7  # seconds: the profile card starts typing once the activity card above it is done


class Session:
    """Lays out a psql session and times it so the queries type themselves."""

    def __init__(self, c, size, advance, speed=.055):
        self.c, self.size, self.advance, self.speed, self.t, self.out = c, size, advance, speed, .4, ""

    def idle(self, x, y, seconds):
        """An empty prompt with a blinking cursor until it is this card's turn. Returns the cursor, to draw last so nothing covers it."""
        self.t = 0
        self.prompt(x, y)
        cursor = f'<rect class="blink" x="{x+self.advance*7.6:.0f}" y="{y-self.size+2}" width="{self.size*.62:.0f}" height="{self.size+2}" fill="{self.c["acc"]}"/>'
        self.t = seconds
        return f'<g class="off" style="animation-delay:{seconds}s">{cursor}</g>'

    def type(self, x, y, line):
        n = len(line)
        spans = "".join(f'<tspan fill="{color}">{escape(words)}</tspan>' for words, color in sql(line, self.c))
        self.out += f'<text x="{x}" y="{y}" font-size="{self.size}" xml:space="preserve">{spans}</text>'
        self.out += (f'<rect class="wipe" x="{x-1}" y="{y-self.size+1}" width="{n*self.advance+6:.0f}" height="{self.size+4}" fill="{self.c["bg"]}" '
                     f'style="animation-duration:{n*self.speed:.2f}s;animation-delay:{self.t:.2f}s;animation-timing-function:steps({n})"/>')
        self.t += n * self.speed + .12

    def show(self, body, pause=.09):
        self.out += f'<g class="on" style="animation-delay:{self.t:.2f}s">{body}</g>'
        self.t += pause

    def prompt(self, x, y):
        self.show(text(x, y, "raza=#", self.c["acc"], self.size, extra='font-weight="700"'), .25)


def art(c, x=40):
    bold, y, s = 'font-weight="700"', 46, Session(c, 16, 9.8, .04)
    session = [(("SELECT motto", "FROM me;"), [" motto", "----------", *MOTTO.split(), "(3 rows)"]),
               (("SELECT count(bugs)", "FROM prod;"), [" count", "-------", "0", "(1 row, on Fridays)"]),
               (("SELECT sleep", "FROM week;"), ["(0 rows)"])]
    cursor = s.idle(x, y, TURN)
    for query, result in session:
        if y > 46:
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
    return s.out + cursor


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
    s = Session(c, 14, 8.6, .04)
    cursor = s.idle(16, 34, TURN)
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
    out = s.out + cursor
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
    s = Session(c, 12.5, 7.6, .03)

    def query(y, line):
        s.prompt(16, y)
        s.type(70, y, line)
    query(34, "SELECT * FROM past_year;")
    result(s, 16, 58, d, (16, 115, 201, 280), (10.5, 21), 8)
    grow = s.t
    back = lambda x, y: y > 134 + (x - 42) / 5.55
    sky = night(c, (20, 112, 340, 180), (308, 106), 3, back, 12) + skyline(42, 186, d["days"], c, (5.55, 1.0), (-3.4, 3.6), 62, 12, grow)
    s.t += 1.6
    query(302, "SELECT languages FROM public.repos;")
    s.show(languages(16, 342, 328, d["langs"], c))
    y = 342 + len(d["langs"]) * 22 + 14
    query(y, "SELECT hours FROM public.commits;")
    s.show(heatmap(16, y + 16, 328, d["grid"], c))
    return card(y + 184, f'{d["total"]:,} contributions in the past year', sky + s.out, c, 360)


def readme(d):
    def picture(kind, alt):
        return (f'<p align="center"><picture>\n'
                f'  <source media="(max-width: 600px) and (prefers-color-scheme: dark)" srcset="assets/{kind}-phone-dark.svg">\n'
                f'  <source media="(max-width: 600px)" srcset="assets/{kind}-phone-light.svg">\n'
                f'  <source media="(prefers-color-scheme: dark)" srcset="assets/{kind}-dark.svg">\n'
                f'  <img src="assets/{kind}-light.svg" alt="{escape(alt)}" width="780">\n</picture></p>\n')
    def row(items):
        return " \u00b7\n  ".join(f'<a href="{escape(url)}">{escape(label)}</a>' for label, url in items)
    alt = ". ".join([d["name"]] + [f"{k}: {v}" for k, v in about(d)] + ["I build: " + "; ".join(f"{k}, {claim} {tech}" for k, claim, tech in d["craft"])])
    return "\n".join([
        "<!-- Generated by scripts/build.py. Edit that file, not this one. -->",
        picture("activity", f'{d["total"]:,} GitHub contributions in the past year, by week, language and hour'),
        picture("profile", alt),
        f'<p align="center">\n  <b>Find me:</b>\n  {row(LINKS)}\n</p>\n',
        f'<p align="center"><i>{LINE}</i></p>\n',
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
