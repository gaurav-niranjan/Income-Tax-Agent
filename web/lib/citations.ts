// Answers cite like "[Section 202(1)]" or "[Sections 93 and 94; Schedule I]" (prompts.py).
const CITATION_RE = /\[[^\]]*(?:Section|Schedule)[^\]]*\]/g;

/** Show each citation as a small tag "§202(1)": inline code, styled by the CSS. */
export const citeTags = (answer: string) =>
  answer.replace(
    CITATION_RE,
    (m) => "`" + m.slice(1, -1).replaceAll("Sections ", "§§").replaceAll("Section ", "§") + "`",
  );

/** "Section 202, Schedule I". */
export const sectionLabel = (sections: string[]) =>
  sections.map((s) => (s.startsWith("Schedule") ? s : `Section ${s}`)).join(", ");

/** The short form in the table of contents: "s. 6, Sch. I". */
export const shortCitations = (citations: string[]) =>
  citations.map((c) => (c.startsWith("Schedule") ? c.replace("Schedule", "Sch.") : `s. ${c}`)).join(", ");
