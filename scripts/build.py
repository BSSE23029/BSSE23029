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
from concurrent.futures import ThreadPoolExecutor
from html import escape

LOGIN = "BSSE23029"
TZ = dt.timezone(dt.timedelta(hours=5))
FONT = "font-family=\"ui-monospace,SFMono-Regular,Menlo,Consolas,'Liberation Mono',monospace\""
THEMES = {
    "dark": dict(bg="#161b22", ink="#e6edf3", mut="#9198a1", dot="#484f58", acc="#7ee787", neg="#f85149", bar="#2ea043", bd="#30363d"),
    "light": dict(bg="#f6f8fa", ink="#1f2328", mut="#59636e", dot="#b7bfc8", acc="#1a7f37", neg="#cf222e", bar="#2da44e", bd="#d1d9e0"),
}
# Hand-written: words and facts about me that no API knows. Everything that can change by itself is fetched.
MOTTO = "Dreamed. Coded. Shipped."
FIRST_COMMIT = dt.date(2023, 10, 30)  # first commit on GitHub, in PF-Project_Real-Estate
LINE = "Low-level enough to understand memory, high-level enough to ship products,<br>curious enough to do both at once."
EMAIL = "contact.raza.dev@gmail.com"
DISCORD = "mukarram.raza"  # plain text: Discord has no profile links by username
# Projects: pinned repos win. With no pins, KEEP plus the most active described repos.
KEEP = ["netscope", "aws_url_shortner", "VGG16-Transfer-Learning"]
SKIP = {LOGIN, "Quran"}
LABELS = {"VGG16-Transfer-Learning": "TB Classifier", "aws_url_shortner": "URL Shortener"}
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
QUOTES = [
    ("The best performance improvement is the transition from nonworking to working.", "John Ousterhout"),
    ("Simplicity is prerequisite for reliability.", "Edsger W. Dijkstra"),
    ("Controlling complexity is the essence of computer programming.", "Brian Kernighan"),
    ("Talk is cheap. Show me the code.", "Linus Torvalds"),
    ("Programs must be written for people to read, and only incidentally for machines to execute.", "Abelson and Sussman"),
]
JOKES = [
    ("What is the biggest lie you have heard from a programmer?", "It should work now."),
    ("Why do developers mix up terminals and polygraphs?", "Because they can both see a lie (CLI)."),
    ("Why are keyboards always working so hard?", "Because they have two shifts."),
    ("Why do programmers prefer dark mode?", "Because light attracts bugs."),
    ("Why do programmers mix up Halloween and Christmas?", "Because Oct 31 equals Dec 25."),
    ("How many programmers does it take to change a light bulb?", "None. That's a hardware problem."),
    ("Why did the developer go broke?", "They used up all their cache."),
]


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


def pick_projects(repos, pinned, count=5):
    known = {r["name"]: r for r in repos}
    chosen = [known[n] for n in pinned if n in known][:count]
    if not chosen:
        chosen = [known[n] for n in KEEP if n in known and known[n]["description"]]
        rest = [r for r in repos if r["description"] and r["name"] not in SKIP and r not in chosen]
        rest.sort(key=lambda r: (len(r["times"]) + 5 * r["stargazerCount"], r["pushedAt"]), reverse=True)
        chosen = sorted(chosen + rest[:count - len(chosen)], key=lambda r: len(r["times"]), reverse=True)
    return [(LABELS.get(r["name"], r["name"].title() if r["name"].islower() else r["name"]), r["description"] or "", r["url"]) for r in chosen]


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
        out.append((area, f'{claim} {", ".join(tech)}'))
    return out


def repo_lines(name, user_id):
    """Commits, additions and deletions by me in one repo, over all time.

    Merges and commits over 2,000 changed lines (datasets, lockfiles, vendored code) count as commits but not as lines.
    """
    commits = added = removed = 0
    cursor = None
    while True:
        ref = gql("""query($l:String!,$n:String!,$id:ID!,$c:String){repository(owner:$l,name:$n){defaultBranchRef{target{... on Commit{
          history(first:100,author:{id:$id},after:$c){pageInfo{hasNextPage endCursor} nodes{additions deletions parents{totalCount}}}}}}}}""",
                  l=LOGIN, n=name, id=user_id, c=cursor)["repository"]["defaultBranchRef"]
        history = ((ref or {}).get("target") or {}).get("history")
        if not history:
            return commits, added, removed
        for node in history["nodes"]:
            commits += 1
            if node["parents"]["totalCount"] < 2 and node["additions"] + node["deletions"] <= 2000:
                added += node["additions"]
                removed += node["deletions"]
        if not history["pageInfo"]["hasNextPage"]:
            return commits, added, removed
        cursor = history["pageInfo"]["endCursor"]


def public_repos():
    """The same number GitHub shows on the profile page, forks included."""
    req = urllib.request.Request(f"https://api.github.com/users/{LOGIN}", headers={"Authorization": "Bearer " + os.environ["GITHUB_TOKEN"]})
    with urllib.request.urlopen(req, timeout=30) as res:
        return json.load(res)["public_repos"]


def fetch():
    user = gql("""query($l:String!){user(login:$l){id name bio createdAt websiteUrl followers{totalCount} repositoriesContributedTo(first:1,includeUserRepositories:true,privacy:PUBLIC,contributionTypes:[COMMIT,PULL_REQUEST,ISSUE,REPOSITORY]){totalCount} socialAccounts(first:6){nodes{provider url}}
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
        if lang:
            commits[lang] += len(r["times"])
            counts[lang] += 1
        for t in r["times"]:
            grid[t.weekday()][t.hour] += 1
    with ThreadPoolExecutor(6) as pool:
        lines = [sum(col) for col in zip(*pool.map(lambda r: repo_lines(r["name"], user["id"]), repos))]
    links = []
    if user["websiteUrl"]:
        links.append(("Portfolio", re.sub(r"^(?!https?://)", "https://", user["websiteUrl"])))
    for acc in user["socialAccounts"]["nodes"]:
        host = re.sub(r"^www\.", "", acc["url"].split("/")[2])
        label = {"linkedin.com": "LinkedIn", "scholar.google.com": "Google Scholar", "x.com": "X", "orcid.org": "ORCID"}.get(host, host)
        links.append((label, acc["url"]))
    links += [("Email", "mailto:" + EMAIL), ("Discord: " + DISCORD, None)]
    return dict(name=user["name"] or LOGIN, role=user["bio"] or "Software Engineer", links=links, craft=pick_craft(repos),
                projects=pick_projects(repos, [p["name"] for p in user["pinnedItems"]["nodes"]]),
                total=calendar["totalContributions"], active=sum(1 for _, n in days if n), longest=longest, best=max(n for _, n in days),
                weeks=[(w["contributionDays"][0]["date"], sum(d["contributionCount"] for d in w["contributionDays"])) for w in calendar["weeks"]][-52:],
                repos=public_repos(), commits=lines[0], added=lines[1], removed=lines[2], followers=user["followers"]["totalCount"],
                contributed=user["repositoriesContributedTo"]["totalCount"], stars=sum(r["stargazerCount"] for r in repos), grid=grid, langs=[(k, n, counts[k]) for k, n in commits.most_common(6)])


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


def card(height, label, body, c):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1000 {height}" role="img" aria-label="{escape(label)}">'
            f'<rect x="1" y="1" width="998" height="{height-2}" rx="12" fill="{c["bg"]}" stroke="{c["bd"]}" stroke-width="1.5"/>'
            f'<g {FONT}>{body}</g></svg>\n')


def activity(d, c):
    facts = [("Contributions", f'{d["total"]:,}'), ("Active days", d["active"]), ("Longest streak", f'{d["longest"]} days'), ("Best day", d["best"]), ("Public repos", d["repos"])]
    out = heading(40, 46, 290, "The past year", c)
    out += "".join(leader(40, 80 + i * 27, k, v, c, 290) for i, (k, v) in enumerate(facts))
    out += heading(370, 46, 590, "Contributions by week", c)
    labels, last = [], None
    for date, _ in d["weeks"]:
        month = date[5:7]
        labels.append(dt.date.fromisoformat(date).strftime("%b") if month != last and last is not None else "")
        last = month
    out += columns(370, 188, 590, 100, [n for _, n in d["weeks"]], labels, c, 2)
    out += heading(40, 258, 290, "Public languages", c) + languages(40, 304, 290, d["langs"], c)
    out += heading(370, 258, 590, "When I commit (public repos)", c) + heatmap(370, 280, 590, d["grid"], c)
    label = f'{d["total"]} contributions in the past year. Commits by language: ' + ", ".join(f"{k} {n}" for k, n, _ in d["langs"])
    return card(450, label, out, c)


def art(c, x=40):
    """A psql session: prompt lines, dim table furniture and bold results."""
    bold, out, y = 'font-weight="700"', "", 46
    session = [("SELECT motto", "FROM me;"), " motto", "----------", *MOTTO.split(), "(3 rows)", None,
               ("SELECT count(bugs)", "FROM prod;"), " count", "-------", "    0", "(1 row, on Fridays)", None,
               ("SELECT sleep", "FROM week;"), "(0 rows)", None]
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
    return [("Role", d["role"]), ("Focus", "Systems + ML + backend + apps"), ("OS", "macOS, Linux"),
            ("Uptime", uptime(dt.datetime.now(TZ).date())), ("IDE", " ".join(["VS Code", d["vscode"]]).strip()),
            ("Hobbies.Software", "Go that plays chess, RISC-V for fun")]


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
    for i, (area, claim) in enumerate(d["craft"]):
        out += leader(x, 235 + i * 21, area, claim, c, 595)
    out += heading(x, 382, 595, "Projects", c)
    for i, (name, desc, _) in enumerate(d["projects"]):
        out += leader(x, 403 + i * 21, name, shorten(desc, 62 - len(name) - 6), c, 595)
    out += heading(x, 529, 595, "GitHub stats (public)", c)
    out += leader(x, 550, "Repos", f'{d["repos"]} (contributed to {d["contributed"]})', c, 335) + leader(x + 365, 550, "Stars", d["stars"], c, 230)
    out += leader(x, 571, "Commits", f'{d["commits"]:,}', c, 335) + leader(x + 365, 571, "Followers", d["followers"], c, 230)
    out += leader(x, 592, "Lines of code", f'{d["added"] - d["removed"]:,}', c, 335)
    out += text(x + 365, 592, f'{d["added"]:,}++', c["acc"]) + text(x + 595, 592, f'{d["removed"]:,}--', c["neg"], anchor="end")
    return card(630, d["name"], out, c)


def readme(d):
    def picture(kind, alt):
        return (f'<p align="center"><picture>\n  <source media="(prefers-color-scheme: dark)" srcset="assets/{kind}-dark.svg">\n'
                f'  <img src="assets/{kind}-light.svg" alt="{escape(alt)}" width="100%">\n</picture></p>\n')
    def row(items):
        return " \u00b7\n  ".join(f'<a href="{escape(url)}">{escape(label)}</a>' if url else escape(label) for label, url in items)
    alt = ". ".join([d["name"]] + [f"{k}: {v}" for k, v in about(d)] + ["I build: " + "; ".join(f"{k}, {v}" for k, v in d["craft"])] + [f"{n}: {a.rstrip('.')}" for n, a, _ in d["projects"]])
    return "\n".join([
        "<!-- Generated by scripts/build.py. Edit that file, not this one. -->",
        picture("profile", alt),
        f'<p align="center">\n  <b>Find me:</b>\n  {row(d["links"])}\n  <br>\n  <b>Work:</b>\n  {row([(n, u) for n, _, u in d["projects"]])}\n</p>\n',
        f'<p align="center"><i>{LINE}</i></p>\n',
        picture("activity", f'{d["total"]:,} GitHub contributions in the past year, by week, language and hour'),
        picture("today", "A programming quote and a joke, changed daily"),
    ])


def today(joke, c):
    day = dt.datetime.now(TZ).date().toordinal()
    (quote, who), (q, a) = QUOTES[day % len(QUOTES)], joke or JOKES[day % len(JOKES)]
    out = heading(40, 46, 430, "Today's philosophy", c) + heading(530, 46, 430, "Today's bug report", c)
    lines = textwrap.wrap(f"\u201c{quote}\u201d", 44)
    for i, line in enumerate(lines):
        out += text(40, 80 + i * 24, line, c["ink"])
    out += text(470, 80 + len(lines) * 24 + 6, "- " + who, c["acc"], 15, "end")
    lines = textwrap.wrap("Q: " + q, 44)
    for i, line in enumerate(lines):
        out += text(530, 80 + i * 24, line, c["ink"])
    for j, line in enumerate(textwrap.wrap("A: " + a, 44)):
        out += text(530, 80 + (len(lines) + j) * 24 + 6, line, c["acc"])
    return card(182, f"{quote} {who}. {q} {a}", out, c)


def fetch_vscode():
    """Latest stable VS Code version, which auto-update keeps installed."""
    try:
        with urllib.request.urlopen("https://update.code.visualstudio.com/api/releases/stable", timeout=15) as res:
            version = json.load(res)[0]
        return version if re.fullmatch(r"[\d.]+", version) else ""
    except (OSError, ValueError, LookupError, TypeError):
        return ""


def drawn_today(path):
    try:
        with open(path, encoding="utf-8") as f:
            return f"<!-- {dt.datetime.now(TZ).date()} -->" in f.read()
    except OSError:
        return False


def fetch_joke():
    """A safe-mode programming joke, or None so the built-in list is used."""
    url = "https://v2.jokeapi.dev/joke/Programming?type=twopart&safe-mode"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "profile-readme"}), timeout=15) as res:
            joke = json.load(res)
        q, a = (" ".join(joke[k].split()) for k in ("setup", "delivery"))
        return (q, a) if joke.get("safe") and len(q) <= 88 and len(a) <= 88 else None
    except (OSError, ValueError, KeyError, AttributeError):
        return None


if __name__ == "__main__":
    # Everything is fetched before anything is written, so a failed run keeps the old cards.
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
    keep = all(drawn_today(os.path.join(root, f"assets/today-{name}.svg")) for name in THEMES)
    data, joke = fetch(), None if keep else fetch_joke()
    data["vscode"] = fetch_vscode()
    files = {"README.md": readme(data)}
    for name, colors in THEMES.items():
        files[f"assets/profile-{name}.svg"] = profile(data, colors)
        files[f"assets/activity-{name}.svg"] = activity(data, colors)
        if not keep:
            files[f"assets/today-{name}.svg"] = today(joke, colors) + f"<!-- {dt.datetime.now(TZ).date()} -->\n"
    for path, body in files.items():
        with open(os.path.join(root, path), "w", encoding="utf-8") as f:
            f.write(body)
    print(json.dumps({"projects": data["projects"], "craft": data["craft"], "joke": joke}, indent=1))
