const API_BASE = (import.meta.env.VITE_API_URL || "http://localhost:8000").replace(/\/$/, "");

async function request(path, options = {}) {
  const response = await fetch(`${API_BASE}${path}`, {
    headers: {
      "Content-Type": "application/json",
      ...(options.headers || {}),
    },
    ...options,
  });

  if (!response.ok) {
    let message = `Request failed (${response.status})`;
    try {
      const data = await response.json();
      if (data && data.detail) {
        message = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail);
      }
    } catch {
      // keep fallback error message
    }
    throw new Error(message);
  }
  return response.json();
}

export function listRepos() {
  return request("/repos");
}

export function indexRepo(url) {
  return request("/repos", {
    method: "POST",
    body: JSON.stringify({ url }),
  });
}

export function getJob(jobId) {
  return request(`/jobs/${encodeURIComponent(jobId)}`);
}

export function askQuestion(repoId, question) {
  return request("/ask", {
    method: "POST",
    body: JSON.stringify({ repo_id: repoId, question }),
  });
}

export function submitFeedback(askId, thumbsUp) {
  return request("/feedback", {
    method: "POST",
    body: JSON.stringify({ ask_id: askId, thumbs_up: thumbsUp }),
  });
}

export function getRepoFile(repoId, path, start = 1, end = null) {
  const params = new URLSearchParams({ path, start: String(start) });
  if (end !== null && end !== undefined) {
    params.set("end", String(end));
  }
  return request(`/repos/${encodeURIComponent(repoId)}/file?${params.toString()}`);
}
