import zipfile, os, fnmatch

ARCHIVE = "simulacrum_deploy.zip"
EXCLUDES = [
    "*.pyc", "__pycache__", ".venv", "venv", "env",
    ".git", ".gitignore", "instance", "*.db", "*.sqlite3",
    ".env", "build_zip.py", "uploads",
    ".vscode", ".idea",  # editor config — local only
    ".claude",           # Claude Code skills and settings — tooling, not app code
    ".htaccess",        # cPanel owns this — never overwrite it
    "passenger_wsgi.py", # cPanel generates this wrapper — our app lives in wsgi.py
    "*.egg-info", "dist", "build",
    "*.zip",             # never bundle old deploy zips into the new one
    "*.log",             # server/debug logs
    "*.log.*",           # rotated logs — "*.log" misses error.log.1, and a 2 MB
                         # rotated error log full of stack traces has no business
                         # in a deploy artifact
    "docs",              # PRD/requirements docs — not needed on server
    "worker",            # Run Videos render worker: runs off cPanel (worker/README.md)
    "founder_private",   # Founder Track uploads/pitch drafts: server data, never shipped
    "*.mp4",             # large marketing videos — already on server, rarely change
    "app/static/qr/*",   # bio QR codes are generated on the server at publish; local ones are test output
]

def should_exclude(path):
    norm = path.replace("\\", "/")
    parts = norm.split("/")
    for pat in EXCLUDES:
        if fnmatch.fnmatch(norm, pat):
            return True
        for part in parts:
            if fnmatch.fnmatch(part, pat):
                return True
    return False

count = 0
with zipfile.ZipFile(ARCHIVE, "w", zipfile.ZIP_DEFLATED) as zf:
    for root, dirs, files in os.walk("."):
        dirs[:] = [
            d for d in dirs
            if not should_exclude(os.path.join(root, d).lstrip("./\\"))
        ]
        for f in files:
            full = os.path.join(root, f)
            rel = os.path.relpath(full, ".").replace("\\", "/")
            if rel == ARCHIVE:
                continue
            if not should_exclude(rel):
                zf.write(full, rel)
                count += 1

size = os.path.getsize(ARCHIVE)
print(f"Done. {ARCHIVE} — {count} files, {size // 1024} KB")
