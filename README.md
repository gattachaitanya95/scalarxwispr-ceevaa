# Ceevaa — real-time voice business assistant

> Prototype for Sweet Crumbs Bakery: talk to your business in Hindi-English, interrupt freely, confirm stock changes, and let Ceevaa monitor supplier promises.

## Quick start

```bash
docker compose up --build
```

Open **http://localhost:3000**. No `.env` and no API keys are needed: the app starts in **keyless demo mode** on a local SQLite snapshot of the bakery data.

To enable live voice, copy `.env.example` to `.env` and set `GEMINI_API_KEY`.

_Work in progress; see [PLAN.md](PLAN.md) for milestones._
