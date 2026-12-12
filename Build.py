#!/usr/bin/env python3

import csv, io, json, math, os, re, sys, urllib.request, urllib.parse, datetime as dt
from pathlib import Path

SHEET_ID = os.environ.get("SHEET_ID") or "1ztLdTln-zPF13Dj_QOADMgGY_gYpM1GTGx_oT8JyopE"
CLASS_GID = os.environ.get("SHEET_GID") or "1553132224"        # class-level tab
LEARNER_GID = os.environ.get("LEARNERS_GID") or "1709780149"   # learner-level tab
JOBS_SHEET = os.environ.get("JOBS_SHEET", "Combined Job Profiles")  # job-openings tab (by name)
JOBS_GID = os.environ.get("JOBS_GID", "")                      # optional: fetch jobs tab by gid instead
PROGRAM = os.environ.get("PROGRAM", "")                        # optional class filter, e.g. "Devops"

# Columns dropped from the jobs tab: recruiter emails (per request), plus the Drive
# path and the raw JD text blob (file internals, not listing fields).
JOBS_DROP = {"recruiters", "drive_path", "job_desc_file_text_part_1"}

# Curriculum modules to keep, each assigned to a program (track). Every other
# module_name in the sheet (DSA, Beginner Python, ...) is dropped at build time.
# Keys match module_name in the sheet; values are (short label, track). The track
# drives the program switcher in the dashboard. MLOps and System Design (the sheet's
# "High Level Design") sit under DevOps; move them to another track by editing here.
MODULES = {
    # --- DevOps ---
    "Linux Shell Scripting and Computer Systems 1": ("Linux 1", "DevOps"),
    "Linux Shell Scripting and Computer Systems 2": ("Linux 2", "DevOps"),
    "DevOps Tools 1": ("DevOps Tools 1", "DevOps"),
    "DevOps Tools 2": ("DevOps Tools 2", "DevOps"),
    "AWS 1": ("AWS 1", "DevOps"),
    "AWS 2": ("AWS 2", "DevOps"),
    "MLOps": ("MLOps", "DevOps"),
    "High Level Design": ("System Design", "DevOps"),
    # --- Cybersecurity ---
    "Foundations & Network Security": ("Network Security", "Cybersecurity"),
    "OS & Infrastructure Security": ("OS & Infra Security", "Cybersecurity"),
    "Web, API, Application (VAPT) & Cloud Security": ("VAPT & Cloud Security", "Cybersecurity"),
    "GRC, SOC & Capstone (Blue + Red Team Integration)": ("GRC, SOC & Capstone", "Cybersecurity"),
    "AI & Cybersecurity": ("AI & Cybersecurity", "Cybersecurity"),
}
# Matching is case/whitespace tolerant so minor sheet edits don't silently drop a module.
_MLOOK = {re.sub(r"\s+", " ", k.strip()).lower(): v for k, v in MODULES.items()}
_KEEP = {m.strip() for m in os.environ.get("KEEP_MODULES", "").split(",") if m.strip()}
_TRACKS = {t.strip() for t in os.environ.get("KEEP_TRACKS", "").split(",") if t.strip()}

def module_meta(cell):
    # Return (short label, track) for a kept module, or None to drop the row.
    meta = _MLOOK.get(re.sub(r"\s+", " ", (cell or "").strip()).lower())
    if meta is None: return None
    label, track = meta
    if _KEEP and label not in _KEEP: return None
    if _TRACKS and track not in _TRACKS: return None
    return meta

_SSL_CTX = None
def ssl_ctx():
    # Built lazily so offline builds (local CSVs) never need certifi. Homebrew Python
    # ships no CA bundle wired into SSL defaults, so point it at certifi (or SSL_CERT_FILE).
    global _SSL_CTX
    if _SSL_CTX is None:
        import ssl
        cafile = os.environ.get("SSL_CERT_FILE")
        if not cafile:
            import certifi
            cafile = certifi.where()
        _SSL_CTX = ssl.create_default_context(cafile=cafile)
    return _SSL_CTX

def fetch(gid, local_env):
    if os.environ.get(local_env):                               # local CSV for offline testing
        return Path(os.environ[local_env]).read_text(encoding="utf-8-sig")
    url = f"https://docs.google.com/spreadsheets/d/{SHEET_ID}/export?format=csv&gid={gid}"
    req = urllib.request.Request(url, headers={"User-Agent": "dashboard-build"})
    raw = urllib.request.urlopen(req, timeout=60, context=ssl_ctx()).read().decode("utf-8-sig")
    if raw.lstrip().startswith("<"):
        sys.exit(f"gid {gid}: got HTML instead of CSV. Is the sheet shared as 'Anyone with the link'?")
    return raw

def day(v):
    for f in ("%m/%d/%Y", "%Y-%m-%d"):                          # US month/day/year
        try: return dt.datetime.strptime((v or "").strip(), f).date().isoformat()
        except ValueError: pass

def num(v, nd=None):
    try: x = float((v or "").strip())
    except ValueError: return None
    if math.isnan(x) or math.isinf(x): return None              # sheet contains literal "NaN"
    return round(x, nd) if nd is not None else x

def instructor_name(cell):
    # One class cell may list several emails (co-taught) and the same person appears under
    # scaler.com / interviewbit.com and with a trailing _1 account suffix. Credit the class to
    # the PRIMARY (first-listed) instructor, keyed on the local part only, so all those
    # variants collapse to one person: pragy@scaler.com == pragy@interviewbit.com,
    # akanksha.gaur@scaler.com == akanksha.gaur_1@scaler.com.
    primary = (cell or "").split(",")[0]
    local = primary.split("@")[0].strip().lower()
    local = re.sub(r"_\d+$", "", local)                         # drop _1 / _2 account suffix
    return re.sub(r"[._]+", " ", local).title() or "Unknown"

def clean(v):
    return re.sub(r"\s+", " ", (v or "").strip())

def classes():
    out = []
    for r in csv.DictReader(io.StringIO(fetch(CLASS_GID, "SHEET_CSV_FILE"))):
        d = day(r.get("class_date"))
        if not d or not (r.get("class_topic") or "").strip(): continue
        if PROGRAM and (r.get("program") or "").strip().lower() != PROGRAM.lower(): continue
        meta = module_meta(r.get("module_name"))                # drop DSA / Python / etc.
        if not meta: continue
        label, track = meta
        n = num(r.get("number_of_ratings"))
        out.append({"date": d, "instructor": instructor_name(r.get("instructor") or ""), "topic": r["class_topic"].strip(),
                    "batches": [b.strip() for b in (r.get("batches") or "").split(",") if b.strip()],
                    "module": label, "tag": label, "track": track,
                    "nRatings": int(n) if n is not None else None,
                    "rating": num(r.get("class_rating"), 2), "livePct": num(r.get("live_pct"), 1)})
    return sorted(out, key=lambda x: (x["date"], x["topic"]))

def learners():
    # Owner-run dashboard: learner names ARE shown (to act on who needs help). Contact and
    # sensitive columns (email, phone, address, resume/LinkedIn/GitHub, salary) are still left out.
    out = []
    for r in csv.DictReader(io.StringIO(fetch(LEARNER_GID, "LEARNERS_CSV_FILE"))):
        mid = (r.get("m_id") or "").strip()
        if not mid: continue
        nm = clean(r.get("name"))
        if not nm:                                              # fall back to a name derived from the email local part
            nm = re.sub(r"[._]+", " ", re.sub(r"_\d+$", "", (r.get("email") or "").split("@")[0])).title()
        pr = num(r.get("problems_solved"))
        out.append({"name": nm or "Unknown",
                    "status": (r.get("mentee_status") or "").strip(),
                    "batch": (r.get("super_batch") or "").strip(),
                    "attendance": num(r.get("overall_attendance"), 1), "assignment": num(r.get("assignment"), 1),
                    "homework": num(r.get("homework"), 1), "problems": int(pr) if pr is not None else None,
                    "psp": num(r.get("psp"), 1)})
    return out

def fetch_jobs():
    # Jobs tab is fetched by name via the gviz endpoint (no gid needed); JOBS_GID or a
    # local JOBS_CSV_FILE override it. The export disposition only matters to browsers.
    if os.environ.get("JOBS_CSV_FILE"):
        return Path(os.environ["JOBS_CSV_FILE"]).read_text(encoding="utf-8-sig")
    if JOBS_GID:
        return fetch(JOBS_GID, "JOBS_CSV_FILE")
    url = (f"https://docs.google.com/spreadsheets/d/{SHEET_ID}/gviz/tq"
           f"?tqx=out:csv&sheet={urllib.parse.quote(JOBS_SHEET)}")
    req = urllib.request.Request(url, headers={"User-Agent": "dashboard-build"})
    raw = urllib.request.urlopen(req, timeout=60, context=ssl_ctx()).read().decode("utf-8-sig")
    if raw.lstrip().startswith("<"):
        sys.exit(f"jobs tab '{JOBS_SHEET}': got HTML instead of CSV. Is the sheet shared as 'Anyone with the link'?")
    return raw

def role_group(title, intern):
    # Normalise messy job titles into (family, seniority, roleGroup) so openings can be
    # charted by kind of role. Heuristic, title-keyword based.
    t = (title or "").lower()
    if intern or re.search(r"intern|trainee|apprentice|\bgat\b", t):
        return "Intern/Trainee", "Intern", "Intern/Trainee"
    if re.search(r"site reliability|\bsre\b", t): fam = "SRE"
    elif re.search(r"devsecops|security|\bvapt\b|\bsoc\b|\bgrc\b", t): fam = "DevSecOps/Security"
    elif re.search(r"platform", t): fam = "Platform"
    elif re.search(r"mlops|dataops|machine learning|\bml\b|\bdata\b", t): fam = "Data/ML Ops"
    elif re.search(r"\bcloud\b", t): fam = "Cloud"
    else: fam = "DevOps"
    if re.search(r"principal|staff|architect|\blead\b|\bhead\b|director|manager|master", t): sen = "Lead/Principal"
    elif re.search(r"senior|\bsr\b|sr\.|\biii\b|\bl3\b", t): sen = "Senior"
    elif re.search(r"associate|junior|\bjr\b|fresher|graduate|\bl1\b", t): sen = "Associate"
    else: sen = "Mid"
    base = {"DevOps": "DevOps Engineer", "SRE": "SRE", "Cloud": "Cloud Engineer",
            "Platform": "Platform Engineer", "DevSecOps/Security": "DevSecOps",
            "Data/ML Ops": "DataOps/MLOps"}[fam]
    rg = base if sen == "Mid" else f"{sen.split('/')[0]} {base}"
    return fam, sen, rg

def jobs():
    # One row per opening. Recruiter emails, Drive path and the JD text blob are dropped;
    # everything else is kept. Experience is in months in the sheet; CTC in LPA, stipend monthly.
    out = []
    for r in csv.DictReader(io.StringIO(fetch_jobs())):
        company, title = clean(r.get("Company Name")), clean(r.get("Job Title"))
        if not company and not title: continue
        intern = num(r.get("Role Type")) == 1
        fam, sen, rg = role_group(title, intern)
        out.append({
            "id": clean(r.get("Job Profile ID")), "title": title, "company": company,
            "program": clean(r.get("Program")),
            "family": fam, "seniority": sen, "roleGroup": rg,
            "minExp": num(r.get("Min Experience")), "maxExp": num(r.get("Max Experience")),
            "minCtc": num(r.get("Min CTC"), 2), "maxCtc": num(r.get("Max CTC"), 2),
            "notice": num(r.get("Preferred Notice Period")),
            "negotiable": num(r.get("Open For Discussion CTC")) == 1,
            "intern": intern,
            "stipend": num(r.get("Stipend")), "openings": num(r.get("Openings Count")),
            "lastDate": day(r.get("Last Date To Apply")),
            "e2": num(r.get("E2 Eligible Users")), "e3": num(r.get("E3 Eligible Users")), "e5": num(r.get("E5 Eligible Users")),
            "apps": num(r.get("Applications")), "resume": num(r.get("Resume Sent")),
            "shortlisted": num(r.get("Shortlisted")), "interviewed": num(r.get("Interviewed")), "offers": num(r.get("Offers")),
        })
    return sorted(out, key=lambda x: (x["lastDate"] or "", x["id"]), reverse=True)

def main():
    C, L, J = classes(), learners(), jobs()
    if not C: sys.exit("No valid class rows parsed; refusing to publish")
    if not L: sys.exit("No valid learner rows parsed; refusing to publish")
    out = Path("dist"); out.mkdir(exist_ok=True)
    # data.json is handy for local debugging but holds the raw rows; set SKIP_DATA_JSON=1 so it is
    # never written on a public deploy (the data still lives inline in index.html — see README).
    if not os.environ.get("SKIP_DATA_JSON"):
        (out / "data.json").write_text(json.dumps({"classes": C, "learners": L, "jobs": J}, indent=1), encoding="utf-8")
    enc = lambda x: json.dumps(x, separators=(",", ":")).replace("</", "<\\/")
    stamp = dt.datetime.now(dt.timezone.utc).strftime("%d %b %Y, %H:%M UTC")
    html = Path("template.html").read_text(encoding="utf-8")
    html = (html.replace("/*__DATA__*/[]", enc(C)).replace("/*__LEARNERS__*/[]", enc(L)).replace("/*__JOBS__*/[]", enc(J))
                .replace("__UPDATED__", stamp)
                .replace("__SHEET_URL__", f"https://docs.google.com/spreadsheets/d/{SHEET_ID}/edit"))
    (out / "index.html").write_text(html, encoding="utf-8")
    tracks = {}
    for c in C: tracks.setdefault(c["track"], 0); tracks[c["track"]] += 1
    summary = "; ".join(f"{t}: {n} classes" for t, n in sorted(tracks.items()))
    print(f"Built dashboard: {len(C)} classes, {len(L)} learners, {len(J)} job openings ({summary})")

if __name__ == "__main__":
    main()
