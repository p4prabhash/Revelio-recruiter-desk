from __future__ import annotations

import json
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .agent import connection_payload, get_session, handle, list_connections
from .config import DICTIONARY_PATH, STATIC_DIR, data_dir
from .db import connect, init_app_tables
from .ingest import load
from .search import Catalog, draft_outreach, now_iso

catalog: Optional[Catalog] = None
db = None


@asynccontextmanager
async def lifespan(_app: FastAPI):
    global catalog, db
    db = connect()
    init_app_tables(db)
    folder = data_dir()
    if not folder.is_dir():
        raise RuntimeError(
            f"Revelio CSV folder not found at {folder}. Set REVELIO_DATA_DIR to the folder of sample CSVs."
        )
    load(db, folder)
    catalog = Catalog(db)
    yield
    db.close()


app = FastAPI(title="Relay", version="1.0.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    session_id: str = Field(min_length=4, max_length=80)


class ConnectIn(BaseModel):
    user_id: str
    note: Optional[str] = None


class MessageIn(BaseModel):
    body: str = Field(min_length=1, max_length=4000)


class StatusIn(BaseModel):
    status: str


def _catalog() -> Catalog:
    if catalog is None:
        raise HTTPException(503, "Talent index is still loading")
    return catalog


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
def health():
    cat = _catalog()
    links = db.execute("SELECT COUNT(*) FROM connection").fetchone()[0]
    return {
        "ok": True,
        "candidates": len(cat.candidates),
        "postings": len(cat.postings),
        "countries": cat.countries,
        "tables": cat.loaded,
        "connections": links,
        "data_dir": str(data_dir()),
        "privacy": "Predicted sex and ethnicity are not loaded. Person records have no email or phone.",
    }


@app.get("/api/dictionary")
def dictionary():
    if not DICTIONARY_PATH.is_file():
        raise HTTPException(404, "Dictionary file missing")
    payload = json.loads(DICTIONARY_PATH.read_text(encoding="utf-8"))
    payload["loaded"] = _catalog().loaded
    return payload


@app.get("/api/candidates")
def candidates(q: str = "", limit: int = 8):
    people, interpreted = _catalog().search_talent(q, limit=max(1, min(limit, 25)))
    return {"candidates": people, "interpreted": interpreted}


@app.get("/api/candidates/{user_id}")
def candidate(user_id: str):
    profile = _catalog().profile(user_id)
    if not profile:
        raise HTTPException(404, "No position for that USER_ID in this extract")
    return profile


@app.get("/api/candidates/{user_id}/outreach")
def outreach(user_id: str):
    profile = _catalog().profile(user_id)
    if not profile:
        raise HTTPException(404, "No position for that USER_ID in this extract")
    return {"note": draft_outreach(profile)}


@app.post("/api/chat")
def chat(body: ChatIn):
    session = get_session(body.session_id)
    return handle(_catalog(), session, body.message, db)


@app.get("/api/connections")
def connections():
    return {"connections": list_connections(db)}


@app.post("/api/connections")
def open_connection(body: ConnectIn):
    profile = _catalog().by_user.get(body.user_id)
    if not profile:
        raise HTTPException(404, "No position for that USER_ID in this extract")
    note = (body.note or "").strip() or draft_outreach(profile)
    created = now_iso()
    cur = db.execute(
        """
        INSERT INTO connection (recruiter_id, user_id, headline, company, country, company_linkedin, status, created_at)
        VALUES (1, ?, ?, ?, ?, ?, 'sent', ?)
        """,
        (
            profile["user_id"],
            profile["headline"],
            profile["company"],
            profile["country"],
            profile["company_linkedin"],
            created,
        ),
    )
    connection_id = cur.lastrowid
    db.execute(
        "INSERT INTO message (connection_id, sender, body, created_at) VALUES (?, 'recruiter', ?, ?)",
        (connection_id, note, created),
    )
    db.execute(
        "INSERT INTO message (connection_id, sender, body, created_at) VALUES (?, 'system', ?, ?)",
        (
            connection_id,
            "No personal email or phone is stored on this record. Copy the note into your ATS or InMail. "
            "Log a real reply here if they write back.",
            created,
        ),
    )
    db.commit()
    return connection_payload(db, connection_id)


@app.get("/api/connections/{connection_id}")
def connection_detail(connection_id: int):
    payload = connection_payload(db, connection_id)
    if not payload:
        raise HTTPException(404, "Connection not found")
    return payload


@app.post("/api/connections/{connection_id}/messages")
def log_reply(connection_id: int, body: MessageIn):
    row = db.execute("SELECT id, status FROM connection WHERE id = ?", (connection_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Connection not found")
    db.execute(
        "INSERT INTO message (connection_id, sender, body, created_at) VALUES (?, 'log', ?, ?)",
        (connection_id, body.body.strip(), now_iso()),
    )
    if row["status"] == "sent":
        db.execute("UPDATE connection SET status = 'replied' WHERE id = ?", (connection_id,))
    db.commit()
    return connection_payload(db, connection_id)


@app.post("/api/connections/{connection_id}/status")
def set_status(connection_id: int, body: StatusIn):
    allowed = {"sent", "replied", "accepted", "closed"}
    if body.status not in allowed:
        raise HTTPException(400, "Status must be sent, replied, accepted, or closed")
    row = db.execute("SELECT id FROM connection WHERE id = ?", (connection_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Connection not found")
    db.execute("UPDATE connection SET status = ? WHERE id = ?", (body.status, connection_id))
    db.commit()
    return connection_payload(db, connection_id)
