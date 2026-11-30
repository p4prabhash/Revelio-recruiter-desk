"""Talent search over the loaded Revelio extract.

Candidates are people in INDIVIDUAL_POSITION. Skills and education attach
when USER_ID overlaps; this sample's slices mostly do not, so title, role,
location, and description carry the match.
"""

from __future__ import annotations

import html
import re
import sqlite3
from datetime import datetime, timezone

STOP = {
    "a", "an", "the", "for", "in", "on", "of", "to", "and", "or", "with", "from",
    "me", "my", "find", "search", "show", "get", "who", "people", "person",
    "candidate", "candidates", "talent", "looking", "hire", "hiring", "want",
    "need", "some", "any", "please", "dhund", "dhundo", "dhundho", "karo",
    "kare", "chahiye", "wala", "wale", "wali", "bhejo", "bhej", "mujhe", "log",
    "logo", "mein", "main", "hai", "hain", "ke", "ka", "ki", "ko", "se", "ek",
    "aur", "like", "open", "role", "roles", "job", "jobs", "based", "around",
    "someone", "somebody", "profile", "profiles", "connect", "reach", "out",
    "message", "outreach", "contact", "top", "best", "first", "second", "third",
    "this", "that", "them", "with", "into", "desk", "relay",
}

CATEGORY_WORDS = {
    "engineer": "Engineer",
    "engineering": "Engineer",
    "sales": "Sales",
    "seller": "Sales",
    "marketing": "Marketing",
    "marketer": "Marketing",
    "finance": "Finance",
    "accountant": "Finance",
    "accounting": "Finance",
    "operations": "Operations",
    "scientist": "Scientist",
    "researcher": "Scientist",
    "research": "Scientist",
    "admin": "Admin",
    "administrator": "Admin",
}

SENIOR_MIN = {
    "senior": 4,
    "sr": 4,
    "lead": 5,
    "principal": 5,
    "director": 5,
    "head": 5,
    "vp": 6,
    "founder": 6,
    "executive": 6,
    "chief": 6,
}
JUNIOR_MAX = {
    "junior": 2,
    "jr": 2,
    "intern": 1,
    "internship": 1,
    "entry": 2,
    "fresher": 2,
    "graduate": 2,
}

COUNTRY_ALIASES = {
    "us": "United States",
    "usa": "United States",
    "america": "United States",
    "uk": "United Kingdom",
    "britain": "United Kingdom",
    "uae": "United Arab Emirates",
    "nz": "New Zealand",
}


def plain(value) -> str:
    if value is None:
        return ""
    text = html.unescape(str(value))
    text = re.sub(r"<[^>]+>", " ", text)
    text = " ".join(text.split())
    if text.lower() in {"", "empty", "null", "none"}:
        return ""
    return text


def tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9+#]+", text.lower())


def stem(token: str) -> str:
    if len(token) > 4 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


def content_tokens(text: str) -> list[str]:
    return [t for t in tokens(text) if t not in STOP and len(t) > 1]


def norm_set(text: str) -> set[str]:
    return {stem(t) for t in tokens(text) if len(t) > 1}


def _num(value) -> float | None:
    text = plain(value).replace(",", "")
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def _table_rows(conn: sqlite3.Connection, table: str) -> list[dict]:
    found = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table,),
    ).fetchone()
    if not found:
        return []
    cur = conn.execute(f'SELECT * FROM "{table}"')
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


class Catalog:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self.loaded = {}
        names = conn.execute(
            """
            SELECT name FROM sqlite_master
            WHERE type = 'table' AND (name LIKE 'revelio_%' OR name LIKE 'reftbl_%')
            """
        ).fetchall()
        for (name,) in names:
            self.loaded[name] = conn.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]

        positions = _table_rows(conn, "revelio_individual_position_202611")
        skills = _table_rows(conn, "revelio_individual_user_skill_202611")
        education = _table_rows(conn, "revelio_individual_user_education_202611")
        users = _table_rows(conn, "revelio_individual_user_202611")
        self.posting_rows = _table_rows(conn, "revelio_unified_postings_20261118")
        self.companies = _table_rows(conn, "revelio_company_ref_full_202611")
        self.layoffs = _table_rows(conn, "revelio_layoffs_202611")
        self.sentiment = _table_rows(conn, "revelio_sentiment_scores_202611")
        self.ratings = _table_rows(conn, "revelio_indeed_employer_ratings_202611")
        self.interviews = _table_rows(conn, "revelio_glassdoor_interviews_202611")
        self.outflows = _table_rows(conn, "revelio_transition_outflows_202611")
        self.inflows = _table_rows(conn, "revelio_transition_inflows_202611")
        self.skill_taxonomy = _table_rows(conn, "reftbl_skill_taxonomy")
        self.job_taxonomy = {
            plain(r.get("MAPPED_ROLE")).lower(): r
            for r in _table_rows(conn, "reftbl_job_taxonomy")
            if plain(r.get("MAPPED_ROLE"))
        }

        skill_map: dict[str, list[str]] = {}
        for row in skills:
            uid = plain(row.get("USER_ID"))
            skill = plain(row.get("SKILL_MAPPED")) or plain(row.get("SKILL_RAW"))
            if uid and skill:
                skill_map.setdefault(uid, [])
                if skill not in skill_map[uid]:
                    skill_map[uid].append(skill)

        edu_map: dict[str, list[dict]] = {}
        for row in education:
            uid = plain(row.get("USER_ID"))
            if not uid:
                continue
            edu_map.setdefault(uid, []).append(
                {
                    "school": plain(row.get("SCHOOL")),
                    "degree": plain(row.get("DEGREE")) or plain(row.get("DEGREE_RAW")),
                    "field": plain(row.get("FIELD")) or plain(row.get("FIELD_RAW")),
                    "start": plain(row.get("STARTDATE")),
                    "end": plain(row.get("ENDDATE")),
                }
            )

        user_map = {}
        for row in users:
            uid = plain(row.get("USER_ID"))
            if uid:
                user_map[uid] = {
                    "prestige": _num(row.get("PRESTIGE")),
                    "highest_degree": plain(row.get("HIGHEST_DEGREE")),
                }

        grouped: dict[str, list[dict]] = {}
        for row in positions:
            if plain(row.get("IS_BAD_USER")).upper() == "TRUE":
                continue
            uid = plain(row.get("USER_ID"))
            if not uid:
                continue
            grouped.setdefault(uid, []).append(row)

        self.candidates: list[dict] = []
        for uid, rows in grouped.items():
            rows.sort(key=lambda r: plain(r.get("STARTDATE")), reverse=True)
            current = next((r for r in rows if not plain(r.get("ENDDATE"))), rows[0])
            prior = []
            for row in rows:
                if row is current:
                    continue
                prior.append(
                    {
                        "title": plain(row.get("JOBTITLE_RAW")) or "Untitled role",
                        "company": plain(row.get("COMPANY_NAME")) or plain(row.get("COMPANY_RAW")),
                        "start": plain(row.get("STARTDATE")),
                        "end": plain(row.get("ENDDATE")),
                    }
                )
            person = user_map.get(uid, {})
            title = plain(current.get("JOBTITLE_RAW")) or plain(current.get("ROLE_K17000_V3")) or "Untitled role"
            company = plain(current.get("COMPANY_NAME")) or plain(current.get("COMPANY_RAW")) or "Unknown company"
            description = plain(current.get("DESCRIPTION"))[:1200]
            self.candidates.append(
                {
                    "user_id": uid,
                    "headline": title,
                    "company": company,
                    "company_linkedin": plain(current.get("COMPANY_LINKEDIN_URL")),
                    "location": plain(current.get("LOCATION_RAW")),
                    "region": plain(current.get("REGION")),
                    "country": plain(current.get("COUNTRY")),
                    "state": plain(current.get("STATE")),
                    "metro": plain(current.get("METRO_AREA")),
                    "seniority": int(_num(current.get("SENIORITY")) or 0),
                    "salary": _num(current.get("SALARY")),
                    "total_compensation": _num(current.get("TOTAL_COMPENSATION")),
                    "mapped_role": plain(current.get("MAPPED_ROLE")),
                    "job_category": plain(current.get("JOB_CATEGORY")),
                    "role_v3": plain(current.get("ROLE_K17000_V3")),
                    "start_date": plain(current.get("STARTDATE")),
                    "end_date": plain(current.get("ENDDATE")),
                    "is_current": not plain(current.get("ENDDATE")),
                    "description": description,
                    "skills": skill_map.get(uid, []),
                    "education": edu_map.get(uid, []),
                    "prior_roles": prior[:6],
                    "prestige": person.get("prestige"),
                    "highest_degree": person.get("highest_degree"),
                    "rcid": plain(current.get("RCID")),
                    "position_count": len(rows),
                }
            )

        self.by_user = {c["user_id"]: c for c in self.candidates}
        self.countries = sorted({c["country"] for c in self.candidates if c["country"]})
        self._country_phrases = self._build_country_phrases()
        self.postings = [self._posting(row) for row in self.posting_rows]
        self.company_names = self._company_names()

    def _build_country_phrases(self) -> list[tuple[str, str]]:
        phrases = []
        for name in self.countries:
            phrases.append((name.lower(), name))
        for alias, canonical in COUNTRY_ALIASES.items():
            if canonical in self.countries or canonical:
                phrases.append((alias, canonical))
        phrases.sort(key=lambda item: len(item[0]), reverse=True)
        return phrases

    def _company_names(self) -> list[str]:
        names = set()
        for cand in self.candidates:
            if len(cand["company"]) >= 8:
                names.add(cand["company"])
        for row in self.companies:
            name = plain(row.get("COMPANY"))
            if len(name) >= 8:
                names.add(name)
        return sorted(names, key=len, reverse=True)

    def _posting(self, row: dict) -> dict:
        salary = _num(row.get("SALARY_REPORTED")) or _num(row.get("SALARY_PREDICTED"))
        return {
            "job_id": plain(row.get("JOB_ID")),
            "title": plain(row.get("JOBTITLE_RAW")) or plain(row.get("JOBTITLE_TRANSLATED")) or "Untitled posting",
            "company": plain(row.get("COMPANY_NAME")) or plain(row.get("COMPANY_RAW")),
            "country": plain(row.get("COUNTRY")),
            "state": plain(row.get("STATE")),
            "location": plain(row.get("LOCATION_RAW")),
            "category": plain(row.get("JOB_CATEGORY")),
            "mapped_role": plain(row.get("MAPPED_ROLE")),
            "role_v3": plain(row.get("ROLE_K17000_V3")),
            "seniority": int(_num(row.get("SENIORITY")) or 0),
            "salary": salary,
            "salary_is_predicted": _num(row.get("SALARY_REPORTED")) is None and salary is not None,
            "posted": plain(row.get("POST_DATE")),
            "removed": plain(row.get("REMOVE_DATE")),
            "url": plain(row.get("POSTING_URL")),
            "remote": plain(row.get("REMOTE_TYPE")),
            "description": plain(row.get("DESCRIPTION"))[:600],
        }

    def interpret(self, query: str) -> dict:
        raw_tokens = tokens(query)
        country = None
        low = " ".join(query.lower().split())
        for phrase, canonical in self._country_phrases:
            if " " in phrase:
                if phrase in low:
                    country = canonical
                    break
            elif re.search(rf"\b{re.escape(phrase)}\b", low):
                country = canonical
                break

        seniority_min = None
        seniority_max = None
        for token in raw_tokens:
            if token in SENIOR_MIN:
                seniority_min = max(seniority_min or 0, SENIOR_MIN[token])
            if token in JUNIOR_MAX:
                cap = JUNIOR_MAX[token]
                seniority_max = cap if seniority_max is None else min(seniority_max, cap)

        company = None
        country_names = [c.lower() for c in self.countries]
        for name in self.company_names:
            lowered = name.lower()
            if any(lowered == country or lowered in country for country in country_names):
                continue
            if lowered in low:
                company = name
                break

        category = None
        for token in raw_tokens:
            key = token if token in CATEGORY_WORDS else stem(token)
            if key in CATEGORY_WORDS:
                category = CATEGORY_WORDS[key]
                break

        consumed = set(STOP)
        if country:
            consumed |= set(tokens(country))
            for alias, canonical in COUNTRY_ALIASES.items():
                if canonical == country:
                    consumed.add(alias)
        consumed |= set(SENIOR_MIN) | set(JUNIOR_MAX)
        if category:
            labels = {t for t, name in CATEGORY_WORDS.items() if name == category}
            consumed |= labels
            consumed |= {t for t in raw_tokens if t in labels or stem(t) in labels}
        if company:
            consumed |= set(tokens(company))

        q_tokens = [t for t in raw_tokens if t not in consumed and len(t) > 1]
        hard_category = bool(category) and not q_tokens
        return {
            "country": country,
            "seniority_min": seniority_min,
            "seniority_max": seniority_max,
            "category": category,
            "hard_category": hard_category,
            "company": company,
            "tokens": q_tokens,
        }

    def search_talent(self, query: str, limit: int = 8) -> tuple[list[dict], dict]:
        interpreted = self.interpret(query)
        q_tokens = [stem(t) for t in interpreted["tokens"]]
        has_filter = any(
            interpreted[key]
            for key in ("country", "seniority_min", "seniority_max", "company", "category")
        )
        scored = []
        for cand in self.candidates:
            if interpreted["country"] and cand["country"] != interpreted["country"]:
                continue
            if interpreted["company"] and interpreted["company"].lower() not in cand["company"].lower():
                continue
            if interpreted["seniority_min"] and cand["seniority"] < interpreted["seniority_min"]:
                continue
            if interpreted["seniority_max"] is not None and cand["seniority"] > interpreted["seniority_max"]:
                continue
            if interpreted["hard_category"] and cand["job_category"] != interpreted["category"]:
                continue

            reasons = []
            score = 0
            hay_title = norm_set(
                " ".join(
                    [
                        cand["headline"],
                        cand["mapped_role"],
                        cand["role_v3"],
                        cand["job_category"],
                    ]
                )
            )
            hay_all = hay_title | norm_set(
                cand["description"] + " " + cand["company"] + " " + " ".join(cand["skills"])
            )
            title_hits = [t for t in q_tokens if t in hay_title]
            other_hits = [t for t in q_tokens if t in hay_all and t not in title_hits]
            if title_hits:
                score += 6 * len(title_hits)
                reasons.append("Role matches " + ", ".join(title_hits))
            if other_hits:
                score += 2 * len(other_hits)
                reasons.append("Profile text matches " + ", ".join(other_hits[:4]))
            if interpreted["category"] and cand["job_category"] == interpreted["category"]:
                score += 4
                reasons.append(f"Job family {cand['job_category']}")
            if interpreted["country"]:
                score += 3
                reasons.append(cand["country"])
            if interpreted["seniority_min"] and cand["seniority"] >= interpreted["seniority_min"]:
                score += 2
                reasons.append(f"Seniority {cand['seniority']}")
            if interpreted["company"]:
                score += 4
                reasons.append(cand["company"])
            skill_hits = [s for s in cand["skills"] if any(t in s.lower() for t in q_tokens)]
            if skill_hits:
                score += 5
                reasons.append("Skills: " + ", ".join(skill_hits[:3]))

            # Browse mode: a country or family with no leftover words still returns people.
            browse = has_filter and not q_tokens
            if q_tokens and not title_hits and not other_hits and not skill_hits:
                continue
            if not q_tokens and not has_filter:
                score = cand["seniority"]
                reasons.append("Shown from the extract because the request had no role words")
            if score <= 0 and not browse and q_tokens:
                continue
            if browse and score == 0:
                score = 1 + cand["seniority"]
                reasons.append(f"Seniority {cand['seniority']}")

            item = dict(cand)
            item["score"] = score
            item["reasons"] = reasons[:4]
            item.pop("description", None)
            scored.append(item)

        scored.sort(key=lambda c: (c["score"], c["seniority"], c["salary"] or 0), reverse=True)
        top = scored[:limit]
        best = top[0]["score"] if top else 1
        for item in top:
            item["match"] = max(1, round(100 * item["score"] / best))
            item["description"] = self.by_user[item["user_id"]]["description"][:280]
        return top, interpreted

    def search_postings(self, query: str, limit: int = 8) -> tuple[list[dict], dict]:
        interpreted = self.interpret(query)
        q_tokens = [stem(t) for t in interpreted["tokens"]]
        scored = []
        for post in self.postings:
            if interpreted["country"] and post["country"] != interpreted["country"]:
                continue
            if interpreted["company"] and interpreted["company"].lower() not in (post["company"] or "").lower():
                continue
            if interpreted["hard_category"] and post["category"] != interpreted["category"]:
                continue
            hay = norm_set(
                " ".join(
                    [
                        post["title"],
                        post["mapped_role"] or "",
                        post["role_v3"] or "",
                        post["category"] or "",
                        post["description"],
                    ]
                )
            )
            hits = [t for t in q_tokens if t in hay]
            if q_tokens and not hits:
                continue
            score = 5 * len(hits) + (3 if interpreted["country"] else 0)
            if interpreted["category"] and post["category"] == interpreted["category"]:
                score += 3
            if not q_tokens and not interpreted["country"] and not interpreted["category"]:
                score = 1
            item = dict(post)
            item["score"] = score
            item["reasons"] = (["Title matches " + ", ".join(hits)] if hits else ["Open posting in this extract"])
            scored.append(item)
        scored.sort(key=lambda p: (p["score"], p["posted"] or ""), reverse=True)
        return scored[:limit], interpreted

    def profile(self, user_id: str) -> dict | None:
        cand = self.by_user.get(str(user_id))
        if not cand:
            return None
        item = dict(cand)
        item["related_postings"] = self.related_postings(cand, limit=3)
        item["employer"] = self.employer_context(cand["company"], cand.get("rcid"))
        return item

    def related_postings(self, cand: dict, limit: int = 3) -> list[dict]:
        hay = set(tokens(cand["headline"] + " " + cand["mapped_role"] + " " + (cand["job_category"] or "")))
        scored = []
        for post in self.postings:
            post_tokens = set(tokens(post["title"] + " " + (post["mapped_role"] or "") + " " + (post["category"] or "")))
            overlap = hay & post_tokens
            score = len(overlap)
            if cand["job_category"] and post["category"] == cand["job_category"]:
                score += 2
            if cand["country"] and post["country"] == cand["country"]:
                score += 2
            if score <= 0:
                continue
            item = dict(post)
            item["score"] = score
            scored.append(item)
        scored.sort(key=lambda p: p["score"], reverse=True)
        return scored[:limit]

    def employer_context(self, company: str, rcid: str | None = None) -> dict:
        def hit(rows: list[dict], *fields: str) -> list[dict]:
            found = []
            for row in rows:
                if rcid and plain(row.get("RCID")) == rcid:
                    found.append(row)
                    continue
                blob = " ".join(plain(row.get(field)) for field in fields).lower()
                if company and len(company) >= 8 and company.lower() in blob:
                    found.append(row)
            return found

        master = hit(self.companies, "COMPANY", "CHILD_COMPANY")
        layoff_rows = hit(self.layoffs, "COMPANY_NAME", "COMPANY")
        # Layoff file uses varying headers; keep a light projection.
        return {
            "master": _project_company(master[0]) if master else None,
            "layoffs": len(layoff_rows),
            "sentiment_rows": len(hit(self.sentiment, "COMPANY", "COMPANY_NAME")),
            "indeed_ratings": len(hit(self.ratings, "COMPANY", "COMPANY_NAME")),
            "interviews": len(hit(self.interviews, "COMPANY", "COMPANY_NAME")),
            "note": (
                "Employer tables joined on RCID when it overlaps, otherwise on the company name. "
                "This extract's samples often do not share keys."
            ),
        }

    def transitions_for(self, query: str, limit: int = 6) -> list[dict]:
        interpreted = self.interpret(query)
        q_tokens = set(interpreted["tokens"])
        rows = []
        for source, direction in ((self.outflows, "outflow"), (self.inflows, "inflow")):
            for row in source:
                prev_title = plain(row.get("PREV_JOBTITLE"))
                new_title = plain(row.get("NEW_JOBTITLE"))
                prev_co = plain(row.get("PREV_COMPANY"))
                new_co = plain(row.get("NEW_COMPANY"))
                blob = tokens(" ".join([prev_title, new_title, prev_co, new_co, plain(row.get("PREV_COUNTRY")), plain(row.get("NEW_COUNTRY"))]))
                if q_tokens and not q_tokens & set(blob):
                    continue
                if interpreted["country"]:
                    countries = {plain(row.get("PREV_COUNTRY")), plain(row.get("NEW_COUNTRY"))}
                    if interpreted["country"] not in countries:
                        continue
                rows.append(
                    {
                        "direction": direction,
                        "user_id": plain(row.get("USER_ID")),
                        "from_title": prev_title,
                        "from_company": prev_co,
                        "to_title": new_title,
                        "to_company": new_co,
                        "from_country": plain(row.get("PREV_COUNTRY")),
                        "to_country": plain(row.get("NEW_COUNTRY")),
                        "left": plain(row.get("PREV_ENDDATE")),
                        "joined": plain(row.get("NEW_STARTDATE")),
                    }
                )
        return rows[:limit]

    def skill_lookup(self, query: str, limit: int = 8) -> list[dict]:
        q_tokens = content_tokens(query)
        found = []
        for row in self.skill_taxonomy:
            skill = plain(row.get("SKILL_MAPPED"))
            family = plain(row.get("SKILL_K15"))
            hay = tokens(skill + " " + family + " " + plain(row.get("SKILL_K50")))
            if q_tokens and not set(q_tokens) & set(hay):
                continue
            found.append(
                {
                    "skill": skill,
                    "family": family,
                    "group": plain(row.get("SKILL_K50")),
                }
            )
        return found[:limit]


def _project_company(row: dict) -> dict:
    return {
        "rcid": plain(row.get("RCID")),
        "name": plain(row.get("COMPANY")),
        "website": plain(row.get("URL")),
        "linkedin": plain(row.get("LINKEDIN_URL")),
        "industry": plain(row.get("NAICS_TITLE")) or plain(row.get("RICS_K400")),
        "sector": plain(row.get("GICS_SECTOR_NAME")),
        "year_founded": plain(row.get("YEAR_FOUNDED")),
    }


def draft_outreach(cand: dict, hint: str | None = None) -> str:
    role = hint or cand.get("mapped_role") or cand.get("job_category") or "a role on my desk"
    place = cand.get("location") or cand.get("country") or "your market"
    return (
        f"Hello — I am hiring for {role}. Your record as {cand['headline']} at {cand['company']} "
        f"({place}) is a close match in the Revelio extract. "
        f"Would you be open to a short conversation about scope and timing?"
    )


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()
