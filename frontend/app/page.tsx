"use client";

import { useEffect, useState } from "react";
import { QuerySection } from "@/components/QuerySection";
import { UploadSection } from "@/components/UploadSection";
import { UserGate } from "@/components/UserGate";
import { useUser } from "@/components/useUser";
import { getHealth } from "@/lib/client";
import type { HealthView } from "@/lib/types";

export default function Home() {
  const { user, setUser, clearUser } = useUser();
  const [health, setHealth] = useState<HealthView | null>(null);
  const [offline, setOffline] = useState(false);

  useEffect(() => {
    getHealth()
      .then(setHealth)
      .catch(() => setOffline(true));
  }, []);

  return (
    <main>
      <header>
        <h1>Agentic CRAG Pipeline</h1>
        {health && (
          <a href={health.phoenixUrl} target="_blank" rel="noreferrer">
            Phoenix traces ↗
          </a>
        )}
      </header>
      {offline && (
        <p role="alert" className="error">
          Can&apos;t reach the backend. Start it with <code>npm run dev:backend</code>.
        </p>
      )}
      {user === null && <UserGate onSubmit={setUser} />}
      {user && (
        <>
          <p className="workspace">
            Workspace: <strong>{user}</strong>{" "}
            <button type="button" className="link" onClick={clearUser}>
              Switch user
            </button>
          </p>
          <UploadSection user={user} />
          <QuerySection user={user} />
        </>
      )}
    </main>
  );
}
