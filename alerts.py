"""Send alerts by Telegram and email. Run `python alerts.py` to send a test."""
import smtplib
from email.message import EmailMessage

import requests

import config


def send_telegram(text):
    reply = requests.post(
        f"https://api.telegram.org/bot{config.TELEGRAM_BOT_TOKEN}/sendMessage",
        json={"chat_id": config.TELEGRAM_CHAT_ID, "text": text}, timeout=10)
    reply.raise_for_status()


def send_email(subject, text):
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = config.SMTP_USER
    msg["To"] = config.ALERT_EMAIL_TO
    msg.set_content(text)
    with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=15) as server:
        server.starttls()
        server.login(config.SMTP_USER, config.SMTP_PASSWORD)
        server.send_message(msg)


def send(subject, text):
    """Try each channel that is set up. Returns one line per channel."""
    channels = []
    if config.TELEGRAM_BOT_TOKEN and config.TELEGRAM_CHAT_ID:
        channels.append(("Telegram", lambda: send_telegram(f"{subject}\n{text}")))
    if config.SMTP_USER and config.SMTP_PASSWORD and config.ALERT_EMAIL_TO:
        channels.append(("Email", lambda: send_email(subject, text)))

    results = []
    for name, deliver in channels:
        try:
            deliver()
            results.append(f"{name} alert sent")
        except Exception as err:
            # Only the error type: the full message can contain the bot token.
            results.append(f"{name} alert failed ({type(err).__name__})")
    return results


if __name__ == "__main__":
    lines = send("Test alert", "Your NOC Dashboard can reach you.")
    print("\n".join(lines) or "No alerts are set up. Fill in the .env file first.")
