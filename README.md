# NOC Dashboard

A small network operations center for your own laptop. It checks websites, ports and
servers every minute, opens a ticket when one goes down, sends an alert, and closes
the ticket when the service recovers.

Built with Python, Flask, SQLite, psutil and Chart.js.

## Run it

In the VS Code terminal, inside this folder:

    .\start.bat

Then open http://127.0.0.1:5050. The first run takes about a minute to set up.
Press Ctrl+C to stop.

## Show an outage (good for a demo)

1. In a second terminal, run `python demo_server.py`.
2. On the Services page, add a **Website** with the address `http://127.0.0.1:9000`.
3. On the Dashboard, click **Check now**. The demo server is up.
4. Press Ctrl+C in the second terminal, then click **Check now** three times. A ticket opens.
5. Open the ticket, acknowledge it and add a note.
6. Start `demo_server.py` again and click **Check now**. The ticket closes by itself.

## Get alerts (optional, free)

Copy `.env.example`, name the copy `.env`, and fill in Telegram, Gmail or both.
Then send a test:

    .venv\Scripts\python alerts.py

- **Telegram:** message @BotFather, send `/newbot` and copy the token. Send your new bot
  any message, open `https://api.telegram.org/bot<TOKEN>/getUpdates`, and copy the number
  after `"chat":{"id":`.
- **Gmail:** turn on 2-Step Verification, then create an App Password in your Google account.

Never upload `.env` to GitHub. `.gitignore` already leaves it out.

## How it works

| File | Job |
|---|---|
| `monitor.py` | Runs the checks, decides UP or DOWN, opens and closes tickets |
| `app.py` | Web pages, forms and the uptime report |
| `alerts.py` | Telegram and email |
| `db.py` | SQLite tables |
| `config.py` | Settings from `.env` |

- **Three failures before an alert.** One slow reply is not an outage, so this avoids false alarms.
- **Laptop offline check.** If every outside service fails and the internet is unreachable, the
  laptop is the problem, so no tickets are opened.
- **Checks run in parallel,** so one slow site does not delay the others.
- **Background thread.** Monitoring continues while the web pages are being used.

## Test it

    .venv\Scripts\python -m unittest discover tests
