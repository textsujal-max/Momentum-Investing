"""Step 0: read every NSE Indices press release and pull out Nifty 500 changes.

Run:  python backtest/survivorship/parse_press_releases.py CACHE_DIR
Needs the 'pdftotext' program (poppler-utils). Writes data/universe/nifty500_changes_parsed.csv.

1. niftyindices.com/media-center/press-release lists every release since 2004 (date, title, PDF link).
2. We download the equity-index ones (skipping bond, SME, launches) and turn them into text.
3. In each release we find the section headed 'NIFTY 500' (or 'CNX 500' before 2015) and read the
   tables under 'being excluded' and 'being included'. The effective date is the last
   'effective from <date>' sentence above that section.
Special cases the parser cannot know (e.g. the March 2020 review that was cancelled because of
COVID) are fixed by hand in data/universe/manual_fixes.csv, each with the reason.
"""
import glob, os, re, subprocess, sys
import pandas as pd, requests

C = sys.argv[1]
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
H = {"User-Agent": "Mozilla/5.0"}
os.makedirs(f"{C}/pr", exist_ok=True); os.makedirs(f"{C}/prtxt", exist_ok=True)

html = requests.get("https://www.niftyindices.com/media-center/press-release", headers=H, timeout=60).text
items = re.findall(r'data-date="([^"]+)"[^>]*>\s*<p>.*?</p>\s*<a href=\'([^\']+)\'[^>]*>(.*?)</a>', html, re.S)
pr = pd.DataFrame(items, columns=["date", "url", "title"])
pr["date"] = pd.to_datetime(pr.date); pr["title"] = pr.title.str.replace(r"\s+", " ", regex=True).str.strip()
pr = pr[(pr.date >= "2013-06-01") & ~pr.title.str.contains(
    "Fixed Income|SDL|SME|G-Sec|Bharat Bond|T-Bill|Gilt|Target Maturity|launch|Bond", case=False)]
for u in pr.url:
    f = f"{C}/pr/{os.path.basename(u)}"
    if not os.path.exists(f):
        r = requests.get("https://www.niftyindices.com" + u, headers=H, timeout=60)
        if r.status_code == 200 and r.content[:4] == b"%PDF":
            open(f, "wb").write(r.content)
    t = f"{C}/prtxt/{os.path.basename(u)[:-4]}.txt"
    if os.path.exists(f) and not os.path.exists(t):
        subprocess.run(["pdftotext", "-layout", f, t], stderr=subprocess.DEVNULL)

HEAD = re.compile(r'^\s*\(?([0-9]{1,2}|[a-z])[\).]\s+(.{3,80}?)\s*:?\s*$')
ROW = re.compile(r'^\s*(\d{1,3})\.?\s+(.+?)\s{2,}([A-Z0-9][A-Z0-9&\-_.]*)\s*$')
EFF = re.compile(r'effective\s+(?:from\s+)?(?:\w+\s+)?([A-Z][a-z]+ \d{1,2}, ?\d{4})', re.S)
norm = lambda s: re.sub(r'[^a-z0-9]', '', s.lower().replace('index', ''))
out = []
for f in sorted(glob.glob(f"{C}/prtxt/*.txt")):
    txt = open(f, encoding="utf8", errors="ignore").read()
    if not re.search(r'(nifty|cnx)\s?500', txt, re.I):
        continue
    lines = txt.splitlines()
    effs = EFF.findall(re.sub(r'\s+', ' ', txt))
    sec = None; mode = None; cur = effs[0] if effs else None
    for i, ln in enumerate(lines):
        r = ROW.match(ln)
        if not r:
            e = EFF.findall(re.sub(r'\s+', ' ', ln + ' ' + (lines[i + 1] if i + 1 < len(lines) else '')))
            if e and not re.search(r'revoked|announced|continue', ln, re.I):
                cur = e[0]
            m = HEAD.match(ln)
            if m:
                sec = norm(m.group(2)); mode = None; continue
            if re.search(r'being excluded|exclusions?\b\s*:?\s*$', ln, re.I): mode = 'OUT'
            elif re.search(r'being included|inclusions?\b\s*:?\s*$', ln, re.I): mode = 'IN'
            continue
        if sec in ('nifty500', 'cnx500') and mode:
            out.append((os.path.basename(f), sec, mode, r.group(3), r.group(2).strip(), cur, len(set(effs))))
df = pd.DataFrame(out, columns=['file', 'sec', 'side', 'symbol', 'name', 'eff', 'n_eff'])
df.to_csv(f"{ROOT}/data/universe/nifty500_changes_parsed.csv", index=False)
print(len(df), "change rows from", df.file.nunique(), "press releases")
