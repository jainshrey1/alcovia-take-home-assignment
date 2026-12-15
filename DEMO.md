# Loom recording guide

Target 10–15 minutes. Record the screen and explain the decisions in your own words. Start with `python server.py` and open http://localhost:3000. For a clean run, set `ALCOVIA_DATA_DIR` to a new empty directory before starting the server. Keep the terminal running.

## Demo · about 6 minutes

1. On Overview select **Set 6 PM IST**, then **Payment succeeded**. Enter a student, parent email and mobile, and a student mobile. Show the parent and CRO messages in the outbox.
2. Advance the clock four hours. At 10 PM the reminder is deferred to 8 AM IST. Show the next reminder in the student’s activity, then advance ten hours and show the delivered reminder in the outbox.
3. Open **Student pipeline**, find the student and select **View**. Submit the parent form. Show the app link messages to the parent and student. Open the current step and select **Simulate install & first login**.
4. Answer the adaptive questions. Choose No for competitive exams and show that the exam question is skipped. Finish the remaining questions. The portal now accepts study logs.
5. Open **Learning & engagement**. Schedule a class or mentor session. In **Automation settings**, temporarily set study interval to 2 hours, parent delay to 1 hour and inactivity threshold to 4 hours. Advance two hours, then two more. Show study, session and CRO messages in the outbox. Record a study log to clear the pending study cycle.
6. Show the editable question tree and reminder settings. Optionally simulate an SMS outage during parent form submission and inspect the failed app-link send and parent email fallback.

## Reasoning · about 5 minutes

- Explain the Python standard-library server, single-process lock, atomic state file and durable outbox. The local design makes the flow easy to inspect. At 10x, move state and jobs to a transactional database and workers with unique event keys and provider idempotency.
- Payment references and trial keys deduplicate entry. A send records status and attempts; failures retry with delay or use the same recipient’s alternate channel. Quiet hours use IST and queued work survives restart. Three reminders trigger a CRO alert and stop onboarding reminders until intervention.
- The question engine walks an ordered tree. A question appears only when all its conditions match earlier answers. Sessions retain a tree snapshot. An LLM could draft questions for human review, while eligibility and branching remain deterministic.
- Engagement starts after adaptive onboarding. Study nudges go to the student, then the parent; missed sessions notify the family and CRO. Inactivity alerts repeat at the configured threshold until activity resumes.
- Explain the v1 cuts. Payments, providers and installation are simulated; production needs signed webhooks, authentication, consent controls, transactional storage and monitoring. Track conversion to first login, time to onboard, duplicate rate, delivery failures and retry recovery, quiet-hour violations, adaptive completion and study-log recovery after nudges.

Submit the repository URL and your Loom URL. The recording must be created and shared separately.
