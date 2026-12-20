export type Tone = "green" | "yellow" | "red";

export function StatusList({ title, items, tone }: { title: string; items: string[]; tone: Tone }) {
  if (items.length === 0) return null;
  return (
    <div className={`badge ${tone}`}>
      <strong>{title}</strong>
      <ul>
        {items.map((item, i) => (
          <li key={`${i}-${item}`}>{item}</li>
        ))}
      </ul>
    </div>
  );
}
