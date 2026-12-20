"use client";

import { useState } from "react";
import { LIMITS } from "@/lib/config";
import { validateUserName } from "@/lib/user";

/** Asks for a workspace name. Documents are isolated per name (not authenticated). */
export function UserGate({ onSubmit }: { onSubmit: (name: string) => void }) {
  const [value, setValue] = useState("");
  const [error, setError] = useState<string | null>(null);

  function submit(e: React.FormEvent) {
    e.preventDefault();
    const result = validateUserName(value);
    if (!result.ok) return setError(result.error);
    onSubmit(result.name);
  }

  return (
    <section>
      <h2>Welcome</h2>
      <p>Enter your name to open your personal document workspace. Documents are kept separate per name.</p>
      <form onSubmit={submit}>
        <input
          aria-label="Your name"
          value={value}
          maxLength={LIMITS.maxUserNameLength}
          onChange={(e) => {
            setValue(e.target.value);
            setError(null);
          }}
          placeholder="e.g. Alice"
          autoFocus
        />
        <button>Start</button>
      </form>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
    </section>
  );
}
