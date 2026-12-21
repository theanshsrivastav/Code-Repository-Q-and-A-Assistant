import { useEffect, useRef } from "react";

export default function CodeViewer({ fileData, loading, error }) {
  const firstHighlightRef = useRef(null);

  useEffect(() => {
    if (firstHighlightRef.current) {
      firstHighlightRef.current.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  }, [fileData]);

  return (
    <aside className="panel code-panel">
      <div className="panel-header">
        <h2>Code Viewer</h2>
        {fileData && (
          <span className="muted small">
            {fileData.path} (L{fileData.start_line}–L{fileData.end_line})
          </span>
        )}
      </div>

      {loading && <p className="muted small">Loading file...</p>}
      {error && <div className="alert alert-error small">{error}</div>}

      {!loading && !error && !fileData && (
        <p className="muted small">Click any citation chip to inspect the exact lines of code.</p>
      )}

      {!loading && fileData && (
        <div className="code-container">
          {fileData.content.split("\n").map((line, index) => {
            const lineNum = index + 1;
            const highlighted = lineNum >= fileData.start_line && lineNum <= fileData.end_line;
            const isFirst = lineNum === fileData.start_line;
            return (
              <div
                key={lineNum}
                ref={isFirst ? firstHighlightRef : null}
                className={`code-line ${highlighted ? "highlighted" : ""}`}
              >
                <span className="line-num">{lineNum}</span>
                <pre className="line-text">{line || " "}</pre>
              </div>
            );
          })}
        </div>
      )}
    </aside>
  );
}
