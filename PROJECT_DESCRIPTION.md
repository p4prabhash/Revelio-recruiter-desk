# Relay — project description

Relay ek recruiter desk hai. Recruiter isme Revelio workforce data se log dhoondhta hai aur jis record se baat karni ho uske liye outreach note save karta hai. Screen teen hisson mein banti hai: baayi taraf agent se baat, beech mein match hue records, daayi taraf profile aur pipeline.

Ye external chatbot nahi hai. Sawal ka jawab usi local extract se aata hai jo startup pe load hota hai. Agent naam, email, phone, ya koi contact khud se nahi banata.

## Data kis pe khada hai

Source `Revelio_Data_Dictionary_v2.xlsx` hai. Usme 30 table families hain: workforce profiles, job postings, transitions, company master, sentiment, layoffs, aur reference taxonomies (role, skill, industry, calendar).

Chalne wala data CSV sample hai, default folder:

`/Users/prabhashchandrajha/Desktop/aniket/revelio`

Startup pe sirf latest snapshot load hota hai, purane `202509` / `202610` / `20261111` files nahi. Har latest file is sample mein lagbhag 100 rows hai. Load ke baad desk pe roughly 77 log (ek `USER_ID` ki kai job spells ek candidate ban jaati hain) aur 100 postings hote hain.

Candidate ka spine `REVELIO_INDIVIDUAL_POSITION` hai: job title, company, location, country, seniority, modelled salary, mapped role, job family, description. Skills aur education `USER_ID` se judte hain jab sample mein woh id maujood ho. Is extract mein woh ids aksar overlap nahi karti, isliye match title, mapped role, aur description se hota hai.

Dictionary ki short copy `app/dictionary.json` mein hai. UI ka “Data dictionary” button har family ka grain, key, description, full-table row count, aur is desk pe kitni sample rows load hui, dikhata hai.

## Recruiter kya kar sakta hai

Agent English aur simple Hinglish dono samajhta hai. Message dekh kar woh ek kaam chunta hai:

- **Log dhoondhna.** Role, country, seniority, aur company. Jaise “Java developers in India” ya “Senior marketers in the United States”. Country hard filter hai. “Senior” ka matlab Revelio seniority 4 ya usse upar. Sirf family bolo (“engineers in India”) to us job family tak limited rehta hai.
- **Open postings.** “Open software postings” `REVELIO_UNIFIED_POSTINGS` (18 Nov 2026 sample) se aata hai. Card pe “Find people like this” us posting ke role aur country se log dhoondhta hai.
- **Job moves.** Inflow aur outflow samples se pehle role/company se agli role/company.
- **Employer context.** Company ka naam do to company master, layoffs, sentiment, Indeed ratings, aur Glassdoor interview rows gin kar batata hai. Is sample mein RCID aksar match nahi hota, isliye result khali ho sakta hai.
- **Skill taxonomy.** `REFTBL_SKILL_TAXONOMY` se skill aur uska family.
- **Dictionary.** “What data do you have?” pe families aur join keys: log `USER_ID` pe, company `RCID` pe, posting `JOB_ID` pe.

Har card pe match score aur reason hota hai (title match, country, job family, seniority). Profile pe current spell, modelled pay, pehle spells, company page ka URL, aur sample ke similar postings hote hain.

**Connect** us profile ke liye ek thread kholta hai. Pehla message recruiter ka outreach note hota hai. Status `sent`, `replied`, `accepted`, ya `closed` ho sakta hai. Recruiter bahar se aaya hua asli reply “Log reply” se likh sakta hai, note copy kar sakta hai, aur company page khol sakta hai.

Revelio person file mein personal email ya phone nahi hai, isliye Connect message kisi candidate ke inbox mein nahi bhejta. Note desk pe rehta hai, taaki use ATS ya InMail mein paste kiya ja sake.

Predicted sex aur ethnicity (`F_PROB`, `M_PROB`, `SEX_PREDICTED`, `ETHNICITY_PREDICTED`, aur ethnicity probabilities) database mein load hi nahi hoti. Search un columns pe nahi chalti.

## Andar kya hai

| Path | Kaam |
|---|---|
| `app/main.py` | FastAPI app, pages, aur neeche wale API routes |
| `app/agent.py` | Message se intent chunta hai, tool chalata hai, reply rows se likhta hai |
| `app/search.py` | Candidates, postings, transitions, employer context, outreach draft |
| `app/ingest.py` | Latest CSVs ko SQLite tables mein daalta hai |
| `app/db.py` | `data/relay.db`: recruiter, connection, message |
| `app/config.py` | Data folder, dictionary path, sensitive columns |
| `app/dictionary.json` | Dictionary v2 ki families aur join keys |
| `static/index.html` | Desk layout |
| `static/app.js` | Chat, cards, profile, pipeline |
| `static/styles.css` | Layout, desktop aur phone |
| `tests/test_relay.py` | India Java search, US senior marketing, connect, sensitive columns |
| `requirements.txt` | FastAPI aur Uvicorn |
| `run.sh` | Venv bana ke server start karta hai |

API:

- `GET /` desk
- `GET /api/health` counts, countries, loaded tables
- `GET /api/dictionary`
- `GET /api/candidates?q=`
- `GET /api/candidates/{user_id}` aur `.../outreach`
- `POST /api/chat` body: `message`, `session_id`
- `GET` aur `POST /api/connections`
- `POST /api/connections/{id}/messages` logged reply
- `POST /api/connections/{id}/status`

## Kaise chalta hai

1. `./run.sh` ya `uvicorn app.main:app --host 127.0.0.1 --port 8765`
2. App `REVELIO_DATA_DIR` padhta hai. Set na ho to Desktop wala `revelio` folder, warna project ke `data/revelio`.
3. CSVs SQLite mein load hoti hain. Connection tables dubara start pe delete nahi hote.
4. Browser: `http://127.0.0.1:8765/`

Alag CSV folder ke liye:

```bash
REVELIO_DATA_DIR="/path/to/csvs" ./run.sh
```
