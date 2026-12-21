import { useCallback, useEffect, useState } from "react";
import { getRepoFile, listRepos } from "./api/client";
import Chat from "./components/Chat";
import CodeViewer from "./components/CodeViewer";
import RepoForm from "./components/RepoForm";

export default function App() {
  const [repos, setRepos] = useState([]);
  const [selectedRepoId, setSelectedRepoId] = useState(null);
  const [fileData, setFileData] = useState(null);
  const [fileLoading, setFileLoading] = useState(false);
  const [fileError, setFileError] = useState("");

  const refreshRepos = useCallback(async () => {
    try {
      const items = await listRepos();
      setRepos(items);
      setSelectedRepoId((current) => {
        if (current && items.some((r) => r.id === current)) return current;
        const done = items.find((r) => r.status === "done");
        return done ? done.id : items[0]?.id || null;
      });
    } catch {
      // Backend might still be starting up; user sees errors on action.
    }
  }, []);

  useEffect(() => {
    refreshRepos();
  }, [refreshRepos]);

  const selectedRepo = repos.find((r) => r.id === selectedRepoId) || null;

  async function handleOpenCitation(cite) {
    if (!selectedRepo) return;
    setFileLoading(true);
    setFileError("");
    try {
      const data = await getRepoFile(selectedRepo.id, cite.path, cite.start_line, cite.end_line);
      setFileData(data);
    } catch (err) {
      setFileError(err.message);
      setFileData(null);
    } finally {
      setFileLoading(false);
    }
  }

  return (
    <div className="app-shell">
      <header className="topbar">
        <h1>Code Repository Q&amp;A Assistant</h1>
        <span className="muted small">Python repositories &middot; Verified citations</span>
      </header>

      <main className="workspace-grid">
        <RepoForm
          repos={repos}
          selectedRepoId={selectedRepoId}
          onSelectRepo={(id) => {
            setSelectedRepoId(id);
            setFileData(null);
            setFileError("");
          }}
          onReposChanged={refreshRepos}
        />
        <Chat repo={selectedRepo} onOpenCitation={handleOpenCitation} />
        <CodeViewer fileData={fileData} loading={fileLoading} error={fileError} />
      </main>
    </div>
  );
}
