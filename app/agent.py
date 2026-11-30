"""Recruiter agent.

The planner picks a tool from the message, runs it on the Revelio extract,
and answers from those rows. It does not invent contact details or names.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from .config import DICTIONARY_PATH
from .search import Catalog, content_tokens, draft_outreach, now_iso

CONNECT_WORDS = ("connect", "reach out", "outreach", "inmail", "judwa", "jod do", "bhej do")
POSTING_WORDS = ("posting", "postings", "vacancy", "vacancies", "open role", "open roles", "job ad", "requisition")
SIGNAL_WORDS = ("layoff", "layoffs", "sentiment", "glassdoor", "indeed rating", "employer rating", "happiness", "interview review")
MOVE_WORDS = ("transition", "transitions", "outflow", "inflow", "moved from", "switched", "job move", "who left", "who joined")
DICT_WORDS = ("dictionary", "schema", "join key", "what data", "which table", "data dictionary", "kaun si table", "tables do you")
ORDINALS = {
    "first": 0,
    "top": 0,
    "best": 0,
    "1": 0,
    "second": 1,
    "2": 1,
    "third": 2,
    "3": 2,
    "fourth": 3,
    "4": 3,
}


@dataclass
class Session:
    last_candidates: list = field(default_factory=list)
    last_postings: list = field(default_factory=list)


SESSIONS: dict[str, Session] = {}


def get_session(session_id: str) -> Session:
    if session_id not in SESSIONS:
        SESSIONS[session_id] = Session()
    return SESSIONS[session_id]


def _load_dictionary() -> dict:
    if not DICTIONARY_PATH.is_file():
        return {"families": [], "join_keys": [], "notes": []}
    return json.loads(DICTIONARY_PATH.read_text(encoding="utf-8"))


def _hinglish(message: str) -> bool:
    if any("\u0900" <= ch <= "\u097f" for ch in message):
        return True
    low = message.lower()
    return any(word in low.split() for word in ("dhundo", "dhundho", "chahiye", "bhejo", "dikhao", "mujhe", "karo", "mein"))


def _mentions(message: str, phrases: tuple[str, ...]) -> bool:
    low = message.lower()
    return any(phrase in low for phrase in phrases)


def _ordinal(message: str) -> int | None:
    low = message.lower()
    for word, index in ORDINALS.items():
        if re.search(rf"\b{re.escape(word)}\b", low):
            return index
    return None


def _user_id(message: str) -> str | None:
    match = re.search(r"\b(\d{6,})\b", message)
    return match.group(1) if match else None


def _pick(message: str, rows: list[dict]) -> dict | None:
    uid = _user_id(message)
    if uid:
        for row in rows:
            if str(row.get("user_id")) == uid:
                return row
    index = _ordinal(message)
    if index is not None and index < len(rows):
        return rows[index]
    low = message.lower()
    for row in rows:
        title = (row.get("headline") or "").lower()
        if title and title in low:
            return row
    return None


def _filters_sentence(interpreted: dict) -> str:
    bits = []
    if interpreted.get("country"):
        bits.append(interpreted["country"])
    if interpreted.get("category"):
        bits.append(interpreted["category"] + (" only" if interpreted.get("hard_category") else ""))
    if interpreted.get("seniority_min"):
        bits.append(f"seniority {interpreted['seniority_min']}+")
    if interpreted.get("seniority_max") is not None:
        bits.append(f"seniority ≤ {interpreted['seniority_max']}")
    if interpreted.get("company"):
        bits.append(interpreted["company"])
    if interpreted.get("tokens"):
        bits.append("words: " + ", ".join(interpreted["tokens"]))
    if not bits:
        return "No hard filter — browsing the extract."
    return "Read as " + " · ".join(bits) + "."


def _dictionary_reply(message: str, catalog: Catalog) -> str:
    doc = _load_dictionary()
    low = message.lower()
    families = doc.get("families", [])
    joins = doc.get("join_keys", [])
    family_hits = [
        fam for fam in families
        if fam.get("family", "").lower() in low or fam.get("latest_table", "").lower() in low
    ]
    key_hits = [key for key in joins if key.get("key", "").split("/")[0].strip().lower() in low]
    lines = []
    if family_hits:
        for fam in family_hits[:3]:
            table = fam.get("latest_table", "").lower()
            loaded = catalog.loaded.get(table)
            loaded_bit = f" This desk loaded {loaded} sample rows." if loaded is not None else ""
            lines.append(
                f"{fam.get('family')} ({fam.get('subject')}). Grain: {fam.get('grain')} "
                f"Key: {fam.get('primary_key')}. {fam.get('description')}{loaded_bit}"
            )
    elif key_hits:
        for key in key_hits[:2]:
            lines.append(
                f"{key.get('key')} — {key.get('meaning')}. Master: {key.get('master')}. "
                f"{key.get('full_table_check')}"
            )
    else:
        lines.append(
            "This desk follows Revelio Data Dictionary v2: 30 table families across workforce profiles, "
            "job postings, transitions, company master, sentiment, layoffs, and reference taxonomies."
        )
        lines.append(
            "People live in REVELIO_INDIVIDUAL_POSITION (USER_ID, one row per job spell) and join to "
            "skills and education on USER_ID, to companies on RCID, and to postings only by role and location — "
            "postings use JOB_ID, not USER_ID."
        )
        sample = sum(catalog.loaded.values())
        lines.append(
            f"The full Snowflake schema is about 110 billion rows. This local extract loaded {sample} sample rows "
            f"across {len(catalog.loaded)} latest tables, so most USER_IDs do not overlap between files."
        )
    lines.append("Predicted sex and ethnicity columns are not loaded.")
    return " ".join(lines)


def _public_candidate(cand: dict) -> dict:
    keep = (
        "user_id", "headline", "company", "company_linkedin", "location", "country",
        "state", "metro", "seniority", "salary", "mapped_role", "job_category",
        "role_v3", "start_date", "end_date", "is_current", "skills", "match",
        "reasons", "description", "position_count", "highest_degree",
    )
    return {key: cand.get(key) for key in keep}


def handle(catalog: Catalog, session: Session, message: str, conn) -> dict:
    text = message.strip()
    hinglish = _hinglish(text)
    if not text:
        return {"reply": "Tell me a role, a country, or both.", "intent": "help", "candidates": [], "postings": []}

    low = text.lower()
    connect = _mentions(low, CONNECT_WORDS) or low.startswith("connect")
    extra = content_tokens(re.sub(r"\b(connect|outreach|message|contact)\b", " ", low))

    if _mentions(low, DICT_WORDS) and not connect:
        return {
            "reply": _dictionary_reply(text, catalog),
            "intent": "dictionary",
            "candidates": [],
            "postings": [],
        }

    if connect:
        return _connect(catalog, session, text, extra, hinglish, conn)

    if _mentions(low, POSTING_WORDS):
        posts, interpreted = catalog.search_postings(text, limit=8)
        session.last_postings = posts
        if not posts:
            reply = "No posting in this extract matched. Try a role word such as software, nurse, or driver."
        else:
            lead = posts[0]
            reply = (
                f"{len(posts)} posting{'s' if len(posts) != 1 else ''} in the 18 Nov 2026 unified postings sample. "
                f"Closest is {lead['title']} at {lead['company'] or 'an unnamed company'}. "
                + _filters_sentence(interpreted)
                + " Ask me to find people like the top posting if you want a talent list."
            )
        return {"reply": reply, "intent": "postings", "candidates": [], "postings": posts, "interpreted": interpreted}

    if _mentions(low, MOVE_WORDS):
        moves = catalog.transitions_for(text, limit=6)
        if not moves:
            reply = "No transition row in this sample matched those words."
        else:
            first = moves[0]
            reply = (
                f"{len(moves)} transition row{'s' if len(moves) != 1 else ''} from inflow and outflow samples. "
                f"One move is {first['from_title'] or 'a prior role'} at {first['from_company'] or 'unknown'} "
                f"to {first['to_title'] or 'a next role'} at {first['to_company'] or 'unknown'}."
            )
        return {"reply": reply, "intent": "transitions", "candidates": [], "postings": [], "transitions": moves}

    if _mentions(low, SIGNAL_WORDS):
        interpreted = catalog.interpret(text)
        company = interpreted.get("company")
        if not company:
            return {
                "reply": "Name a company that appears in the extract and I will check layoffs, sentiment, ratings, and interview rows.",
                "intent": "employer",
                "candidates": [],
                "postings": [],
            }
        ctx = catalog.employer_context(company)
        reply = (
            f"For {company}: company master {'found' if ctx['master'] else 'not in this sample'}, "
            f"{ctx['layoffs']} layoff row{'s' if ctx['layoffs'] != 1 else ''}, "
            f"{ctx['sentiment_rows']} sentiment row{'s' if ctx['sentiment_rows'] != 1 else ''}, "
            f"{ctx['indeed_ratings']} Indeed rating row{'s' if ctx['indeed_ratings'] != 1 else ''}, "
            f"{ctx['interviews']} Glassdoor interview row{'s' if ctx['interviews'] != 1 else ''}. "
            + ctx["note"]
        )
        return {"reply": reply, "intent": "employer", "candidates": [], "postings": [], "employer": ctx}

    if any(word in low for word in ("skill taxonomy", "what skills", "skill family")):
        skills = catalog.skill_lookup(text, limit=8)
        if not skills:
            reply = "No skill in the loaded taxonomy sample matched. The taxonomy file in this extract is only a slice of the 33,418 skills."
        else:
            reply = "From REFTBL_SKILL_TAXONOMY: " + "; ".join(
                f"{row['skill']} ({row['family']})" for row in skills[:6]
            )
        return {"reply": reply, "intent": "skills", "candidates": [], "postings": [], "skills": skills}

    people, interpreted = catalog.search_talent(text, limit=8)
    session.last_candidates = people
    if not people:
        reply = (
            "Koi match nahi mila is sample mein."
            if hinglish
            else "No one in this extract matched. Try a role and a country, for example Java developers in India."
        )
    else:
        top = people[0]
        place = f" in {interpreted['country']}" if interpreted.get("country") else ""
        opener = (
            f"Is sample mein {len(people)} log mile{place}."
            if hinglish
            else f"{len(people)} {'person' if len(people) == 1 else 'people'} matched{place}."
        )
        reply = (
            f"{opener} Strongest record: {top['headline']} at {top['company']}"
            + (f", {top['country']}" if top.get("country") else "")
            + f". {_filters_sentence(interpreted)} "
            "Records have no personal email or phone. Connect logs an outreach note and the company page when Revelio has one."
        )
    return {
        "reply": reply,
        "intent": "search",
        "candidates": [_public_candidate(c) for c in people],
        "postings": [],
        "interpreted": interpreted,
    }


def _connect(catalog: Catalog, session: Session, message: str, extra: list[str], hinglish: bool, conn) -> dict:
    searched = False
    interpreted = None
    uid = _user_id(message)
    if uid and uid in catalog.by_user:
        target = catalog.by_user[uid]
        pool = [target]
    elif extra:
        # New role words mean a fresh search. "top" then refers to that result, not the previous list.
        people, interpreted = catalog.search_talent(message, limit=8)
        session.last_candidates = people
        pool = people
        searched = True
        index = _ordinal(message)
        if index is not None and index < len(people):
            target = people[index]
        else:
            target = people[0] if people else None
    else:
        pool = list(session.last_candidates)
        target = _pick(message, pool)
    if target is None:
        if not pool:
            reply = "Pehle role batao, phir main thread khol dunga." if hinglish else "Tell me the role or country first, then I can open a thread with the strongest match."
        else:
            reply = "Kaun sa person? 'connect with the first' bolo, ya title likho." if hinglish else "Which person? Say “connect with the first”, or use the Connect button on a card."
        return {
            "reply": reply,
            "intent": "connect",
            "candidates": [_public_candidate(c) for c in pool],
            "postings": [],
            "interpreted": interpreted,
        }

    full = catalog.by_user.get(target["user_id"], target)
    hint = None
    if interpreted and interpreted.get("tokens"):
        hint = " ".join(interpreted["tokens"])
    note = draft_outreach(full, hint)
    created = _save_connection(conn, full, note)
    opener = "Thread khol diya." if hinglish else "Outreach logged."
    linkedin = full.get("company_linkedin")
    channel = f" Company page on the record: {linkedin}." if linkedin else " This record has no company page URL either."
    reply = (
        f"{opener} {full['headline']} at {full['company']}. "
        f"The note is saved on your desk.{channel} "
        "Revelio does not include a personal email or phone, so this is the connection record — paste the note into your ATS or InMail to send it for real."
    )
    return {
        "reply": reply,
        "intent": "connect",
        "candidates": [_public_candidate(full)],
        "postings": [],
        "interpreted": interpreted,
        "connection": created,
        "searched": searched,
    }


def _save_connection(conn, cand: dict, note: str) -> dict:
    created = now_iso()
    cur = conn.execute(
        """
        INSERT INTO connection (recruiter_id, user_id, headline, company, country, company_linkedin, status, created_at)
        VALUES (1, ?, ?, ?, ?, ?, 'sent', ?)
        """,
        (
            cand["user_id"],
            cand.get("headline"),
            cand.get("company"),
            cand.get("country"),
            cand.get("company_linkedin"),
            created,
        ),
    )
    connection_id = cur.lastrowid
    conn.execute(
        "INSERT INTO message (connection_id, sender, body, created_at) VALUES (?, 'recruiter', ?, ?)",
        (connection_id, note, created),
    )
    system = (
        "No personal contact channel is stored on this Revelio person record. "
        "The note above is ready to copy. Log any real reply they send you back into this thread."
    )
    conn.execute(
        "INSERT INTO message (connection_id, sender, body, created_at) VALUES (?, 'system', ?, ?)",
        (connection_id, system, created),
    )
    conn.commit()
    return connection_payload(conn, connection_id)


def connection_payload(conn, connection_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM connection WHERE id = ?", (connection_id,)).fetchone()
    if not row:
        return None
    messages = conn.execute(
        "SELECT id, sender, body, created_at FROM message WHERE connection_id = ? ORDER BY id",
        (connection_id,),
    ).fetchall()
    return {
        "id": row["id"],
        "user_id": row["user_id"],
        "headline": row["headline"],
        "company": row["company"],
        "country": row["country"],
        "company_linkedin": row["company_linkedin"],
        "status": row["status"],
        "created_at": row["created_at"],
        "messages": [dict(m) for m in messages],
    }


def list_connections(conn) -> list[dict]:
    rows = conn.execute("SELECT id FROM connection ORDER BY id DESC").fetchall()
    return [connection_payload(conn, row["id"]) for row in rows]
