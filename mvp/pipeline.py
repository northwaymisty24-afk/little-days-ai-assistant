from __future__ import annotations

import json
from uuid import uuid4

from .channel import append_event, list_failed_events, update_event
from .coach import CoachAgent
from .db import Database
from .parser import Parser
from .records import get_event, get_task, insert_tasks, list_tasks, update_task
from .response import compose_receipt
from .data_trace import trace_input, write_trace
from .role_two import RoleTwoService
from .role_three import RoleThreeService
from .role_two_parsing import save_parsed_items
from .parser import validate_parse_result


def _now() -> str:
    from .channel import utc_now

    return utc_now()


def _envelope(request_id: str, data: dict, *, code: str = "OK", message: str = "") -> dict:
    return {
        "code": code,
        "message": message,
        "request_id": request_id,
        "timestamp": _now(),
        "data": data,
    }


class Pipeline:
    def __init__(
        self,
        db: Database,
        parser: Parser,
        *,
        coach: CoachAgent | None = None,
        reset_db: bool = False,
    ):
        self.db = db
        self.parser = parser
        self.coach = coach
        if reset_db:
            self.db.reset()
        else:
            self.db.init()
        self.expanded = bool(getattr(parser, "expanded", False))
        if self.expanded:
            self.role_two = RoleTwoService(db, parser=parser)
            self.role_three = RoleThreeService(db, role_two=self.role_two)

    def run_turn(
        self,
        *,
        user_id: str,
        source: str,
        source_message_id: str,
        content: str,
        request_id: str | None = None,
    ) -> dict:
        accepted = self.accept_turn(
            user_id=user_id,
            source=source,
            source_message_id=source_message_id,
            content=content,
            request_id=request_id,
        )
        if accepted["payload"] is not None:
            return accepted["payload"]
        return self.process_event(
            event_id=accepted["event_id"],
            user_id=user_id,
            request_id=accepted["request_id"],
        )

    def accept_turn(
        self,
        *,
        user_id: str,
        source: str,
        source_message_id: str,
        content: str,
        request_id: str | None = None,
    ) -> dict:
        """Persist the raw utterance and return before any model call."""
        request_id = request_id or str(uuid4())
        with self.db.session() as conn:
            event, duplicate = append_event(
                conn,
                user_id=user_id,
                source=source,
                source_message_id=source_message_id,
                event_type="utterance",
                content=content,
                parse_status="received",
            )
            if self.expanded and not duplicate:
                trace_input(conn, event)
            if duplicate:
                existing = get_event(
                    conn, event_id=event["event_id"], user_id=user_id
                )
                cached = (
                    json.loads(existing["response_payload_json"])
                    if existing and existing.get("response_payload_json")
                    else None
                )
                if cached:
                    cached.setdefault("data", {})["duplicate"] = True
                    return {
                        "event_id": event["event_id"],
                        "duplicate": True,
                        "request_id": request_id,
                        "payload": cached,
                    }
                # A previous run may have failed before writing a cached response.
                data = {
                    "status": "processing" if existing else "duplicate",
                    "duplicate": True,
                    "event_id": event["event_id"],
                    "reply_text": (
                        "这条消息已经收到，正在整理。"
                        if existing and existing.get("parse_status") == "received"
                        else "这条消息已经处理过。"
                    ),
                    "tasks": existing["tasks"] if existing else [],
                    "clarification": None,
                    "coach_text": None,
                }
                return {
                    "event_id": event["event_id"],
                    "duplicate": True,
                    "request_id": request_id,
                    "payload": _envelope(request_id, data),
                }
        return {
            "event_id": event["event_id"],
            "duplicate": False,
            "request_id": request_id,
            "payload": None,
        }

    def process_event(
        self,
        *,
        event_id: str,
        user_id: str,
        request_id: str | None = None,
    ) -> dict:
        request_id = request_id or str(uuid4())
        if self.expanded:
            return self._process_expanded(event_id, user_id, request_id)
        with self.db.session() as conn:
            existing = get_event(conn, event_id=event_id, user_id=user_id)
            if existing is None:
                raise LookupError("event not found")
            if existing.get("response_payload_json"):
                cached = json.loads(existing["response_payload_json"])
                cached.setdefault("data", {})["duplicate"] = True
                return cached
            content = existing["content"]
            existing_tasks = existing["tasks"]
            cached_parse = (
                json.loads(existing["parse_result_json"])
                if existing.get("parse_result_json")
                else None
            )

        if existing_tasks and isinstance(cached_parse, dict):
            parsed = cached_parse
            tasks = existing_tasks
        else:
            try:
                parsed = self.parser.parse(content, session_id=user_id)
            except Exception as exc:
                return self._parse_failure(
                    event_id=event_id,
                    user_id=user_id,
                    request_id=request_id,
                    error=exc,
                )
            with self.db.session() as conn:
                event_now = get_event(conn, event_id=event_id, user_id=user_id)
                if event_now is None:
                    raise LookupError("event not found")
                if event_now.get("response_payload_json"):
                    cached = json.loads(event_now["response_payload_json"])
                    cached.setdefault("data", {})["duplicate"] = True
                    return cached
                try:
                    tasks = insert_tasks(
                        conn,
                        user_id=user_id,
                        source_event_id=event_id,
                        records=parsed["records"],
                    )
                    update_event(
                        conn,
                        event_id=event_id,
                        parse_status="parsed",
                        parse_result_json=json.dumps(
                            parsed, ensure_ascii=False
                        ),
                    )
                except Exception as exc:
                    clarification = (
                        "我没判断出这句要记成任务还是进展，你是想记录哪一件？"
                    )
                    payload = _envelope(
                        request_id,
                        {
                            "status": "clarification_required",
                            "event_id": event_id,
                            "reply_text": clarification,
                            "tasks": [],
                            "clarification": clarification,
                            "coach_text": None,
                            "error": str(exc),
                        },
                        code="PARSE_REJECTED",
                    )
                    update_event(
                        conn,
                        event_id=event_id,
                        parse_status="failed",
                        parse_result_json=json.dumps(
                            {"error": str(exc)}, ensure_ascii=False
                        ),
                        response_payload_json=json.dumps(
                            payload, ensure_ascii=False
                        ),
                    )
                    return payload

        # The coach is deliberately outside the write transaction. It cannot
        # block or roll back a successful record write.
        with self.db.session() as conn:
            event_after = get_event(
                conn, event_id=event_id, user_id=user_id
            )
        if event_after is None:
            raise LookupError("event not found")
        context = {
            "recent_events": [
                {
                    "event_id": event_after["event_id"],
                    "content": event_after["content"],
                    "created_at": event_after["created_at"],
                }
            ],
            "open_tasks": [
                {
                    "record_id": task["record_id"],
                    "kind": task["kind"],
                    "title": task["title"],
                    "status": task["status"],
                }
                for task in event_after["tasks"]
                if task["status"] not in {"done", "cancelled", "revoked"}
            ],
        }
        coach_text = None
        if self.coach is not None:
            try:
                coach_text = self.coach.advise(user_id=user_id, context=context)
            except Exception:
                coach_text = None

        reply_text = compose_receipt(tasks, parsed["clarification"])
        data = {
            "status": "recorded" if parsed["records"] else "clarification_required",
            "event_id": event_id,
            "reply_text": reply_text,
            "tasks": tasks,
            "clarification": parsed["clarification"],
            "coach_text": coach_text,
        }
        payload = _envelope(request_id, data)
        with self.db.session() as conn:
            update_event(
                conn,
                event_id=event_id,
                response_payload_json=json.dumps(payload, ensure_ascii=False),
            )
        return payload

    def _process_expanded(self, event_id, user_id, request_id):
        with self.db.session() as conn:
            event = get_event(conn, event_id=event_id, user_id=user_id)
        if not event:
            raise LookupError("event not found")
        if event.get("response_payload_json"):
            result = json.loads(event["response_payload_json"])
            result["data"]["duplicate"] = True
            return result
        if event["parse_status"] == "received":
            try:
                parsed = validate_parse_result(self.parser.parse(event["content"], session_id=user_id),
                                               expanded=True, source_content=event["content"])
                with self.db.session() as conn:
                    conn.execute("BEGIN IMMEDIATE")
                    fresh = get_event(conn, event_id=event_id, user_id=user_id)
                    if fresh["parse_status"] == "received":
                        parsed, tasks = save_parsed_items(conn, fresh, parsed)
                        write_trace(conn, event_id, "parse", "parse", parsed)
                        evidence = getattr(self.parser, "last_model_evidence", None)
                        if evidence:
                            write_trace(conn, event_id, "model", "parse", evidence)
                        write_trace(conn, event_id, "persist", "persist", {"tasks": tasks})
                        update_event(conn, event_id=event_id, parse_status="parsed",
                                     parse_result_json=json.dumps(parsed, ensure_ascii=False))
            except Exception:
                with self.db.session() as conn:
                    conn.execute("BEGIN IMMEDIATE")
                    fresh = get_event(conn, event_id=event_id, user_id=user_id)
                    if fresh["parse_status"] == "received":
                        update_event(conn, event_id=event_id, parse_status="failed",
                                     parse_result_json=json.dumps({"error": "PARSE_REJECTED"}))
                        write_trace(conn, event_id, "parse", "parse", {"error": "PARSE_REJECTED"})
                        evidence = getattr(self.parser, "last_model_evidence", None)
                        if evidence:
                            write_trace(conn, event_id, "model", "parse", evidence)
                        write_trace(conn, event_id, "persist", "persist", {"tasks": []})
        with self.db.session() as conn:
            event = get_event(conn, event_id=event_id, user_id=user_id)
        parsed = json.loads(event["parse_result_json"] or "{}")
        tasks = event["tasks"]
        diary, diary_error = [], False
        if event["parse_status"] == "parsed":
            try:
                diary = self.role_three.diary.save_parsed(user_id=user_id, event_id=event_id)
            except Exception:
                diary_error = True
        clarification = parsed.get("clarification")
        pending = parsed.get("pending_actions", [])
        if pending:
            clarification = "有事项需要确认关联，请在网页选择对应任务。"
        if event["parse_status"] == "failed":
            clarification = "原话已保存，但暂未完成解析，请换一种说法。"
        parts = [compose_receipt(tasks)] if tasks else []
        if diary:
            parts.append(f"已保存 {len(diary)} 条日记片段。")
        if diary_error:
            parts.append("部分日记可能尚未保存，请核对日记列表。")
        if clarification:
            parts.append(clarification)
        reply = "\n".join(parts) or "原话已保存。"
        payload = _envelope(request_id, {"status": "clarification_required" if clarification else "recorded",
                            "event_id": event_id, "tasks": tasks, "diary": diary,
                            "pending_actions": pending, "reply_text": reply,
                            "clarification": clarification, "coach_text": None},
                            code="PARSE_REJECTED" if event["parse_status"] == "failed" else "OK")
        self.role_two.task_data.store_response(user_id=user_id, event_id=event_id, response=payload)
        return payload

    def _parse_failure(
        self,
        *,
        event_id: str,
        user_id: str,
        request_id: str,
        error: Exception,
    ) -> dict:
        clarification = (
            "我没判断出这句要记成任务还是进展，你是想记录哪一件？"
        )
        payload = _envelope(
            request_id,
            {
                "status": "clarification_required",
                "event_id": event_id,
                "reply_text": clarification,
                "tasks": [],
                "clarification": clarification,
                "coach_text": None,
                "error": str(error),
            },
            code="PARSE_REJECTED",
        )
        with self.db.session() as conn:
            update_event(
                conn,
                event_id=event_id,
                parse_status="failed",
                parse_result_json=json.dumps(
                    {"error": str(error)}, ensure_ascii=False
                ),
                response_payload_json=json.dumps(payload, ensure_ascii=False),
            )
        return payload

    def correct(
        self,
        *,
        user_id: str,
        source: str,
        source_message_id: str,
        target_record_id: str,
        content: str,
        changes: dict,
        request_id: str | None = None,
    ) -> dict:
        request_id = request_id or str(uuid4())
        if self.expanded:
            result = self.role_two.task_data.correct(user_id=user_id, source=source,
                        source_message_id=source_message_id, target_record_id=target_record_id,
                        content=content, changes=changes)
            return _envelope(request_id, {**result, "status": "corrected",
                        "reply_text": "已更新这条记录。", "clarification": None, "coach_text": None})
        with self.db.session() as conn:
            task = get_task(conn, record_id=target_record_id, user_id=user_id)
            if not task:
                raise LookupError("task not found")
            event, duplicate = append_event(
                conn,
                user_id=user_id,
                source=source,
                source_message_id=source_message_id,
                event_type="correction",
                content=content,
                related_event_id=task["source_event_id"],
                target_record_id=target_record_id,
                parse_status="parsed",
            )
            if duplicate:
                existing = get_event(
                    conn, event_id=event["event_id"], user_id=user_id
                )
                payload = (
                    json.loads(existing["response_payload_json"])
                    if existing and existing.get("response_payload_json")
                    else _envelope(request_id, {"status": "duplicate"})
                )
                payload.setdefault("data", {})["duplicate"] = True
                return payload
            updated = update_task(
                conn,
                record_id=target_record_id,
                user_id=user_id,
                changes=changes,
            )
            payload = _envelope(
                request_id,
                {
                    "status": "corrected",
                    "event_id": event["event_id"],
                    "target_record_id": target_record_id,
                    "task": updated,
                    "reply_text": "已更新这条记录。",
                    "clarification": None,
                    "coach_text": None,
                },
            )
            update_event(
                conn,
                event_id=event["event_id"],
                parse_status="parsed",
                response_payload_json=json.dumps(payload, ensure_ascii=False),
            )
            return payload

    def tasks(self, *, user_id: str, date: str | None = None, through: str | None = None) -> list[dict]:
        with self.db.session() as conn:
            return list_tasks(conn, user_id=user_id, date=date, through=through)

    def failed_events(self, *, user_id: str) -> list[dict]:
        with self.db.session() as conn:
            return list_failed_events(conn, user_id=user_id)

    def event(self, *, event_id: str, user_id: str) -> dict | None:
        with self.db.session() as conn:
            return get_event(conn, event_id=event_id, user_id=user_id)

