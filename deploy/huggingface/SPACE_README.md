---
title: Ballast
emoji: ⚓
colorFrom: blue
colorTo: gray
sdk: docker
app_port: 7860
pinned: false
short_description: AI voice & chat agents on a durable Temporal workflow engine
---

# Ballast

AI voice and chat agents (lead qualification, clinic front desk, EMI reminders) running on a fault-tolerant
workflow engine: Temporal, FastAPI, Postgres, Redis and a React console — all in this one container.

Sign in with `admin@acme.test` / `Demo@12345` (more demo roles are listed on the sign-in page).

* Demo data is reset whenever the Space restarts or wakes from sleep.
* The language model runs in deterministic mode here; add a free Groq key as the Space secrets
  `BALLAST_LLM_PROVIDER=openai` and `BALLAST_OPENAI_API_KEY=...` to enable the LLM path.
* Temporal's workflow history UI is at `/temporal`.
