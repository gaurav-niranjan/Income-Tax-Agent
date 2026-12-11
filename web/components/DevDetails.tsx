import type { Debug } from "@/lib/api";

const sum = (calls: Debug["llm_calls"], key: string) => calls.reduce((n, c) => n + (c.usage?.[key] ?? 0), 0);

/** Dev mode only: timings, AI calls and their prompts, the ranked search results. Cache hits
 * cost nothing; their token counts are from the first call. */
export function DevDetails({ debug }: { debug: Debug }) {
  const calls = debug.llm_calls;
  const api = calls.filter((c) => !c.cached);
  return (
    <details className="dev">
      <summary>🛠 Dev metrics</summary>
      <p className="caption">
        {debug.total_ms.toLocaleString()} ms · {api.length} API call(s), {calls.length - api.length} cache hit(s) ·
        API tokens: {sum(api, "input").toLocaleString()} in, {sum(api, "output").toLocaleString()} out (of which{" "}
        {sum(api, "thinking").toLocaleString()} thinking)
      </p>
      <table>
        <thead>
          <tr><th>step</th><th>ms</th></tr>
        </thead>
        <tbody>
          {debug.steps.map((s, i) => (
            <tr key={i}><td>{s.step}</td><td>{s.ms.toLocaleString()}</td></tr>
          ))}
        </tbody>
      </table>
      {Object.entries(debug.errors).map(([name, error]) => (
        <p key={name} className="warn">{name}: {error}</p>
      ))}
      <table>
        <thead>
          <tr><th>rank</th><th>score</th><th>chunk</th><th>neighbour of</th></tr>
        </thead>
        <tbody>
          {debug.hits.map((h) => (
            <tr key={h.chunk_id}><td>{h.rank}</td><td>{h.score}</td><td>{h.chunk_id}</td><td>{h.neighbour_of}</td></tr>
          ))}
        </tbody>
      </table>
      {calls.map((c, i) => (
        <details key={i}>
          <summary>
            {c.step} · {c.model} · {c.ms.toLocaleString()} ms{c.cached ? " · cached" : ""}
          </summary>
          <pre>{`[system]\n${c.system}\n\n[user]\n${c.user}\n\n[reply]\n${c.reply}`}</pre>
        </details>
      ))}
    </details>
  );
}
