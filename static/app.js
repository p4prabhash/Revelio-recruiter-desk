const state = {
  sessionId: localStorage.getItem("relay-session") || crypto.randomUUID(),
  candidates: [],
  postings: [],
  activeId: null,
  connectionId: null,
};

localStorage.setItem("relay-session", state.sessionId);

const chatLog = document.querySelector("#chat-log");
const results = document.querySelector("#results");
const profilePane = document.querySelector("#profile");
const pipelinePane = document.querySelector("#pipeline");
const filters = document.querySelector("#filters");
const boardTitle = document.querySelector("#board-title");
const boardKicker = document.querySelector("#board-kicker");

const PROMPTS = [
  "Java developers in India",
  "Senior marketers in the United States",
  "Engineers in India",
  "Open software postings",
  "What data do you have?",
];

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text != null) node.textContent = text;
  return node;
}

function money(value) {
  if (value == null || Number.isNaN(Number(value))) return "Not on record";
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: 0,
  }).format(value);
}

async function api(path, options) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!response.ok) {
    const detail = await response.json().catch(() => ({}));
    throw new Error(detail.detail || response.statusText);
  }
  return response.json();
}

function addBubble(role, text) {
  const bubble = el("div", `bubble ${role}`, text);
  chatLog.appendChild(bubble);
  chatLog.scrollTop = chatLog.scrollHeight;
}

function showChips() {
  const wrap = el("div", "chips");
  PROMPTS.forEach((prompt) => {
    const button = el("button", "chip", prompt);
    button.type = "button";
    button.addEventListener("click", () => send(prompt));
    wrap.appendChild(button);
  });
  chatLog.appendChild(wrap);
}

function filterLine(interpreted) {
  if (!interpreted) {
    filters.textContent = "";
    return;
  }
  const bits = [];
  if (interpreted.country) bits.push(interpreted.country);
  if (interpreted.category) bits.push(interpreted.category);
  if (interpreted.seniority_min) bits.push(`seniority ${interpreted.seniority_min}+`);
  if (interpreted.seniority_max != null) bits.push(`seniority ≤ ${interpreted.seniority_max}`);
  if (interpreted.company) bits.push(interpreted.company);
  if (interpreted.tokens && interpreted.tokens.length) bits.push(interpreted.tokens.join(", "));
  filters.textContent = bits.length ? `Read as ${bits.join(" · ")}` : "";
}

function renderCandidates(people) {
  state.candidates = people;
  state.postings = [];
  boardKicker.textContent = "Talent";
  boardTitle.textContent = people.length
    ? `${people.length} matching ${people.length === 1 ? "record" : "records"}`
    : "No matching records";
  results.replaceChildren();
  if (!people.length) {
    results.appendChild(el("p", "empty", "Nothing in this sample matched. Try a role and a country together."));
    return;
  }
  people.forEach((person) => {
    const card = el("article", "card" + (person.user_id === state.activeId ? " on" : ""));
    card.tabIndex = 0;
    const top = el("div", "card-top");
    const left = el("div");
    left.appendChild(el("h2", "who", person.headline));
    left.appendChild(el("div", "meta", `${person.company} · ${person.country || "Country not on record"}`));
    top.appendChild(left);
    top.appendChild(el("div", "match", `${person.match || "—"} match`));
    card.appendChild(top);
    const bits = [
      person.job_category,
      person.mapped_role,
      `seniority ${person.seniority}`,
      person.salary ? `modelled ${money(person.salary)}` : null,
    ].filter(Boolean);
    card.appendChild(el("div", "quiet", bits.join(" · ")));
    if (person.reasons && person.reasons.length) {
      const reasons = el("div", "reasons");
      person.reasons.forEach((reason) => reasons.appendChild(el("span", "reason", reason)));
      card.appendChild(reasons);
    }
    if (person.description) card.appendChild(el("p", null, person.description));
    card.addEventListener("click", () => openProfile(person.user_id));
    card.addEventListener("keydown", (event) => {
      if (event.key === "Enter") openProfile(person.user_id);
    });
    results.appendChild(card);
  });
}

function renderPostings(postings) {
  state.postings = postings;
  state.candidates = [];
  boardKicker.textContent = "Postings";
  boardTitle.textContent = postings.length
    ? `${postings.length} open ${postings.length === 1 ? "record" : "records"}`
    : "No matching postings";
  results.replaceChildren();
  postings.forEach((post) => {
    const card = el("article", "card");
    const top = el("div", "card-top");
    const left = el("div");
    left.appendChild(el("h2", "who", post.title));
    left.appendChild(el("div", "meta", `${post.company || "Company not named"} · ${post.country || "Country not on record"}`));
    top.appendChild(left);
    card.appendChild(top);
    const bits = [post.category, post.mapped_role, post.posted ? `posted ${post.posted}` : null].filter(Boolean);
    card.appendChild(el("div", "quiet", bits.join(" · ")));
    if (post.salary) {
      card.appendChild(el("p", null, `${post.salary_is_predicted ? "Predicted" : "Reported"} pay ${money(post.salary)}`));
    }
    const actions = el("div", "actions");
    const find = el("button", "primary", "Find people like this");
    find.type = "button";
    find.addEventListener("click", (event) => {
      event.stopPropagation();
      const role = post.mapped_role || post.category || post.title;
      const place = post.country ? ` in ${post.country}` : "";
      send(`Find candidates for ${role}${place}`);
    });
    actions.appendChild(find);
    if (post.url) {
      const link = el("a", "link", "Posting");
      link.href = post.url;
      link.target = "_blank";
      link.rel = "noreferrer";
      actions.appendChild(link);
    }
    card.appendChild(actions);
    results.appendChild(card);
  });
}

function renderTransitions(rows) {
  boardKicker.textContent = "Transitions";
  boardTitle.textContent = rows.length ? `${rows.length} moves` : "No moves";
  results.replaceChildren();
  rows.forEach((row) => {
    const card = el("article", "card");
    card.appendChild(el("h2", "who", `${row.from_title || "Prior role"} → ${row.to_title || "Next role"}`));
    card.appendChild(el("div", "meta", `${row.from_company || "Unknown"} to ${row.to_company || "Unknown"}`));
    card.appendChild(el("div", "quiet", [row.direction, row.from_country, row.to_country, row.left].filter(Boolean).join(" · ")));
    results.appendChild(card);
  });
}

async function openProfile(userId) {
  state.activeId = userId;
  document.querySelectorAll(".card").forEach((card) => card.classList.remove("on"));
  showTab("profile");
  profilePane.replaceChildren(el("p", "empty", "Opening the record…"));
  const person = await api(`/api/candidates/${encodeURIComponent(userId)}`);
  const outreach = await api(`/api/candidates/${encodeURIComponent(userId)}/outreach`);
  document.querySelectorAll(".results .card").forEach((card, index) => {
    const row = state.candidates[index];
    card.classList.toggle("on", Boolean(row && row.user_id === userId));
  });
  profilePane.replaceChildren();
  const card = el("div", "profile-card");
  card.appendChild(el("p", "kicker", person.user_id));
  card.appendChild(el("h2", null, person.headline));
  card.appendChild(el("div", "meta", `${person.company} · ${person.location || person.country || "Location not on record"}`));
  const facts = el("div", "facts");
  [
    ["Family", person.job_category || "—"],
    ["Mapped role", person.mapped_role || "—"],
    ["V3 role", person.role_v3 || "—"],
    ["Seniority", String(person.seniority)],
    ["Modelled pay", money(person.salary)],
    ["Started", person.start_date || "—"],
    ["Current", person.is_current ? "No end date on record" : person.end_date || "—"],
    ["Degree", person.highest_degree || "Not joined in this sample"],
  ].forEach(([label, value]) => {
    const fact = el("div", "fact");
    fact.appendChild(el("span", null, label));
    fact.appendChild(document.createTextNode(value));
    facts.appendChild(fact);
  });
  card.appendChild(facts);
  if (person.skills && person.skills.length) {
    card.appendChild(el("p", null, `Skills on the person file: ${person.skills.join(", ")}`));
  } else {
    card.appendChild(el("p", "quiet", "No skill row shares this USER_ID in the sample. Match used the job title, mapped role, and description."));
  }
  if (person.description) card.appendChild(el("p", null, person.description));
  if (person.prior_roles && person.prior_roles.length) {
    card.appendChild(el("h3", null, "Other spells"));
    person.prior_roles.forEach((role) => {
      card.appendChild(el("p", "quiet", `${role.title} at ${role.company || "unknown"} (${role.start || "?"} – ${role.end || "open"})`));
    });
  }
  if (person.company_linkedin) {
    const link = el("a", "link", "Company page on the record");
    link.href = person.company_linkedin.startsWith("http") ? person.company_linkedin : `https://${person.company_linkedin}`;
    link.target = "_blank";
    link.rel = "noreferrer";
    card.appendChild(link);
  }
  card.appendChild(el("h3", null, "Outreach note"));
  const note = el("textarea", "note");
  note.value = outreach.note;
  card.appendChild(note);
  const actions = el("div", "actions");
  const connect = el("button", "primary", "Connect");
  connect.type = "button";
  connect.addEventListener("click", async () => {
    connect.disabled = true;
    const connection = await api("/api/connections", {
      method: "POST",
      body: JSON.stringify({ user_id: person.user_id, note: note.value }),
    });
    state.connectionId = connection.id;
    await refreshStats();
    showTab("pipeline");
    renderThread(connection);
    connect.disabled = false;
  });
  actions.appendChild(connect);
  card.appendChild(actions);
  if (person.related_postings && person.related_postings.length) {
    card.appendChild(el("h3", null, "Similar postings in the sample"));
    person.related_postings.forEach((post) => {
      card.appendChild(el("p", "quiet", `${post.title} · ${post.company || ""} · ${post.country || ""}`));
    });
  }
  profilePane.appendChild(card);
}

function showTab(name) {
  document.querySelectorAll(".tab").forEach((tab) => {
    tab.classList.toggle("on", tab.dataset.tab === name);
  });
  profilePane.classList.toggle("hidden", name !== "profile");
  pipelinePane.classList.toggle("hidden", name !== "pipeline");
  if (name === "pipeline") loadPipeline();
}

async function loadPipeline() {
  const payload = await api("/api/connections");
  pipelinePane.replaceChildren();
  if (!payload.connections.length) {
    pipelinePane.appendChild(el("p", "empty", "No outreach yet. Open a person and press Connect. The thread stays on this desk."));
    return;
  }
  payload.connections.forEach((connection) => {
    const button = el("button", "pipe");
    button.type = "button";
    button.appendChild(el("strong", null, connection.headline));
    button.appendChild(el("span", "quiet", `${connection.company || ""} · ${connection.country || ""}`));
    button.appendChild(el("span", "status", connection.status));
    button.addEventListener("click", () => renderThread(connection));
    pipelinePane.appendChild(button);
  });
  if (state.connectionId) {
    const current = payload.connections.find((item) => item.id === state.connectionId);
    if (current) renderThread(current);
  }
}

function renderThread(connection) {
  state.connectionId = connection.id;
  const existing = pipelinePane.querySelector(".thread-wrap");
  if (existing) existing.remove();
  const wrap = el("div", "thread-wrap");
  wrap.appendChild(el("h2", null, connection.headline));
  wrap.appendChild(el("div", "quiet", `${connection.company || ""} · ${connection.status}`));
  const thread = el("div", "thread");
  connection.messages.forEach((message) => {
    thread.appendChild(el("div", `msg ${message.sender}`, message.body));
  });
  wrap.appendChild(thread);
  if (connection.company_linkedin) {
    const link = el("a", "link", "Company page");
    link.href = connection.company_linkedin.startsWith("http") ? connection.company_linkedin : `https://${connection.company_linkedin}`;
    link.target = "_blank";
    link.rel = "noreferrer";
    wrap.appendChild(link);
  }
  const reply = el("textarea", "note");
  reply.placeholder = "Log a reply you actually received";
  wrap.appendChild(reply);
  const actions = el("div", "actions");
  const save = el("button", "primary", "Log reply");
  save.type = "button";
  save.addEventListener("click", async () => {
    if (!reply.value.trim()) return;
    const updated = await api(`/api/connections/${connection.id}/messages`, {
      method: "POST",
      body: JSON.stringify({ body: reply.value }),
    });
    renderThread(updated);
    loadPipeline();
  });
  const accept = el("button", "ghost", "Mark accepted");
  accept.type = "button";
  accept.addEventListener("click", async () => {
    const updated = await api(`/api/connections/${connection.id}/status`, {
      method: "POST",
      body: JSON.stringify({ status: "accepted" }),
    });
    renderThread(updated);
    loadPipeline();
  });
  const copy = el("button", "ghost", "Copy note");
  copy.type = "button";
  copy.addEventListener("click", async () => {
    const note = connection.messages.find((message) => message.sender === "recruiter");
    if (note) await navigator.clipboard.writeText(note.body);
    copy.textContent = "Copied";
  });
  actions.append(save, accept, copy);
  wrap.appendChild(actions);
  pipelinePane.prepend(wrap);
}

async function send(message) {
  const text = message.trim();
  if (!text) return;
  addBubble("user", text);
  addBubble("agent", "Looking through the extract…");
  const pending = chatLog.lastChild;
  try {
    const payload = await api("/api/chat", {
      method: "POST",
      body: JSON.stringify({ message: text, session_id: state.sessionId }),
    });
    pending.textContent = payload.reply;
    filterLine(payload.interpreted);
    if (payload.candidates && payload.candidates.length) renderCandidates(payload.candidates);
    else if (payload.postings && payload.postings.length) renderPostings(payload.postings);
    else if (payload.transitions) renderTransitions(payload.transitions);
    if (payload.connection) {
      state.connectionId = payload.connection.id;
      showTab("pipeline");
      renderThread(payload.connection);
      refreshStats();
    }
  } catch (error) {
    pending.textContent = error.message;
  }
}

async function refreshStats() {
  const health = await api("/api/health");
  const stats = document.querySelector("#stats");
  stats.replaceChildren();
  [
    ["People", health.candidates],
    ["Postings", health.postings],
    ["Threads", health.connections],
  ].forEach(([label, value]) => {
    const item = el("span");
    item.appendChild(el("strong", null, String(value)));
    item.append(` ${label}`);
    stats.appendChild(item);
  });
}

async function openDictionary() {
  const dialog = document.querySelector("#dictionary");
  const body = document.querySelector("#dictionary-body");
  const payload = await api("/api/dictionary");
  body.replaceChildren();
  body.appendChild(el("p", null, payload.privacy));
  payload.families.forEach((family) => {
    const block = el("article", "family");
    const loaded = payload.loaded[String(family.latest_table || "").toLowerCase()];
    block.appendChild(el("h3", null, family.family));
    block.appendChild(el("p", "quiet", `${family.subject} · ${family.type} · key ${family.primary_key}`));
    block.appendChild(el("p", null, family.description));
    const sample = loaded == null ? "not loaded" : `${loaded} sample rows loaded`;
    block.appendChild(el("p", "quiet", `Latest table ${family.latest_table}. Full table rows ${family.rows}. ${sample}.`));
    body.appendChild(block);
  });
  dialog.showModal();
}

document.querySelectorAll(".tab").forEach((tab) => {
  tab.addEventListener("click", () => showTab(tab.dataset.tab));
});

document.querySelector("#chat-form").addEventListener("submit", (event) => {
  event.preventDefault();
  const input = document.querySelector("#chat-input");
  const text = input.value;
  input.value = "";
  send(text);
});

document.querySelector("#chat-input").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    event.currentTarget.form.requestSubmit();
  }
});

document.querySelector("#search-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const q = document.querySelector("#search-input").value.trim();
  const payload = await api(`/api/candidates?q=${encodeURIComponent(q)}`);
  filterLine(payload.interpreted);
  renderCandidates(payload.candidates);
});

document.querySelector("#open-dictionary").addEventListener("click", openDictionary);

profilePane.appendChild(el("p", "empty", "A person record opens here. Revelio’s sample has no personal name, email, or phone — the job spell is the identity."));
showChips();
addBubble("agent", "I search the local Revelio extract: positions, postings, transitions, and the data dictionary. Ask for a role and a country, then connect. Predicted gender and ethnicity are not used.");
refreshStats().catch((error) => addBubble("agent", error.message));
