"use client";

import { useEffect, useRef, useState } from "react";
import {
  getHealth,
  ingestFiles,
  runQuery,
  type Health,
  type IngestResult,
  type QueryResult,
} from "@/lib/api";

const PASS_THRESHOLD = 0.7;

export default function Home() {
  const [health, setHealth] = useState<Health | null>(null);
  const [offline, setOffline] = useState(false);

  useEffect(() => {
    getHealth().then(setHealth).catch(() => setOffline(true));
  }, []);

  return (
    <main>
      <header>
        <h1>Agentic CRAG Pipeline</h1>
        {health && (
          <a href={health.phoenix_url} target="_blank" rel="noreferrer">
            Phoenix traces ↗
          </a>
        )}
      </header>
      {offline && (
        <p className="error">
          Can&apos;t reach the API. Start it with <code>uvicorn app:app --port 8000</code>.
        </p>
      )}
      <UploadSection />
      <QuerySection />
    </main>
  );
}

function UploadSection() {
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<IngestResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function upload(list: FileList | File[]) {
    const files = Array.from(list);
    if (!files.length) return;
    setBusy(true);
    setError(null);
    try {
      setResult(await ingestFiles(files));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
      if (inputRef.current) inputRef.current.value = "";
    }
  }

  return (
    <section>
      <h2>1. Upload PDFs</h2>
      <div
        className={`drop ${dragging ? "drag" : ""}`}
        onClick={() => inputRef.current?.click()}
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          upload(e.dataTransfer.files);
        }}
      >
        {busy ? "Ingesting…" : "Drag & drop PDFs here, or click to browse"}
        <input
          ref={inputRef}
          type="file"
          accept="application/pdf"
          multiple
          hidden
          onChange={(e) => e.target.files && upload(e.target.files)}
        />
      </div>
      {error && <p className="error">{error}</p>}
      {result && (
        <div className="status">
          <StatusList title="Ingested" items={result.ingested} tone="green" />
          <StatusList title="Skipped (already in knowledge base)" items={result.skipped} tone="yellow" />
          <StatusList title="Failed" items={result.failed} tone="red" />
        </div>
      )}
    </section>
  );
}

function StatusList({ title, items, tone }: { title: string; items: string[]; tone: string }) {
  if (!items.length) return null;
  return (
    <div className={`badge ${tone}`}>
      <strong>{title}</strong>
      <ul>
        {items.map((f) => (
          <li key={f}>{f}</li>
        ))}
      </ul>
    </div>
  );
}

function QuerySection() {
  const [question, setQuestion] = useState("");
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<QueryResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!question.trim() || loading) return;
    setLoading(true);
    setError(null);
    setResult(null);
    try {
      setResult(await runQuery(question));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setLoading(false);
    }
  }

  return (
    <section>
      <h2>2. Ask a question</h2>
      <form onSubmit={submit}>
        <input
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="Ask something about your documents…"
        />
        <button disabled={loading || !question.trim()}>{loading ? "Thinking…" : "Ask"}</button>
      </form>
      {error && <p className="error">{error}</p>}
      {result && (
        <>
          <div className="answer">{result.final_answer}</div>
          <details>
            <summary>Debug / Trace</summary>
            <p>
              <strong>Iterations:</strong> {result.iteration_count}
            </p>
            {result.reformulated_query && (
              <p>
                <strong>Original:</strong> {result.original_query}
                <br />
                <strong>Reformulated:</strong> {result.reformulated_query}
              </p>
            )}
            <h3>Retrieved chunks</h3>
            {result.documents.map((d, i) => {
              const pass = d.relevant && (d.score ?? 0) >= PASS_THRESHOLD;
              return (
                <div key={i} className={`chunk ${pass ? "pass" : "fail"}`}>
                  <div className="meta">
                    <span>
                      {d.source}
                      {d.page !== null && ` · p.${d.page + 1}`}
                    </span>
                    <span>{d.score !== null ? d.score.toFixed(2) : "n/a"}</span>
                  </div>
                  <p className="reason">{d.reason}</p>
                  <p className="content">{d.content}</p>
                </div>
              );
            })}
          </details>
        </>
      )}
    </section>
  );
}
