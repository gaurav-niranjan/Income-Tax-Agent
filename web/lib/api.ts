// Calls the Python API (src/income_tax_agent/api.py). In development this page runs on
// localhost:3000 and the API on localhost:8000. In production both sit behind one domain
// (CloudFront), so the paths are relative. NEXT_PUBLIC_API_URL overrides both.
const BASE =
  process.env.NEXT_PUBLIC_API_URL ?? (process.env.NODE_ENV === "development" ? "http://localhost:8000" : "");

export type Mode = "dense" | "bm25" | "hybrid";
export type Search = { mode: Mode; neighbours: boolean; expand: boolean; rerank: boolean; index: string };

export type Config = {
  model: string;
  dev_mode: boolean;
  defaults: Search;
  indexes: { name: string; label: string }[];
  limits: { per_visitor: number; window_hours: number; questions_left: number | null };
};

export type Source = {
  sections: string[];
  section_titles: string[];
  pages: number[];
  text: string;
  cited: boolean;
  neighbour: boolean; // added for context: the text just before or after a match
};

export type LlmCall = {
  step: string;
  model: string;
  cached: boolean;
  ms: number;
  usage: Record<string, number> | null;
  system: string;
  user: string;
  reply: string;
};

export type Debug = {
  total_ms: number;
  steps: { step: string; ms: number }[];
  llm_calls: LlmCall[];
  errors: Record<string, string>;
  hits: { rank: number; score: number; chunk_id: string; neighbour_of: string | null }[];
};

export type Turn = {
  question: string;
  standalone_question: string | null; // what a follow-up was searched as
  answer: string;
  refused: boolean;
  citations: string[];
  unsupported_citations: string[];
  extra_queries: string[];
  search: Omit<Search, "index">;
  index: string; // the index searched
  sources: Source[];
  debug?: Debug; // dev mode only
  questions_left?: number; // only in the answer to a new question
};

/** An error to show as is: the API's own message, or a plain one. */
export class ApiError extends Error {}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(BASE + path, init);
  } catch {
    // No answer at all. Locally this is also how a server crash looks: its error reply lacks
    // the CORS headers, so the browser hides it. The API's log has the details.
    throw new ApiError("Could not reach the server, or it failed. Please try again in a minute.");
  }
  const body = await res.json().catch(() => null);
  if (!res.ok) {
    // The API's errors carry a plain message; a 422's detail is a list of field errors.
    throw new ApiError(typeof body?.detail === "string" ? body.detail : `The server answered ${res.status}.`);
  }
  return body as T;
}

export const getConfig = () => call<Config>("/api/config");

export const getChat = (threadId: string) =>
  call<{ turns: Turn[] }>(`/api/chat/${encodeURIComponent(threadId)}`).then((r) => r.turns);

/** Hex SHA-256 of a request body. On AWS, CloudFront signs each request to the API on the
 * page's behalf (origin access control); for a POST it needs the body's hash in this header. */
async function sha256(text: string): Promise<string> {
  const hash = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return Array.from(new Uint8Array(hash), (b) => b.toString(16).padStart(2, "0")).join("");
}

/** What the page hears while an answer is worked out (see POST /api/ask in api.py). */
export type AskEvents = {
  onStep: (step: string) => void; // a step finished: rewrite, expand, retrieve, generate, not_found
  onToken: (text: string) => void; // a piece of the answer, as the model writes it
};

/** Ask a question. The answer streams back as one JSON event per line; resolves with the
 * finished turn. */
export async function ask(body: Search & { question: string; thread_id: string }, on: AskEvents) {
  const json = JSON.stringify(body);
  let res: Response;
  try {
    res = await fetch(BASE + "/api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json", "x-amz-content-sha256": await sha256(json) },
      body: json,
    });
  } catch {
    throw new ApiError("Could not reach the server, or it failed. Please try again in a minute.");
  }
  if (!res.ok || !res.body) {
    // Refused before answering (question limit, bad request): a plain JSON error.
    const err = await res.json().catch(() => null);
    throw new ApiError(typeof err?.detail === "string" ? err.detail : `The server answered ${res.status}.`);
  }
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read().catch(() => ({ value: undefined, done: true }));
    buffer += value ?? "";
    const lines = buffer.split("\n");
    buffer = done ? "" : lines.pop()!; // keep a line that hasn't fully arrived
    for (const line of lines.filter(Boolean)) {
      const event = JSON.parse(line);
      if (event.type === "step") on.onStep(event.step);
      else if (event.type === "token") on.onToken(event.text);
      else if (event.type === "done") return event.turn as Turn;
      else if (event.type === "error") throw new ApiError(event.detail);
    }
    if (done) throw new ApiError("The answer was cut off. Please try again.");
  }
}
