"use client";

import { useRef, useState } from "react";
import { errorMessage, ingestFiles } from "@/lib/client";
import type { IngestResult } from "@/lib/types";
import { StatusList } from "./StatusList";

export function UploadSection({ user }: { user: string }) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<IngestResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function upload(list: FileList | File[]) {
    const files = Array.from(list);
    if (files.length === 0) return;
    setBusy(true);
    setError(null);
    try {
      setResult(await ingestFiles(files, user));
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
      if (inputRef.current) inputRef.current.value = "";
    }
  }

  return (
    <section>
      <h2>1. Upload PDFs</h2>
      <div
        data-testid="dropzone"
        role="button"
        tabIndex={0}
        aria-busy={busy}
        aria-label="Upload PDFs: drag and drop files here, or press Enter to browse"
        className={`drop ${dragging ? "drag" : ""}`}
        onClick={() => inputRef.current?.click()}
        onKeyDown={(e) => {
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            inputRef.current?.click();
          }
        }}
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          void upload(e.dataTransfer.files);
        }}
      >
        {busy ? "Ingesting…" : "Drag & drop PDFs here, or click to browse"}
        <input
          ref={inputRef}
          data-testid="file-input"
          type="file"
          accept="application/pdf"
          multiple
          hidden
          onChange={(e) => e.target.files && void upload(e.target.files)}
        />
      </div>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {result && (
        <div className="status" aria-live="polite">
          <StatusList title="Ingested" items={result.ingested} tone="green" />
          <StatusList title="Skipped (already in knowledge base)" items={result.skipped} tone="yellow" />
          <StatusList title="Failed" items={result.failed} tone="red" />
        </div>
      )}
    </section>
  );
}
