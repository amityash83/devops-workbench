"""Shared parsing of the work tracker (TRACKER_FILE, default <IAC_REPO>/WORK_STATUS.md) for tracker-brief,
tracker-archive and brief-facts.

Layout it expects (markdown):
  ## Active work (updated YYYY-MM-DD)     first table below it = the active rows (Item | State | Next step | Depends)
  ## Log ...                              dated entries after it: "## YYYY-MM-DD <title>" until the end of the file
"""
import datetime as dt
import os
import re

ENTRY = re.compile(r"^##\s+(\d{4}-\d{2}-\d{2})\b\s*[—–-]*\s*(.*)$")


def path(cfg):
    return os.path.expanduser(cfg.get("TRACKER_FILE", os.path.join(os.path.expanduser(cfg.repo), "WORK_STATUS.md")))


def archive_path(cfg, tracker):
    root, ext = os.path.splitext(tracker)
    return os.path.expanduser(cfg.get("TRACKER_ARCHIVE_FILE", f"{root}-archive{ext}"))


def active(lines):
    """(updated date or None, header cells, [cells]) of the first table under '## Active work'."""
    start = next((i for i, ln in enumerate(lines) if re.match(r"^##\s+Active work", ln, re.I)), None)
    if start is None:
        return None, [], []
    m = re.search(r"updated (\d{4}-\d{2}-\d{2})", lines[start])
    updated = dt.date.fromisoformat(m[1]) if m else None
    header, rows = [], []
    for ln in lines[start + 1:]:
        if ln.startswith("## ") or ln.strip() == "---":
            break
        if not ln.startswith("|"):
            continue
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if not header:
            header = cells
            continue
        if set("".join(cells)) <= set("-: "):
            continue
        rows.append(cells)
    return updated, header, rows


def log_entries(lines):
    """[(date, title, first_line_index, end_index_exclusive)] of dated '## YYYY-MM-DD' entries after '## Log'."""
    start = next((i for i, ln in enumerate(lines) if re.match(r"^##\s+Log\b", ln, re.I)), None)
    if start is None:
        return []
    heads = [(i, ENTRY.match(ln)) for i, ln in enumerate(lines) if i > start and ln.startswith("## ")]
    out = []
    for k, (i, m) in enumerate(heads):
        end = heads[k + 1][0] if k + 1 < len(heads) else len(lines)
        if m:
            out.append((dt.date.fromisoformat(m[1]), m[2].strip(), i, end))
    return out


def col(header, *names):
    """Index of the first header cell containing one of the names (case-insensitive), else None."""
    for n in names:
        for i, h in enumerate(header):
            if n.lower() in h.lower():
                return i
    return None


def short(text, n):
    t = re.sub(r"\s+", " ", text).strip()
    return t if len(t) <= n else t[: n - 1].rstrip() + "…"
 