#!/usr/bin/env python3
"""Generate bilingual, self-hosted SVG cards from public data and optionally selected private language totals."""
import argparse
from collections import Counter
from html import escape
import json
import os
from pathlib import Path
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, quote
from urllib.request import Request, urlopen
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets" / "stats"
USER = "AtillaPoyraz"
API = "https://api.github.com"
COLORS = {"HTML":"#e34c26","JavaScript":"#f1e05a","TypeScript":"#3178c6","Python":"#3572a5","Swift":"#f05138","Kotlin":"#a97bff","C":"#a9b6c5","C++":"#f34b7d","C#":"#8bcb50","CSS":"#a277d9","Astro":"#ff9266","Shell":"#89e051","Java":"#b07219","Other":"#64748b"}
PALETTE = ("#58a6ff", "#2dd4bf", "#e2b86a", "#a78bfa", "#f472b6", "#94a3b8")

def api(path, params=None, *, private_token=None):
    url = API + path + ("?" + urlencode(params) if params else "")
    headers = {"Accept":"application/vnd.github+json", "User-Agent":"AtillaPoyraz-profile-stats", "X-GitHub-Api-Version":"2022-11-28"}
    token = private_token if private_token is not None else os.environ.get("GH_TOKEN")
    if token:
        headers["Authorization"] = "Bearer " + token
    for attempt in range(3):
        try:
            with urlopen(Request(url, headers=headers), timeout=30) as res:
                return json.load(res)
        except HTTPError as exc:
            if private_token is None and exc.code in (401, 403, 404) and "Authorization" in headers:
                # Public endpoints remain accessible without an installation token.
                headers.pop("Authorization")
                continue
            if exc.code not in (429, 500, 502, 503, 504) or attempt == 2:
                raise
        except URLError:
            if attempt == 2:
                raise
        time.sleep(2 ** attempt)
    raise RuntimeError("GitHub API retry budget exhausted")

def count_search(endpoint, qualifier):
    result = api("/search/" + endpoint, {"q": f"author:{USER} is:public {qualifier}".strip(), "per_page":1})
    if result.get("incomplete_results") is not False:
        raise RuntimeError("Incomplete GitHub search results; retaining existing cards")
    return int(result["total_count"])

def equal_repo_shares(data):
    """Give each nonempty repository a total weight of exactly one."""
    if not isinstance(data, dict) or not all(isinstance(v, int) and v >= 0 for v in data.values()):
        raise ValueError("Unexpected repository language response")
    total = sum(data.values())
    return {name: value / total for name, value in data.items() if value > 0} if total else {}


def collect_private_languages(token):
    """Read only language byte totals, never source code or private repo details into output."""
    totals = Counter()
    found = 0
    try:
        for page in range(1, 101):
            batch = api("/user/repos", {"visibility":"private","affiliation":"owner","per_page":100,"page":page}, private_token=token)
            if not isinstance(batch, list):
                raise ValueError("Unexpected private repository response")
            for repo in batch:
                if repo.get("private") is not True or repo.get("fork") or repo["owner"]["login"].lower() != USER.lower():
                    continue
                found += 1
                data = api("/repos/" + quote(repo["full_name"], safe="/") + "/languages", private_token=token)
                totals.update(equal_repo_shares(data))
            if len(batch) < 100:
                break
        else:
            raise RuntimeError("Private repository pagination limit exceeded")
        if not found:
            raise RuntimeError("No eligible private repositories were authorized")
    except Exception:
        # Do not expose private repository names, URLs or credentials in public Actions logs.
        raise RuntimeError("Private language refresh failed; verify the token's selected repositories and Metadata read permission. Existing cards retained.") from None
    return totals

def collect():
    repos = []
    for page in range(1, 101):
        batch = api(f"/users/{USER}/repos", {"type":"owner","per_page":100,"page":page})
        if not isinstance(batch, list):
            raise ValueError("Unexpected repository response")
        repos.extend(r for r in batch if r.get("private") is False and not r.get("fork") and r["owner"]["login"].lower() == USER.lower())
        if len(batch) < 100:
            break
    else:
        raise RuntimeError("Repository pagination limit exceeded")
    sizes = Counter()
    for repo in repos:
        data = api("/repos/" + quote(repo["full_name"], safe="/") + "/languages")
        sizes.update(equal_repo_shares(data))
    private_token = os.environ.get("PROFILE_LANGUAGES_TOKEN", "").strip()
    if private_token:
        sizes.update(collect_private_languages(private_token))
    return {"repos":len(repos),"stars":sum(r["stargazers_count"] for r in repos),
            "forks":sum(r["forks_count"] for r in repos),
            "commits":count_search("commits", ""),
            "prs":count_search("issues", "is:pr"),
            "issues":count_search("issues", "is:issue"),
            "languages":dict(sizes),"basis":"equal_repos","language_scope":"mixed" if private_token else "public"}

def txt(x,y,value,size=13,color="#c9d7e5",weight=400,anchor="start"):
    return f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" fill="{color}" text-anchor="{anchor}">{escape(str(value))}</text>'

def rect(x,y,w,h,fill,rx=0,stroke="none"):
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" stroke="{stroke}"/>'

def svg(title,desc,body,height=242):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="460" height="{height}" viewBox="0 0 460 {height}" role="img" aria-labelledby="title desc">\n'
            f'<title id="title">{escape(title)}</title><desc id="desc">{escape(desc)}</desc>\n'
            '<g font-family="system-ui, -apple-system, Segoe UI, sans-serif">'
            + rect(.5,.5,459,height-1,"#0d141e",12,"#26384a")
            + rect(18,20,4,25,"#58a6ff",2)
            + txt(34,39,title,19,"#e6edf3",650) + body + '</g></svg>\n')

def stats_card(d,tr):
    title = "GitHub istatistikleri" if tr else "GitHub statistics"
    labels = [("repos","Açık depo" if tr else "Public repositories"),("stars","Alınan yıldız" if tr else "Stars received"),
              ("commits","Açık commit" if tr else "Public commits"),("prs","Pull request",""),
              ("issues","Issue",""),("forks","Fork","")]
    body = ""
    summary = []
    for i,item in enumerate(labels):
        key,label = item[:2]
        x,y = 20+(i%3)*142,58+(i//3)*72
        value = d.get(key)
        shown = "—" if value is None else f"{value:,}"
        body += rect(x,y,136,64,"#121e2b",7)
        body += txt(x+10,y+28,shown,22,"#58a6ff",700)
        body += txt(x+10,y+48,label,11,"#b5c4d4",500)
        summary.append(f"{label}: {shown}")
    foot = "Açık veriler · fork depoları hariç" if tr else "Public data · fork repositories excluded"
    if d.get("commits") is None:
        foot = "Commit: ilk güncelleme bekleniyor" if tr else "Commits: awaiting first refresh"
    body += txt(20,224,foot,11,"#8b9eb1")
    return svg(title, "; ".join(summary),body)

def language_card(d,tr):
    title = "Programlama dili dağılımı" if tr else "Programming language distribution"
    sizes = Counter({k:v for k,v in d["languages"].items() if v>0})
    total = sum(sizes.values())
    if not total:
        message = "Henüz dil verisi yok" if tr else "No language data yet"
        return svg(title,message,txt(20,120,message,15))
    items = sorted(sizes.items(), key=lambda item: (-item[1], item[0].casefold()))
    columns = 3 if len(items)>8 else 2
    rows = (len(items)+columns-1)//columns
    step = 24 if columns==3 else 29
    last_y = 99+(rows-1)*step
    height = max(242,last_y+56)
    body = ""
    pos = 20
    for i,(name,value) in enumerate(items):
        width = 420 * value / total
        color = COLORS.get(name,PALETTE[i%len(PALETTE)])
        body += rect(round(pos,2),65,round(width,2),12,color)
        pos += width
        x,y = 20+(i%columns)*(216 if columns==2 else 143),99+(i//columns)*step
        label_limit = 20 if columns==2 else 12
        label = name if len(name)<=label_limit else name[:label_limit-1]+"…"
        body += rect(x,y-9,9,9,color,3)
        body += txt(x+13,y,label,12 if columns==2 else 10)
        percent = "<0.1%" if 0<value/total<0.0005 else f"{value/total:.1%}"
        body += txt(x+(199 if columns==2 else 132),y,percent,12 if columns==2 else 10,"#e6edf3",600,"end")
    if d.get("basis") == "equal_repos":
        foot = "Her kod içeren depo eşit ağırlıklı" if tr else "Equal weight per repository with code"
        scope = ("Açık + seçili özel depolar · fork hariç" if tr else "Public + selected private repositories · no forks") if d.get("language_scope") == "mixed" else ("Açık depolar · fork hariç" if tr else "Public repositories · no forks")
    else:
        foot = "Kod baytlarına göre" if tr else "By code bytes"
        scope = "Açık + seçili özel depolar" if tr else "Public + selected private repositories"
    body += txt(20,height-31,foot,11,"#8b9eb1") + txt(20,height-14,scope,10,"#8b9eb1")
    summary = "; ".join(f"{n}: "+("<0.1%" if 0<v/total<0.0005 else f"{v/total:.1%}") for n,v in items)
    return svg(title,summary,body,height)

def render(data):
    OUT.mkdir(parents=True,exist_ok=True)
    results = {}
    for tr in (False,True):
        suffix = "-tr" if tr else ""
        results[f"overview{suffix}.svg"] = stats_card(data,tr)
        results[f"language-breakdown{suffix}.svg"] = language_card(data,tr)
    # Validate all four documents before touching existing files.
    for content in results.values():
        ElementTree.fromstring(content)
    for name,content in results.items():
        (OUT/name).write_text(content,encoding="utf-8")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--snapshot",type=Path,help="Render a verified offline snapshot for bootstrap/testing")
    args = parser.parse_args()
    render(json.loads(args.snapshot.read_text()) if args.snapshot else collect())
