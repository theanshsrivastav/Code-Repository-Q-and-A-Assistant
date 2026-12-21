import { useState } from "react";
import { askQuestion, submitFeedback } from "../api/client";

export default function Chat({ repo, onOpenCitation }) {
  const [question, setQuestion] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [messages, setMessages] = useState([]);
  const [feedbackMap, setFeedbackMap] = useState({});

  async function handleAsk(event) {
    event.preventDefault();
    const trimmed = question.trim();
    if (!repo || !trimmed) return;

    setLoading(true);
    setError("");
    try {
      const response = await askQuestion(repo.id, trimmed);
      setMessages((prev) => [
        ...prev,
        {
          id: response.ask_id,
          question: trimmed,
          ...response,
        },
      ]);
      setQuestion("");
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  async function handleFeedback(askId, thumbsUp) {
    try {
      await submitFeedback(askId, thumbsUp);
      setFeedbackMap((prev) => ({ ...prev, [askId]: thumbsUp }));
    } catch (err) {
      setError(err.message);
    }
  }

  if (!repo) {
    return (
      <section className="panel chat-panel">
        <div className="empty-state">
          <h3>Select or index a Python repository</h3>
          <p className="muted">Paste a GitHub URL on the left to start indexing in the background.</p>
        </div>
      </section>
    );
  }

  const ready = repo.status === "done";

  return (
    <section className="panel chat-panel">
      <div className="panel-header">
        <div>
          <h2>
            {repo.owner}/{repo.name}
          </h2>
          <span className="muted small">
            {ready ? "Ready for questions" : `Status: ${repo.status}`}
          </span>
        </div>
      </div>

      <div className="messages">
        {messages.length === 0 && (
          <p className="muted small">
            Ask a question about functions, classes, config, or control flow. Answers cite exact
            file and line ranges.
          </p>
        )}

        {messages.map((msg) => {
          const vote = feedbackMap[msg.id];
          return (
            <article key={msg.id} className="qa-card">
              <div className="qa-question">{msg.question}</div>
              <div className="qa-answer">{msg.answer}</div>

              {msg.citations.length > 0 && (
                <div className="citation-list">
                  {msg.citations.map((cite) => (
                    <button
                      key={`${msg.id}-${cite.number}`}
                      type="button"
                      className="citation-chip"
                      onClick={() => onOpenCitation(cite)}
                    >
                      [{cite.number}] {cite.path}:{cite.start_line}-{cite.end_line}
                      {cite.symbol ? ` · ${cite.symbol}` : ""}
                    </button>
                  ))}
                </div>
              )}

              {msg.unverified && msg.unverified.length > 0 && (
                <div className="alert alert-warn small">
                  <strong>Unverified claims:</strong>
                  <ul>
                    {msg.unverified.map((item, idx) => (
                      <li key={idx}>{item}</li>
                    ))}
                  </ul>
                </div>
              )}

              <div className="qa-meta">
                <span className="muted small">
                  {msg.latency_ms} ms &middot; {msg.tokens} tokens
                  {msg.cached ? " · cached" : ""}
                </span>
                <div className="feedback-group">
                  <button
                    type="button"
                    className={`vote-btn ${vote === true ? "selected" : ""}`}
                    onClick={() => handleFeedback(msg.id, true)}
                    title="Helpful answer"
                  >
                    &#128077;
                  </button>
                  <button
                    type="button"
                    className={`vote-btn ${vote === false ? "selected" : ""}`}
                    onClick={() => handleFeedback(msg.id, false)}
                    title="Unhelpful answer"
                  >
                    &#128078;
                  </button>
                </div>
              </div>
            </article>
          );
        })}
      </div>

      {error && <div className="alert alert-error">{error}</div>}

      <form className="ask-form" onSubmit={handleAsk}>
        <input
          type="text"
          placeholder={ready ? "Ask about this codebase..." : "Wait for indexing to finish..."}
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          disabled={!ready || loading}
        />
        <button type="submit" disabled={!ready || loading || !question.trim()}>
          {loading ? "Thinking..." : "Ask"}
        </button>
      </form>
    </section>
  );
}
