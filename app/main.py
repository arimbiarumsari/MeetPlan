"""Integrated MeetPlan FastAPI application."""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal
from uuid import uuid4

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response, status
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, EmailStr, Field

from app.database import connect, initialize, transaction
from app.security import hash_password, new_token, verify_password
from app.scheduling import rank_intervals, utc
from app.places import rank_places, search_places


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"

@asynccontextmanager
async def lifespan(_app: FastAPI):
    initialize()
    yield


app = FastAPI(title="MeetPlan", version="1.0.0", lifespan=lifespan)
app.mount("/assets", StaticFiles(directory=WEB / "assets"), name="assets")


def now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def as_dict(row):
    return dict(row) if row is not None else None


def require_text(value: str, field: str) -> str:
    clean = value.strip()
    if not clean:
        raise HTTPException(400, f"{field} tidak boleh kosong")
    return clean


async def current_user(authorization: str | None = Header(default=None)) -> dict:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Silakan masuk terlebih dahulu")
    token = authorization[7:]
    with connect() as connection:
        row = connection.execute(
            """
            SELECT u.user_id, u.name, u.email, s.expires_at
            FROM sessions s JOIN users u ON u.user_id = s.user_id
            WHERE s.token = ?
            """,
            (token,),
        ).fetchone()
    if not row or row["expires_at"] <= now():
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sesi tidak valid")
    return {"user_id": row["user_id"], "name": row["name"], "email": row["email"], "token": token}


def event_access(connection, event_id: str, user_id: str, organizer=False):
    event = connection.execute("SELECT * FROM events WHERE event_id = ?", (event_id,)).fetchone()
    if not event:
        raise HTTPException(404, "Acara tidak ditemukan")
    if organizer and event["organizer_id"] != user_id:
        raise HTTPException(403, "Hanya organizer yang dapat melakukan tindakan ini")
    if not organizer and event["organizer_id"] != user_id:
        member = connection.execute(
            "SELECT status FROM event_members WHERE event_id = ? AND user_id = ?",
            (event_id, user_id),
        ).fetchone()
        if not member or member["status"] == "declined":
            raise HTTPException(403, "Anda bukan anggota acara ini")
    return event


def event_payload(connection, row, user_id: str) -> dict:
    data = as_dict(row)
    data["is_organizer"] = row["organizer_id"] == user_id
    if data["is_organizer"]:
        data["membership_status"] = "organizer"
    else:
        membership = connection.execute(
            "SELECT status FROM event_members WHERE event_id = ? AND user_id = ?",
            (row["event_id"], user_id),
        ).fetchone()
        data["membership_status"] = membership["status"] if membership else None
    data["member_count"] = connection.execute(
        "SELECT COUNT(*) FROM event_members WHERE event_id = ? AND status = 'joined'",
        (row["event_id"],),
    ).fetchone()[0] + 1
    return data


def participant_access(connection, event_id, user_id):
    event = event_access(connection, event_id, user_id)
    if event['organizer_id'] != user_id:
        member = connection.execute('SELECT status FROM event_members WHERE event_id = ? AND user_id = ?', (event_id, user_id)).fetchone()
        if not member or member['status'] != 'joined':
            raise HTTPException(403, 'Terima undangan terlebih dahulu')
    return event


def require_open(event):
    if event['status'] not in ('draft', 'active'):
        raise HTTPException(409, 'Acara sudah final atau dibatalkan')


def participant_ids(connection, event_id):
    """Organizer plus every member who has joined the event."""
    rows = connection.execute(
        """SELECT organizer_id AS user_id FROM events WHERE event_id = ?
           UNION SELECT user_id FROM event_members WHERE event_id = ? AND status = 'joined'""",
        (event_id, event_id),
    ).fetchall()
    return [row["user_id"] for row in rows]


def notify(connection, user_id, event_id, kind, actor_name=""):
    """Create an in-app notification. Unread chat notifications for one event are merged into a counter."""
    if kind == "chat":
        merged = connection.execute(
            "UPDATE notifications SET message_count = message_count + 1, created_at = ? "
            "WHERE user_id = ? AND event_id = ? AND kind = 'chat' AND read_at IS NULL",
            (now(), user_id, event_id),
        ).rowcount
        if merged:
            return
    connection.execute(
        "INSERT INTO notifications(user_id, event_id, kind, actor_name, message_count, created_at) VALUES (?, ?, ?, ?, 1, ?)",
        (user_id, event_id, kind, actor_name, now()),
    )


def notification_text(row):
    event = f"“{row['event_name']}”"
    if row["kind"] == "invite":
        return f"{row['actor_name']} mengundangmu ke acara {event}"
    if row["kind"] == "cancelled":
        return f"Acara {event} dibatalkan"
    count = row["message_count"]
    return f"Pesan baru di {event}" if count == 1 else f"{count} pesan baru di {event}"


def apply_unanimous_cancel(connection, event):
    """Batalkan acara jika seluruh peserta aktif (organizer + anggota joined) memilih cancel."""
    event_id = event["event_id"]
    participants = connection.execute("SELECT COUNT(*) FROM event_members WHERE event_id = ? AND status = 'joined'", (event_id,)).fetchone()[0] + 1
    cancel_count = connection.execute("SELECT COUNT(*) FROM cancel_requests c WHERE c.event_id = ? AND is_cancel = 1 AND (c.user_id = ? OR EXISTS (SELECT 1 FROM event_members m WHERE m.event_id = c.event_id AND m.user_id = c.user_id AND m.status = 'joined'))", (event_id, event['organizer_id'])).fetchone()[0]
    if participants > 0 and cancel_count == participants:
        already_cancelled = event["status"] == "cancelled"
        connection.execute("UPDATE events SET status = 'cancelled' WHERE event_id = ?", (event_id,))
        connection.execute("UPDATE polls SET status = 'closed' WHERE event_id = ?", (event_id,))
        if not already_cancelled:
            # Deliberately no actor: who voted cancel must stay anonymous.
            for member_id in participant_ids(connection, event_id):
                notify(connection, member_id, event_id, "cancelled")


def invalidate_candidates(connection, event_id):
    connection.execute('DELETE FROM time_candidates WHERE event_id = ?', (event_id,))


class RegisterInput(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class LoginInput(BaseModel):
    email: EmailStr
    password: str


class EventInput(BaseModel):
    name: str = Field(min_length=2, max_length=150)
    description: str = Field(default="", max_length=2000)
    duration_minutes: int = Field(default=60, ge=15, le=1440)


class EventUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=150)
    description: str | None = Field(default=None, max_length=2000)
    duration_minutes: int | None = Field(default=None, ge=15, le=1440)


class InviteInput(BaseModel):
    email: EmailStr


class MembershipInput(BaseModel):
    decision: Literal["joined", "declined"]


class AvailabilityInput(BaseModel):
    slot: datetime
    end_slot: datetime | None = None
    state: Literal["available", "tentative", "busy"]


class PollInput(BaseModel):
    title: str = Field(min_length=2, max_length=150)
    poll_type: Literal["location", "activity", "time"]
    options: list[str] = Field(min_length=2, max_length=10)


class PlaceSearchInput(BaseModel):
    area: str = Field(min_length=3, max_length=120)
    seen_ids: list[str] = Field(default_factory=list, max_length=100)


class PlaceSelectInput(BaseModel):
    area: str = Field(min_length=3, max_length=120)
    osm_id: str = Field(min_length=3, max_length=60)


class VoteInput(BaseModel):
    option_id: str


class MessageInput(BaseModel):
    body: str = Field(min_length=1, max_length=1000)


class ReadInput(BaseModel):
    ids: list[int] | None = Field(default=None, max_length=100)


class CancelInput(BaseModel):
    is_cancel: bool


class FinalizeInput(BaseModel):
    candidate_id: str | None = None
    final_time: datetime | None = None
    final_location: str = Field(min_length=1, max_length=255)
    final_activity: str = Field(min_length=1, max_length=255)


@app.get("/", include_in_schema=False)
async def index():
    return FileResponse(WEB / "index.html")


@app.get("/api/health")
async def health():
    with connect() as connection:
        connection.execute("SELECT 1").fetchone()
    return {"status": "ok", "service": "meetplan", "version": app.version}


@app.post("/api/auth/register", status_code=201)
async def register(payload: RegisterInput):
    user_id = str(uuid4())
    token = new_token()
    created = now()
    expires = (datetime.now(timezone.utc) + timedelta(days=7)).replace(microsecond=0).isoformat()
    try:
        with transaction() as connection:
            connection.execute(
                "INSERT INTO users VALUES (?, ?, ?, ?, ?)",
                (user_id, require_text(payload.name, "Nama"), payload.email.lower(), hash_password(payload.password), created),
            )
            connection.execute("INSERT INTO sessions VALUES (?, ?, ?)", (token, user_id, expires))
    except Exception as error:
        if "UNIQUE" in str(error):
            raise HTTPException(409, "Email sudah terdaftar") from error
        raise
    return {"token": token, "user": {"user_id": user_id, "name": payload.name.strip(), "email": payload.email.lower()}}


@app.post("/api/auth/login")
async def login(payload: LoginInput):
    with transaction() as connection:
        row = connection.execute("SELECT * FROM users WHERE email = ?", (payload.email.lower(),)).fetchone()
        if not row or not verify_password(payload.password, row["password_hash"]):
            raise HTTPException(401, "Email atau kata sandi salah")
        token = new_token()
        expires = (datetime.now(timezone.utc) + timedelta(days=7)).replace(microsecond=0).isoformat()
        connection.execute("INSERT INTO sessions VALUES (?, ?, ?)", (token, row["user_id"], expires))
    return {"token": token, "user": {"user_id": row["user_id"], "name": row["name"], "email": row["email"]}}


@app.post("/api/auth/logout", status_code=204)
async def logout(user=Depends(current_user)):
    with transaction() as connection:
        connection.execute("DELETE FROM sessions WHERE token = ?", (user["token"],))
    return Response(status_code=204)


@app.get("/api/me")
async def me(user=Depends(current_user)):
    return {key: user[key] for key in ("user_id", "name", "email")}


@app.get("/api/events")
async def list_events(user=Depends(current_user)):
    with connect() as connection:
        rows = connection.execute(
            """
            SELECT DISTINCT e.* FROM events e
            LEFT JOIN event_members m ON m.event_id = e.event_id
            WHERE e.organizer_id = ? OR (m.user_id = ? AND m.status != 'declined')
            ORDER BY e.created_at DESC
            """,
            (user["user_id"], user["user_id"]),
        ).fetchall()
        return [event_payload(connection, row, user["user_id"]) for row in rows]


@app.post("/api/events", status_code=201)
async def create_event(payload: EventInput, user=Depends(current_user)):
    event_id = str(uuid4())
    with transaction() as connection:
        connection.execute(
            "INSERT INTO events(event_id, organizer_id, name, description, duration_minutes, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (event_id, user["user_id"], require_text(payload.name, "Nama acara"), payload.description.strip(), payload.duration_minutes, now()),
        )
        row = connection.execute("SELECT * FROM events WHERE event_id = ?", (event_id,)).fetchone()
        return event_payload(connection, row, user["user_id"])


@app.get("/api/events/{event_id}")
async def get_event(event_id: str, user=Depends(current_user)):
    with connect() as connection:
        row = event_access(connection, event_id, user["user_id"])
        return event_payload(connection, row, user["user_id"])


@app.patch("/api/events/{event_id}")
async def update_event(event_id: str, payload: EventUpdate, user=Depends(current_user)):
    fields = payload.model_dump(exclude_none=True)
    if not fields:
        raise HTTPException(400, "Tidak ada perubahan")
    with transaction() as connection:
        require_open(event_access(connection, event_id, user["user_id"], organizer=True))
        if 'name' in fields:
            fields['name'] = require_text(fields['name'], 'Nama acara')
        invalidate_candidates(connection, event_id)
        columns = ", ".join(f"{name} = ?" for name in fields)
        connection.execute(f"UPDATE events SET {columns} WHERE event_id = ?", (*fields.values(), event_id))
        row = connection.execute("SELECT * FROM events WHERE event_id = ?", (event_id,)).fetchone()
        return event_payload(connection, row, user["user_id"])


@app.delete("/api/events/{event_id}", status_code=204)
async def delete_event(event_id: str, user=Depends(current_user)):
    with transaction() as connection:
        event_access(connection, event_id, user["user_id"], organizer=True)
        connection.execute("DELETE FROM events WHERE event_id = ?", (event_id,))
    return Response(status_code=204)


@app.get("/api/events/{event_id}/members")
async def members(event_id: str, user=Depends(current_user)):
    with connect() as connection:
        event = event_access(connection, event_id, user["user_id"])
        rows = connection.execute(
            """
            SELECT u.user_id, u.name, u.email, m.status, m.joined_at
            FROM event_members m JOIN users u ON u.user_id = m.user_id
            WHERE m.event_id = ? ORDER BY u.name
            """,
            (event_id,),
        ).fetchall()
        result = [{"user_id": event["organizer_id"], "name": connection.execute("SELECT name FROM users WHERE user_id = ?", (event["organizer_id"],)).fetchone()[0], "status": "organizer"}]
        result.extend(as_dict(row) for row in rows)
        return result


@app.post("/api/events/{event_id}/invite", status_code=201)
async def invite(event_id: str, payload: InviteInput, user=Depends(current_user)):
    with transaction() as connection:
        require_open(event_access(connection, event_id, user["user_id"], organizer=True))
        invitee = connection.execute("SELECT * FROM users WHERE email = ?", (payload.email.lower(),)).fetchone()
        if not invitee:
            raise HTTPException(404, "Pengguna dengan email tersebut belum terdaftar")
        if invitee["user_id"] == user["user_id"]:
            raise HTTPException(400, "Organizer sudah menjadi peserta")
        existing = connection.execute('SELECT status FROM event_members WHERE event_id = ? AND user_id = ?', (event_id, invitee['user_id'])).fetchone()
        if existing and existing['status'] in ('joined', 'invited'):
            raise HTTPException(409, 'Pengguna sudah bergabung atau memiliki undangan')
        connection.execute(
            "INSERT INTO event_members(event_id, user_id, status) VALUES (?, ?, 'invited') ON CONFLICT(event_id, user_id) DO UPDATE SET status = 'invited'",
            (event_id, invitee["user_id"]),
        )
        notify(connection, invitee["user_id"], event_id, "invite", user["name"])
        return {"message": "Undangan dikirim", "user_id": invitee["user_id"], "name": invitee["name"]}


@app.post("/api/events/{event_id}/membership")
async def membership(event_id: str, payload: MembershipInput, user=Depends(current_user)):
    with transaction() as connection:
        event = connection.execute('SELECT * FROM events WHERE event_id = ?', (event_id,)).fetchone()
        if not event:
            raise HTTPException(404, 'Acara tidak ditemukan')
        require_open(event)
        member = connection.execute("SELECT * FROM event_members WHERE event_id = ? AND user_id = ?", (event_id, user["user_id"])).fetchone()
        if not member:
            raise HTTPException(404, "Undangan tidak ditemukan")
        connection.execute(
            "UPDATE event_members SET status = ?, joined_at = ? WHERE event_id = ? AND user_id = ?",
            (payload.decision, now() if payload.decision == "joined" else None, event_id, user["user_id"]),
        )
        invalidate_candidates(connection, event_id)
        if payload.decision == 'declined':
            for table in ('availability', 'cancel_requests'):
                connection.execute(f'DELETE FROM {table} WHERE event_id = ? AND user_id = ?', (event_id, user['user_id']))
            connection.execute('DELETE FROM votes WHERE user_id = ? AND poll_id IN (SELECT poll_id FROM polls WHERE event_id = ?)', (user['user_id'], event_id))
            # Peserta yang keluar tidak lagi dihitung, jadi cek ulang aturan cancel unanimous.
            apply_unanimous_cancel(connection, event)
    return {"status": payload.decision}


@app.get("/api/events/{event_id}/availability")
async def get_availability(event_id: str, user=Depends(current_user)):
    with connect() as connection:
        event_access(connection, event_id, user["user_id"])
        rows = connection.execute(
            """
            SELECT a.availability_id, a.user_id, u.name, a.slot, a.end_slot, a.state, a.updated_at
            FROM availability a JOIN users u ON u.user_id = a.user_id
            WHERE a.event_id = ? ORDER BY a.slot, u.name
            """, (event_id,)
        ).fetchall()
        return [as_dict(row) for row in rows]


@app.post("/api/events/{event_id}/availability")
async def set_availability(event_id: str, payload: AvailabilityInput, user=Depends(current_user)):
    with transaction() as connection:
        event = participant_access(connection, event_id, user['user_id'])
        require_open(event)
        try:
            start = utc(payload.slot)
            end = utc(payload.end_slot) if payload.end_slot else start + timedelta(minutes=event['duration_minutes'])
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        if end <= start or end - start > timedelta(days=7):
            raise HTTPException(400, 'Waktu selesai harus setelah mulai dan rentang maksimal 7 hari')
        slot = start.isoformat()
        availability_id = str(uuid4())
        connection.execute(
            """
            INSERT INTO availability(availability_id,event_id,user_id,slot,state,updated_at,end_slot) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(event_id, user_id, slot)
            DO UPDATE SET state = excluded.state, updated_at = excluded.updated_at, end_slot = excluded.end_slot
            """,
            (availability_id, event_id, user["user_id"], slot, payload.state, now(), end.isoformat()),
        )
        invalidate_candidates(connection, event_id)
    return {"event_id": event_id, "slot": slot, "end_slot": end.isoformat(), "state": payload.state}


@app.delete('/api/events/{event_id}/availability/{availability_id}', status_code=204)
async def delete_availability(event_id: str, availability_id: str, user=Depends(current_user)):
    with transaction() as connection:
        require_open(participant_access(connection, event_id, user['user_id']))
        result = connection.execute('DELETE FROM availability WHERE availability_id = ? AND event_id = ? AND user_id = ?', (availability_id, event_id, user['user_id']))
        if not result.rowcount:
            raise HTTPException(404, 'Ketersediaan tidak ditemukan')
        invalidate_candidates(connection, event_id)
    return Response(status_code=204)


@app.post("/api/events/{event_id}/recommendations")
async def recommendations(event_id: str, user=Depends(current_user)):
    with transaction() as connection:
        event = event_access(connection, event_id, user["user_id"], organizer=True)
        require_open(event)
        people = connection.execute(
            """
            SELECT u.user_id, u.name FROM users u
            WHERE u.user_id = (SELECT organizer_id FROM events WHERE event_id = ?)
            UNION
            SELECT u.user_id, u.name FROM event_members m JOIN users u ON u.user_id = m.user_id
            WHERE m.event_id = ? AND m.status = 'joined'
            """, (event_id, event_id)
        ).fetchall()
        entries = connection.execute("SELECT user_id, slot, end_slot, state FROM availability WHERE event_id = ?", (event_id,)).fetchall()
        by_user = {person["user_id"]: {} for person in people}
        for entry in entries:
            if entry["user_id"] in by_user:
                by_user[entry["user_id"]][entry["slot"]] = entry["state"]
        if not entries:
            raise HTTPException(400, "Belum ada data ketersediaan")
        ranked = rank_intervals(list(by_user), entries, event['duration_minutes'])
        connection.execute("DELETE FROM time_candidates WHERE event_id = ?", (event_id,))
        result = []
        for item in ranked[:5]:
            candidate_id = str(uuid4())
            connection.execute(
                "INSERT INTO time_candidates VALUES (?, ?, ?, ?, ?, ?, 'proposed')",
                (candidate_id, event_id, item["slot"], item["score"], item["available_count"], item["tentative_count"]),
            )
            result.append({"candidate_id": candidate_id, **item})
        return {"event_id": event_id, "participant_count": len(people), "recommendations": result}


@app.get("/api/events/{event_id}/recommendations")
async def get_recommendations(event_id: str, user=Depends(current_user)):
    with connect() as connection:
        event_access(connection, event_id, user["user_id"])
        rows = connection.execute("SELECT * FROM time_candidates WHERE event_id = ? ORDER BY score DESC, slot", (event_id,)).fetchall()
        return [as_dict(row) for row in rows]


@app.get("/api/events/{event_id}/selected-place")
async def get_selected_place(event_id: str, user=Depends(current_user)):
    with connect() as connection:
        participant_access(connection, event_id, user["user_id"])
        row = connection.execute("SELECT * FROM selected_places WHERE event_id = ?", (event_id,)).fetchone()
        return as_dict(row)


@app.post("/api/events/{event_id}/place-suggestions")
async def place_suggestions(event_id: str, payload: PlaceSearchInput, user=Depends(current_user)):
    with connect() as connection:
        event = event_access(connection, event_id, user["user_id"], organizer=True)
        require_open(event)
        agenda = (event["name"] + ". " + event["description"]).strip()
    try:
        places = await search_places(payload.area.strip(), agenda)
        ranked = rank_places(agenda, places)
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
    except Exception as error:
        raise HTTPException(503, "Layanan lokasi atau model AI belum tersedia. Coba lagi nanti atau masukkan lokasi manual.") from error
    fresh = [place for place in ranked if place["osm_id"] not in payload.seen_ids]
    return {"suggestions": fresh[:5], "remaining": max(0, len(fresh) - 5), "total": len(ranked),
            "source": "© OpenStreetMap contributors · ODbL"}


@app.post("/api/events/{event_id}/selected-place")
async def select_place(event_id: str, payload: PlaceSelectInput, user=Depends(current_user)):
    with connect() as connection:
        event = event_access(connection, event_id, user["user_id"], organizer=True)
        require_open(event)
        agenda = (event["name"] + ". " + event["description"]).strip()
    try:
        places = await search_places(payload.area.strip(), agenda)
    except Exception as error:
        raise HTTPException(503, "Layanan lokasi sedang tidak tersedia") from error
    place = next((item for item in places if item["osm_id"] == payload.osm_id), None)
    if not place:
        raise HTTPException(400, "Tempat tidak ditemukan dalam hasil area tersebut")
    with transaction() as connection:
        require_open(event_access(connection, event_id, user["user_id"], organizer=True))
        connection.execute(
            """INSERT INTO selected_places(event_id, osm_id, name, address, map_url, selected_at)
               VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(event_id) DO UPDATE SET
               osm_id=excluded.osm_id, name=excluded.name, address=excluded.address,
               map_url=excluded.map_url, selected_at=excluded.selected_at""",
            (event_id, place["osm_id"], place["name"], place["address"], place["map_url"], now()),
        )
    return place


@app.post("/api/events/{event_id}/polls", status_code=201)
async def create_poll(event_id: str, payload: PollInput, user=Depends(current_user)):
    if payload.poll_type == "time":
        try:
            options = sorted({utc(option.strip()).isoformat() for option in payload.options if option.strip()})
        except ValueError as error:
            raise HTTPException(400, "Setiap pilihan waktu harus berupa tanggal dan jam lengkap dengan zona waktu") from error
    else:
        options = list({option.strip().lower(): option.strip() for option in payload.options if option.strip()}.values())
    if len(set(option.lower() for option in options)) < 2:
        raise HTTPException(400, "Minimal dua pilihan unik diperlukan")
    poll_id = str(uuid4())
    with transaction() as connection:
        require_open(event_access(connection, event_id, user["user_id"], organizer=True))
        connection.execute("INSERT INTO polls VALUES (?, ?, ?, ?, 'open', ?)", (poll_id, event_id, require_text(payload.title, "Judul polling"), payload.poll_type, now()))
        for label in options:
            connection.execute("INSERT INTO poll_options VALUES (?, ?, ?)", (str(uuid4()), poll_id, label))
    return {"poll_id": poll_id, "title": payload.title, "poll_type": payload.poll_type, "status": "open"}


@app.get("/api/events/{event_id}/polls")
async def get_polls(event_id: str, user=Depends(current_user)):
    with connect() as connection:
        event_access(connection, event_id, user["user_id"])
        polls = connection.execute("SELECT * FROM polls WHERE event_id = ? ORDER BY created_at DESC", (event_id,)).fetchall()
        result = []
        for poll in polls:
            data = as_dict(poll)
            options = connection.execute(
                """
                SELECT o.option_id, o.label, COUNT(v.user_id) AS votes,
                       MAX(CASE WHEN v.user_id = ? THEN 1 ELSE 0 END) AS selected
                FROM poll_options o LEFT JOIN votes v ON v.option_id = o.option_id
                WHERE o.poll_id = ? GROUP BY o.option_id, o.label ORDER BY o.label
                """, (user["user_id"], poll["poll_id"])
            ).fetchall()
            data["options"] = [as_dict(option) for option in options]
            result.append(data)
        return result


@app.post("/api/polls/{poll_id}/vote")
async def vote(poll_id: str, payload: VoteInput, user=Depends(current_user)):
    with transaction() as connection:
        poll = connection.execute("SELECT * FROM polls WHERE poll_id = ?", (poll_id,)).fetchone()
        if not poll:
            raise HTTPException(404, "Polling tidak ditemukan")
        require_open(participant_access(connection, poll["event_id"], user["user_id"]))
        if poll["status"] != "open":
            raise HTTPException(409, "Polling sudah ditutup")
        option = connection.execute("SELECT 1 FROM poll_options WHERE option_id = ? AND poll_id = ?", (payload.option_id, poll_id)).fetchone()
        if not option:
            raise HTTPException(400, "Pilihan polling tidak valid")
        connection.execute(
            "INSERT INTO votes VALUES (?, ?, ?, ?) ON CONFLICT(poll_id, user_id) DO UPDATE SET option_id = excluded.option_id, voted_at = excluded.voted_at",
            (poll_id, payload.option_id, user["user_id"], now()),
        )
    return {"message": "Suara tersimpan"}


@app.get("/api/notifications")
async def list_notifications(user=Depends(current_user)):
    with connect() as connection:
        rows = connection.execute(
            """SELECT n.notification_id, n.kind, n.event_id, n.actor_name, n.message_count, n.created_at, n.read_at,
                      e.name AS event_name
               FROM notifications n JOIN events e ON e.event_id = n.event_id
               WHERE n.user_id = ? ORDER BY n.created_at DESC, n.notification_id DESC LIMIT 30""",
            (user["user_id"],),
        ).fetchall()
        unread = connection.execute(
            "SELECT COUNT(*) FROM notifications WHERE user_id = ? AND read_at IS NULL", (user["user_id"],)
        ).fetchone()[0]
    items = [
        {"notification_id": row["notification_id"], "kind": row["kind"], "event_id": row["event_id"],
         "event_name": row["event_name"], "text": notification_text(row), "created_at": row["created_at"],
         "read": row["read_at"] is not None}
        for row in rows
    ]
    return {"unread": unread, "items": items}


@app.post("/api/notifications/read")
async def mark_notifications_read(payload: ReadInput, user=Depends(current_user)):
    """Mark the given notifications (or all, when no ids are sent) as read. Only the caller's own rows are touched."""
    with transaction() as connection:
        if payload.ids is None:
            connection.execute(
                "UPDATE notifications SET read_at = ? WHERE user_id = ? AND read_at IS NULL", (now(), user["user_id"])
            )
        elif payload.ids:
            marks = ",".join("?" * len(payload.ids))
            connection.execute(
                f"UPDATE notifications SET read_at = ? WHERE user_id = ? AND read_at IS NULL AND notification_id IN ({marks})",
                (now(), user["user_id"], *payload.ids),
            )
    return {"message": "Notifikasi ditandai dibaca"}


def message_dict(row, user_id):
    return {"message_id": row["message_id"], "name": row["name"], "body": row["body"],
            "created_at": row["created_at"], "mine": row["user_id"] == user_id}


@app.get("/api/events/{event_id}/messages")
async def list_messages(event_id: str, after: int = Query(default=0, ge=0), user=Depends(current_user)):
    """Members poll this endpoint with the last message id they have seen."""
    with transaction() as connection:
        participant_access(connection, event_id, user["user_id"])
        # Reading the chat means its notifications no longer need attention.
        connection.execute(
            "UPDATE notifications SET read_at = ? WHERE user_id = ? AND event_id = ? AND kind = 'chat' AND read_at IS NULL",
            (now(), user["user_id"], event_id),
        )
        rows = connection.execute(
            """SELECT * FROM (
                   SELECT m.message_id, m.user_id, m.body, m.created_at, u.name
                   FROM messages m JOIN users u ON u.user_id = m.user_id
                   WHERE m.event_id = ? AND m.message_id > ?
                   ORDER BY m.message_id DESC LIMIT 100
               ) ORDER BY message_id ASC""",
            (event_id, after),
        ).fetchall()
        return [message_dict(row, user["user_id"]) for row in rows]


@app.post("/api/events/{event_id}/messages", status_code=201)
async def send_message(event_id: str, payload: MessageInput, user=Depends(current_user)):
    body = require_text(payload.body, "Pesan")
    with transaction() as connection:
        event = participant_access(connection, event_id, user["user_id"])
        if event["status"] == "cancelled":
            raise HTTPException(409, "Acara sudah dibatalkan")
        created_at = now()
        cursor = connection.execute(
            "INSERT INTO messages(event_id, user_id, body, created_at) VALUES (?, ?, ?, ?)",
            (event_id, user["user_id"], body, created_at),
        )
        for member_id in participant_ids(connection, event_id):
            if member_id != user["user_id"]:
                notify(connection, member_id, event_id, "chat")
        return {"message_id": cursor.lastrowid, "name": user["name"], "body": body, "created_at": created_at, "mine": True}


@app.post("/api/events/{event_id}/cancel-request")
async def cancel_request(event_id: str, payload: CancelInput, user=Depends(current_user)):
    with transaction() as connection:
        event = participant_access(connection, event_id, user["user_id"])
        if event['status'] == 'cancelled':
            raise HTTPException(409, 'Acara sudah dibatalkan')
        connection.execute(
            "INSERT INTO cancel_requests VALUES (?, ?, ?, ?) ON CONFLICT(event_id, user_id) DO UPDATE SET is_cancel = excluded.is_cancel, updated_at = excluded.updated_at",
            (event_id, user["user_id"], int(payload.is_cancel), now()),
        )
        apply_unanimous_cancel(connection, event)
        status_value = connection.execute("SELECT status FROM events WHERE event_id = ?", (event_id,)).fetchone()[0]
    return {"status": status_value, "anonymous": True}


@app.get("/api/events/{event_id}/cancel-status")
async def cancel_status(event_id: str, user=Depends(current_user)):
    # Only the caller's own choice and the event status are exposed. Totals stay
    # private, so cancellation is revealed only when it is unanimous.
    with connect() as connection:
        event = event_access(connection, event_id, user["user_id"])
        mine = connection.execute("SELECT is_cancel FROM cancel_requests WHERE event_id = ? AND user_id = ?", (event_id, user["user_id"])).fetchone()
        return {"status": event["status"], "my_choice": bool(mine[0]) if mine else False, "anonymous": True}


@app.post("/api/events/{event_id}/finalize")
async def finalize(event_id: str, payload: FinalizeInput, user=Depends(current_user)):
    with transaction() as connection:
        require_open(event_access(connection, event_id, user["user_id"], organizer=True))
        try:
            final_time = utc(payload.final_time).isoformat() if payload.final_time else None
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        if payload.candidate_id:
            candidate = connection.execute("SELECT * FROM time_candidates WHERE candidate_id = ? AND event_id = ?", (payload.candidate_id, event_id)).fetchone()
            if not candidate:
                raise HTTPException(400, "Kandidat waktu tidak valid")
            final_time = candidate["slot"]
            connection.execute("UPDATE time_candidates SET status = CASE WHEN candidate_id = ? THEN 'selected' ELSE 'rejected' END WHERE event_id = ?", (payload.candidate_id, event_id))
        if not final_time:
            raise HTTPException(400, "Pilih kandidat atau masukkan waktu final")
        connection.execute(
            "UPDATE events SET final_time = ?, final_location = ?, final_activity = ?, status = 'finalized' WHERE event_id = ?",
            (final_time, require_text(payload.final_location, "Lokasi"), require_text(payload.final_activity, "Aktivitas"), event_id),
        )
        connection.execute("UPDATE polls SET status = 'closed' WHERE event_id = ?", (event_id,))
    return {"event_id": event_id, "status": "finalized", "final_time": final_time, "final_location": payload.final_location, "final_activity": payload.final_activity}


@app.get("/api/events/{event_id}/summary")
async def summary(event_id: str, user=Depends(current_user)):
    with connect() as connection:
        event = event_access(connection, event_id, user["user_id"])
        organizer = connection.execute("SELECT name FROM users WHERE user_id = ?", (event["organizer_id"],)).fetchone()[0]
        joined = connection.execute(
            "SELECT u.name FROM event_members m JOIN users u ON u.user_id = m.user_id WHERE m.event_id = ? AND m.status = 'joined' ORDER BY u.name",
            (event_id,),
        ).fetchall()
        return {**as_dict(event), "organizer": organizer, "participants": [organizer, *[row[0] for row in joined]]}

