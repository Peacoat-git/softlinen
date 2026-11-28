"""Weekly, every template site: Google Search clicks and impressions per page over the last 90 days,
written to data/popular.json in the site repo. The site templates read it to order the homepage,
related links and the "Popular guides" sidebar by what searchers actually see and click.
A repo is committed only when its scores changed.
Needs GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, GOOGLE_REFRESH_TOKEN (Search Console read) and GH_TOKEN (contents write on peacoat-sites).
Usage: python popular_pages.py [--out-dir DIR] [repo ...]   (--out-dir writes DIR/<repo>/data/popular.json instead of committing)"""
import json
import os
import sys
import time
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import quote, urlparse

import requests

SITES = {
    "keto-living-guide": "ketolivingguide.com", "solar-home-planner": "solarhomeplanner.com",
    "pet-doctor-guide": "petdoctorguide.com", "rv-life-guide": "rv-life-guide.com",
    "mortgage-advisor-guide": "mortgageadvisorguide.com", "home-insurance-guide": "homeinsuranceclear.com",
    "small-biz-finance-guide": "smallbizfinanceguide.com", "seniorstrength": "seniorstrength.today",
    "chicken-keeper-guide": "chickenkeeperguide.com", "fixitrightway": "fixitrightway.com",
    "injury-victim-guide": "injuryvictimguide.com", "medicare-starter": "medicarestarter.com",
    "therapy-finder-guide": "therapyfinderguide.com", "gamedevproducer": "gamedevproducer.com",
}
PATH = "data/popular.json"
args = sys.argv[1:]
OUT = None
if "--out-dir" in args:
    i = args.index("--out-dir")
    OUT = Path(args[i + 1])
    del args[i:i + 2]
REPOS = args or list(SITES)

tok = requests.post("https://oauth2.googleapis.com/token", data={
    "client_id": os.environ["GOOGLE_CLIENT_ID"], "client_secret": os.environ["GOOGLE_CLIENT_SECRET"],
    "refresh_token": os.environ["GOOGLE_REFRESH_TOKEN"], "grant_type": "refresh_token"}, timeout=30).json()["access_token"]
G = {"Authorization": f"Bearer {tok}"}
GH = {"Authorization": f"token {os.environ.get('GH_TOKEN', '')}", "Accept": "application/vnd.github+json"}
end = date.today() - timedelta(days=2)
start = end - timedelta(days=89)


def scores(dom):
    for prop in (f"sc-domain:{dom}", f"https://{dom}/"):
        r = requests.post(f"https://www.googleapis.com/webmasters/v3/sites/{quote(prop, safe='')}/searchAnalytics/query", headers=G, timeout=60,
                          json={"startDate": str(start), "endDate": str(end), "dimensions": ["page"], "rowLimit": 5000})
        if r.status_code == 200:
            break
    r.raise_for_status()
    out = {}
    for row in r.json().get("rows", []):
        path = urlparse(row["keys"][0]).path
        if path != "/":
            out[path] = out.get(path, 0) + round(row["clicks"] * 10 + row["impressions"])
    return dict(sorted(out.items(), key=lambda kv: (-kv[1], kv[0])))


def gh(method, url, body=None):
    r = requests.request(method, f"https://api.github.com/repos/peacoat-sites/{url}", headers=GH, json=body, timeout=60)
    r.raise_for_status()
    return r.json()


def commit(repo, text):
    blob = gh("POST", f"{repo}/git/blobs", {"content": text, "encoding": "utf-8"})["sha"]
    for attempt in range(4):
        head = gh("GET", f"{repo}/git/ref/heads/main")["object"]["sha"]
        tree = gh("POST", f"{repo}/git/trees", {"base_tree": gh("GET", f"{repo}/git/commits/{head}")["tree"]["sha"],
                                                "tree": [{"path": PATH, "mode": "100644", "type": "blob", "sha": blob}]})["sha"]
        c = gh("POST", f"{repo}/git/commits", {"message": f"data: popular pages from Search Console ({start} to {end})", "tree": tree, "parents": [head]})["sha"]
        r = requests.patch(f"https://api.github.com/repos/peacoat-sites/{repo}/git/refs/heads/main", headers=GH, json={"sha": c}, timeout=60)
        if r.status_code == 422:
            time.sleep(5 * (attempt + 1))
            continue
        r.raise_for_status()
        if gh("GET", f"{repo}/git/ref/heads/main")["object"]["sha"] == c:
            return c[:8]
    raise RuntimeError(f"{repo}: ref update kept failing")


failed = 0
for repo in REPOS:
    try:
        pages = scores(SITES[repo])
        text = json.dumps({"source": "Google Search Console, clicks x10 + impressions per page", "start": str(start), "end": str(end), "pages": pages}, indent=1) + "\n"
        if OUT:
            (OUT / repo / "data").mkdir(parents=True, exist_ok=True)
            (OUT / repo / PATH).write_text(text, encoding="utf-8")
            print(f"{repo:<24} {len(pages):>4} pages written")
            continue
        r = requests.get(f"https://api.github.com/repos/peacoat-sites/{repo}/contents/{PATH}", headers={**GH, "Accept": "application/vnd.github.raw"}, timeout=60)
        if r.status_code == 200 and json.loads(r.text).get("pages") == pages:
            print(f"{repo:<24} {len(pages):>4} pages, unchanged")
            continue
        print(f"{repo:<24} {len(pages):>4} pages, committed {commit(repo, text)}")
    except Exception as e:
        failed += 1
        print(f"{repo:<24} FAILED: {e}")
sys.exit(1 if failed else 0)
