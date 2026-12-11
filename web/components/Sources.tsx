import { useState } from "react";

import type { Source, Turn } from "@/lib/api";
import { sectionLabel } from "@/lib/citations";

/** The sources of one answer (the focused one), split into cited and not cited. The picker
 * switches to another answer, like the "Sources" button under each answer. */
export function Sources(props: { turns: Turn[]; focused: number; onPick: (i: number) => void }) {
  const { turns, focused, onPick } = props;
  const [tab, setTab] = useState<"cited" | "other">("cited");
  const turn = turns[focused];
  const groups = { cited: turn.sources.filter((s) => s.cited), other: turn.sources.filter((s) => !s.cited) };

  return (
    <div className="sources">
      <div className="lab">
        <span>Sources</span>
        <span>question {focused + 1}</span>
      </div>
      {turns.length > 1 && (
        <select value={focused} onChange={(e) => onPick(Number(e.target.value))} aria-label="Show the sources of">
          {turns.map((t, i) => (
            <option key={i} value={i}>
              {i + 1}. {t.question}
            </option>
          ))}
        </select>
      )}
      {turn.sources.length === 0 ? (
        <p className="caption">Nothing was retrieved for this answer.</p>
      ) : (
        <>
          {turn.extra_queries.length > 0 && (
            <p className="caption">
              Also searched for: <em>{turn.extra_queries.join(" · ")}</em>
            </p>
          )}
          <div className="tabs" role="tablist">
            <button role="tab" aria-selected={tab === "cited"} onClick={() => setTab("cited")}>
              Cited · {groups.cited.length}
            </button>
            <button role="tab" aria-selected={tab === "other"} onClick={() => setTab("other")}>
              Also read · {groups.other.length}
            </button>
          </div>
          {groups[tab].length === 0 && <p className="caption">None.</p>}
          {groups[tab].map((s, i) => (
            <Card key={i} source={s} />
          ))}
        </>
      )}
    </div>
  );
}

function Card({ source: s }: { source: Source }) {
  const tags = [s.cited && "cited", s.neighbour && "added for context"].filter(Boolean).join(" · ");
  return (
    <div className="card">
      <div className="h">
        <span>{sectionLabel(s.sections)}</span>
        <span>p. {s.pages.join(", ")}</span>
      </div>
      <div className="ttl">{s.section_titles.filter(Boolean).join("; ")}</div>
      <div className="tx">{s.text}</div>
      {tags && <span className={s.cited ? "tag" : "tag ctx"}>{tags}</span>}
    </div>
  );
}
