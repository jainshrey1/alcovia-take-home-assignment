# Alcovia onboarding and engagement

A local Python onboarding engine with an operations dashboard, adaptive student portal and simulated notification outbox. It covers Stages 1–6.

## Run

Requires Python 3.10+. From this folder run `python server.py` (Windows can use `py -3 server.py`), then open [http://localhost:3000](http://localhost:3000). No packages are required. Run tests with `python -m unittest discover -s tests -v`.

For the demo, select **Set 6 PM IST**, create a payment, and advance four hours. The reminder waits until 8 AM. Advance ten more hours, open the parent form, submit it and simulate first login. Complete the adaptive questions, then open **Learning & engagement** to simulate sessions and activity. See [DEMO.md](DEMO.md) for the recording walkthrough.

The clock starts in live IST mode. Fast-forwarding switches it to simulated time. Use **Return to live** to restore the current time. Demo-generated timestamps move with the clock to preserve pending intervals; existing pre-demo timestamps are retained where known.

## Assumptions

Payments, delivery and APK installation are simulated locally. The first-login action represents a verified app sign-in. Links expire after seven days. Three follow-ups precede CRO escalation. Question trees are versioned per session; engagement starts after adaptive onboarding. State persists in `data/state.json` using atomic replacement and a single-process lock. Set `PORT` or `ALCOVIA_DATA_DIR` to override defaults. The local admin is unauthenticated and intended for demonstration only. Production needs authenticated roles, signed webhooks, a transactional database and provider integrations.
