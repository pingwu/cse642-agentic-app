import { useEffect, useState } from "react";

// Session 9: Career Companion intake. Pick a model, paste your OpenRouter key (kept in this
// tab's memory only, sent with each request, never saved), then either paste a resume or
// answer questions. Both paths end in the same structured profile.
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
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [checkingKey, setCheckingKey] = useState(false);
  const [keyCheck, setKeyCheck] = useState(null);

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
        body: JSON.stringify({ thread_id: threadId, model: custom.trim() || model, api_key: apiKey, ...body }),
      });
      const data = await r.json();
      if (!r.ok) throw new Error(data.detail || r.statusText);
      setThreadId(data.thread_id);
      setQuestion(data.question);
      setProfile(data.profile && Object.keys(data.profile).length ? data.profile : null);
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
    </div>
  );
}
