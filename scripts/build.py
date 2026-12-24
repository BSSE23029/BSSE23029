"""Rebuilds README.md and every card in assets/ from public GitHub data.

Run: GITHUB_TOKEN=... python3 scripts/build.py
"""
import collections
import datetime as dt
import json
import os
import re
import textwrap
import time
import urllib.request
from html import escape

LOGIN = "BSSE23029"
TZ = dt.timezone(dt.timedelta(hours=5))
FONT = "font-family=\"ui-monospace,SFMono-Regular,Menlo,Consolas,'Liberation Mono',monospace\""
THEMES = {
    "dark": dict(bg="#161b22", ink="#e6edf3", mut="#9198a1", dot="#484f58", acc="#7ee787", bar="#2ea043", bd="#30363d"),
    "light": dict(bg="#f6f8fa", ink="#1f2328", mut="#59636e", dot="#b7bfc8", acc="#1a7f37", bar="#2da44e", bd="#d1d9e0"),
}
# Hand-written: words and facts about me that no API knows. Everything that can change by itself is fetched.
MOTTO = "Dreamed. Coded. Shipped."
FIRST_COMMIT = dt.date(2023, 10, 30)  # first commit on GitHub, in PF-Project_Real-Estate
LINE = "Low-level enough to understand memory, high-level enough to ship products,<br>curious enough to do both at once."
EMAIL = "contact.raza.dev@gmail.com"
DISCORD = "https://discord.com/users/764126578971246612"  # mukarram.raza
# Projects: three pinned repos, KEEP ones first, then in pin order. With no pins, KEEP plus the most active described repos.
KEEP = ["chess-go", "portunus", "netscope"]
SKIP = {LOGIN, "Quran"}
LABELS = {"VGG16-Transfer-Learning": "TB Classifier", "aws_url_shortner": "URL Shortener"}
# repo: (what it is, proof from its own README). Other repos show their GitHub description.
PROOF = {
    "chess-go": ("Rules, engine, terminal UI and online play", "Perft-verified moves, 55 runnable examples"),
    "portunus": ("BitTorrent-compatible P2P engine in Rust", "Full-stack test across 8,192 endpoints"),
    "netscope": ("Passive, layer-by-layer traffic dissector", "Reads TCP, UDP, TLS and HTTP"),
}
MARKUP = {"HTML", "CSS"}  # not counted as languages
LINK_ORDER = ["LinkedIn", "Email", "Google Scholar", "Portfolio", "Discord"]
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
          pageInfo{hasNextPage endCursor} nodes{name description url pushedAt stargazerCount primaryLanguage{name}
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


def pick_projects(repos, pinned, count=3):
    known = {r["name"]: r for r in repos}
    featured = sorted(pinned, key=lambda n: KEEP.index(n) if n in KEEP else len(KEEP))
    chosen = [known[n] for n in featured if n in known][:count]
    if not chosen:
        chosen = [known[n] for n in KEEP if n in known and known[n]["description"]]
        rest = [r for r in repos if r["description"] and r["name"] not in SKIP and r not in chosen]
        rest.sort(key=lambda r: (len(r["times"]) + 5 * r["stargazerCount"], r["pushedAt"]), reverse=True)
        chosen += rest[:count - len(chosen)]
    out = []
    for r in chosen:
        what, proof = PROOF.get(r["name"].lower(), (r["description"] or "", ""))
        name = LABELS.get(r["name"], r["name"].title() if r["name"].islower() else r["name"])
        out.append((name, shorten(what, 42), proof, r["url"]))
    return out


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
    user = gql("""query($l:String!){user(login:$l){id name bio createdAt websiteUrl socialAccounts(first:6){nodes{provider url}}
      pinnedItems(first:6,types:REPOSITORY){nodes{... on Repository{name}}}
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
    links = []
    if user["websiteUrl"]:
        links.append(("Portfolio", re.sub(r"^(?!https?://)", "https://", user["websiteUrl"])))
    for acc in user["socialAccounts"]["nodes"]:
        host = re.sub(r"^www\.", "", acc["url"].split("/")[2])
        label = {"linkedin.com": "LinkedIn", "scholar.google.com": "Google Scholar", "x.com": "X", "orcid.org": "ORCID"}.get(host, host)
        links.append((label, acc["url"]))
    links += [("Email", "mailto:" + EMAIL), ("Discord", DISCORD)]
    links.sort(key=lambda k: LINK_ORDER.index(k[0]) if k[0] in LINK_ORDER else len(LINK_ORDER))
    return dict(name=user["name"] or LOGIN, role=user["bio"] or "Software Engineer", links=links, craft=pick_craft(repos),
                projects=pick_projects(repos, [p["name"] for p in user["pinnedItems"]["nodes"]]),
                total=calendar["totalContributions"], active=sum(1 for _, n in days if n), longest=longest, best=max(n for _, n in days),
                weeks=[(w["contributionDays"][0]["date"], sum(d["contributionCount"] for d in w["contributionDays"])) for w in calendar["weeks"]][-52:],
                grid=grid, langs=[(k, n, counts[k]) for k, n in commits.most_common(6)])


def text(x, y, s, fill, size=16, anchor="start", extra=""):
    return f'<text x="{x:.1f}" y="{y:.1f}" fill="{fill}" font-size="{size}" text-anchor="{anchor}" {extra}>{escape(str(s))}</text>'


def heading(x, y, width, s, c):
    start = x + len(s) * 9.9 + 12
    return text(x, y, s, c["ink"], extra='font-weight="700"') + f'<path d="M{start:.0f} {y-5}H{x+width}" stroke="{c["dot"]}"/>'


def columns(x, base, width, height, values, labels, c, gap=2):
    """Column chart: thin baseline, rounded tops, only the peak is numbered."""
    top, step, out = max(values) or 1, width / len(values), ""
    for i, v in enumerate(values):
        h, w, left = v / top * height, step - gap, x + i * step
        if v:
            h = max(h, 2)
            r = min(3, h, w / 2)
            out += f'<path d="M{left:.1f} {base}v{-(h-r):.1f}q0 {-r:.1f} {r:.1f} {-r:.1f}h{w-2*r:.1f}q{r:.1f} 0 {r:.1f} {r:.1f}v{h-r:.1f}z" fill="{c["bar"]}"/>'
        if labels[i]:
            out += text(left + w / 2, base + 19, labels[i], c["mut"], 13, "middle")
    i = values.index(max(values))
    out += text(x + i * step + (step - gap) / 2, base - height - 7, f"{values[i]:,}", c["ink"], 13, "middle")
    return out + f'<path d="M{x} {base+.5}H{x+width}" stroke="{c["dot"]}"/>'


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
            f'<g {FONT}>{body}</g></svg>\n')


def facts(d):
    return [("Contributions", f'{d["total"]:,}'), ("Active days", d["active"]), ("Longest streak", f'{d["longest"]} days'), ("Best day", d["best"])]


def months(d):
    """A month name above the first week of each month, blank elsewhere."""
    dates = [date for date, _ in d["weeks"]]
    return [""] + [dt.date.fromisoformat(b).strftime("%b") if a[5:7] != b[5:7] else "" for a, b in zip(dates, dates[1:])]


def activity(d, c):
    out = heading(40, 46, 290, "The past year", c)
    out += "".join(leader(40, 80 + i * 27, k, v, c, 290) for i, (k, v) in enumerate(facts(d)))
    out += heading(370, 46, 590, "Contributions by week", c)
    out += columns(370, 188, 590, 100, [n for _, n in d["weeks"]], months(d), c, 2)
    out += heading(40, 258, 290, "Public languages", c) + languages(40, 304, 290, d["langs"], c)
    out += heading(370, 258, 590, "When I commit (public repos)", c) + heatmap(370, 280, 590, d["grid"], c)
    label = f'{d["total"]} contributions in the past year. Commits by language: ' + ", ".join(f"{k} {n}" for k, n, _ in d["langs"])
    return card(450, label, out, c)


def art(c, x=40):
    """A psql session: prompt lines, dim table furniture and bold results."""
    bold, out, y = 'font-weight="700"', "", 46
    session = [("SELECT motto", "FROM me;"), " motto", "----------", *MOTTO.split(), "(3 rows)", None,
               ("SELECT count(bugs)", "FROM prod;"), " count", "-------", "    0", "(1 row, on Fridays)", None]
    for line in session:
        if line is None:
            y += 16
        elif isinstance(line, tuple):
            out += text(x, y, "raza=#", c["acc"], extra=bold)
            for part in line:
                out += text(x + 74, y, part, c["ink"])
                y += 27
        else:
            result = line in MOTTO.split() or line.strip() == "0"
            indent = (len(line) - len(line.lstrip()) + (line in MOTTO.split())) * 9.8
            out += text(x + indent, y, line.strip(), c["ink"] if result else c["mut"], 18 if result else 16, extra=bold if result else "")
            y += 29
    out += text(x, y, "raza=#", c["acc"], extra=bold)
    return out + (f'<rect x="{x+76}" y="{y-14}" width="10" height="18" fill="{c["acc"]}">'
                  '<animate attributeName="opacity" values="1;1;0;0" dur="1.2s" repeatCount="indefinite"/></rect>')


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


def shorten(s, room):
    s = re.sub(r"^(An?|The) ", "", s.strip()).rstrip(".")
    s = s[:1].upper() + s[1:]
    if len(s) <= room:
        return s
    ends = [m.start() for m in re.finditer(r"(, | with | designed | that | for | written )", s) if 12 <= m.start() <= room]
    return s[:ends[-1]] if ends else textwrap.shorten(s, room, placeholder="\u2026")


def profile(d, c):
    x, out = 365, art(c)
    out += heading(x, 46, 595, d["name"], c)
    for i, (k, v) in enumerate(about(d)):
        out += leader(x, 67 + i * 21, k, v, c, 595)
    out += heading(x, 214, 595, "What I build", c)
    for i, (area, claim, tech) in enumerate(d["craft"]):
        out += leader(x, 235 + i * 21, area, f"{claim} {tech}", c, 595)
    out += heading(x, 382, 595, "Projects", c)
    for i, (name, what, proof, _) in enumerate(d["projects"]):
        out += leader(x, 405 + i * 48, name, what, c, 595) + text(x + 595, 425 + i * 48, proof, c["mut"], 14, "end")
    return card(548, d["name"], out, c)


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
    out = text(16, 34, "raza=#", c["acc"], 14, extra=bold) + text(74, 34, "SELECT motto FROM me;", c["ink"], 14)
    out += "".join(text(16 + i * 92, 60, word, c["ink"], 15, extra=bold) for i, word in enumerate(MOTTO.split()))
    out += text(16, 82, "(1 row)", c["mut"], 13) + phone_heading(118, d["name"], c)
    y = 118
    for k, v in about(d):
        y += 22
        out += phone_leader(y, k.split(".")[0], v, c)
    y += 36
    out += phone_heading(y, "What I build", c)
    for area, _, tech in d["craft"]:
        y += 22
        out += phone_leader(y, area, tech, c)
    y += 36
    out += phone_heading(y, "Projects", c)
    for name, what, proof, _ in d["projects"]:
        out += text(16, y + 24, name, c["acc"], 14, extra=bold) + text(16, y + 43, what, c["ink"], 12.5) + text(16, y + 61, proof, c["mut"], 12.5)
        y += 66
    return card(y + 14, d["name"], out, c, 360)


def phone_activity(d, c):
    out = phone_heading(34, "The past year", c)
    out += "".join(phone_leader(58 + i * 22, k, v, c) for i, (k, v) in enumerate(facts(d)))
    labels = [m if m and int(date[5:7]) % 2 else "" for m, (date, _) in zip(months(d), d["weeks"])]
    out += phone_heading(160, "Contributions by week", c) + columns(16, 270, 328, 80, [n for _, n in d["weeks"]], labels, c, 1.5)
    out += phone_heading(324, "Public languages", c) + languages(16, 370, 328, d["langs"], c)
    y = 370 + len(d["langs"]) * 24 + 14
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
    alt = ". ".join([d["name"]] + [f"{k}: {v}" for k, v in about(d)] + ["I build: " + "; ".join(f"{k}, {claim} {tech}" for k, claim, tech in d["craft"])] + [f"{n}: {a.rstrip('.')}" for n, a, _, _ in d["projects"]])
    return "\n".join([
        "<!-- Generated by scripts/build.py. Edit that file, not this one. -->",
        picture("profile", alt),
        f'<p align="center">\n  <b>Work:</b>\n  {row([(n, u) for n, _, _, u in d["projects"]])}\n  <br>\n  <b>Find me:</b>\n  {row(d["links"])}\n</p>\n',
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
    files = {"README.md": readme(data)}
    for name, colors in THEMES.items():
        for kind, draw in {"profile": profile, "activity": activity, "profile-phone": phone_profile, "activity-phone": phone_activity}.items():
            files[f"assets/{kind}-{name}.svg"] = draw(data, colors)
    for path, body in files.items():
        with open(os.path.join(root, path), "w", encoding="utf-8") as f:
            f.write(body)
    print(json.dumps({"projects": data["projects"], "craft": data["craft"]}, indent=1))
