
import json
import os
import time
import uuid
from datetime import datetime, timezone

TRACES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "traces")


class Trace:
    def __init__(self, goal, provider, model):
        self.run_id = datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:6]
        self.t0 = time.perf_counter()
        self.data = {
            "run_id": self.run_id,
            "goal": goal,
            "provider": provider,
            "model": model,
            "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "events": [],
            "summary": {},
        }

    def log(self, step, phase, **fields):
        event = {"step": step, "phase": phase,
                 "t_ms": round((time.perf_counter() - self.t0) * 1000, 1)}
        event.update(fields)
        self.data["events"].append(event)
        return event

    def save(self, final_answer, status, guardrail_events):
        events = self.data["events"]
        tool_calls = [e for e in events if e["phase"] == "act"]
        llm_calls = [e for e in events if e["phase"] == "plan" and "llm_latency_ms" in e]
        self.data["summary"] = {
            "status": status,
            "steps": max([e["step"] for e in events] or [0]),
            "tool_calls": len(tool_calls),
            "tools_used": [e.get("tool") for e in tool_calls],
            "tool_errors": sum(1 for e in tool_calls if not e.get("ok", True)),
            "llm_calls": len(llm_calls),
            "llm_total_ms": round(sum(e["llm_latency_ms"] for e in llm_calls), 1),
            "guardrail_events": guardrail_events,
            "total_latency_ms": round((time.perf_counter() - self.t0) * 1000, 1),
            "final_answer": final_answer,
        }
        os.makedirs(TRACES_DIR, exist_ok=True)
        path = os.path.join(TRACES_DIR, f"trace_{self.run_id}.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.data, f, indent=2, ensure_ascii=False, default=str)
        return path
