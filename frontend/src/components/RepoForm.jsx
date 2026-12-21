import { useEffect, useState } from "react";
import { getJob, indexRepo } from "../api/client";
import StatusBadge from "./StatusBadge";

export default function RepoForm({ repos, selectedRepoId, onSelectRepo, onReposChanged }) {
  const [url, setUrl] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [activeJob, setActiveJob] = useState(null);

  useEffect(() => {
    if (!activeJob || activeJob.status === "done" || activeJob.status === "failed") {
      return undefined;
    }

    const timer = setInterval(async () => {
      try {
        const updated = await getJob(activeJob.job_id);
        setActiveJob(updated);
        if (updated.status === "done" || updated.status === "failed") {
          onReposChanged();
          if (updated.status === "done") {
            onSelectRepo(updated.repo_id);
          }
        }
      } catch (err) {
        setError(err.message);
        setActiveJob(null);
      }
    }, 1500);

    return () => clearInterval(timer);
  }, [activeJob, onReposChanged, onSelectRepo]);

  async function handleSubmit(event) {
    event.preventDefault();
    const trimmed = url.trim();
    if (!trimmed) return;

    setSubmitting(true);
    setError("");
    try {
      const created = await indexRepo(trimmed);
      setUrl("");
      setActiveJob({
        job_id: created.job_id,
        repo_id: created.repo_id,
        status: "queued",
        progress: 0,
        stage: "queued",
      });
      onReposChanged();
    } catch (err) {
      setError(err.message);
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <aside className="panel sidebar">
      <h2>Repositories</h2>
      <form className="repo-form" onSubmit={handleSubmit}>
        <label htmlFor="repo-url">Public GitHub URL (Python)</label>
        <input
          id="repo-url"
          type="url"
          placeholder="https://github.com/owner/repo"
          value={url}
          onChange={(e) => setUrl(e.target.value)}
          required
        />
        <button type="submit" disabled={submitting}>
          {submitting ? "Queuing..." : "Index repository"}
        </button>
      </form>

      {error && <div className="alert alert-error">{error}</div>}

      {activeJob && (
        <div className="job-card">
          <div className="job-row">
            <strong>Job</strong>
            <StatusBadge status={activeJob.status} />
          </div>
          <div className="progress-track">
            <div className="progress-fill" style={{ width: `${activeJob.progress || 0}%` }} />
          </div>
          <div className="muted small">
            {activeJob.stage} ({activeJob.progress || 0}%)
          </div>
          {activeJob.error && <div className="alert alert-error small">{activeJob.error}</div>}
        </div>
      )}

      <div className="repo-list">
        {repos.length === 0 ? (
          <p className="muted small">No repositories indexed yet.</p>
        ) : (
          repos.map((repo) => (
            <button
              key={repo.id}
              type="button"
              className={`repo-item ${selectedRepoId === repo.id ? "active" : ""}`}
              onClick={() => onSelectRepo(repo.id)}
            >
              <div className="repo-item-top">
                <span className="repo-name">
                  {repo.owner}/{repo.name}
                </span>
                <StatusBadge status={repo.status} />
              </div>
              <div className="muted small">
                {repo.file_count} files &middot; {repo.chunk_count} chunks
                {repo.commit_hash ? ` · ${repo.commit_hash.slice(0, 7)}` : ""}
              </div>
            </button>
          ))
        )}
      </div>
    </aside>
  );
}
