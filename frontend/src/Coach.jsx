import { useEffect, useState } from "react";

// Session 9: Career Companion intake. Pick a model, paste your OpenRouter key (kept in this
// tab's memory only, sent with each request, never saved), then either paste a resume or
// answer questions. Both paths end in the same structured profile.
// Session 10: paste the job descriptions you found. Each is saved (and embedded when you give a
// key). Your profile is matched against them in parallel; the best roles, their skill gaps and a
// short training plan come back. With none saved, the fictional demo postings are used.
export default function Coach() {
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
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [checkingKey, setCheckingKey] = useState(false);
  const [keyCheck, setKeyCheck] = useState(null);

  function loadJobs() {
    fetch("/api/jobs").then((r) => r.json()).then((d) => setSavedJobs(d.jobs || [])).catch(() => {});
  }

  async function saveJd() {
    setBusy(true);
    setJobMsg("");
    try {
      const r = await fetch("/api/jobs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: jd, model: custom.trim() || model, api_key: apiKey }),
      });
      const data = await r.json();
      if (!r.ok) throw new Error(data.detail || r.statusText);
      setJobMsg(`Saved: ${data.title}${data.embedded ? " (embedded for Meaning match)" : " (word match only: add your key to embed it)"}`);
      setJd("");
      loadJobs();
    } catch (e) {
      setJobMsg(String(e.message || e));
    } finally {
      setBusy(false);
    }
  }

  async function deleteJd(id) {
    await fetch(`/api/jobs/${id}`, { method: "DELETE" });
    loadJobs();
  }

  useEffect(loadJobs, []);

  useEffect(() => {
    fetch("/api/models")
      .then((r) => r.json())
      .then((m) => { setModels(m.models); setModel(m.default); })
      .catch(() => setError("Backend not reachable."));
  }, []);

  async function send(body) {
    setBusy(true);
    setError("");
    try {
      const r = await fetch("/api/coach", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ thread_id: threadId, model: custom.trim() || model, api_key: apiKey, retriever, ...body }),
      });
      const data = await r.json();
      if (!r.ok) throw new Error(data.detail || r.statusText);
      setThreadId(data.thread_id);
      setQuestion(data.question);
      setProfile(data.profile && Object.keys(data.profile).length ? data.profile : null);
      setRoles(data.target_roles || []);
      setPlan(data.training_plan || []);
      if (data.errors?.length) setError(data.errors.join("; "));
    } catch (e) {
      setError(String(e.message || e));
    } finally {
      setBusy(false);
    }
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

  function restart(next) {
    setMode(next);
    setThreadId(null);
    setQuestion("");
    setProfile(null);
    setRoles([]);
    setPlan([]);
    setError("");
  }

  const needsKey = (custom.trim() || model) !== "offline";

  return (
    <div className="page">
      <nav>
        <a href="/">← Home</a>
        <span>Career Companion</span>
      </nav>
      <h1>Tell me about you</h1>

      <fieldset>
        <legend>Model</legend>
        <select value={model} onChange={(e) => setModel(e.target.value)}>
          {models.map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}
        </select>
        <input placeholder="or a custom OpenRouter model id" value={custom} onChange={(e) => setCustom(e.target.value)} />
        {needsKey && (
          <>
            <input type="password" autoComplete="off" placeholder="OpenRouter API key (sk-or-…)" value={apiKey} onChange={(e) => { setApiKey(e.target.value); setKeyCheck(null); }} />
            <button type="button" disabled={checkingKey || busy || !apiKey.trim()} onClick={testApiKey}>
              {checkingKey ? "Checking key…" : "Test API key"}
            </button>
            {keyCheck && (
              <p role={keyCheck.ok ? "status" : "alert"} style={{ color: keyCheck.ok ? "#276738" : "#a33" }}>
                {keyCheck.message}
              </p>
            )}
          </>
        )}
        <small>Your key stays in this tab and is sent only with your requests. Test checks it with OpenRouter without calling a model. The list comes from backend/config/models.yaml.</small>
      </fieldset>

      <fieldset>
        <legend>Jobs you found</legend>
        <textarea rows={6} value={jd} onChange={(e) => setJd(e.target.value)} placeholder="Paste a job description you found: the title, company and the whole text" />
        <button disabled={busy || jd.trim().length < 40} onClick={saveJd}>Save this job</button>
        {jobMsg && <p role="status">{jobMsg}</p>}
        {savedJobs.length > 0 ? (
          <ul>
            {savedJobs.map((j) => (
              <li key={j.job_id}>
                <strong>{j.title}</strong>{j.company ? `, ${j.company}` : ""} <small>({j.skills.join(", ") || "no skills found"}{j.embedded ? "" : "; not embedded"})</small>{" "}
                <button onClick={() => deleteJd(j.job_id)} aria-label={`Delete ${j.title}`}>Delete</button>
              </li>
            ))}
          </ul>
        ) : (
          <small>No jobs saved yet: matching uses the fictional demo postings until you save one.</small>
        )}
      </fieldset>

      <fieldset>
        <legend>Job search</legend>
        <label>
          <input type="radio" name="retriever" checked={retriever === "lexical"} onChange={() => setRetriever("lexical")} /> Word match (offline, free)
        </label>{" "}
        <label>
          <input type="radio" name="retriever" checked={retriever === "pgvector"} onChange={() => setRetriever("pgvector")} /> Meaning match (pgvector: needs your key, and jobs saved with it)
        </label>
        <small> Searches the jobs you saved.</small>
      </fieldset>

      <p>
        <button disabled={mode === "resume"} onClick={() => restart("resume")}>Paste a resume</button>{" "}
        <button disabled={mode === "chat"} onClick={() => { restart("chat"); send({}); }}>Answer questions</button>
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
          <input value={answer} onChange={(e) => setAnswer(e.target.value)} onKeyDown={(e) => e.key === "Enter" && answer && (send({ answer }), setAnswer(""))} />
          <button disabled={busy || !answer} onClick={() => { send({ answer }); setAnswer(""); }}>Send</button>
        </>
      )}

      {busy && <p>Thinking…</p>}
      {error && <p style={{ color: "#a33" }}>{error}</p>}
      {profile && (
        <section>
          <h2>Your profile</h2>
          <pre style={{ whiteSpace: "pre-wrap" }}>{JSON.stringify(profile, null, 2)}</pre>
        </section>
      )}
      {roles.length > 0 && (
        <section>
          <h2>Roles that fit you</h2>
          <table>
            <thead>
              <tr><th>Role</th><th>Match</th><th>You have</th><th>To learn</th></tr>
            </thead>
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
        </section>
      )}
      {plan.length > 0 && (
        <section>
          <h2>Your next three steps</h2>
          <ol>
            {plan.map((p) => (
              <li key={p.skill}><strong>{p.skill}</strong>: {p.first_step} <small>({p.why})</small></li>
            ))}
          </ol>
        </section>
      )}
    </div>
  );
}
