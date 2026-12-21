export default function StatusBadge({ status }) {
  const safe = (status || "unknown").toLowerCase();
  return <span className={`badge badge-${safe}`}>{safe}</span>;
}
