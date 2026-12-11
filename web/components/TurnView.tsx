import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";

import { DevDetails } from "@/components/DevDetails";
import type { Turn } from "@/lib/api";
import { citeTags, sectionLabel } from "@/lib/citations";

/** One question and its answer in the middle panel. */
export function TurnView(props: { n: number; turn: Turn; focused: boolean; onSources: () => void }) {
  const { n, turn, focused, onSources } = props;
  const cited = turn.sources.filter((s) => s.cited).length;
  return (
    <article id={`q${n}`} className={focused ? "turn focus" : "turn"}>
      <span className="n">{n}</span>
      <h3>{turn.question}</h3>
      {turn.standalone_question && (
        <p className="caption">
          Searched as: <em>{turn.standalone_question}</em>
        </p>
      )}
      <div className="answer">
        <Markdown remarkPlugins={[remarkGfm]}>{citeTags(turn.answer)}</Markdown>
      </div>
      <div className="foot">
        {turn.unsupported_citations.length > 0 ? (
          <span className="warn">
            ⚠ cites {sectionLabel(turn.unsupported_citations)}, which was not among the retrieved text. Treat
            that part with care.
          </span>
        ) : (
          turn.citations.length > 0 && <span><span className="ok">✓</span> citations found in the sources</span>
        )}
        {turn.sources.length > 0 && (
          <>
            <span>
              {turn.sources.length} excerpts · {cited} cited
            </span>
            <button className={focused ? "primary" : ""} onClick={onSources} title="Show this answer's sources.">
              Sources
            </button>
          </>
        )}
      </div>
      {turn.debug && <DevDetails debug={turn.debug} />}
    </article>
  );
}
