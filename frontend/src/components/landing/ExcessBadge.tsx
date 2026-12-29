import { directionClass, signedPct } from "@/lib/stories";

export function ExcessBadge({ value }: { value: number }) {
  return (
    <span className={`whitespace-nowrap font-mono text-[12px] tabular-nums ${directionClass(value)}`}>
      {signedPct(value)} vs SPY
    </span>
  );
}
