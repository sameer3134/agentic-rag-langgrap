import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Agentic CRAG Pipeline",
  description: "Query your PDFs with a self-correcting RAG pipeline",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
