# Alcovia onboarding engine

Local demo for Stages 1–4: payment or trial trigger, secure parent form, IST reminders and CRO escalation, then app activation through first login. SMS and email are simulated in the notification outbox; no messages leave this machine.

## Run

Requires Python 3.10 or newer. From this folder run `python server.py`, then open [http://localhost:3000](http://localhost:3000). The backend uses only Python's standard library. Application data is saved to `data/state.json`; stopping and restarting the server preserves the pipeline and notification history. The initial workspace includes sample students. Use **Payment succeeded** or **Grant a trial** to add one.

The clock advances with real elapsed time, including across restarts. Use **Run clock** to advance it for a demo and observe reminders. Messages outside the delivery window queue until it opens; failed sends retry or use a fallback when available. Reminder interval, IST quiet hours, reminder limit, escalation, and simulated channel outages are configurable under **Automation settings**. Links open a local parent form or app activation page. Submitting the form sends a mocked app link; completing first login moves the student to Onboarded. Payment references are idempotent.

Run the HTTP integration checks with `python -m unittest discover -s tests -v`.

Assumptions for this build: providers and app-install events are represented by a local outbox and explicit demo actions; secure onboarding tokens expire after seven days; three reminders are sent before the assigned CRO is alerted and automated reminders stop. External delivery credentials, production authentication, and Stages 5–6 are outside this demo.
