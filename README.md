# MeetPlan

MeetPlan is an integrated group event-planning web application. Members can
record availability, receive explainable time recommendations, vote on a place
or activity, finalize an event, and anonymously request cancellation.

## Run locally

```bash
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Open <http://localhost:8000>. Data is stored in `data/meetplan.db` by default.
Set `MEETPLAN_DB` to use another SQLite file.

## Run with Docker

```bash
docker compose up --build
```

## Test

```bash
python -m unittest discover -s tests -v
(cd services/scheduler && python -m unittest -v)
```

## Implemented MVP flow

- Register, sign in, and bearer-session logout
- Create, update, list, and delete events
- Invite registered users and accept or decline invitations
- Add `available`, `tentative`, and `busy` time slots
- Generate explainable ranked meeting-time candidates
- Create location/activity polls and cast one vote per member
- Submit anonymous cancellation choices with unanimous cancellation
- Group chat per event for joined members (polling every 3 seconds)
- In-app notifications (bell) for invitations, cancelled events, and new chat messages
- Polls for location, activity, or meeting time (time options from recommendations or entered manually)
- Finalize time, location, and activity
- View the final event summary
- Responsive browser interface and container health check

## Final presentation readiness

- [VM deployment and network architecture](docs/deployment.md)
- [Live demo sequence and slide outline](docs/demo-guide.md)
- [Rule-based AI and reproducible evaluation](docs/ai-evaluation.md)
- [Lean Canvas hypotheses](docs/lean-canvas.md)

Availability now accepts start/end intervals; recommendations check the full
meeting duration, including busy overlaps and missing responses. Existing
single-slot records are migrated without deletion and treated as one meeting-
length window. Use explicit ranges for new entries.

The application is prepared for single-VM hosting. Public deployment is pending
cloud access. The UI includes event settings, membership exit, interval deletion,
readable validation and closed-event controls. Polls close on finalization;
unanimous cancellation remains possible after finalization.

## Team members

- Muhammad Bintang Hidayatullah Marbun — 24/544012/TK/60468
- Arimbi Arum Sari — 24/541867/TK/60129
- Aston Hugo — 24/538303/TK/59700
