"""
run_demo.py - Start the Job Application Agent from the command line.

  python run_demo.py --provider demo                     # offline, no key needed
  python run_demo.py --provider demo --auto-approve      # answer "yes" at the approval gate
  python run_demo.py --provider demo --auto-deny         # answer "no" at the approval gate
  python run_demo.py --provider ollama                   # local model (ollama pull qwen2.5:7b)
  python run_demo.py --provider groq                     # Groq free tier (set GROQ_API_KEY)
  python run_demo.py --role "Python Developer" --city Chennai
  python run_demo.py --self-test                         # run all checks
"""
import argparse
import os
import sys

from agent import run_agent


def main():
    p = argparse.ArgumentParser(description="Job Application Agent demo: find a job, align the resume, apply safely.")
    p.add_argument("--provider", default=os.environ.get("LLM_PROVIDER", "demo"),
                   choices=["demo", "ollama", "groq"], help="which brain to use (default: LLM_PROVIDER or demo)")
    p.add_argument("--role", default="Backend Engineer", help="job title to look for")
    p.add_argument("--city", default="", help="city, e.g. Bengaluru, Chennai, Hyderabad (default: any)")
    p.add_argument("--resume", default=None, help="path to the candidate resume (default: sample_resume.md)")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--auto-approve", action="store_true", help="approve the application automatically (testing)")
    g.add_argument("--auto-deny", action="store_true", help="deny the application automatically (testing)")
    p.add_argument("--max-steps", type=int, default=14, help="step budget (default 14)")
    p.add_argument("--no-fallback", action="store_true",
                   help="do not fall back to the demo planner if the LLM fails")
    p.add_argument("--self-test", action="store_true", help="run the built-in verification checks")
    a = p.parse_args()

    if a.self_test:
        from self_test import run_self_test
        sys.exit(0 if run_self_test() else 1)

    decision = "approve" if a.auto_approve else "deny" if a.auto_deny else None
    try:
        result = run_agent(role=a.role, city=a.city, provider=a.provider, decision=decision,
                           max_steps=a.max_steps, fallback_to_demo=not a.no_fallback,
                           resume_path=a.resume)
    except Exception as e:
        print(f"Error: {e}")
        sys.exit(1)
    sys.exit(0 if result["status"] in ("completed", "stopped_by_guardrail") else 1)


if __name__ == "__main__":
    main()
