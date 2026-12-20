"use client";

import { useEffect, useState } from "react";
import { QuerySection } from "@/components/QuerySection";
import { UploadSection } from "@/components/UploadSection";
import { getHealth } from "@/lib/client";
import type { HealthView } from "@/lib/types";

export default function Home() {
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
      <UploadSection />
      <QuerySection />
    </main>
  );
}
