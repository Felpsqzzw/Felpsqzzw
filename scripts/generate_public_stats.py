#!/usr/bin/env python3
"""Generate the profile stats cards and the achievements section of README.md.

Data sources:
  * GitHub GraphQL API (needs GITHUB_TOKEN; the Actions token is enough) for
    contributions, pull requests, issues, stars and languages.
  * The public achievements tab of the profile, for earned badges and tiers.

Run with --sample to render the cards from fixed numbers without network access.
"""

from __future__ import annotations

import datetime as dt
import html
import json
import os
import pathlib
import re
import sys
import time
import urllib.error
import urllib.request

USERNAME = "Felpsqzzw"
OUTPUT_DIR = pathlib.Path("dist/generated")
README = pathlib.Path("README.md")
USER_AGENT = "Felpsqzzw-profile-stats"
FONT = "'Segoe UI',Ubuntu,'Helvetica Neue',Arial,sans-serif"
WIDTH, HEIGHT = 495, 200

# Thresholds per tier (base, bronze, silver, gold) as documented by the community.
ACHIEVEMENTS = {
    "pull-shark": ("Pull Shark", (2, 16, 128, 1024), "PRs mesclados"),
    "pair-extraordinaire": ("Pair Extraordinaire", (1, 10, 24, 48), "PRs em coautoria"),
    "galaxy-brain": ("Galaxy Brain", (2, 8, 16, 32), "respostas aceitas"),
    "starstruck": ("Starstruck", (16, 128, 512, 4096), "estrelas em um repo"),
    "quickdraw": ("Quickdraw", None, None),
    "yolo": ("YOLO", None, None),
    "public-sponsor": ("Public Sponsor", None, None),
    "heart-on-your-sleeve": ("Heart On Your Sleeve", None, None),
    "open-sourcerer": ("Open Sourcerer", None, None),
    "arctic-code-vault-contributor": ("Arctic Code Vault", None, None),
    "mars-2020-contributor": ("Mars 2020", None, None),
}
TIER_NAMES = {1: "Base", 2: "Bronze", 3: "Prata", 4: "Ouro"}

QUERY = """
query($login: String!) {
  user(login: $login) {
    followers { totalCount }
    pullRequests { totalCount }
    merged: pullRequests(states: MERGED) { totalCount }
    issues { totalCount }
    contributionsCollection {
      totalCommitContributions
      totalPullRequestReviewContributions
      restrictedContributionsCount
      contributionCalendar { totalContributions }
    }
    repositories(first: 100, ownerAffiliations: OWNER, isFork: false, privacy: PUBLIC) {
      totalCount
      nodes {
        stargazerCount
        languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
          edges { size node { name color } }
        }
      }
    }
  }
}
"""


def request(url: str, *, data: bytes | None = None, token: str | None = None, accept: str = "application/json") -> bytes:
    headers = {"User-Agent": USER_AGENT, "Accept": accept}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers)
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as response:
                return response.read()
        except (urllib.error.HTTPError, urllib.error.URLError) as error:
            if attempt == 2:
                raise RuntimeError(f"Request failed for {url}: {error}") from error
            time.sleep(2 ** (attempt + 1))
    raise AssertionError("unreachable")


def fetch_stats(token: str) -> dict:
    body = json.dumps({"query": QUERY, "variables": {"login": USERNAME}}).encode()
    payload = json.loads(request("https://api.github.com/graphql", data=body, token=token))
    if payload.get("errors"):
        raise RuntimeError(f"GraphQL errors: {payload['errors']}")
    user = payload["data"]["user"]
    contrib = user["contributionsCollection"]
    repos = user["repositories"]["nodes"]

    languages: dict[str, list] = {}
    for repo in repos:
        for edge in repo["languages"]["edges"]:
            name = edge["node"]["name"]
            entry = languages.setdefault(name, [0, edge["node"]["color"] or "#8b949e"])
            entry[0] += edge["size"]

    return {
        "contributions": contrib["contributionCalendar"]["totalContributions"],
        "commits": contrib["totalCommitContributions"] + contrib["restrictedContributionsCount"],
        "prs": user["pullRequests"]["totalCount"],
        "merged": user["merged"]["totalCount"],
        "issues": user["issues"]["totalCount"],
        "reviews": contrib["totalPullRequestReviewContributions"],
        "stars": sum(repo["stargazerCount"] for repo in repos),
        "max_stars": max((repo["stargazerCount"] for repo in repos), default=0),
        "repos": user["repositories"]["totalCount"],
        "followers": user["followers"]["totalCount"],
        "languages": languages,
    }


def fetch_achievements() -> list[dict]:
    page = request(f"https://github.com/{USERNAME}?tab=achievements", accept="text/html").decode("utf-8", "replace")
    found: list[dict] = []
    for block in re.findall(r'data-achievement-slug="([^"]+)"(.*?)</summary>', page, flags=re.S):
        slug, inner = block
        if any(item["slug"] == slug for item in found):
            continue
        image = re.search(r'<img src="([^"]+)"', inner)
        tier = re.search(r"achievement-tier-label[^>]*>\s*x(\d)", inner)
        found.append({
            "slug": slug,
            "image": image.group(1) if image else "",
            "tier": int(tier.group(1)) if tier else 1,
        })
    return found


def esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def svg_open(title: str, desc: str) -> list[str]:
    return [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" viewBox="0 0 {WIDTH} {HEIGHT}" role="img" aria-labelledby="t d">',
        f'<title id="t">{esc(title)}</title><desc id="d">{esc(desc)}</desc>',
        "<style>"
        ".bg{fill:#ffffff;stroke:#d0d7de}.h{fill:#1f2328}.v{fill:#1f2328}.l{fill:#59636e}.c{fill:#8c959f}.tr{fill:#eaeef2}.ac{fill:#0969da}"
        "@media(prefers-color-scheme:dark){.bg{fill:#0d1117;stroke:#30363d}.h,.v{fill:#e6edf3}.l{fill:#8b949e}.c{fill:#6e7681}.tr{fill:#21262d}.ac{fill:#58a6ff}}"
        f"text{{font-family:{FONT}}}"
        "</style>",
        f'<rect class="bg" x="0.5" y="0.5" width="{WIDTH-1}" height="{HEIGHT-1}" rx="10" stroke-width="1"/>',
        f'<text class="h" x="24" y="36" font-size="17" font-weight="600">{esc(title)}</text>',
    ]


def write_stats(stats: dict) -> None:
    year = dt.date.today().year
    metrics = [
        ("Contribuições (12 meses)", stats["contributions"]),
        ("Commits (12 meses)", stats["commits"]),
        ("Pull requests", stats["prs"]),
        ("PRs mesclados", stats["merged"]),
        ("Issues", stats["issues"]),
        ("Estrelas", stats["stars"]),
        ("Repos públicos", stats["repos"]),
        ("Seguidores", stats["followers"]),
    ]
    lines = svg_open("GitHub stats", f"Estatísticas de {USERNAME} em {year}")
    for index, (label, value) in enumerate(metrics):
        col, row = index % 2, index // 2
        x = 24 + col * 236
        y = 70 + row * 32
        lines.append(f'<text class="l" x="{x}" y="{y}" font-size="13">{esc(label)}</text>')
        shown = f"{value:,}".replace(",", ".")
        lines.append(f'<text class="v" x="{x + 212}" y="{y}" font-size="14" font-weight="600" text-anchor="end">{shown}</text>')
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%d/%m/%Y")
    lines.append(f'<text class="c" x="{WIDTH-24}" y="{HEIGHT-12}" font-size="10" text-anchor="end">atualizado em {stamp}</text>')
    lines.append("</svg>")
    (OUTPUT_DIR / "overview.svg").write_text("\n".join(lines), encoding="utf-8")


def write_languages(languages: dict[str, list]) -> None:
    ranked = sorted(languages.items(), key=lambda item: item[1][0], reverse=True)
    total = sum(size for size, _ in languages.values())
    top = ranked[:8]
    lines = svg_open("Linguagens mais usadas", f"Linguagens por bytes nos repositórios públicos de {USERNAME}")
    if not total:
        lines.append('<text class="l" x="24" y="80" font-size="13">Sem dados de linguagem ainda.</text>')
    else:
        lines.append('<clipPath id="bar"><rect x="24" y="54" width="447" height="10" rx="5"/></clipPath>')
        lines.append('<g clip-path="url(#bar)"><rect class="tr" x="24" y="54" width="447" height="10"/>')
        x = 24.0
        for name, (size, color) in top:
            width = 447 * size / total
            lines.append(f'<rect x="{x:.2f}" y="54" width="{width:.2f}" height="10" fill="{esc(color)}"/>')
            x += width
        lines.append("</g>")
        for index, (name, (size, color)) in enumerate(top):
            col, row = index % 2, index // 2
            cx = 30 + col * 236
            cy = 92 + row * 26
            pct = size / total * 100
            lines.append(f'<circle cx="{cx}" cy="{cy-4}" r="5" fill="{esc(color)}"/>')
            lines.append(f'<text class="l" x="{cx+12}" y="{cy}" font-size="13">{esc(name)}</text>')
            pct_text = f"{pct:.1f}".replace(".", ",")
            lines.append(f'<text class="v" x="{cx+206}" y="{cy}" font-size="13" font-weight="600" text-anchor="end">{pct_text}%</text>')
    lines.append("</svg>")
    (OUTPUT_DIR / "languages.svg").write_text("\n".join(lines), encoding="utf-8")


def progress_text(slug: str, tier: int, stats: dict | None) -> str:
    meta = ACHIEVEMENTS.get(slug)
    if not meta or not meta[1]:
        return "Conquistada"
    _, thresholds, unit = meta
    if tier >= 4:
        return "Nível máximo"
    current = None
    if stats:
        current = {"pull-shark": stats["merged"], "starstruck": stats["max_stars"]}.get(slug)
    goal = thresholds[tier]  # next tier threshold
    if current is not None:
        return f"{current}/{goal} {unit} para {TIER_NAMES[tier + 1]}"
    return f"{goal} {unit} para {TIER_NAMES[tier + 1]}"


def update_readme(achievements: list[dict], stats: dict | None) -> bool:
    if not README.exists():
        return False
    cells = []
    for item in achievements:
        name = ACHIEVEMENTS.get(item["slug"], (item["slug"].replace("-", " ").title(),))[0]
        tier_name = TIER_NAMES.get(item["tier"], f"x{item['tier']}")
        cells.append(
            '<td align="center" width="150">'
            f'<img src="{esc(item["image"])}" width="72" alt="{esc(name)}" /><br />'
            f"<b>{esc(name)}</b><br /><sub>{esc(tier_name)} · {esc(progress_text(item['slug'], item['tier'], stats))}</sub>"
            "</td>"
        )
    rows = ["<tr>" + "".join(cells[i:i + 4]) + "</tr>" for i in range(0, len(cells), 4)]
    block = (
        "<!-- ACHIEVEMENTS:START -->\n"
        + ("<table align=\"center\">\n" + "\n".join(rows) + "\n</table>\n" if rows else "<p align=\"center\"><sub>Nenhuma conquista ainda.</sub></p>\n")
        + f'<p align="center"><sub>{len(achievements)} {'conquista' if len(achievements) == 1 else 'conquistas'} · atualizado automaticamente</sub></p>\n'
        + "<!-- ACHIEVEMENTS:END -->"
    )
    text = README.read_text(encoding="utf-8")
    updated = re.sub(r"<!-- ACHIEVEMENTS:START -->.*?<!-- ACHIEVEMENTS:END -->", lambda _: block, text, flags=re.S)
    if updated != text:
        README.write_text(updated, encoding="utf-8")
        return True
    return False


SAMPLE = {
    "contributions": 1843, "commits": 1310, "prs": 42, "merged": 38, "issues": 7, "reviews": 3,
    "stars": 4, "max_stars": 3, "repos": 7, "followers": 2,
    "languages": {"HTML": [900000, "#e34c26"], "JavaScript": [600000, "#f1e05a"], "TypeScript": [400000, "#3178c6"],
                  "PLpgSQL": [120000, "#336790"], "CSS": [90000, "#663399"], "Python": [30000, "#3572A5"]},
}


def main() -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    sample = "--sample" in sys.argv
    token = os.environ.get("GITHUB_TOKEN", "")
    stats = SAMPLE if sample else (fetch_stats(token) if token else None)
    if stats:
        write_stats(stats)
        write_languages(stats["languages"])
    else:
        print("GITHUB_TOKEN not set: skipping stats cards.", file=sys.stderr)
    if not sample:
        achievements = fetch_achievements()
        changed = update_readme(achievements, stats)
        print(f"{len(achievements)} achievements found; README {'updated' if changed else 'unchanged'}.")


if __name__ == "__main__":
    main()
