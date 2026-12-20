import type { QueryView } from "@/lib/types";

export function DebugPanel({ result }: { result: QueryView }) {
  return (
    <details>
      <summary>Debug / Trace</summary>
      <p>
        <strong>Iterations:</strong> {result.iterations}
      </p>
      {result.reformulatedQuery && (
        <p>
          <strong>Original:</strong> {result.originalQuery}
          <br />
          <strong>Reformulated:</strong> {result.reformulatedQuery}
        </p>
      )}
      <h3>Retrieved chunks</h3>
      {result.chunks.map((chunk) => (
        <div key={chunk.id} data-testid="chunk" className={`chunk ${chunk.passed ? "pass" : "fail"}`}>
          <div className="meta">
            <span>
              {chunk.source}
              {chunk.pageLabel && ` · ${chunk.pageLabel}`}
            </span>
            <span>{chunk.score !== null ? chunk.score.toFixed(2) : "n/a"}</span>
          </div>
          <p className="reason">{chunk.reason}</p>
          <p className="content">{chunk.content}</p>
        </div>
      ))}
    </details>
  );
}
