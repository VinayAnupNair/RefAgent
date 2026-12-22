import type { ReactNode } from "react";

const bold = (text: string): ReactNode[] =>
  text.split(/\*\*(.+?)\*\*/).map((part, i) => (i % 2 ? <strong key={i}>{part}</strong> : part));

/** Shows the agent's closing note, which uses simple markdown: paragraphs, bullets and bold. */
export default function Prose({ text }: { text: string }) {
  return (
    <div className="prose">
      {text.split("\n").filter((line) => line.trim()).map((line, i) => {
        const bullet = line.match(/^\s*[-*]\s+(.*)/);
        return <p key={i} className={bullet ? "bullet" : undefined}>{bold(bullet ? bullet[1] : line)}</p>;
      })}
    </div>
  );
}
