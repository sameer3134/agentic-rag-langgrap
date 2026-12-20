"use client";

/** Route-level error boundary: shows a recoverable message instead of a blank page. */
export default function ErrorBoundary({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return (
    <main>
      <h1>Something went wrong</h1>
      <p role="alert" className="error">
        The page hit an unexpected error{error.digest ? ` (ref ${error.digest})` : ""}.
      </p>
      <button onClick={reset}>Try again</button>
    </main>
  );
}
