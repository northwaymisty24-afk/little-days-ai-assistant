from __future__ import annotations

import json
import re
import threading
import time
from datetime import date, datetime, timedelta
from typing import Protocol

from .llm_client import OpenCodeGoClient, build_client_or_none
from .task_fields import (
    BUSINESS_TIMEZONE,
    business_today,
    validate_task_date,
    validate_task_state,
    validate_task_timestamp,
)

_WEEKDAY = r"(?P<week>本|这|下)?(?:周|星期)(?P<day>[一二三四五六日天])"
_EXPLICIT_DIARY = re.compile(r"(今天|昨天|前天)?(?:日记|随手记)[：:]\s*(.+)")
_RELATIVE_DAY_OFFSETS = {"今天": 0, "昨天": -1, "前天": -2}
_TASK_DAY = re.compile(rf"^(?:(?P<relative>今天|明天|后天|昨天|前天)|{_WEEKDAY})")


def honor_explicit_diary(result: dict, content: str, reference_day: date) -> None:
    segments = [segment.strip() for segment in re.split(r"[；;\n]", content) if segment.strip()]
    notes = [note for segment in segments if (note := _EXPLICIT_DIARY.fullmatch(segment))]
    if not notes:
        return
    if len(notes) == len(segments):
        result["records"] = []
        result["clarification"] = None
        result["diary_fragments"] = []
    else:
        other_segments = [segment for segment in segments if not _EXPLICIT_DIARY.fullmatch(segment)]

        def belongs_to_note(fragment: str) -> bool:
            return (
                bool(fragment)
                and any(fragment in note[0] for note in notes)
                and not any(fragment in segment for segment in other_segments)
            )

        result["records"] = [item for item in result["records"] if not belongs_to_note(item.get("evidence") or "")]
        result["diary_fragments"] = [
            fragment for fragment in result["diary_fragments"] if not belongs_to_note(fragment["content"])
        ]
    result["diary_fragments"].extend({
        "content": note[2],
        "occurred_on": (
            reference_day + timedelta(days=_RELATIVE_DAY_OFFSETS[note[1]])
        ).isoformat() if note[1] else None,
    } for note in notes)


def align_explicit_task_dates(records: list[dict], reference_day: date) -> None:
    for item in records:
        if item["kind"] != "task":
            continue
        evidence = (item.get("evidence") or "").lstrip(" ，、；。")
        match = _TASK_DAY.match(evidence)
        if not match:
            continue
        rest = evidence[match.end():]
        if re.search(rf"今天|明天|后天|昨天|前天|{_WEEKDAY}|\d+月|\d+号|\d{{4}}-\d{{2}}-\d{{2}}", rest):
            continue
        if match["relative"]:
            offset = {**_RELATIVE_DAY_OFFSETS, "明天": 1, "后天": 2}[match["relative"]]
        else:
            weekday = "一二三四五六日".index(match["day"].replace("天", "日"))
            offset = weekday - reference_day.weekday()
            if match["week"] == "下":
                offset += 7
            elif not match["week"]:
                offset %= 7
        day = reference_day + timedelta(days=offset)
        payload = item.setdefault("payload", {})
        deadline = re.match(r"^.{0,14}?(?:之前|以前|前(?:要|须|交|提交|发|完成|$)|截止)", rest)
        item["occurred_on"] = None if deadline else day.isoformat()
        if deadline and not re.search(r"[0-9零一二两三四五六七八九十]+(?:点|时|[:：])|中午|午夜", deadline[0]):
            item["due_at"] = None
        if item.get("due_at"):
            local = datetime.fromisoformat(item["due_at"].replace("Z", "+00:00")).astimezone(BUSINESS_TIMEZONE)
            item["due_at"] = datetime.combine(day, local.timetz()).isoformat()
        if (deadline and not item.get("due_at")) or payload.get("due_on"):
            payload["due_on"] = day.isoformat()
        if payload.get("planned_start_at") and not deadline:
            local = datetime.fromisoformat(payload["planned_start_at"].replace("Z", "+00:00")).astimezone(BUSINESS_TIMEZONE)
            payload["planned_start_at"] = datetime.combine(day, local.timetz()).isoformat()


class Parser(Protocol):
    def parse(self, content: str, session_id: str | None = None) -> dict:
        ...


class MockParser:
    """Deterministic local equivalent of the C parser output contract."""

    def __init__(self, *, expanded: bool = False):
        self.expanded = expanded

    def parse(self, content: str, session_id: str | None = None) -> dict:
        if not self.expanded:
            return self._parse_tasks(content)

        records, diary = [], []
        clarification = None
        for part in re.split(r"[；;\n]", content):
            part = part.strip()
            if not part:
                continue
            note = _EXPLICIT_DIARY.fullmatch(part)
            if note:
                diary.append({"content": note[2], "occurred_on": (business_today() + timedelta(days={"今天": 0, "昨天": -1, "前天": -2}[note[1]])).isoformat() if note[1] else None})
                continue
            targeted = re.fullmatch(r"(昨天|前天|今天)?(进展|打卡)【([^】]+)】[：:]\s*(.+)", part)
            if targeted:
                day, action, title, details = targeted.groups()
                offset = {"今天": 0, "昨天": -1, "前天": -2}
                checkin = action == "打卡"
                records.append({"kind": "daily_task" if checkin else "task_progress",
                                "title": title, "content": details,
                                "status": "done" if checkin else "active",
                                "occurred_on": (business_today() + timedelta(days=offset[day])).isoformat() if day else None,
                                "confidence": 1.0, "evidence": part,
                                "payload": {"habit_name": title, "amount": details} if checkin else {}})
                continue
            result = self._parse_tasks(part)
            records.extend(result["records"])
            clarification = clarification or result["clarification"]
            feeling = "跟朋友聊完没那么焦虑了"
            if feeling in part:
                diary.append({"content": feeling, "occurred_on": business_today().isoformat() if "今天" in part else None})
        if not records and not diary and not clarification:
            clarification = "需要确认要记录的内容。"
        if diary and not records:
            clarification = None
        return {"records": records, "clarification": clarification, "diary_fragments": diary}

    def _parse_tasks(self, content: str) -> dict:
        today = business_today()
        offset = {"前天": -2, "昨天": -1, "今天": 0}
        explicit = re.fullmatch(
            r"(?:新增)?(?:待办|任务)[：:]\s*(?P<task>\S[^\n]*)"
            r"|(?:补记)?(?:(?P<day>昨天|今天|前天)的?)?进展[：:]\s*(?P<progress>\S[^\n]*)",
            content.strip(),
        )
        if explicit:
            task = explicit.group("task")
            details = (task or explicit.group("progress")).strip()
            day = explicit.group("day")
            occurred_on = (today + timedelta(days=offset[day])).isoformat() if day else None
            record = {
                "kind": "task" if task else "task_progress",
                "title": task,
                "content": details,
                "status": "pending" if task else "active",
                "occurred_on": occurred_on,
                "due_at": None,
                "confidence": 1.0,
                "evidence": explicit[0],
                "payload": {},
            }
            return {"records": [record], "clarification": None}

        records: list[dict] = []
        for clause in re.split(r"[，,。；;！!？?\n]", content):
            clause = clause.strip()
            demo = re.fullmatch(
                r"(前天|昨天|今天)?\s*(背完单词了?|论文开头(?:也|已经|已)?改(?:完|好)?了)",
                clause,
            )
            if not demo:
                continue
            day, fact = demo.groups()
            daily = fact.startswith("背完单词")
            records.append({
                "kind": "daily_task" if daily else "task_progress",
                "title": "背单词" if daily else "毕业论文",
                "content": clause if daily else "论文开头已经修改",
                "status": "done" if daily else "active",
                "occurred_on": (today + timedelta(days=offset.get(day, 0))).isoformat(),
                "due_at": None,
                "confidence": 0.98 if daily else 0.94,
                "evidence": clause,
                "payload": {},
            })
        clarification = None
        if not records:
            clarification = "我没判断出这句要记成任务还是进展，你是想记录哪一件？"
        return {"records": records, "clarification": clarification}


class OpenCodeGoParser:
    def __init__(self, client: OpenCodeGoClient | None = None, *, expanded: bool = False):
        self.client = client or build_client_or_none()
        if self.client is None:
            raise RuntimeError("Model parser requires a configured API key")
        self.version = f"{self.client.primary_model}:spec-v1.0"
        self.expanded = expanded
        self._call = threading.local()

    @property
    def last_model_evidence(self) -> dict:
        """Only current thread's most recent model call, without keys or raw errors."""
        return {"parser_version": self.version, "attempts": list(getattr(self._call, "attempts", []))}

    def parse(self, content: str, session_id: str | None = None) -> dict:
        reference_day = business_today()
        today = reference_day.isoformat()
        weekday_dates = "、".join(
            f"周{'一二三四五六日'[weekday]}："
            f"{reference_day + timedelta(days=(weekday - reference_day.weekday()) % 7)}"
            for weekday in range(7)
        )
        diary_rule = (
            "生活感受、情绪、已发生的生活片段逐段放进 diary_fragments，保留连续原话；和待办、打卡混在同一句时也必须单独提取。"
            if self.expanded else "生活感受、情绪、生活片段不生成 tasks；它们保留在原话中。"
        )
        diary_field = ',\n  "diary_fragments": []' if self.expanded else ""
        prompt = f"""
# 模块身份
你是 MVP 的 C 解析与数据服务中的 LLM 解析器。你只负责把用户原话解析成
records 和 clarification。你不负责生成固定回执，不负责生成教练建议，
不修改数据库，不创建或修改任务状态。

# 其他模块边界
- A：渠道适配与前端，只收集输入和展示结果。
- B：请求编排与教练，负责回执、重复处理、失败降级和教练建议。
- C：你和数据服务，负责解析、校验、落库和查询。

# 输入
当前用户原话：
{content}

当前日期：{today}（Asia/Shanghai）。
未来七天的星期对照（含今天）：{weekday_dates}。

# 输出协议
只能输出一个 JSON 对象，顶层必须且只能有：
{{
  "records": [],
  "clarification": null{diary_field}
}}

records 中每条只能包含以下字段：
- kind: task | task_progress | daily_task
- title: 可空字符串
- content: 必填，保留动作或事实；不要在这里写系统解释
- status: 按 kind 严格取值
  - task: pending | in_progress | done | cancelled | revoked
  - daily_task: pending | done | cancelled | revoked
  - task_progress: active | revoked
- occurred_on: YYYY-MM-DD 或 null
- due_at: RFC3339 或 null
- confidence: 0 到 1 之间的数字
- evidence: 原文中的连续片段
- payload: 对象，可放扩展字段

# 业务规则
1. 完成一次习惯动作生成 daily_task，状态必须是 done。
2. 对已有任务的局部进展生成 task_progress，状态必须是 active；不得把整项任务标完成。
3. {diary_rule}
4. 没有证据的日期、时间、对象、状态必须留空或要求 clarification，不得猜测。
5. 一句话可以生成多条 records。先逐个核对各分句中的行动，保留每个独立的明确安排。预定时间的吃饭、见面、出行等未来安排属于待办，已发生的生活片段遵循第 3 条；两个分句分别有日期或时间时，不要漏掉其中一项，也不要把一个分句的时间带到另一个分句。
6. 对不确定的分句给出 clarification，同时保留同一句里能确定的任务、打卡和日记。没有明确对象的进展不生成任务。
7. 只输出合法 JSON，不要 Markdown、代码围栏、解释或前后缀。
8. 明确补记昨天等相对日期时，以当前日期为基准计算 occurred_on。截止时间只明确到日期时，用 payload.due_on（YYYY-MM-DD），due_at 留空。
8a. 未来待办也必须按每条事项自己的日期填写 occurred_on，只有明确今天才填当前日期。无修饰的星期优先使用上述对照；本周和下周按周一开周分别计算。区分执行日期、截止日期和标题里的时间修饰，例如“今天14点做明天的PPT”执行日仍是今天。“周四下午两点交作业”应填写周四及 +08:00 的 14:00；没有时分就留空。证据必须包含用于判断日期和时间的原话。日期冲突或指代不清时先澄清。
8b. “明天下午三点之前交报告”只指定截止时间，写 due_at，执行日留空。“周五之前发论文，然后约同学讨论”只给发论文填写周五截止日期，讨论的时间留空。明确约定几点执行的事项用 payload.planned_start_at 记录执行时刻。
9. 对同一输入中的项目、步骤或进展，仅在原话明确说明关系时建立关联。用 payload.item_ref 为新条目指定本次输入内的临时编号；子事项或进展用 parent_ref，依赖用 depends_on_refs（临时编号数组）。可以先引用后定义。不要生成已有事项的编号，也不要把对旧事项的交接、撤销、返工或改期解析成新任务。需要确认时用 clarification。
10. 本人执行的事项省略 assignee；明确是他人交付并影响用户行动时，在 payload.assignee 保留执行人，用 follow_up_by 单独保留明确的跟进人，用 source_person 保留提出人。原话给出条件时用 trigger_condition，录入不代替用户确认条件。明确暂缓用 paused；新期限未定用 deadline_pending；已确认的下次处理时刻、计划起止时刻分别用 next_action_at、planned_start_at、planned_end_at（RFC3339）。不要推断用户未给出的角色、条件或时间。

""".strip()
        if not self.expanded:
            prompt += f"""

# 示例
输入：今天背完单词了，论文开头也改了，跟朋友聊完没那么焦虑了。
输出：
{{
  "records": [
    {{
      "kind": "daily_task",
      "title": "背单词",
      "content": "今天背完单词了",
      "status": "done",
      "occurred_on": "{today}",
      "due_at": null,
      "confidence": 0.98,
      "evidence": "今天背完单词了",
      "payload": {{}}
    }},
    {{
      "kind": "task_progress",
      "title": "毕业论文",
      "content": "论文开头已经修改",
      "status": "active",
      "occurred_on": "{today}",
      "due_at": null,
      "confidence": 0.94,
      "evidence": "论文开头也改了",
      "payload": {{}}
    }}
  ],
  "clarification": null
}}
"""
        else:
            prompt += f"""

# 本次启用事项扩展解析
- 顶层返回 diary_fragments 数组，每条只含 content（原话连续片段）与 occurred_on（日期未知用 null）。
- 生活感受和生活经历放到 diary_fragments，保留原话。不生成情绪标签、日记摘要、任务或虚构关联。
- diary_fragments 只能存明确的生活经历或感受，不能当作分类失败的兜底。只有“刚才把那个弄好了”这种指代不明的行动报告时，records 和 diary_fragments 都为空，只请求澄清。
- 进展的 title 只给原话中的明确事项名称，目标范围无法确定时留下 clarification。禁止推测已有事项 ID。
- 打卡使用 daily_task。仅在用户明确指定长期习惯时填写 payload.habit_name，并提供包含该习惯名的 evidence。原话明确说出实际量时填写 payload.amount。
- 事项、打卡与日记片段可以同源。只输出真实片段，提醒、旧事项修改和习惯定义由后续明确确认调用执行。

示例输入：今天练完钢琴了，文档前半段也改完了，散步回来心情好多了。
示例输出：
{{
  "records": [{{"kind":"daily_task","title":"练钢琴","content":"今天练完钢琴了","status":"done","occurred_on":"{today}","due_at":null,"confidence":0.98,"evidence":"今天练完钢琴了","payload":{{}}}}],
  "diary_fragments": [{{"content":"散步回来心情好多了","occurred_on":null}}],
  "clarification":"文档前半段的进展要记到哪一项？"
}}
"""
        failures: list[str] = []
        self._call.attempts = []
        for model in self.client.models:
            started = time.monotonic()
            attempt = {"requested_model": model}
            self._call.attempts.append(attempt)
            try:
                response = self.client.complete(
                    [
                        {
                            "role": "system",
                            "content": "你只输出符合协议的 JSON 对象。",
                        },
                        {"role": "user", "content": prompt},
                    ],
                    model=model,
                    session_id=session_id,
                    temperature=0,
                    max_tokens=4000,
                    reasoning_effort="none" if model == "hy4-flash-free" else None,
                )
                attempt["returned_model"] = response.get("model")
                attempt["usage"] = response.get("usage") or {}
                text = response["content"]
                match = re.search(r"\{[\s\S]*\}", text)
                if not match:
                    raise RuntimeError(
                        f"model={model} did not return a JSON object "
                        f"(finish_reason={response['finish_reason']}, "
                        f"content={text[:300]!r})"
                    )
                result = json.loads(match.group(0))
                validated = validate_parse_result(result, expanded=self.expanded,
                                             source_content=content if self.expanded else None)
                if self.expanded:
                    honor_explicit_diary(validated, content, reference_day)
                    align_explicit_task_dates(validated["records"], reference_day)
                attempt["status"] = "accepted"
                return validated
            except Exception as exc:
                attempt["status"] = "rejected"
                attempt["error_type"] = type(exc).__name__
                failures.append(str(exc))
            finally:
                attempt["elapsed_ms"] = round((time.monotonic() - started) * 1000)
        raise RuntimeError("Model API parse failed: " + " | ".join(failures))


def validate_parse_result(result: dict, *, expanded: bool = False, source_content: str | None = None) -> dict:
    if not isinstance(result, dict):
        raise ValueError("parse result must be an object")
    required = {"records", "clarification"}
    allowed = required | {"diary_fragments"} if expanded else required
    if not required <= set(result) <= allowed:
        raise ValueError("parse result contains unsupported fields")
    records = result["records"]
    clarification = result["clarification"]
    if not isinstance(records, list):
        raise ValueError("records must be a list")
    if clarification is not None and not isinstance(clarification, str):
        raise ValueError("clarification must be null or a string")
    diary = result.get("diary_fragments", [])
    if not isinstance(diary, list):
        raise ValueError("diary_fragments 必须为数组")
    for piece in diary:
        if not isinstance(piece, dict) or not piece.keys() <= {"content", "occurred_on"}:
            raise ValueError("日记片段字段无效")
        snippet = piece.get("content")
        if not isinstance(snippet, str) or not snippet.strip() or (source_content is not None and snippet not in source_content):
            raise ValueError("日记片段须来自用户原话")
        validate_task_date(piece.get("occurred_on"))
    if not records and not diary and (clarification is None or not clarification.strip()):
        raise ValueError("解析结果没有事项或澄清内容")
    allowed_record_keys = {
        "kind",
        "title",
        "content",
        "status",
        "occurred_on",
        "due_at",
        "confidence",
        "evidence",
        "payload",
    }
    for item in records:
        if not isinstance(item, dict):
            raise ValueError("each record must be an object")
        if not set(item).issubset(allowed_record_keys):
            raise ValueError("record contains unsupported fields")
        kind = item.get("kind")
        status = item.get("status")
        validate_task_state(kind, status)
        content = item.get("content")
        if not isinstance(content, str) or not content.strip():
            raise ValueError("record content is required")
        evidence = item.get("evidence")
        if not isinstance(evidence, str) or not evidence.strip():
            raise ValueError("record evidence is required")
        if source_content is not None and evidence not in source_content:
            raise ValueError("事项证据须来自用户原话")
        if item.get("title") is not None and not isinstance(item["title"], str):
            raise ValueError("title must be a string or null")
        confidence = item.get("confidence")
        if type(confidence) not in (int, float) or not 0 <= confidence <= 1:
            raise ValueError("confidence must be a number between 0 and 1")
        validate_task_date(item.get("occurred_on"))
        validate_task_timestamp("due_at", item.get("due_at"))
        if not isinstance(item.get("payload", {}), dict):
            raise ValueError("payload must be an object")
    parsed = {"records": records, "clarification": clarification}
    if expanded:
        parsed["diary_fragments"] = diary
    return parsed


def build_parser(*, expanded: bool = False) -> Parser:
    client = build_client_or_none()
    if client is None:
        return MockParser(expanded=expanded)
    return OpenCodeGoParser(client, expanded=expanded)

