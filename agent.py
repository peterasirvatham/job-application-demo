r"""
agent.py - The Job Application Agent loop, written out step by step.

    PERCEIVE -> PLAN -> GUARDRAIL -> ACT (tool) -> OBSERVE -> REFLECT -> (repeat) -> FINAL ANSWER
                                     |                                  ^
                                     +--> HITL gate for submit          |
                                     |                                  |
                                     +---- results pass the incoming guardrails too (two-way)

Three interchangeable "brains" (choose with --provider or LLM_PROVIDER):
  demo   : a built-in planner that always follows the same sensible steps. No key, no download.
           The loop, tools, guardrails and approval gate are all REAL; only the "thinking" is scripted.
  ollama : a free local model through Ollama (default qwen2.5:7b at localhost:11434/v1)
  groq   : Groq free tier (default llama-3.3-70b-versatile, needs GROQ_API_KEY)

If ollama or groq cannot be reached, the agent falls back to the demo planner,
unless --no-fallback is used.
"""
import json
import os
import re
import time
import urllib.error
import urllib.request

import tools
from guardrails import Guardrails, ask_human
from prompts import build_input_prompt, build_system_prompt
from tools import TOOLS, record_denied, tool_catalog_text
from trace import Trace


# ---------------------------------------------------------------------------
# LLM backends
# ---------------------------------------------------------------------------
class LLMError(RuntimeError):
    pass


class OpenAICompatibleLLM:
    """Small client for any OpenAI-style /chat/completions endpoint.
    Uses only the Python standard library, so there is nothing to install."""

    def __init__(self, name, base_url, model, api_key):
        self.name, self.base_url, self.model, self.api_key = name, base_url.rstrip("/"), model, api_key

    def chat(self, messages):
        body = json.dumps({
            "model": self.model,
            "messages": messages,
            "temperature": 0.1,
            "response_format": {"type": "json_object"},
        }).encode("utf-8")
        req = urllib.request.Request(
            self.base_url + "/chat/completions", data=body, method="POST",
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {self.api_key}"})
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", errors="replace")[:300]
            raise LLMError(f"{self.name} HTTP {e.code}: {detail}")
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise LLMError(f"{self.name} unreachable: {e}")
        try:
            return data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            raise LLMError(f"{self.name} returned an unexpected reply")


def make_llm(provider):
    provider = (provider or "demo").lower()
    if provider == "demo":
        return DemoPlanner()
    if provider == "ollama":
        return OpenAICompatibleLLM("ollama",
                                   os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434/v1"),
                                   os.environ.get("OLLAMA_MODEL", "qwen2.5:7b"),
                                   os.environ.get("OLLAMA_API_KEY", "ollama"))
    if provider == "groq":
        key = os.environ.get("GROQ_API_KEY", "")
        if not key:
            raise LLMError("GROQ_API_KEY is not set")
        return OpenAICompatibleLLM("groq",
                                   os.environ.get("GROQ_BASE_URL", "https://api.groq.com/openai/v1"),
                                   os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile"), key)
    raise LLMError(f"Unknown provider '{provider}'. Use demo, ollama or groq.")


# ---------------------------------------------------------------------------
# Demo planner: a deterministic stand-in for the LLM
# ---------------------------------------------------------------------------
class DemoPlanner:
    """Follows the 5-stage plan from the lecture slide, reading the same memory a real LLM would see:

    load profile -> Naukri -> LinkedIn Jobs -> Foundit -> score fit -> analyze JD keywords
    -> tailor resume -> prepare package -> submit (human decides) -> final answer.
    """
    name = "demo"
    model = "deterministic-planner"

    @staticmethod
    def _observations(messages):
        obs = []
        for m in messages:
            if m["role"] == "user" and m["content"].startswith("<observation"):
                tool = re.search(r'tool="([^"]+)"', m["content"]).group(1)
                body = m["content"].split("\n", 1)[1].rsplit("\n</observation>", 1)[0]
                try:
                    obs.append((tool, json.loads(body)))
                except ValueError:
                    obs.append((tool, {"ok": False, "raw": body}))
        return obs

    @staticmethod
    def _goal_fields(messages):
        goal = next((m["content"] for m in messages if m["role"] == "user"
                     and m["content"].startswith("GOAL:")), "")
        role = re.search(r"Role wanted:\s*(.+)", goal)
        city = re.search(r"City wanted:\s*(.+)", goal)
        role = role.group(1).strip() if role else "Backend Engineer"
        city = city.group(1).strip() if city else ""
        if city.lower() in ("any", "all"):
            city = ""
        return role, city

    def chat(self, messages):
        role, city = self._goal_fields(messages)
        obs = self._observations(messages)
        tried = [t for t, _ in obs]

        def reply(**kw):
            return json.dumps(kw)

        if "load_candidate_profile" not in tried:
            return reply(thought="Stage 1: load the candidate profile (specialization, skills, experience, "
                                 "target cities and base resume).",
                         action="load_candidate_profile", args={})
        for tool, portal in (("search_naukri_jobs", "Naukri"),
                             ("search_linkedin_jobs", "LinkedIn Jobs"),
                             ("search_foundit_jobs", "Foundit")):
            if tool not in tried:
                return reply(thought=f"Stage 2: look for {role} jobs on {portal}.",
                             action=tool, args={"role": role, "city": city})
        if "score_job_fit" not in tried:
            return reply(thought="Stage 3: deduplicate roles, check applied-jobs memory, and score skill and experience fit.",
                         action="score_job_fit", args={"role": role, "city": city})
        score = next((o for t, o in obs if t == "score_job_fit" and o.get("ok")), None)
        best = score.get("best_job_id") if score else None
        if not best:
            return reply(thought="No matching jobs were found.",
                         final_answer=f"I could not find any {role} jobs" + (f" in {city}" if city else "")
                         + " on Naukri, LinkedIn Jobs or Foundit.")
        if "analyze_jd_keywords" not in tried:
            return reply(thought=f"Stage 4: compare the JD keywords of {best} with the resume.",
                         action="analyze_jd_keywords", args={"job_id": best})
        if "tailor_resume_to_jd" not in tried:
            return reply(thought=f"Stage 4: tailor the resume to {best} using only real resume facts.",
                         action="tailor_resume_to_jd", args={"job_id": best})
        if "prepare_application_package" not in tried:
            return reply(thought=f"Stage 5: prepare the application package for {best}.",
                         action="prepare_application_package", args={"job_id": best})
        submit_obs = [o for t, o in obs if t == "submit_job_application"]
        blocked = any(m["role"] == "user" and m["content"].startswith("GUARDRAIL") for m in messages)
        if not submit_obs and not blocked:
            return reply(thought="Stage 5: ask the candidate to approve submitting the application.",
                         action="submit_job_application", args={"job_id": best})
        return reply(thought="All five stages are complete.",
                     final_answer=compose_answer(role, city, obs, messages))


def compose_answer(role, city, obs, messages):
    parts = []
    score = next((o for t, o in obs if t == "score_job_fit" and o.get("ok")), None)
    if score and score.get("ranked_jobs"):
        top = score["ranked_jobs"][0]
        parts.append(f"Best match: {top['title']} at {top['company']}, {top['city']} "
                     f"(fit score {top['fit_score']}/100, seen on {', '.join(top['portals'])}).")
        parts.append(f"Looked at {score['listings_seen']} listings and removed "
                     f"{score['duplicates_removed']} duplicate(s).")
    tail = next((o for t, o in obs if t == "tailor_resume_to_jd"), None)
    if tail and tail.get("ok"):
        parts.append(f"Tailored resume: {tail['tailored_resume']} (honesty check {tail['honesty_check']}).")
        parts.append("Emphasized: " + (", ".join(tail["emphasized"]) or "none") + ".")
        parts.append("Gaps (not added to the resume): " + (", ".join(tail["gaps"]) or "none") + ".")
    sub = next((o for t, o in obs if t == "submit_job_application"), None)
    texts = [m["content"] for m in messages if m["role"] == "user"]
    if sub and sub.get("ok"):
        parts.append(f"Application submitted after human approval. Receipt {sub['receipt']['receipt_id']} "
                     f"saved in {sub['saved_to']}.")
    elif sub and sub.get("status") == "denied_by_human":
        parts.append("Application NOT submitted: the candidate said no. The decision was recorded as denied_by_human.")
    elif sub:
        parts.append("Application NOT submitted: " + str(sub.get("error")))
    elif any("Duplicate blocked" in t for t in texts):
        parts.append("Application NOT submitted: this job was already applied to (duplicate blocked).")
    elif any("Daily limit" in t for t in texts):
        parts.append("Application NOT submitted: the daily application limit was reached.")
    else:
        parts.append("Application NOT submitted.")
    return " ".join(parts)


# ---------------------------------------------------------------------------
# Reading the model's reply
# ---------------------------------------------------------------------------
def parse_decision(raw):
    """Read one JSON decision. Models sometimes wrap JSON in code fences or add words, so be forgiving."""
    if isinstance(raw, dict):
        return raw
    text = str(raw).strip()
    fence = chr(96) * 3
    if text.startswith(fence):
        text = text[len(fence):]
        if text[:4].lower() == "json":
            text = text[4:]
        if text.rstrip().endswith(fence):
            text = text.rstrip()[:-len(fence)]
    try:
        return json.loads(text)
    except ValueError:
        m = re.search(r"\{[\s\S]*\}", text)
        if m:
            try:
                return json.loads(m.group(0))
            except ValueError:
                pass
    raise ValueError("model reply was not valid JSON")


def _short(obj, n=220):
    s = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False, default=str)
    return s if len(s) <= n else s[:n] + "..."


# ---------------------------------------------------------------------------
# The agent loop
# ---------------------------------------------------------------------------
def run_agent(role="Backend Engineer", city="", provider="demo", decision=None, max_steps=14,
              fallback_to_demo=True, verbose=True, input_fn=input, resume_path=None):
    """Run the Job Application Agent once. decision: None (ask), 'approve' or 'deny'."""
    say = print if verbose else (lambda *a, **k: None)
    resume_text = tools.read_resume(resume_path) if resume_path else tools.read_resume()
    tools.reset_run_state(resume_path)

    llm = None
    note = ""
    try:
        llm = make_llm(provider)
    except LLMError as e:
        if not fallback_to_demo:
            raise
        note = f"{e}; falling back to the demo planner"
        llm = DemoPlanner()

    goal = build_input_prompt(role, city, resume_text)
    memory = [{"role": "system", "content": build_system_prompt(tool_catalog_text())},
              {"role": "user", "content": goal}]
    guard = Guardrails(max_steps=max_steps)
    trace = Trace(goal, llm.name, llm.model)

    say(f"GOAL: Find a {role} job" + (f" in {city}" if city else "") +
        ", align the resume to the best job description, and prepare an application.")
    say(f"Brain: {llm.name} ({llm.model})" + (f"  [{note}]" if note else ""))
    say(f"Candidate resume: {os.path.basename(resume_path or tools.RESUME_PATH)}")

    step = 0
    final_answer = None
    status = "completed"
    last_package = None
    bad_json = 0
    fell_back = bool(note)

    while final_answer is None:
        step += 1

        # GUARDRAIL: step budget
        if not guard.check_budget(step).allowed:
            status = "stopped_by_guardrail"
            final_answer = "Stopped: the step budget was used up before the job application run finished."
            trace.log(step, "guardrail", rule="step_budget", allowed=False)
            say(f"\n[step {step}] GUARDRAIL step budget used up; stopping.")
            break

        # 1. PERCEIVE: look at the goal and everything seen so far (the memory)
        trace.log(step, "perceive", memory_messages=len(memory))
        say(f"\n[step {step}] PERCEIVE  memory has {len(memory)} messages")

        # 2. PLAN: ask the brain for ONE JSON decision
        t0 = time.perf_counter()
        try:
            raw = llm.chat(memory)
        except LLMError as e:
            if fallback_to_demo and not isinstance(llm, DemoPlanner):
                say(f"[step {step}] PLAN      {e}; switching to the demo planner.")
                trace.log(step, "plan", error=str(e), fallback="demo")
                llm = DemoPlanner()
                fell_back = True
                raw = llm.chat(memory)
            else:
                status = "llm_error"
                final_answer = f"Stopped: {e}"
                trace.log(step, "plan", error=str(e))
                say(f"[step {step}] PLAN      {e}")
                break
        llm_ms = round((time.perf_counter() - t0) * 1000, 1)
        try:
            plan = parse_decision(raw)
            bad_json = 0
        except ValueError as e:
            bad_json += 1
            trace.log(step, "plan", llm_latency_ms=llm_ms, error=str(e), raw=_short(raw, 300))
            say(f"[step {step}] PLAN      {e}; asking again.")
            memory.append({"role": "assistant", "content": str(raw)})
            memory.append({"role": "user", "content": "Your reply was not valid JSON. Reply with ONE JSON object only."})
            if bad_json >= 3:
                if fallback_to_demo and not isinstance(llm, DemoPlanner):
                    llm = DemoPlanner()
                    fell_back = True
                    bad_json = 0
                    continue
                status = "llm_error"
                final_answer = "Stopped: the model kept replying with invalid JSON."
                break
            continue
        memory.append({"role": "assistant", "content": raw if isinstance(raw, str) else json.dumps(raw)})

        if "final_answer" in plan:
            final_answer = str(plan["final_answer"])
            trace.log(step, "plan", llm_latency_ms=llm_ms, thought=plan.get("thought", ""), decision="final_answer")
            say(f"[step {step}] PLAN      thought: {plan.get('thought', '')}")
            say(f"[step {step}] DECIDE    final answer")
            break

        tool_name = plan.get("action")
        args = plan.get("args", {}) or {}
        trace.log(step, "plan", llm_latency_ms=llm_ms, thought=plan.get("thought", ""),
                  action=tool_name, args=args)
        say(f"[step {step}] PLAN      thought: {plan.get('thought', '')}")
        say(f"[step {step}] ACT?      {tool_name}({_short(args, 120)})")

        # 3. GUARDRAIL (outgoing): allowlist, arguments, repeats, duplicates, daily cap
        check = guard.check_action(tool_name, args)
        trace.log(step, "guardrail", direction="outgoing", tool=tool_name,
                  allowed=check.allowed, rule=check.rule, reason=check.reason)
        if not check.allowed:
            say(f"[step {step}] GUARDRAIL BLOCKED ({check.rule}): {check.reason}")
            memory.append({"role": "user", "content": f"GUARDRAIL ({check.rule}): {check.reason}"})
            say(f"[step {step}] REFLECT   the action was blocked; decide what to do next.")
            continue
        say(f"[step {step}] GUARDRAIL outgoing checks passed (allowlist, arguments, repeats, duplicates)")

        # 3b. HITL gate: submitting an application always waits for a human
        approved = False
        if guard.needs_human_approval(tool_name):
            approved = ask_human(tool_name, args, package=last_package, decision=decision, input_fn=input_fn)
            guard.record_human_decision(tool_name, approved)
            trace.log(step, "hitl", tool=tool_name, approved=approved)
            if not approved:
                rec = record_denied(args.get("job_id"))
                result = {"ok": False, "status": "denied_by_human",
                          "message": "The candidate did not approve. Nothing was submitted.",
                          "recorded": rec}
                guard.note_executed(tool_name, args)
                checked = guard.check_result(tool_name, result)
                memory.append({"role": "user", "content": checked["text"]})
                trace.log(step, "observe", tool=tool_name, ok=False, result=result)
                say(f"[step {step}] OBSERVE   " + _short(result))
                say(f"[step {step}] REFLECT   application denied by the human; nothing was submitted.")
                continue

        # 4. ACT: run the tool
        t0 = time.perf_counter()
        try:
            if tool_name == "submit_job_application":
                result = TOOLS[tool_name](approved_by_human=approved, **args)
            else:
                result = TOOLS[tool_name](**args)
        except TypeError as e:
            result = {"ok": False, "error": f"Bad arguments for {tool_name}: {e}"}
        except Exception as e:  # a tool bug should not crash the agent
            result = {"ok": False, "error": f"{tool_name} failed: {e}"}
        tool_ms = round((time.perf_counter() - t0) * 1000, 1)
        guard.note_executed(tool_name, args)
        if tool_name in tools.SEARCH_TOOLS and result.get("ok"):
            tools.remember_found_jobs(result["jobs"])
        if tool_name == "prepare_application_package" and result.get("ok"):
            last_package = result
        trace.log(step, "act", tool=tool_name, args=args, ok=bool(result.get("ok")), latency_ms=tool_ms)
        if tool_name == "load_candidate_profile" and result.get("ok"):
            say(f"[step {step}] ACT       loaded profile: {result['name']}, {result['specialization']}, "
                f"{result['experience_years']} years, skills: {', '.join(result['core_skills'])}, "
                f"target cities: {', '.join(result['target_cities']) or 'any'}")
        elif tool_name in tools.SEARCH_TOOLS and result.get("ok"):
            say(f"[step {step}] ACT       {tool_name} found {result['count']} listing(s): "
                + ", ".join(f"{j['job_id']} {j['title']} @ {j['company']} ({j['city']})" for j in result["jobs"]))
        elif tool_name == "score_job_fit" and result.get("ok"):
            say(f"[step {step}] ACT       scored {result['unique_jobs']} unique job(s); "
                f"removed {result['duplicates_removed']} duplicate(s)")
            for r in result["ranked_jobs"]:
                say(f"             {r['fit_score']:>3}/100  {r['job_id']}  {r['title']} @ {r['company']} "
                    f"({r['city']})  portals: {', '.join(r['portals'])}")
        else:
            say(f"[step {step}] ACT       ran {tool_name} ({tool_ms} ms)")

        # 5. OBSERVE (incoming guardrails): scan, tag as untrusted, trim
        checked = guard.check_result(tool_name, result)
        memory.append({"role": "user", "content": checked["text"]})
        trace.log(step, "observe", tool=tool_name, ok=bool(result.get("ok")),
                  injection_flags=len(checked["injection_hits"]), trimmed=checked["trimmed"],
                  result=result)
        say(f"[step {step}] OBSERVE   ({tool_ms} ms) " + _short(result))
        if checked["injection_hits"]:
            say(f"[step {step}] GUARDRAIL incoming: possible hidden instructions in {tool_name} result; "
                "tagged as untrusted data and ignored as orders.")
            trace.log(step, "guardrail", direction="incoming", tool=tool_name,
                      rule="prompt_injection_scan", allowed=True)

        # 6. REFLECT: did it work? what next?
        reflection = f"{tool_name} succeeded" if result.get("ok") else \
            f"{tool_name} did not succeed: {result.get('error') or result.get('status')}"
        trace.log(step, "reflect", reflection=reflection)
        say(f"[step {step}] REFLECT   {reflection}; continue.")

    say("\n" + "-" * 70)
    say("FINAL ANSWER:")
    say(final_answer)
    say("-" * 70)
    path = trace.save(final_answer, status, guard.events)
    summary = trace.data["summary"]
    say(f"Run summary: status={status} steps={summary['steps']} tool_calls={summary['tool_calls']} "
        f"guardrail_events={len(guard.events)} total={summary['total_latency_ms']} ms")
    say(f"Trace saved: {os.path.relpath(path, tools.BASE_DIR)}")
    return {"status": status, "final_answer": final_answer, "trace_path": path,
            "steps": summary["steps"], "guardrail_events": guard.events,
            "provider_used": llm.name, "fell_back": fell_back}
