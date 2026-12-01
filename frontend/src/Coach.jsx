import { useEffect, useState } from "react";

// Career Companion. Left panel: Profile, Jobs & Roles, Settings; Resume (Session 11) and
// Interview (Session 12) are shown but not open yet.
// Session 9: build a profile from a pasted resume or six questions.
// Session 10: paste the job descriptions you found (saved, and embedded when you give a key),
// then match your profile against them in parallel: ranked roles, skill gaps, three first steps.
// Your session is kept by the Postgres checkpointer: this tab remembers its id and picks it back up.
// Your OpenRouter key stays in this tab's memory and is sent only with your requests.

const SECTIONS = [
  { id: "profile", label: "Profile" },
  { id: "jobs", label: "Jobs & Roles" },
  { id: "resume", label: "Resume", soon: "Session 11" },
  { id: "interview", label: "Interview", soon: "Session 12" },
  { id: "settings", label: "Settings" },
];
const THREAD_KEY = "career-companion-thread";

function remember(id) {
  try {
    if (id) localStorage.setItem(THREAD_KEY, id);
    else localStorage.removeItem(THREAD_KEY);
  } catch {
    /* private window: the session still works until the tab closes */
  }
}

function recalled() {
  try {
    return localStorage.getItem(THREAD_KEY);
  } catch {
    return null;
  }
}

function money(usd) {
  if (!usd) return "$0";
  return usd < 0.01 ? `$${usd.toFixed(5)}` : `$${usd.toFixed(3)}`;
}

export default function Coach() {
  const [section, setSection] = useState("profile");
  const [models, setModels] = useState([]);
  const [model, setModel] = useState("offline");
  const [custom, setCustom] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [mode, setMode] = useState("resume");
  const [resume, setResume] = useState("");
  const [answer, setAnswer] = useState("");
  const [threadId, setThreadId] = useState(null);
  const [question, setQuestion] = useState("");
  const [profile, setProfile] = useState(null);
  const [retriever, setRetriever] = useState("lexical");
  const [roles, setRoles] = useState([]);
  const [plan, setPlan] = useState([]);
  const [jd, setJd] = useState("");
  const [savedJobs, setSavedJobs] = useState([]);
  const [jobMsg, setJobMsg] = useState("");
  const [notes, setNotes] = useState([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [checkingKey, setCheckingKey] = useState(false);
  const [keyCheck, setKeyCheck] = useState(null);
  const [lastRun, setLastRun] = useState(null);
  const [health, setHealth] = useState(null);

  const chosenModel = custom.trim() || model;
  const needsKey = chosenModel !== "offline";

  function apply(data) {
    setThreadId(data.thread_id);
    remember(data.thread_id);
    setQuestion(data.question || "");
    setProfile(data.profile && Object.keys(data.profile).length ? data.profile : null);
    setRoles(data.target_roles || []);
    setPlan(data.training_plan || []);
    setNotes(data.errors || []);
    if (data.usage) setLastRun({ ...data.usage, model: chosenModel });
  }

  function loadJobs() {
    fetch("/api/jobs").then((r) => r.json()).then((d) => setSavedJobs(d.jobs || [])).catch(() => {});
  }

  useEffect(() => {
    loadJobs();
    fetch("/api/models")
      .then((r) => r.json())
      .then((m) => { setModels(m.models); setModel(m.default); })
      .catch(() => setError("Backend not reachable."));
    fetch("/api/health").then((r) => r.json()).then(setHealth).catch(() => {});
    const saved = recalled();
    if (saved) {
      fetch(`/api/coach/state?thread_id=${encodeURIComponent(saved)}`)
        .then((r) => (r.ok ? r.json() : Promise.reject()))
        .then((data) => { apply(data); if (data.question) setMode("chat"); })
        .catch(() => remember(null));
    }
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  async function post(url, body) {
    setBusy(true);
    setError("");
    try {
      const r = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ model: chosenModel, api_key: apiKey, retriever, ...body }),
      });
      const data = await r.json();
      if (!r.ok) throw new Error(data.detail || r.statusText);
      return data;
    } catch (e) {
      setError(String(e.message || e));
      return null;
    } finally {
      setBusy(false);
    }
  }

  async function send(body) {
    const data = await post("/api/coach", { thread_id: threadId, ...body });
    if (data) apply(data);
  }

  async function matchAgain() {
    const data = await post("/api/coach/roles", { thread_id: threadId });
    if (data) apply(data);
  }

  async function saveJd() {
    setJobMsg("");
    const data = await post("/api/jobs", { text: jd });
    if (!data) return;
    setJobMsg(`Saved: ${data.title}${data.embedded ? " (embedded for Meaning match)" : " (word match only: add your key in Settings to embed it)"}`);
    if (data.usage) setLastRun({ ...data.usage, model: chosenModel });
    setJd("");
    loadJobs();
  }

  async function deleteJd(id) {
    await fetch(`/api/jobs/${id}`, { method: "DELETE" });
    loadJobs();
  }

  async function testApiKey() {
    setCheckingKey(true);
    setKeyCheck(null);
    try {
      const r = await fetch("/api/coach/test-key", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ api_key: apiKey }),
      });
      const data = await r.json();
      if (!r.ok) throw new Error(data.detail || r.statusText);
      setKeyCheck({ ok: true, message: "API key is valid." });
    } catch (e) {
      setKeyCheck({ ok: false, message: String(e.message || e) });
    } finally {
      setCheckingKey(false);
    }
  }

  function startOver(next) {
    setMode(next);
    setThreadId(null);
    remember(null);
    setQuestion("");
    setProfile(null);
    setRoles([]);
    setPlan([]);
    setNotes([]);
    setError("");
  }

  return (
    <div className="coach">
      <aside className="coach-nav">
        <a href="/" className="coach-home">← Home</a>
        <p className="coach-brand">Career Companion</p>
        <nav aria-label="Career Companion sections">
          {SECTIONS.map((s) => (
            <button
              key={s.id}
              className={`coach-tab${section === s.id ? " is-active" : ""}`}
              aria-current={section === s.id ? "page" : undefined}
              aria-label={s.soon ? `${s.label}, coming in ${s.soon}` : s.label}
              disabled={Boolean(s.soon)}
              onClick={() => setSection(s.id)}
            >
              <span>{s.label}</span>
              {s.soon && <small>{s.soon}</small>}
            </button>
          ))}
        </nav>
        <p className="coach-meta">
          Model: <strong>{chosenModel}</strong>
          {health && <><br />Saved in: {health.checkpointer === "postgres" ? "Postgres" : "memory (lost on restart)"}</>}
        </p>
      </aside>

      <main className="coach-main">
        {busy && <p className="coach-busy" role="status">Working…</p>}
        {error && <p className="coach-error" role="alert">{error}</p>}

        {section === "profile" && (
          <section>
            <h1>Tell me about you</h1>
            <p className="intro">Paste your resume, or answer six questions. Both end in the same profile.</p>
            <p>
              <button disabled={mode === "resume"} onClick={() => startOver("resume")}>Paste a resume</button>{" "}
              <button disabled={mode === "chat"} onClick={() => { startOver("chat"); send({}); }}>Answer questions</button>
            </p>
            {mode === "resume" && (
              <>
                <textarea rows={10} value={resume} onChange={(e) => setResume(e.target.value)} placeholder="Paste your resume text" />
                <button disabled={busy || !resume.trim()} onClick={() => send({ resume_text: resume })}>Build my profile</button>
              </>
            )}
            {mode === "chat" && question && (
              <>
                <p><strong>{question}</strong></p>
                <input className="coach-input" value={answer} onChange={(e) => setAnswer(e.target.value)} onKeyDown={(e) => e.key === "Enter" && answer && (send({ answer }), setAnswer(""))} />
                <button disabled={busy || !answer} onClick={() => { send({ answer }); setAnswer(""); }}>Send</button>
              </>
            )}
            {profile && (
              <div className="coach-card">
                <h2>Your profile</h2>
                <p><strong>{profile.name}</strong>{profile.current_role ? `, ${profile.current_role}` : ""}{profile.years_experience ? `, ${profile.years_experience} years` : ""}</p>
                <p>Dream role: <strong>{profile.target_role || "not given"}</strong></p>
                <p>Skills: {profile.skills.map((s) => s.name).join(", ") || "none yet"}</p>
                <p>Interests: {profile.interests.join(", ") || "none yet"}</p>
                <button onClick={() => setSection("jobs")}>See roles that fit →</button>
              </div>
            )}
          </section>
        )}

        {section === "jobs" && (
          <section>
            <h1>Jobs & Roles</h1>
            <p className="intro">Paste the job descriptions you found. Copy and paste only: never scrape job sites.</p>
            <textarea rows={6} value={jd} onChange={(e) => setJd(e.target.value)} placeholder="Paste a job description you found: the title, company and the whole text" />
            <button disabled={busy || jd.trim().length < 40} onClick={saveJd}>Save this job</button>
            {jobMsg && <p role="status">{jobMsg}</p>}
            <h2>Saved jobs</h2>
            {savedJobs.length > 0 ? (
              <ul className="coach-list">
                {savedJobs.map((j) => (
                  <li key={j.job_id}>
                    <span><strong>{j.title}</strong>{j.company ? `, ${j.company}` : ""}<br /><small>{j.skills.join(", ") || "no skills found"}{j.embedded ? "" : " · not embedded"}</small></span>
                    <button className="coach-quiet" onClick={() => deleteJd(j.job_id)} aria-label={`Delete ${j.title}`}>Delete</button>
                  </li>
                ))}
              </ul>
            ) : (
              <p><small>None yet: matching uses eight fictional demo postings until you save one.</small></p>
            )}
            <fieldset className="coach-field">
              <legend>Search with</legend>
              <label><input type="radio" name="retriever" checked={retriever === "lexical"} onChange={() => setRetriever("lexical")} /> Word match (offline, free)</label>
              <label><input type="radio" name="retriever" checked={retriever === "pgvector"} onChange={() => setRetriever("pgvector")} /> Meaning match (pgvector: needs your key, and jobs saved with it)</label>
            </fieldset>
            <button disabled={busy || !profile} onClick={matchAgain}>{profile ? "Match my profile" : "Build your profile first"}</button>
            {notes.length > 0 && <p className="coach-note">{notes.join(" ")}</p>}
            {roles.length > 0 && (
              <>
                <h2>Roles that fit you</h2>
                <div className="coach-table">
                  <table>
                    <thead><tr><th>Role</th><th>Match</th><th>You have</th><th>To learn</th></tr></thead>
                    <tbody>
                      {roles.map((r) => (
                        <tr key={r.job_id}>
                          <td><strong>{r.title}</strong><br /><small>{r.company}</small></td>
                          <td>{Math.round(r.match_score * 100)}%</td>
                          <td>{r.matched_skills.join(", ") || "—"}</td>
                          <td>{r.missing_skills.join(", ") || "Nothing: apply!"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            )}
            {plan.length > 0 && (
              <>
                <h2>Your next three steps</h2>
                <ol>
                  {plan.map((p) => <li key={p.skill}><strong>{p.skill}</strong>: {p.first_step} <small>({p.why})</small></li>)}
                </ol>
              </>
            )}
          </section>
        )}

        {section === "settings" && (
          <section>
            <h1>Settings</h1>
            <fieldset className="coach-field">
              <legend>Model</legend>
              <select value={model} onChange={(e) => setModel(e.target.value)}>
                {models.map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}
              </select>
              <input className="coach-input" placeholder="or a custom OpenRouter model id" value={custom} onChange={(e) => setCustom(e.target.value)} />
              <small>The list comes from backend/config/models.yaml.</small>
            </fieldset>
            <p className="coach-privacy">
              <strong>Privacy:</strong> your resume, answers and job descriptions are sent to the model you pick, through
              OpenRouter. <strong>Offline demo</strong> is the private option: nothing leaves this computer.
            </p>
            {needsKey && (
              <fieldset className="coach-field">
                <legend>OpenRouter key</legend>
                <input className="coach-input" type="password" autoComplete="off" placeholder="sk-or-…" value={apiKey} onChange={(e) => { setApiKey(e.target.value); setKeyCheck(null); }} />
                <button type="button" disabled={checkingKey || busy || !apiKey.trim()} onClick={testApiKey}>{checkingKey ? "Checking key…" : "Test API key"}</button>
                {keyCheck && <p role={keyCheck.ok ? "status" : "alert"} className={keyCheck.ok ? "coach-ok" : "coach-error"}>{keyCheck.message}</p>}
                <small>Your key stays in this tab, is sent only with your requests, and is never saved.</small>
              </fieldset>
            )}
            <fieldset className="coach-field">
              <legend>Cost of the last run</legend>
              {lastRun ? (
                <p>
                  {lastRun.calls} call{lastRun.calls === 1 ? "" : "s"} · {lastRun.tokens.toLocaleString()} tokens · <strong>{money(lastRun.cost_usd)}</strong>
                  {lastRun.models.length > 0 && <><br /><small>{lastRun.models.join(", ")}</small></>}
                </p>
              ) : (
                <p><small>Nothing run yet.</small></p>
              )}
              <small>Tokens × the model's price, as OpenRouter reports it. Offline demo always costs $0.</small>
            </fieldset>
            <fieldset className="coach-field">
              <legend>Your session</legend>
              <p><small>{threadId ? `Saved as ${threadId.slice(0, 8)}…` : "No session yet."}</small></p>
              <button className="coach-quiet" disabled={!threadId} onClick={() => { startOver("resume"); setSection("profile"); }}>Start over</button>
            </fieldset>
          </section>
        )}
      </main>
    </div>
  );
}
