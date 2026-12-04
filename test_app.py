"""Tests for Spider-Log backend, storage, prompt parsing, and API."""

from __future__ import annotations

import json
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import app


class SpiderLogTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.data_dir = Path(self.tmp.name)
        (self.data_dir / "days").mkdir(parents=True, exist_ok=True)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_compute_sleep_hours(self) -> None:
        self.assertEqual(app.compute_sleep_hours("23:30", "07:00"), 7.5)
        self.assertEqual(app.compute_sleep_hours("01:00", "08:15"), 7.25)
        self.assertIsNone(app.compute_sleep_hours("25:00", "07:00"))

    def test_validate_date_blocks_traversal(self) -> None:
        self.assertEqual(app.validate_date("2026-12-03"), "2026-12-03")
        with self.assertRaises(ValueError):
            app.validate_date("../secret")
        with self.assertRaises(ValueError):
            app.validate_date("2026-02-30")

    def test_parse_llm_response(self) -> None:
        raw = "<DEBRIEF>\nGreat focus today.\n</DEBRIEF>\n<UPDATED_PROFILE>\n# Behavioral Study\n- Sleeps better before midnight.\n</UPDATED_PROFILE>"
        debrief, prof = app.parse_llm_response(raw, "OLD")
        self.assertEqual(debrief, "Great focus today.")
        self.assertIn("Sleeps better before midnight.", prof)

        # Fallback preserves existing profile when tags are missing
        d2, p2 = app.parse_llm_response("Plain reply without tags", "OLD_PROFILE")
        self.assertEqual(d2, "Plain reply without tags")
        self.assertEqual(p2, "OLD_PROFILE")

    def test_api_auth_and_analyze_flow(self) -> None:
        def fake_llm(_cfg: dict, prompt: str) -> str:
            self.assertIn("Finished Spider-Log", prompt)
            self.assertIn("7.5", prompt)
            self.assertIn("Ship Amazing HUD", prompt)
            self.assertIn("Locked In", prompt)
            self.assertIn("[HIGH]", prompt)
            return (
                "<DEBRIEF>Solid 7.5h sleep boosted Deep Work completion.</DEBRIEF>\n"
                "<UPDATED_PROFILE># Behavioral Study — Living Profile\n- Thrives on 7.5h sleep.</UPDATED_PROFILE>"
            )

        server, token, port = app.start_server(self.data_dir, llm_caller=fake_llm)
        try:
            base = f"http://127.0.0.1:{port}"

            # Root HTML injects session token without clobbering window.__SESSION_TOKEN__
            with urllib.request.urlopen(f"{base}/") as resp:
                html = resp.read().decode("utf-8")
            self.assertIn(f'window.__SESSION_TOKEN__ = "{token}";', html)
            self.assertNotIn("<select", html)

            # Missing token -> 403
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(f"{base}/api/profile")
            self.assertEqual(ctx.exception.code, 403)

            def req(path: str, body: dict | None = None) -> dict:
                data = json.dumps(body).encode() if body is not None else None
                r = urllib.request.Request(
                    f"{base}{path}",
                    data=data,
                    headers={"Content-Type": "application/json", "X-Session-Token": token},
                    method="POST" if data is not None else "GET",
                )
                with urllib.request.urlopen(r) as resp:
                    return json.loads(resp.read().decode())

            day_payload = {
                "date": "2026-12-03",
                "mood": "Locked In",
                "top_priority": "Ship Amazing HUD",
                "habits_done": ["hydrate", "move"],
                "sleep": {"bedtime": "23:30", "waketime": "07:00", "quality": 4},
                "tasks": [
                    {"text": "Finished Spider-Log", "category": "Deep Work", "priority": "high", "done": True},
                    {"text": "Evening run", "category": "Health", "priority": "normal", "done": False},
                ],
                "journal": "Felt sharp in the morning after sleeping before midnight.",
            }
            saved = req("/api/day", day_payload)
            self.assertEqual(saved["day"]["sleep"]["hours"], 7.5)
            self.assertEqual(saved["recent"]["categories"]["Deep Work"]["done"], 1)
            self.assertEqual(saved["recent"]["habit_streaks"]["hydrate"], 1)
            self.assertEqual(len(saved["recent"]["heatmap"]), 28)

            # Carry-over unfinished mission from 2026-12-03 into 2026-12-04
            co1 = req("/api/carry-over", {"date": "2026-12-04"})
            self.assertEqual(co1["added"], 1)
            self.assertEqual(co1["day"]["tasks"][0]["text"], "Evening run")
            # Running carry-over again should not duplicate
            co2 = req("/api/carry-over", {"date": "2026-12-04"})
            self.assertEqual(co2["added"], 0)

            analyzed = req("/api/analyze", {"date": "2026-12-03"})
            self.assertIn("Solid 7.5h sleep", analyzed["day"]["ai_debrief"])
            self.assertIn("Thrives on 7.5h sleep", analyzed["profile"])

            # Verify persisted on disk
            self.assertIn("Thrives on 7.5h sleep", app.load_profile(self.data_dir))
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
