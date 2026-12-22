"""Run synthetic semantic checks, in a fresh isolated SQLite DB; never send WeChat messages."""
from __future__ import annotations
import argparse
from collections import Counter
import csv
from datetime import timedelta
import json
import os
from pathlib import Path
import tempfile
import time

from mvp.app import make_pipeline
from mvp.parser import MockParser
from mvp.llm_client import configured_api_key
from mvp.task_fields import business_today

# Expected outcome is a lower-bound acceptance test, not an exhaustive gold label.
# Counts are exact for the selected kinds; evidence and full reply are retained for human review.
CASES = [
    ("S01", "explicit", "待办：提交论文", {"task": 1}, 0, False, None),
    ("S02", "explicit", "待办：买文具；待办：整理笔记", {"task": 2}, 0, False, None),
    ("S03", "explicit", "今天日记：和朋友聊天很开心。", {}, 1, False, 0),
    ("S04", "explicit", "昨天日记：散步以后感觉很放松。", {}, 1, False, -1),
    ("S05", "explicit", "待办：准备汇报；今天日记：今天找到了新的思路。", {"task": 1}, 1, False, None),
    ("S06", "explicit", "今天进展【不存在的项目】：完成一半", {}, 0, True, None),
    ("S07", "natural", "今天背完单词了。", {"daily_task": 1}, 0, False, 0),
    ("S08", "natural", "明天下午三点之前要把读书报告交给老师。", {"task": 1}, 0, False, None),
    ("S09", "natural", "昨天晚上陪妈妈聊天，心情好多了。", {}, 1, False, -1),
    ("S10", "natural", "周五之前记得把期末论文发给导师，然后约同学讨论。", {"task": 2}, 0, False, None),
    ("S11", "natural", "今天背完单词了，论文开头也改了，跟朋友聊完没那么焦虑了。", {"daily_task": 1}, 1, True, None),
    ("S12", "natural", "刚才把那个弄好了。", {}, 0, True, None),
]

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--mode", choices=("mock","live"), required=True)
    p.add_argument("--output-dir", required=True)
    p.add_argument("--case", choices=[x[0] for x in CASES], action="append", help="Optionally run selected case(s) only")
    args=p.parse_args()
    out=Path(args.output_dir)
    out.mkdir(parents=True, exist_ok=False)
    os.environ["LLM_MODE"]="mock" if args.mode=="mock" else "opencode"
    if args.mode=="live" and not configured_api_key():
        raise SystemExit("Live mode requires LLM_API_KEY or legacy OPENCODE_API_KEY. No mock fallback.")
    rows=[]
    with tempfile.TemporaryDirectory(prefix="life-eval-") as temp:
        pipeline=make_pipeline(Path(temp)/"test.db")
        if args.mode=="live" and isinstance(pipeline.parser, MockParser):
            raise SystemExit("Live mode unexpectedly configured mock parser")
        today=business_today()
        for case, category, content, kinds, count, clarification, offset in CASES:
            if args.case and case not in args.case:
                continue
            # Each case receives an independent synthetic user so no hidden prior context leaks.
            user="eval-"+case
            start=time.monotonic()
            response=pipeline.run_turn(user_id=user, source="h5", source_message_id=case, content=content)
            info=response["data"]
            event=pipeline.event(user_id=user,event_id=info["event_id"])
            tasks=event["tasks"]
            actual_diary = []
            with pipeline.db.session() as conn:
                actual_diary=[dict(r) for r in conn.execute(
                    "SELECT entry_id, original, occurred_on, source_event_id FROM r3_diary WHERE user_id=? AND source_event_id=? AND state='active'", (user,event["event_id"]))]
            tags=[]
            if response["code"]!="OK": tags.append("解析失败")
            if dict(Counter(t["kind"] for t in tasks))!=kinds or len(actual_diary)!=count: tags.append("分类")
            if bool(info.get("clarification"))!=clarification: tags.append("澄清")
            if offset is not None:
                expected_day=(today+timedelta(days=offset)).isoformat()
                if any(item.get("occurred_on")!=expected_day for item in tasks+actual_diary): tags.append("日期")
            if event["content"]!=content or any(t["source_event_id"]!=event["event_id"] for t in tasks+actual_diary): tags.append("数据溯源")
            trace=pipeline.role_two.trace.read(user_id=user,event_id=event["event_id"])
            if not {"input","parse","persist","reply"} <= {t["stage"] for t in trace["entries"]}: tags.append("数据溯源")
            retry=pipeline.run_turn(user_id=user,source="h5",source_message_id=case,content=content)
            if retry["data"]["event_id"]!=event["event_id"] or not retry["data"].get("duplicate"): tags.append("重复写入")
            rows.append({"case_id":case,"category":category,"mode":args.mode,"model":getattr(pipeline.parser,"version","mock"),
                "model_evidence":getattr(pipeline.parser,"last_model_evidence",{}),
                "input":content,"expected":{"kinds":kinds,"diary_count":count,"clarification":clarification,"date_offset":offset},
                "parse":json.loads(event.get("parse_result_json") or "{}"),"saved_tasks":tasks,
                "saved_diary":actual_diary,"reply":info.get("reply_text"),
                "event_id":event["event_id"],"trace":trace,"delivery":"not_sent_synthetic",
                "elapsed_seconds":round(time.monotonic()-start,2),"automated_result":"pass" if not tags else "fail",
                "automated_tags":list(dict.fromkeys(tags)),"manual_result":"","manual_error_tags":"","manual_notes":""})
    (out/"results.jsonl").write_text("".join(json.dumps(r,ensure_ascii=False)+"\n" for r in rows),encoding="utf-8")
    cols=["case_id","category","mode","model","model_evidence","input","expected","parse","saved_tasks","saved_diary","reply","delivery","elapsed_seconds","automated_result","automated_tags","manual_result","manual_error_tags","manual_notes"]
    with (out/"review.csv").open("w", encoding="utf-8-sig", newline="") as fh:
        w=csv.DictWriter(fh,fieldnames=cols,extrasaction="ignore");w.writeheader()
        for r in rows:
            w.writerow({k:json.dumps(v,ensure_ascii=False) if isinstance(v,(list,dict)) else v for k,v in r.items() if k in cols})
    summary={"mode":args.mode,"synthetic_cases":len(rows),"passed":sum(r["automated_result"]=="pass" for r in rows),
        "failed":sum(r["automated_result"]=="fail" for r in rows),"tags":dict(Counter(t for r in rows for t in r["automated_tags"])),
        "manual_review_required":True,"actual_wechat_delivery_tested":False}
    (out/"summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(summary,ensure_ascii=False))
    return 0 if summary["failed"]==0 else 1

if __name__=="__main__":
    raise SystemExit(main())
