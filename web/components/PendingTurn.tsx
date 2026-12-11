import { useEffect, useState } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";

import type { Search } from "@/lib/api";
import { citeTags } from "@/lib/citations";

/** The question being answered: its search settings, the last step that finished, and the
 * answer's text so far (empty until the model starts writing). */
export type Pending = { question: string; search: Search; step: string | null; text: string };

/** What is happening now, from the last step that finished (graph order in api.py). */
function status({ search, step }: Pending): string {
  switch (step) {
    case null:
      return "Reading your question";
    case "rewrite":
      return search.expand ? "Rewording it in the Act's language" : "Searching the Act";
    case "expand":
      return search.rerank
        ? "Searching the Act and reranking the matches (the slow part on this budget server)"
        : "Searching the Act";
    case "retrieve":
      return "Reading the matching sections and thinking";
    default:
      return "Finishing";
  }
}

/** The turn in the middle panel while its answer is worked out: a loader with the current
 * step and the time so far, then the answer as it streams in. */
export function PendingTurn({ n, pending }: { n: number; pending: Pending }) {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    const timer = setInterval(() => setSeconds((s) => s + 1), 1000);
    return () => clearInterval(timer);
  }, []);

  return (
    <article className="turn" aria-busy="true">
      <span className="n">{n}</span>
      <h3>{pending.question}</h3>
      {pending.text ? (
        <div className="answer streaming">
          <Markdown remarkPlugins={[remarkGfm]}>{citeTags(pending.text)}</Markdown>
        </div>
      ) : (
        <div className="working" role="status">
          <span className="dots" aria-hidden="true">
            <i />
            <i />
            <i />
          </span>
          <span>{status(pending)}</span>
          <span className="secs">{seconds} s</span>
        </div>
      )}
    </article>
  );
}
