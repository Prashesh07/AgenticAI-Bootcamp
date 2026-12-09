# Retail agent: bootcamp starter

The app you build over the ten days of the Ycotek bootcamp's AI module: a chat that answers
questions about the retail warehouse in plain English.

You need Docker, [just](https://just.systems/man/en/packages.html) and an Anthropic API key.

```bash
cp .env.example .env     # add your Anthropic API key
just start               # builds the app, loads the warehouse once, serves the chat
```

Then open http://localhost:8501. The first start builds the image and loads the seeded warehouse,
which takes a few minutes; later starts take seconds.

The app runs in Docker with this folder mounted, so your edits reload by themselves. Claude works
inside the container too, so the commands it runs can't reach the rest of your laptop.

```bash
just check 1             # the day's check, with just start running; `all` runs days 3 to 9
just stop                # stop everything; the warehouse keeps its data
just install             # optional: a local environment, so your editor knows the packages
```

## What is already here

- `app/` is the chat UI. Don't edit it. It calls `answer()` and draws whatever fields of the
  returned `Answer` (`app/contract.py`) are filled.
- `agent/answer.py` is where you start. It yields one `Answer` and does nothing else yet.
- `docs/` describes the warehouse for the agent: tables, metric definitions and query rules.
- `db/seed.py` builds a seeded copy of the Gold layer, for days 1–2 and as a fallback later.
- `checks/` holds each day's check questions and the checker behind `just check`.
- `playground/` is a small file with bugs, for day 1. `git checkout playground/` puts it back.

## Your own Gold layer

From day 3 the agent queries the Gold layer you built in Module 2. Set `APP_DATABASE_URL` in `.env`
to a read-only role on it, using `host.docker.internal` for a database on your machine, then
restart. For day 6, `WAREHOUSE_ADMIN_URL=… just customers` adds loyalty customers to it.

Each day's finished result lives on the `day-NN` branch, published after that day's check.
