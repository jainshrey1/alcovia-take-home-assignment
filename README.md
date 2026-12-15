# Alcovia onboarding and engagement

A local Python onboarding engine with an operations dashboard, adaptive student portal and simulated notification outbox. It covers Stages 1–6.

## Run locally

1. Install Python 3.10 or newer. No additional packages are required.
2. Clone the repository and enter its folder.

   ```powershell
   git clone https://github.com/jainshrey1/alcovia-take-home-assignment.git
   cd alcovia-take-home-assignment
   ```

   If you already have the repository, open a terminal in its folder.

3. Start the server.

   ```powershell
   py -3 server.py
   ```

   On macOS or Linux, use `python3 server.py`. Keep the terminal open.

4. Open [http://localhost:3000](http://localhost:3000) in your browser. Press `Ctrl+C` in the terminal to stop the server.

Run the tests from the repository folder with `py -3 -m unittest discover -s tests -v` on Windows or `python3 -m unittest discover -s tests -v` on macOS/Linux. If port 3000 is already in use, set `$env:PORT = "3001"` in PowerShell before starting and open [http://localhost:3001](http://localhost:3001).

For the demo, select **Set 6 PM IST**, create a payment, and advance four hours. The reminder waits until 8 AM. Advance ten more hours, open the parent form, submit it and simulate first login. Complete the adaptive questions, then open **Learning & engagement** to simulate sessions and activity. See [DEMO.md](DEMO.md) for the recording walkthrough.

The clock starts in live IST mode. Fast-forwarding switches it to simulated time. Use **Return to live** to restore the current time. Demo-generated timestamps move with the clock to preserve pending intervals; existing pre-demo timestamps are retained where known.

## Assumptions

Payments, delivery and APK installation are simulated locally. The first-login action represents a verified app sign-in. Links expire after seven days. Three follow-ups precede CRO escalation. Question trees are versioned per session; engagement starts after adaptive onboarding. State persists in `data/state.json` using atomic replacement and a single-process lock. Set `PORT` or `ALCOVIA_DATA_DIR` to override defaults. The local admin is unauthenticated and intended for demonstration only. Production needs authenticated roles, signed webhooks, a transactional database and provider integrations.
