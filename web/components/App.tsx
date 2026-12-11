"use client";

import { useEffect, useRef, useState } from "react";

import { Sources } from "@/components/Sources";
import { TurnView } from "@/components/TurnView";
import { ask, getChat, getConfig, type Config, type Mode, type Search, type Turn } from "@/lib/api";
import { shortCitations } from "@/lib/citations";

// Layout ("Workbench"): left, this chat's questions; middle, every turn with the input at the
// end; right, the search settings and the sources of ONE answer, the focused one.

const THREAD_KEY = "income-tax-act-thread";
const MODE_LABELS: Record<Mode, string> = { dense: "Meaning", hybrid: "+ Keywords", bm25: "Keywords" };
const EXAMPLES = [
  "What are the income tax rates under the new regime?",
  "How many days must I stay in India to count as a resident?",
  "What is the GST rate on restaurant food?",
];
const DISCLAIMER =
  "AI-written from the Act. It can be wrong or incomplete. Check the sources, or ask a tax " +
  "professional. Don't type personal details: questions go to the DeepSeek API.";
const TOGGLES = [
  ["neighbours", "Include surrounding text",
    "Also give the AI the text just before and after each match, from the same section. " +
    "Helps with tables that are split across excerpts."],
  ["expand", "Rewrite my question for search",
    "The AI also searches with versions of your question in the Act's own wording, e.g. '12 lakh' " +
    "becomes 'Rs. 1200000' and 'TDS' becomes 'tax deducted at source'."],
  ["rerank", "Rerank results",
    "A second, more careful model reads your question next to each search result and puts the best " +
    "matches first. In our tests the right section came first for 23 of 23 questions, against 18 of " +
    "23 without it. On this demo's low-cost server that takes about 15–20 seconds; on a fast " +
    "computer, about 2."],
] as const;
// Shown, not only on hover: why answers are slow with reranking on.
const RERANK_NOTE =
  "Better answers, slower replies. This demo runs on a budget server to stay free, and the extra " +
  "model that rereads every match takes 15–20 seconds there. Switch off if you'd rather have a " +
  "quick answer.";

/** The chat's id, kept in the browser so a reload finds the chat again. */
function storedThread(): string {
  const id = localStorage.getItem(THREAD_KEY) ?? crypto.randomUUID();
  localStorage.setItem(THREAD_KEY, id);
  return id;
}

export default function App() {
  const [threadId, setThreadId] = useState(storedThread);
  const [config, setConfig] = useState<Config | null>(null);
  const [search, setSearch] = useState<Search | null>(null); // for the next question
  const [left, setLeft] = useState<number | null>(null); // questions left; null = no limit
  const [turns, setTurns] = useState<Turn[] | null>(null); // null until the chat has loaded
  const [picked, setPicked] = useState<number | null>(null); // whose sources to show; null = the latest
  const [pending, setPending] = useState<string | null>(null); // the question being answered
  const [error, setError] = useState<string | null>(null);
  const [text, setText] = useState("");
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => {
    getConfig()
      .then((c) => {
        setConfig(c);
        setSearch(c.defaults);
        setLeft(c.limits.questions_left);
      })
      .catch((e: Error) => setError(`The app could not start: ${e.message}`));
  }, []);

  useEffect(() => {
    getChat(threadId)
      .then(setTurns)
      .catch((e: Error) => setError(e.message));
  }, [threadId]);

  // Keep the newest turn (or the question being answered) in view.
  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" }); // newer browsers return a Promise: don't pass it to React
  }, [turns, pending]);

  const done = turns ?? [];
  const focused = picked ?? (done.length ? done.length - 1 : null);
  const blocked = left !== null && left <= 0;
  const ready = config && search && turns && !pending && !blocked;

  async function send(question: string) {
    question = question.trim();
    if (!question || !ready) return;
    setPending(question);
    setError(null);
    setText("");
    try {
      const turn = await ask({ ...search, question, thread_id: threadId });
      setTurns([...done, turn]);
      setPicked(null); // a new answer becomes the focused one
      if (turn.questions_left !== undefined) setLeft(turn.questions_left);
    } catch (e) {
      setError((e as Error).message);
      setText(question); // give the question back, to send again
    } finally {
      setPending(null);
    }
  }

  function newChat() {
    const id = crypto.randomUUID();
    localStorage.setItem(THREAD_KEY, id);
    setThreadId(id);
    setTurns(null);
    setPicked(null);
    setError(null);
  }

  return (
    <div className="page">
      <header className="top">
        <div>
          <h1>
            Income-tax Act <span className="yr">2025</span> · Q&amp;A
          </h1>
          <p>
            Ask in plain English. Answers come only from the Act, as amended by the Finance Act, 2026, and cite
            the sections they use.
          </p>
        </div>
        <small>Not tax advice</small>
      </header>

      <main className="cols">
        <aside className="panel">
          <div className="lab">
            <span>This chat</span>
            <span>{done.length}</span>
          </div>
          {done.length > 0 ? (
            <nav className="toc">
              {done.map((t, i) => (
                <a key={i} href={`#q${i + 1}`} className={i === focused ? "focus" : ""} onClick={() => setPicked(i)}>
                  <span>{t.question}</span>
                  <small className={t.refused ? "no" : ""}>
                    {t.refused ? "not found in the Act" : shortCitations(t.citations) || "no citations"}
                  </small>
                </a>
              ))}
            </nav>
          ) : (
            <>
              <p className="caption">Your questions will be listed here.</p>
              <div className="lab">Try</div>
              <div className="examples">
                {EXAMPLES.map((q) => (
                  <button key={q} disabled={!ready} onClick={() => send(q)}>
                    {q}
                  </button>
                ))}
              </div>
            </>
          )}
          <hr />
          {config &&
            (left === null ? (
              <p className="caption">Dev mode: no question limit · model {config.model}</p>
            ) : (
              <>
                <div className="lab">Questions left</div>
                <div className="bar">
                  {Array.from({ length: config.limits.per_visitor }, (_, k) => (
                    <i key={k} className={k < left ? "" : "u"} />
                  ))}
                </div>
                <p className="caption">
                  {Math.max(left, 0)} of {config.limits.per_visitor} per {config.limits.window_hours} hours · model{" "}
                  {config.model}
                </p>
              </>
            ))}
          <button className="new" onClick={newChat} disabled={!!pending || done.length === 0}>
            New chat
          </button>
        </aside>

        <section className="panel mid">
          <div className="flow">
            {done.map((t, i) => (
              <TurnView key={i} n={i + 1} turn={t} focused={i === focused} onSources={() => setPicked(i)} />
            ))}
            {pending && (
              <article className="turn">
                <span className="n">{done.length + 1}</span>
                <h3>{pending}</h3>
                <p className="caption loading">
                  Searching the Act and writing an answer
                  {search?.rerank && " (reranking is on: allow 15–20 seconds more)"}
                </p>
              </article>
            )}
            {!config && !error && <p className="caption loading">Loading the Act</p>}
            {config && turns && !done.length && !pending && (
              <p className="caption">Ask a question about the Income-tax Act, 2025. The answer cites the sections it uses.</p>
            )}
            {error && <p className="error">{error}</p>}
            <div ref={end} />
          </div>
          {search?.rerank && !blocked && (
            <p className="caption slow">
              Reranking is on, so answers take 15–20 seconds longer: this free demo runs on a budget
              server. Switch it off under Search setup for quicker replies.
            </p>
          )}
          <p className="caption">{DISCLAIMER}</p>
          <form
            className="ask"
            onSubmit={(e) => {
              e.preventDefault();
              send(text);
            }}
          >
            <input
              value={text}
              onChange={(e) => setText(e.target.value)}
              maxLength={500}
              disabled={!ready}
              aria-label="Your question"
              placeholder={
                blocked ? "Question limit reached"
                  : pending ? "Writing the answer..."
                  : done.length ? "Ask a follow-up, or a new question"
                  : "Ask about the Income-tax Act, 2025"
              }
            />
            <button type="submit" className="primary" disabled={!ready || !text.trim()}>
              Ask
            </button>
          </form>
          {blocked && config && (
            <p className="caption">
              This demo allows {config.limits.per_visitor} questions per {config.limits.window_hours} hours. Please
              try again later.
            </p>
          )}
        </section>

        <aside className="panel">
          <div className="lab">
            <span>Search setup</span>
            <span>next question</span>
          </div>
          {config && search && (
            <div className="setup">
              <div className="seg" role="radiogroup" aria-label="How to search the Act"
                title="'Meaning' finds text with similar meaning. 'Keywords' matches exact words and numbers. '+ Keywords' uses both.">
                {(Object.keys(MODE_LABELS) as Mode[]).map((m) => (
                  <button key={m} role="radio" aria-checked={search.mode === m} onClick={() => setSearch({ ...search, mode: m })}>
                    {MODE_LABELS[m]}
                  </button>
                ))}
              </div>
              {TOGGLES.map(([key, label, help]) => (
                <div key={key}>
                  <label className="toggle" title={help}>
                    <input type="checkbox" checked={search[key]} onChange={(e) => setSearch({ ...search, [key]: e.target.checked })} />
                    {label}
                  </label>
                  {key === "rerank" && <p className="caption note">{RERANK_NOTE}</p>}
                </div>
              ))}
              {config.indexes.length > 1 && (
                <label className="pick"
                  title="The Act is split into chunks before search. 'Fixed' cuts every 1,000 characters; 'Structured' cuts where the Act does (sections, sub-sections, table rows).">
                  How the Act is split for search
                  <select value={search.index} onChange={(e) => setSearch({ ...search, index: e.target.value })}>
                    {config.indexes.map((x) => (
                      <option key={x.name} value={x.name}>{x.label}</option>
                    ))}
                  </select>
                </label>
              )}
              <p className="caption">
                Source: Income-tax Act, 2025, as amended by the Finance Act, 2026 (incometaxindia.gov.in).
                {config.dev_mode && <><br />Thread <code>{threadId}</code></>}
              </p>
            </div>
          )}
          {focused !== null && (
            <>
              <hr />
              <Sources turns={done} focused={focused} onPick={setPicked} />
            </>
          )}
        </aside>
      </main>

      {focused !== null && config && (
        <footer className="status">
          answer <strong>{focused + 1}</strong> · search <strong>{MODE_LABELS[done[focused].search.mode]}</strong> ·
          rerank <strong>{done[focused].search.rerank ? "on" : "off"}</strong> · index{" "}
          <strong>{done[focused].index}</strong> · model <strong>{config.model}</strong>
        </footer>
      )}
    </div>
  );
}
