import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { DebugPanel } from "@/components/DebugPanel";
import { QuerySection } from "@/components/QuerySection";
import { StatusList } from "@/components/StatusList";
import { UploadSection } from "@/components/UploadSection";
import Home from "@/app/page";
import type { QueryView } from "@/lib/types";

const view: QueryView = {
  answer: "The answer is 42.",
  originalQuery: "what?",
  reformulatedQuery: null,
  iterations: 0,
  chunks: [
    { id: "1", source: "a.pdf", pageLabel: "p.3", score: 0.91, passed: true, reason: "on topic", content: "alpha" },
    { id: "2", source: "b.pdf", pageLabel: null, score: null, passed: false, reason: "off topic", content: "beta" },
  ],
};

function stubFetch(handler: (url: string, init?: RequestInit) => Response | Promise<Response>) {
  const fn = vi.fn(async (url: string, init?: RequestInit) => handler(url, init));
  vi.stubGlobal("fetch", fn);
  return fn;
}

describe("StatusList", () => {
  it("renders nothing for an empty list", () => {
    const { container } = render(<StatusList title="T" items={[]} tone="green" />);
    expect(container).toBeEmptyDOMElement();
  });

  it("renders items with the tone class", () => {
    const { container } = render(<StatusList title="Ingested" items={["a.pdf", "b.pdf"]} tone="green" />);
    expect(container.querySelector(".badge.green")).toBeInTheDocument();
    expect(screen.getAllByRole("listitem")).toHaveLength(2);
  });
});

describe("DebugPanel", () => {
  it("is collapsed by default and shows iterations and chunk details", () => {
    render(<DebugPanel result={view} />);
    expect(screen.getByText("Debug / Trace").closest("details")).not.toHaveAttribute("open");
    expect(screen.getByText(/Iterations:/).parentElement).toHaveTextContent("Iterations: 0");

    const chunks = screen.getAllByTestId("chunk");
    expect(chunks[0]).toHaveClass("pass");
    expect(chunks[0]).toHaveTextContent("a.pdf · p.3");
    expect(chunks[0]).toHaveTextContent("0.91");
    expect(chunks[1]).toHaveClass("fail");
    expect(chunks[1]).toHaveTextContent("n/a");
    expect(chunks[1]).not.toHaveTextContent("·");
  });

  it("shows original and reformulated queries only when reformulation happened", () => {
    const { rerender } = render(<DebugPanel result={view} />);
    expect(screen.queryByText("Reformulated:")).not.toBeInTheDocument();

    rerender(<DebugPanel result={{ ...view, reformulatedQuery: "better?", iterations: 2 }} />);
    expect(screen.getByText("Reformulated:").parentElement).toHaveTextContent("Original: what?");
    expect(screen.getByText("Reformulated:").parentElement).toHaveTextContent("Reformulated: better?");
  });
});

describe("UploadSection", () => {
  const pdf = new File(["x"], "a.pdf", { type: "application/pdf" });

  it("uploads picked files and shows green/yellow/red results", async () => {
    const fn = stubFetch(() =>
      Response.json({ ingested: ["a.pdf"], skipped: ["b.pdf"], failed: ["c.pdf: bad"] }),
    );
    render(<UploadSection />);
    await userEvent.upload(screen.getByTestId("file-input"), pdf);

    expect(await screen.findByText("a.pdf")).toBeInTheDocument();
    expect(screen.getByText("b.pdf")).toBeInTheDocument();
    expect(screen.getByText("c.pdf: bad")).toBeInTheDocument();
    expect(fn).toHaveBeenCalledWith("/api/ingest", expect.objectContaining({ method: "POST" }));
  });

  it("is keyboard accessible: Enter and Space open the picker", async () => {
    render(<UploadSection />);
    const clicked = vi.fn();
    screen.getByTestId("file-input").addEventListener("click", clicked);
    const zone = screen.getByRole("button", { name: /Upload PDFs/ });

    zone.focus();
    await userEvent.keyboard("{Enter}");
    await userEvent.keyboard(" ");
    await userEvent.keyboard("a");
    expect(clicked).toHaveBeenCalledTimes(2);
  });

  it("announces upload errors with role=alert", async () => {
    stubFetch(() => Response.json({ error: "Upload is too large." }, { status: 413 }));
    render(<UploadSection />);
    await userEvent.upload(screen.getByTestId("file-input"), pdf);
    expect(await screen.findByRole("alert")).toHaveTextContent("Upload is too large.");
  });

  it("opens the file picker when the drop zone is clicked", async () => {
    render(<UploadSection />);
    const clicked = vi.fn();
    screen.getByTestId("file-input").addEventListener("click", clicked);
    await userEvent.click(screen.getByTestId("dropzone"));
    expect(clicked).toHaveBeenCalled();
  });

  it("highlights while dragging and uploads dropped files", async () => {
    stubFetch(() => Response.json({ ingested: ["a.pdf"], skipped: [], failed: [] }));
    render(<UploadSection />);
    const zone = screen.getByTestId("dropzone");

    fireEvent.dragOver(zone);
    expect(zone).toHaveClass("drag");
    fireEvent.dragLeave(zone);
    expect(zone).not.toHaveClass("drag");

    fireEvent.dragOver(zone);
    fireEvent.drop(zone, { dataTransfer: { files: [pdf] } });
    expect(zone).not.toHaveClass("drag");
    expect(await screen.findByText("a.pdf")).toBeInTheDocument();
  });

  it("ignores an empty drop", () => {
    const fn = stubFetch(() => Response.json({}));
    render(<UploadSection />);
    fireEvent.drop(screen.getByTestId("dropzone"), { dataTransfer: { files: [] } });
    expect(fn).not.toHaveBeenCalled();
  });

  it("shows a busy state, then the error when the upload fails", async () => {
    let release!: () => void;
    stubFetch(
      () =>
        new Promise<Response>((resolve) => {
          release = () => resolve(Response.json({ error: "Can't reach the backend service." }, { status: 502 }));
        }),
    );
    render(<UploadSection />);
    await userEvent.upload(screen.getByTestId("file-input"), pdf);

    expect(screen.getByTestId("dropzone")).toHaveTextContent("Ingesting…");
    release();
    expect(await screen.findByText("Can't reach the backend service.")).toBeInTheDocument();
    expect(screen.getByTestId("dropzone")).toHaveTextContent("Drag & drop");
  });

  it("does nothing when the file input fires with no selection", () => {
    const fn = stubFetch(() => Response.json({}));
    render(<UploadSection />);
    fireEvent.change(screen.getByTestId("file-input"), { target: { files: null } });
    expect(fn).not.toHaveBeenCalled();
  });
});

describe("QuerySection", () => {
  it("disables Ask until there is text", async () => {
    render(<QuerySection />);
    const button = screen.getByRole("button", { name: "Ask" });
    expect(button).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Question"), "hi");
    expect(button).toBeEnabled();
  });

  it("submits, shows loading, then the answer above a collapsed debug panel", async () => {
    let release!: () => void;
    const fn = stubFetch(
      () => new Promise<Response>((resolve) => (release = () => resolve(Response.json(view)))),
    );
    render(<QuerySection />);
    await userEvent.type(screen.getByLabelText("Question"), "what?");
    await userEvent.click(screen.getByRole("button", { name: "Ask" }));

    expect(screen.getByRole("button", { name: "Thinking…" })).toBeDisabled();
    release();

    const answer = await screen.findByText("The answer is 42.");
    const details = screen.getByText("Debug / Trace").closest("details")!;
    expect(answer.compareDocumentPosition(details) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(details).not.toHaveAttribute("open");
    expect(JSON.parse((fn.mock.calls[0][1] as RequestInit).body as string)).toEqual({ query: "what?" });
  });

  it("shows duplicate filenames without key collisions", () => {
    render(<StatusList title="Failed" items={["a.pdf: bad", "a.pdf: bad"]} tone="red" />);
    expect(screen.getAllByText("a.pdf: bad")).toHaveLength(2);
  });

  it("shows the error and clears the previous result on failure", async () => {
    const fn = stubFetch(() => Response.json(view));
    render(<QuerySection />);
    await userEvent.type(screen.getByLabelText("Question"), "q");
    await userEvent.click(screen.getByRole("button", { name: "Ask" }));
    await screen.findByText("The answer is 42.");

    fn.mockImplementation(async () => Response.json({ error: "openai down" }, { status: 502 }));
    await userEvent.click(screen.getByRole("button", { name: "Ask" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("openai down");
    expect(screen.queryByText("The answer is 42.")).not.toBeInTheDocument();
  });

  it("does not submit a blank question or while already loading", async () => {
    const fn = stubFetch(() => new Promise<Response>(() => {}));
    render(<QuerySection />);
    const input = screen.getByLabelText("Question");

    await userEvent.type(input, "   {enter}");
    expect(fn).not.toHaveBeenCalled();

    await userEvent.clear(input);
    await userEvent.type(input, "real{enter}");
    expect(fn).toHaveBeenCalledTimes(1);
    fireEvent.submit(input.closest("form")!);
    expect(fn).toHaveBeenCalledTimes(1);
  });
});

describe("Home page", () => {
  it("links to Phoenix when the backend is healthy", async () => {
    stubFetch(() => Response.json({ status: "ok", phoenixUrl: "http://localhost:6006" }));
    render(<Home />);
    const link = await screen.findByRole("link", { name: /Phoenix traces/ });
    expect(link).toHaveAttribute("href", "http://localhost:6006");
    expect(screen.queryByText(/Can't reach the backend/)).not.toBeInTheDocument();
  });

  it("shows an offline banner when the BFF health check fails", async () => {
    stubFetch(() => Response.json({ error: "Can't reach the backend service." }, { status: 502 }));
    render(<Home />);
    await waitFor(() => expect(screen.getByText(/Can't reach the backend/)).toBeInTheDocument());
    expect(screen.queryByRole("link", { name: /Phoenix/ })).not.toBeInTheDocument();
  });
});
