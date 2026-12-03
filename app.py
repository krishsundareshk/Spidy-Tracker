#!/usr/bin/env python3
"""Spider-Log: Linux desktop day planner, habit tracker & LLM behavioral study."""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import secrets
import threading
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

APP_DIR = Path(__file__).resolve().parent
UI_DIR = APP_DIR / "ui"
ICON_PATH = APP_DIR / "assets" / "spider-icon.svg"
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

DEFAULT_PROFILE = """# Behavioral Study — Living Profile

_No AI analysis yet. Log your sleep, tasks, and field notes, then hit **Send to Karen AI** to start building your behavioral study._

## Sleep & Energy Patterns
- Pending data.

## Productivity & Focus Triggers
- Pending data.

## Category Balance & Habits
- Pending data.

## Blockers & Friction Points
- Pending data.

## Actionable Experiments
- Pending data.
"""

DEFAULT_CONFIG = {
    "provider": "ollama",
    "model": "llama3.2",
    "api_key": "",
    "base_url": "http://127.0.0.1:11434",
}

DEFAULT_CATEGORIES = [
    "Deep Work",
    "Health",
    "Learning",
    "Personal",
    "Admin",
    "Side Project",
]

DEFAULT_HABITS = [
    {"id": "hydrate", "name": "Hydrate 3L Water", "category": "Health"},
    {"id": "move", "name": "Workout / Move 30m", "category": "Health"},
    {"id": "read", "name": "Read / Learn 20m", "category": "Learning"},
    {"id": "screens", "name": "No Phone Before Bed", "category": "Personal"},
]

VALID_MOODS = {"", "Fired Up", "Locked In", "Steady", "Stretched", "Drained"}


def get_data_dir() -> Path:
    env_dir = os.environ.get("SPIDER_HABITS_DATA_DIR")
    if env_dir:
        base = Path(env_dir)
    else:
        xdg = os.environ.get("XDG_DATA_HOME")
        base = (Path(xdg) if xdg else Path.home() / ".local" / "share") / "spider-habits"
    (base / "days").mkdir(parents=True, exist_ok=True)
    return base


def atomic_write(path: Path, text: str, mode: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + f".tmp.{os.getpid()}.{threading.get_ident()}")
    tmp.write_text(text, encoding="utf-8")
    if mode is not None:
        os.chmod(tmp, mode)
    os.replace(tmp, path)


def validate_date(date_str: str) -> str:
    if not isinstance(date_str, str) or not DATE_RE.match(date_str):
        raise ValueError("Invalid date format; expected YYYY-MM-DD")
    dt.date.fromisoformat(date_str)  # validates calendar date
    return date_str


def compute_sleep_hours(bedtime: str, waketime: str) -> float | None:
    """Compute duration in hours between HH:MM strings, handling overnight sleep."""
    try:
        bh, bm = (int(x) for x in bedtime.split(":"))
        wh, wm = (int(x) for x in waketime.split(":"))
        if not (0 <= bh <= 23 and 0 <= bm <= 59 and 0 <= wh <= 23 and 0 <= wm <= 59):
            return None
    except Exception:
        return None
    start = bh * 60 + bm
    end = wh * 60 + wm
    diff = (end - start) % (24 * 60)
    return round(diff / 60.0, 2)


def empty_day(date_str: str) -> dict[str, Any]:
    return {
        "date": date_str,
        "sleep": {"bedtime": "", "waketime": "", "hours": None, "quality": 3},
        "mood": "",
        "top_priority": "",
        "habits_done": [],
        "tasks": [],
        "journal": "",
        "ai_debrief": "",
        "ai_updated_at": "",
    }


def load_habits(data_dir: Path) -> list[dict[str, str]]:
    path = data_dir / "habits.json"
    if not path.exists():
        atomic_write(path, json.dumps(DEFAULT_HABITS, indent=2))
        return list(DEFAULT_HABITS)
    try:
        items = json.loads(path.read_text(encoding="utf-8"))
        return [h for h in items if isinstance(h, dict) and h.get("id") and h.get("name")]
    except Exception:
        return list(DEFAULT_HABITS)


def save_habits(data_dir: Path, items: list[dict[str, Any]]) -> list[dict[str, str]]:
    cleaned = []
    seen = set()
    for h in items:
        name = str(h.get("name", "")).strip()[:80]
        if not name:
            continue
        hid = str(h.get("id") or secrets.token_hex(4))[:24]
        if hid in seen:
            continue
        seen.add(hid)
        cleaned.append({
            "id": hid,
            "name": name,
            "category": (str(h.get("category") or "Health").strip() or "Health")[:40],
        })
    atomic_write(data_dir / "habits.json", json.dumps(cleaned, indent=2))
    return cleaned


def load_day(data_dir: Path, date_str: str) -> dict[str, Any]:
    date_str = validate_date(date_str)
    path = data_dir / "days" / f"{date_str}.json"
    if not path.exists():
        return empty_day(date_str)
    data = json.loads(path.read_text(encoding="utf-8"))
    base = empty_day(date_str)
    base.update(data)
    base["date"] = date_str
    return base


def save_day(data_dir: Path, payload: dict[str, Any]) -> dict[str, Any]:
    date_str = validate_date(payload.get("date", ""))
    sleep_in = payload.get("sleep") or {}
    bedtime = str(sleep_in.get("bedtime", "") or "")[:5]
    waketime = str(sleep_in.get("waketime", "") or "")[:5]
    hours = sleep_in.get("hours")
    if hours in ("", None) and bedtime and waketime:
        hours = compute_sleep_hours(bedtime, waketime)
    elif hours not in ("", None):
        hours = max(0.0, min(24.0, round(float(hours), 2)))
    else:
        hours = None
    quality = int(sleep_in.get("quality", 3) or 3)
    quality = max(1, min(5, quality))

    mood = str(payload.get("mood", "") or "").strip()
    if mood not in VALID_MOODS:
        mood = ""

    top_priority = str(payload.get("top_priority", "") or "").strip()[:180]
    habits_done = sorted({str(h)[:24] for h in (payload.get("habits_done") or []) if str(h).strip()})

    tasks_out = []
    for t in payload.get("tasks") or []:
        text = str(t.get("text", "")).strip()
        if not text:
            continue
        prio = "high" if str(t.get("priority", "normal")).lower() == "high" else "normal"
        tasks_out.append({
            "id": str(t.get("id") or secrets.token_hex(4)),
            "text": text[:300],
            "category": (str(t.get("category") or "Personal").strip() or "Personal")[:40],
            "priority": prio,
            "done": bool(t.get("done", False)),
        })

    existing = load_day(data_dir, date_str)
    record = {
        "date": date_str,
        "sleep": {
            "bedtime": bedtime,
            "waketime": waketime,
            "hours": hours,
            "quality": quality,
        },
        "mood": mood,
        "top_priority": top_priority,
        "habits_done": habits_done,
        "tasks": tasks_out,
        "journal": str(payload.get("journal", "") or ""),
        "ai_debrief": str(payload.get("ai_debrief", existing.get("ai_debrief", "")) or ""),
        "ai_updated_at": str(payload.get("ai_updated_at", existing.get("ai_updated_at", "")) or ""),
    }
    atomic_write(data_dir / "days" / f"{date_str}.json", json.dumps(record, indent=2))
    return record


def carry_over_tasks(data_dir: Path, date_str: str) -> tuple[dict[str, Any], int]:
    """Copy unfinished tasks from yesterday into date_str without duplicates."""
    target_d = dt.date.fromisoformat(validate_date(date_str))
    prev_ds = (target_d - dt.timedelta(days=1)).isoformat()
    prev_day = load_day(data_dir, prev_ds)
    cur_day = load_day(data_dir, date_str)

    existing_keys = {(t["text"].strip().lower(), t["category"]) for t in cur_day["tasks"]}
    added = 0
    for t in prev_day["tasks"]:
        if t.get("done"):
            continue
        key = (t["text"].strip().lower(), t["category"])
        if key in existing_keys:
            continue
        cur_day["tasks"].append({
            "id": secrets.token_hex(4),
            "text": t["text"],
            "category": t["category"],
            "priority": t.get("priority", "normal"),
            "done": False,
        })
        existing_keys.add(key)
        added += 1

    if added:
        cur_day = save_day(data_dir, cur_day)
    return cur_day, added


def load_profile(data_dir: Path) -> str:
    path = data_dir / "profile.md"
    if not path.exists():
        atomic_write(path, DEFAULT_PROFILE)
        return DEFAULT_PROFILE
    return path.read_text(encoding="utf-8")


def save_profile(data_dir: Path, content: str) -> str:
    atomic_write(data_dir / "profile.md", content)
    return content


def load_config(data_dir: Path) -> dict[str, Any]:
    path = data_dir / "config.json"
    cfg = dict(DEFAULT_CONFIG)
    if path.exists():
        try:
            cfg.update(json.loads(path.read_text(encoding="utf-8")))
        except Exception:
            pass
    return cfg


def save_config(data_dir: Path, payload: dict[str, Any]) -> dict[str, Any]:
    cfg = load_config(data_dir)
    provider = str(payload.get("provider", cfg["provider"])).strip().lower()
    if provider not in {"ollama", "gemini", "openai", "anthropic"}:
        raise ValueError("Unsupported provider")
    cfg["provider"] = provider
    cfg["model"] = str(payload.get("model", cfg["model"])).strip()
    if "api_key" in payload:
        cfg["api_key"] = str(payload["api_key"]).strip()
    if "base_url" in payload:
        cfg["base_url"] = str(payload["base_url"]).strip().rstrip("/")
    atomic_write(data_dir / "config.json", json.dumps(cfg, indent=2), mode=0o600)
    return cfg


def get_recent_summary(data_dir: Path, end_date_str: str, days: int = 7) -> dict[str, Any]:
    end_d = dt.date.fromisoformat(validate_date(end_date_str))
    habits = load_habits(data_dir)
    series = []
    category_counts: dict[str, dict[str, int]] = {}
    streak = 0
    counting_streak = True

    # Load last 28 days once for both 7-day series, streaks, and patrol heatmap
    window_days = max(days, 28)
    window_recs: list[tuple[dt.date, dict[str, Any]]] = []
    for offset in range(window_days - 1, -1, -1):
        d = end_d - dt.timedelta(days=offset)
        window_recs.append((d, load_day(data_dir, d.isoformat())))

    for d, rec in window_recs[-days:]:
        ds = d.isoformat()
        tasks = rec["tasks"]
        done = sum(1 for t in tasks if t["done"])
        total = len(tasks)
        for t in tasks:
            cat = t["category"]
            entry = category_counts.setdefault(cat, {"done": 0, "total": 0})
            entry["total"] += 1
            if t["done"]:
                entry["done"] += 1
        h_done = len(rec.get("habits_done") or [])
        has_activity = bool(tasks or h_done or rec["journal"].strip() or rec["sleep"]["hours"] is not None)
        series.append({
            "date": ds,
            "label": d.strftime("%a %d"),
            "sleep_hours": rec["sleep"]["hours"],
            "sleep_quality": rec["sleep"]["quality"],
            "mood": rec.get("mood", ""),
            "tasks_done": done,
            "tasks_total": total,
            "habits_done": h_done,
            "habits_total": len(habits),
            "has_journal": bool(rec["journal"].strip()),
            "has_activity": has_activity,
        })

    # Overall active logging streak across the 28-day window
    for _d, rec in reversed(window_recs):
        active = bool(
            rec["tasks"]
            or rec.get("habits_done")
            or rec["journal"].strip()
            or rec["sleep"]["hours"] is not None
        )
        if counting_streak and active:
            streak += 1
        else:
            counting_streak = False

    # Per-habit streaks ending on end_date
    habit_streaks: dict[str, int] = {}
    for h in habits:
        hid = h["id"]
        h_streak = 0
        for _d, rec in reversed(window_recs):
            if hid in (rec.get("habits_done") or []):
                h_streak += 1
            else:
                break
        habit_streaks[hid] = h_streak

    # 28-day patrol heatmap (0..4 intensity)
    heatmap = []
    for d, rec in window_recs[-28:]:
        score = 0
        if rec["sleep"]["hours"] is not None:
            score += 1
        if rec["journal"].strip():
            score += 1
        if rec.get("habits_done"):
            score += 1
        if any(t.get("done") for t in rec["tasks"]):
            score += 1
        heatmap.append({
            "date": d.isoformat(),
            "label": d.strftime("%b %d"),
            "level": score,
        })

    logged_dates = sorted(
        p.stem for p in (data_dir / "days").glob("*.json") if DATE_RE.match(p.stem)
    )
    return {
        "series": series,
        "categories": category_counts,
        "streak": streak,
        "habit_streaks": habit_streaks,
        "heatmap": heatmap,
        "logged_dates": logged_dates,
    }


def build_analysis_prompt(
    day: dict[str, Any],
    profile: str,
    recent: dict[str, Any],
    habits: list[dict[str, str]] | None = None,
) -> str:
    tasks = day["tasks"]
    done = [t for t in tasks if t["done"]]
    missed = [t for t in tasks if not t["done"]]

    cat_lines = []
    by_cat: dict[str, list[dict[str, Any]]] = {}
    for t in tasks:
        by_cat.setdefault(t["category"], []).append(t)
    for cat, items in by_cat.items():
        c_done = sum(1 for i in items if i["done"])
        cat_lines.append(f"- {cat}: {c_done}/{len(items)} done")

    habit_lines = []
    done_set = set(day.get("habits_done") or [])
    h_streaks = recent.get("habit_streaks") or {}
    for h in habits or []:
        mark = "x" if h["id"] in done_set else " "
        st = h_streaks.get(h["id"], 0)
        habit_lines.append(f"- [{mark}] {h['name']} ({h['category']}) — streak: {st}d")

    recent_lines = []
    for r in recent["series"]:
        sh = f"{r['sleep_hours']}h" if r["sleep_hours"] is not None else "n/a"
        recent_lines.append(
            f"- {r['date']}: sleep={sh} (q={r['sleep_quality']}/5), mood={r.get('mood') or 'n/a'}, "
            f"habits={r.get('habits_done', 0)}/{r.get('habits_total', 0)}, "
            f"tasks={r['tasks_done']}/{r['tasks_total']}, journal={'yes' if r['has_journal'] else 'no'}"
        )

    sleep = day["sleep"]
    sleep_desc = (
        f"bedtime={sleep['bedtime'] or 'n/a'}, waketime={sleep['waketime'] or 'n/a'}, "
        f"hours={sleep['hours'] if sleep['hours'] is not None else 'n/a'}, quality={sleep['quality']}/5"
    )

    def fmt_task(t: dict[str, Any]) -> str:
        p = "[HIGH] " if t.get("priority") == "high" else ""
        return f"{p}({t['category']}) {t['text']}"

    return f"""You are KAREN, a sharp, empathetic personal behavioral analyst embedded in the user's daily planner.
Your job is to study the user's sleep, mood, recurring core rituals, completed/missed tasks, category balance, and journal entry, then:
1. Give a concise, insightful Daily Debrief (patterns noticed today, honest feedback, 1-2 concrete tweaks for tomorrow).
2. Update their living Behavioral Study Profile in Markdown so it accumulates real long-term insights about their energy curves, sleep impact, procrastination triggers, strengths, and habit patterns. Preserve valid older insights and refine/replace outdated ones.

CURRENT BEHAVIORAL PROFILE:
{profile}

LAST 7 DAYS SUMMARY:
{chr(10).join(recent_lines)}

TODAY'S LOG ({day['date']}):
Main Objective: {day.get('top_priority') or '(Not set)'}
Mood: {day.get('mood') or '(Not logged)'}
Sleep: {sleep_desc}

Core Daily Rituals:
{chr(10).join(habit_lines) or "- None configured"}

Tasks Completed ({len(done)}/{len(tasks)}):
{chr(10).join(f"- [x] {fmt_task(t)}" for t in done) or "- None"}

Tasks Not Completed ({len(missed)}):
{chr(10).join(f"- [ ] {fmt_task(t)}" for t in missed) or "- None"}

Category Breakdown:
{chr(10).join(cat_lines) or "- None"}

Journal / Field Notes:
{day['journal'].strip() or "(No journal entry written today.)"}

Respond using EXACTLY these two XML-style tags and nothing outside them:
<DEBRIEF>
(Markdown daily debrief for {day['date']}: keep it under 220 words, direct, specific to today's data.)
</DEBRIEF>
<UPDATED_PROFILE>
(Complete updated Markdown behavioral study profile starting with '# Behavioral Study — Living Profile'.)
</UPDATED_PROFILE>
"""


def parse_llm_response(raw_text: str, current_profile: str) -> tuple[str, str]:
    debrief_m = re.search(r"<DEBRIEF>\s*(.*?)\s*</DEBRIEF>", raw_text, re.DOTALL | re.IGNORECASE)
    profile_m = re.search(
        r"<UPDATED_PROFILE>\s*(.*?)\s*</UPDATED_PROFILE>", raw_text, re.DOTALL | re.IGNORECASE
    )
    debrief = debrief_m.group(1).strip() if debrief_m else raw_text.strip()
    updated_profile = profile_m.group(1).strip() if profile_m else current_profile
    return debrief, updated_profile


def http_json(url: str, body: dict[str, Any] | None = None, headers: dict[str, str] | None = None, timeout: int = 120) -> Any:
    hdrs = {"Content-Type": "application/json", **(headers or {})}
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, headers=hdrs, method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"HTTP {e.code}: {detail}") from e
    except urllib.error.URLError as e:
        raise RuntimeError(f"Connection failed: {e.reason}") from e


def call_llm(cfg: dict[str, Any], prompt: str) -> str:
    provider = cfg.get("provider", "ollama")
    model = cfg.get("model", "").strip()
    api_key = cfg.get("api_key", "").strip()
    base_url = (cfg.get("base_url") or "").strip().rstrip("/")

    if provider == "ollama":
        url = f"{base_url or 'http://127.0.0.1:11434'}/api/generate"
        res = http_json(url, {"model": model or "llama3.2", "prompt": prompt, "stream": False})
        return str(res.get("response", "")).strip()

    if not api_key:
        raise RuntimeError(f"Missing API key for provider '{provider}'. Open Settings (gear icon) to add it.")

    if provider == "gemini":
        m = model or "gemini-2.5-flash"
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{urllib.parse.quote(m)}:generateContent?key={urllib.parse.quote(api_key)}"
        res = http_json(url, {"contents": [{"parts": [{"text": prompt}]}]})
        candidates = res.get("candidates") or []
        parts = (candidates[0].get("content") or {}).get("parts") or [] if candidates else []
        return "".join(p.get("text", "") for p in parts).strip()

    if provider == "openai":
        url = f"{base_url or 'https://api.openai.com/v1'}/chat/completions"
        res = http_json(
            url,
            {"model": model or "gpt-4o-mini", "messages": [{"role": "user", "content": prompt}]},
            headers={"Authorization": f"Bearer {api_key}"},
        )
        return str(res["choices"][0]["message"]["content"]).strip()

    if provider == "anthropic":
        url = f"{base_url or 'https://api.anthropic.com'}/v1/messages"
        res = http_json(
            url,
            {
                "model": model or "claude-sonnet-4-20250514",
                "max_tokens": 2048,
                "messages": [{"role": "user", "content": prompt}],
            },
            headers={"x-api-key": api_key, "anthropic-version": "2023-06-01"},
        )
        return "".join(b.get("text", "") for b in res.get("content", []) if b.get("type") == "text").strip()

    raise RuntimeError(f"Unsupported provider: {provider}")


def list_ollama_models(base_url: str) -> list[str]:
    url = f"{(base_url or 'http://127.0.0.1:11434').rstrip('/')}/api/tags"
    res = http_json(url, body=None, timeout=4)
    return [m["name"] for m in res.get("models", []) if "name" in m]


def make_handler(data_dir: Path, session_token: str, llm_caller=call_llm):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            pass  # keep terminal clean

        def _send(self, status: int, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, obj: Any) -> None:
            self._send(status, json.dumps(obj).encode("utf-8"), "application/json; charset=utf-8")

        def _check_auth(self) -> bool:
            if self.headers.get("X-Session-Token") != session_token:
                self._json(403, {"error": "Invalid session token"})
                return False
            return True

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length > 2_000_000:
                raise ValueError("Payload too large")
            raw = self.rfile.read(length) if length else b"{}"
            return json.loads(raw.decode("utf-8"))

        def do_GET(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path

            if path == "/":
                html = (UI_DIR / "index.html").read_text(encoding="utf-8")
                html = html.replace("__SESSION_TOKEN__", session_token)
                self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
                return
            if path == "/style.css":
                self._send(200, (UI_DIR / "style.css").read_bytes(), "text/css; charset=utf-8")
                return
            if path == "/app.js":
                self._send(200, (UI_DIR / "app.js").read_bytes(), "application/javascript; charset=utf-8")
                return
            if path == "/spider-icon.svg":
                self._send(200, ICON_PATH.read_bytes(), "image/svg+xml")
                return

            if not path.startswith("/api/"):
                self._send(404, b"Not Found", "text/plain")
                return
            if not self._check_auth():
                return

            try:
                qs = urllib.parse.parse_qs(parsed.query)
                if path == "/api/day":
                    date_str = qs.get("date", [dt.date.today().isoformat()])[0]
                    day = load_day(data_dir, date_str)
                    recent = get_recent_summary(data_dir, date_str)
                    habits = load_habits(data_dir)
                    self._json(200, {"day": day, "recent": recent, "habits": habits, "categories": DEFAULT_CATEGORIES})
                elif path == "/api/habits":
                    self._json(200, {"habits": load_habits(data_dir)})
                elif path == "/api/profile":
                    self._json(200, {"profile": load_profile(data_dir)})
                elif path == "/api/config":
                    self._json(200, load_config(data_dir))
                elif path == "/api/ollama-models":
                    cfg = load_config(data_dir)
                    base = qs.get("base_url", [cfg.get("base_url") or "http://127.0.0.1:11434"])[0]
                    try:
                        models = list_ollama_models(base)
                        self._json(200, {"models": models, "ok": True})
                    except Exception as e:
                        self._json(200, {"models": [], "ok": False, "error": str(e)})
                else:
                    self._json(404, {"error": "Unknown API endpoint"})
            except ValueError as e:
                self._json(400, {"error": str(e)})
            except Exception as e:
                self._json(500, {"error": str(e)})

        def do_POST(self) -> None:
            parsed = urllib.parse.urlparse(self.path)
            path = parsed.path
            if not self._check_auth():
                return

            try:
                body = self._read_json()
                if path == "/api/day":
                    saved = save_day(data_dir, body)
                    recent = get_recent_summary(data_dir, saved["date"])
                    self._json(200, {"day": saved, "recent": recent})
                elif path == "/api/habits":
                    saved = save_habits(data_dir, body.get("habits") or [])
                    date_str = body.get("date", dt.date.today().isoformat())
                    recent = get_recent_summary(data_dir, date_str)
                    self._json(200, {"habits": saved, "recent": recent})
                elif path == "/api/carry-over":
                    date_str = body.get("date", dt.date.today().isoformat())
                    day, added = carry_over_tasks(data_dir, date_str)
                    recent = get_recent_summary(data_dir, date_str)
                    self._json(200, {"day": day, "added": added, "recent": recent})
                elif path == "/api/profile":
                    saved = save_profile(data_dir, str(body.get("profile", "")))
                    self._json(200, {"profile": saved})
                elif path == "/api/config":
                    saved = save_config(data_dir, body)
                    self._json(200, saved)
                elif path == "/api/analyze":
                    # Save latest day edits first if provided
                    if "day" in body and isinstance(body["day"], dict):
                        day = save_day(data_dir, body["day"])
                    else:
                        day = load_day(data_dir, body.get("date", dt.date.today().isoformat()))
                    profile = load_profile(data_dir)
                    recent = get_recent_summary(data_dir, day["date"])
                    habits = load_habits(data_dir)
                    cfg = load_config(data_dir)
                    prompt = build_analysis_prompt(day, profile, recent, habits)
                    raw = llm_caller(cfg, prompt)
                    debrief, updated_profile = parse_llm_response(raw, profile)
                    day["ai_debrief"] = debrief
                    day["ai_updated_at"] = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
                    day = save_day(data_dir, day)
                    save_profile(data_dir, updated_profile)
                    self._json(200, {"day": day, "profile": updated_profile, "recent": recent})
                else:
                    self._json(404, {"error": "Unknown API endpoint"})
            except ValueError as e:
                self._json(400, {"error": str(e)})
            except Exception as e:
                self._json(500, {"error": str(e)})

    return Handler


def start_server(data_dir: Path, llm_caller=call_llm) -> tuple[ThreadingHTTPServer, str, int]:
    token = secrets.token_urlsafe(24)
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(data_dir, token, llm_caller))
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, token, port


def run_desktop_app() -> None:
    import gi

    gi.require_version("Gdk", "3.0")
    gi.require_version("Gtk", "3.0")
    gi.require_version("WebKit2", "4.1")
    from gi.repository import Gdk, Gtk, WebKit2

    data_dir = get_data_dir()
    server, _token, port = start_server(data_dir)

    win = Gtk.Window(title="SPIDER-LOG // Daily Planner & KAREN AI")
    win.set_default_size(1260, 840)
    win.set_position(Gtk.WindowPosition.CENTER)
    if ICON_PATH.exists():
        win.set_icon_from_file(str(ICON_PATH))

    webview = WebKit2.WebView()
    settings = webview.get_settings()
    settings.set_enable_developer_extras(False)
    rgba = Gdk.RGBA()
    rgba.parse("#090B11")
    webview.set_background_color(rgba)
    webview.load_uri(f"http://127.0.0.1:{port}/")

    win.add(webview)

    def on_destroy(*_args: Any) -> None:
        server.shutdown()
        Gtk.main_quit()

    win.connect("destroy", on_destroy)
    win.show_all()
    Gtk.main()


if __name__ == "__main__":
    run_desktop_app()
