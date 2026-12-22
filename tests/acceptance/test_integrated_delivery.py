"""Repeatable local HTTP smoke test for the integrated A/B/C delivery."""
import json
import unittest
from datetime import timedelta
from mvp.parser import MockParser
from mvp.pipeline import Pipeline
from mvp.task_fields import business_today
from mvp.db import Database
from mvp.tests import test_session_api


class IntegratedDeliveryTest(unittest.TestCase):
    setUp = test_session_api.SessionApiTest.setUp
    tearDown = test_session_api.SessionApiTest.tearDown
    _request = test_session_api.SessionApiTest._request
    _login = test_session_api.SessionApiTest._login

    def test_integrated_channels_and_life(self):
        self.pipeline = Pipeline(Database(self.temp_dir.name + "/session.db"), MockParser(expanded=True))
        self.handler_class.pipeline = self.pipeline
        self.handler_class.auth_required = True
        cookie, user = self._login()
        h = {"Cookie": cookie}
        day = business_today().isoformat()
        def request(method, path, body=None, headers=h, status=200):
            code, _, raw = self._request(method, path, body=body, headers=dict(headers))
            self.assertEqual(code, status, raw.decode())
            return json.loads(raw)["data"] if code == 200 else None
        def action(name, params, key):
            return request("POST", "/api/v1/life/actions", {"action": name, "params": params, "request_id": key})
        # Same account as the WeChat identity used for token issuance.
        turn = self.pipeline.run_turn(user_id=user, source="wechat", source_message_id="wx-1",
                                      content="待办：毕业论文；今天日记：和朋友聊天很开心。")
        self.assertEqual(turn["code"], "OK", turn)
        life = request("GET", "/api/v1/life?date=" + day)
        self.assertEqual(len(life["day"]["diary"]), 1, life)
        tasks = request("GET", "/api/v1/tasks?date=" + day)["tasks"]
        self.assertEqual(len(tasks), 1, tasks)
        task = tasks[0]
        habit = action("habit.define", {"name": "阅读"}, "habit")["habit"]
        action("habit.check_in", {"habit_id": habit["habit_id"], "occurred_on": day}, "check-in")
        action("habit.check_in", {"habit_id": habit["habit_id"], "occurred_on": day}, "check-in")
        diary = life["day"]["diary"][0]
        event = request("GET", "/api/v1/events/" + diary["source_event_id"])
        start = event["content"].index(diary["original"])
        action("experience.save", {"source_event_id": diary["source_event_id"], "source_version": 1,
            "entry_id": diary["entry_id"], "start": start, "end": start + len(diary["original"]),
            "text": diary["original"]}, "experience")
        action("plan.save", {"day": life["tomorrow"], "items": [{"task_id": task["record_id"], "note": ""}],
            "confirmed": True}, "plan")
        from datetime import datetime, timezone
        action("reminder.confirm", {"text": "交论文", "at": (datetime.now(timezone.utc)+timedelta(hours=2)).isoformat(),
            "confirmed": True}, "reminder")
        life = request("GET", "/api/v1/life?date=" + day)
        self.assertEqual(life["week"]["summary"]["checkin_count"], 1)
        self.assertEqual(len(life["experiences"]), 1)
        self.assertEqual(len(life["tomorrow_plan"]["items"]), 1)
        self.assertEqual(len(life["reminders"]), 1)
        request("POST", "/api/v1/corrections", {"source_message_id": "done", "target_record_id": task["record_id"],
            "changes": {"status": "done"}})
        self.assertEqual(request("GET", "/api/v1/tasks?date=" + day)["tasks"][0]["status"], "done")
        second = self.identity.resolve_or_create(channel="wechat", external_id="other-openid")
        token = self.identity.issue_login_token(user_id=second["user_id"], ttl_seconds=300)["token"]
        code, headers, _ = self._request("POST", "/api/v1/session/exchange", body={"token": token})
        self.assertEqual(code, 200)
        other = {"Cookie": headers["Set-Cookie"].split(";")[0]}
        self.assertEqual(request("GET", "/api/v1/tasks?user_id=" + user, headers=other)["tasks"], [])
        self.assertEqual(request("GET", "/api/v1/life", headers=other)["habits"], [])
        request("GET", "/api/v1/events/" + diary["source_event_id"], headers=other, status=404)
        trace = self.pipeline.role_two.trace.read(user_id=user, event_id=diary["source_event_id"])
        self.assertTrue({"input", "parse", "persist", "reply"} <= {e["stage"] for e in trace["entries"]}, trace)
