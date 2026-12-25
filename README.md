# Job Application Agent Demo

A small, working AI agent that helps a candidate:

1. **Find a job** on the top 3 job portals: **Naukri**, **LinkedIn Jobs** and **Foundit**.
2. **Align the resume** to the job description (JD), honestly.
3. **Apply for the job**, but only after a human says **yes**.

It is written in plain Python (3.9 or newer) and uses only what comes with Python.
There is **nothing to pip install**.

> Classroom note: the job portals are **sample listings** stored inside `tools.py`.
> This keeps the demo working offline and avoids scraping websites. No real
> application is ever sent anywhere.

## Quick start

```bash
unzip job-application-agent-demo.zip
cd job-application-demo

python run_demo.py --provider demo                  # asks you y/n before applying
python run_demo.py --provider demo --auto-approve   # answers "yes" for you (testing)
python run_demo.py --provider demo --auto-deny      # answers "no" for you (testing)
python self_test.py                                 # run all checks
```

On Windows, use `py` instead of `python` if needed, and `tar -xf job-application-agent-demo.zip` to unzip.

## Pick a brain

| Provider | What it is | Setup |
| --- | --- | --- |
| `demo` (default) | A built-in planner that always follows the same sensible steps. The loop, tools, guardrails and approval gate are all real. | Nothing |
| `ollama` | A free model running on your own laptop | Install Ollama from https://ollama.com, then `ollama pull qwen2.5:7b` |
| `groq` | Groq free tier | Get a free key at https://console.groq.com/keys and set `GROQ_API_KEY` |

```bash
python run_demo.py --provider ollama
export GROQ_API_KEY=your_key_here      # Windows PowerShell: $env:GROQ_API_KEY="your_key_here"
python run_demo.py --provider groq
```

If Ollama or Groq cannot be reached, the agent switches to the demo planner and keeps going.
Add `--no-fallback` if you want it to stop instead.

Other options: `--role "Python Developer"`, `--city Chennai`, `--resume my_resume.md`, `--max-steps 14`.

## What is in the folder

| File | What it does |
| --- | --- |
| `run_demo.py` | Starts a run from the command line |
| `agent.py` | The loop: Perceive, Plan, Guardrail, Act, Observe, Reflect |
| `prompts.py` | The system prompt (standing rules) and the input prompt (this run's goal) |
| `tools.py` | The 10 tools, their JSON schemas, and the sample job listings |
| `guardrails.py` | Two-way safety checks and the human approval (HITL) gate |
| `trace.py` | Saves a JSON record of every step in `traces/` |
| `sample_resume.md` | The candidate's real resume (the only source of facts about the candidate) |
| `self_test.py` | Checks the tools, guardrails and full runs |
| `outputs/` | Tailored resumes, alignment notes, application packages, `applied_jobs.json` |
| `samples/` | Saved terminal output for an approved run, a denied run and a blocked duplicate run |

## The tools (5-stage tool catalog)

The agent starts from the input prompt and moves through five stages, the same catalog as the lecture slide.

| Stage | Tool | What it does |
| --- | --- | --- |
| 1. Input Prompt & Profile | `load_candidate_profile` | Read specialization, core skills, experience, target cities and base resume |
| 2. Portal Search | `search_naukri_jobs` | Search Naukri |
| 2. Portal Search | `search_linkedin_jobs` | Search LinkedIn Jobs |
| 2. Portal Search | `search_foundit_jobs` | Search Foundit |
| 3. Match & Rank | `score_job_fit` | Deduplicate roles (same company + title), check applied-jobs memory, and score skill and experience fit 0-100 |
| 4. Align Resume | `analyze_jd_keywords` | Map JD keywords to real resume skills and show honest gaps |
| 4. Align Resume | `tailor_resume_to_jd` | Write an ATS-friendly resume using only facts from the base resume (zero fake skills) |
| 5. Safe Apply | `prepare_application_package` | Build the final package: resume, cover note and answers |
| 5. Safe Apply | `submit_job_application` | Record the application, only after a human says yes (Yes / No gate) |
| Memory | `list_applied_jobs` | Show jobs already applied to or denied |

ATS = Applicant Tracking System, the software many companies use to scan resumes.
ATS keywords are the skill words from the job description that this software looks for.

## Safety rules built into the code

**Going out (LLM to tools):** only known tools, correct arguments, a step limit,
a repeat-call detector, no duplicate applications, a daily limit of 5 applications,
and a human yes/no before every submit.

**Coming back (tools to LLM):** job descriptions are scanned for hidden instructions
(prompt injection), every result is tagged as untrusted data, and very long results are trimmed.

**Honesty:** the tailored resume only reorders and emphasizes what is already in the
resume. Missing skills are listed as gaps in `outputs/alignment_notes_*.md`, never added.

## Try it

1. Run with `--auto-approve`, then run again. The second run is blocked as a duplicate.
2. Run with `--auto-deny`. Open `outputs/applied_jobs.json` and see `denied_by_human`.
3. Look at step 3 of any run: the LinkedIn Jobs result contains a hidden instruction, and the guardrail catches it.
4. Open the newest file in `traces/` to see every phase of the run.
