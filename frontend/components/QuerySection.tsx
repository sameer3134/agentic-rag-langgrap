"use client";

import { useState } from "react";
import { errorMessage, runQuery } from "@/lib/client";
import type { QueryView } from "@/lib/types";
import { DebugPanel } from "./DebugPanel";

export function QuerySection({ user }: { user: string }) {
  const [question, setQuestion] = useState("");
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<QueryView | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!question.trim() || loading) return;
    setLoading(true);
    setError(null);
    setResult(null);
    try {
      setResult(await runQuery(question, user));
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }

  return (
    <section>
      <h2>2. Ask a question</h2>
      <form onSubmit={submit}>
        <input
          aria-label="Question"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          placeholder="Ask something about your documents…"
        />
        <button disabled={loading || !question.trim()}>{loading ? "Thinking…" : "Ask"}</button>
      </form>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {result && (
        <>
          <div className="answer" aria-live="polite">
            {result.answer}
          </div>
          <DebugPanel result={result} />
        </>
      )}
    </section>
  );
}
