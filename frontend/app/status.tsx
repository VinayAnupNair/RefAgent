/** A small coloured dot with a muted word: the only way status is shown. */
export default function Status({ label, tone }: { label: string; tone: string }) {
  return <span className="status"><i className={`dot ${tone}`} />{label}</span>;
}
