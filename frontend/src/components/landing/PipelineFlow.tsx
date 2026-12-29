import { AudioLines, FileText, Receipt } from "lucide-react";
import { MurmurMark } from "@/components/brand/MurmurMark";
import { formatDay } from "@/lib/stories";
import { STORIES } from "./data";
import { ExcessBadge } from "./ExcessBadge";

/** Desktop geometry in px. The connector SVGs are drawn at this exact size, never
 *  scaled, so each path meets the middle of the card it belongs to. */
const H = 440;
const GAP_W = 112;

function Bars() {
  return (
    <span className="flex h-4 items-center gap-[3px]" aria-hidden="true">
      {[0.5, 0.9, 0.6, 1, 0.45, 0.8, 0.55].map((h, i) => (
        <span
          key={i}
          className="w-[2px] origin-center animate-audio-bar bg-primary motion-reduce:animate-none"
          style={{ height: `${h * 100}%`, animationDelay: `${i * -0.23}s` }}
        />
      ))}
    </span>
  );
}

const INPUTS = [
  { icon: <FileText className="h-4 w-4" />, label: "SEC filings", detail: "10-K, 10-Q, 8-K and Form 4" },
  { icon: <Receipt className="h-4 w-4" />, label: "Earnings releases", detail: "Filed with the SEC as 8-Ks" },
  { icon: <AudioLines className="h-4 w-4" />, label: "Podcasts and video", detail: "Transcribed on arrival", extra: <Bars /> },
  { icon: <span className="block w-4 text-center font-mono text-[14px] leading-none">X</span>, label: "X posts", detail: "Tracked accounts and searches" },
];

const OUTPUTS = ["AAPL", "ORCL", "PLTR"].map((t) => STORIES.find((s) => s.ticker === t)!);

function Connector({ count, side }: { count: number; side: "in" | "out" }) {
  return (
    <svg width={GAP_W} height={H} viewBox={`0 0 ${GAP_W} ${H}`} fill="none" aria-hidden="true" className="hidden lg:block">
      {Array.from({ length: count }, (_, i) => {
        const y = ((i + 0.5) / count) * H;
        const [from, to] = side === "in" ? [y, H / 2] : [H / 2, y];
        const d = `M0,${from} C${GAP_W / 2},${from} ${GAP_W / 2},${to} ${GAP_W},${to}`;
        // Spread evenly over the 6s loop so something is always moving.
        const delay = `${(i / count) * -6}s`;
        return (
          <g key={i}>
            <path d={d} stroke="hsl(var(--primary))" strokeOpacity={0.22} />
            <g className="animate-flow motion-reduce:hidden" style={{ offsetPath: `path("${d}")`, animationDelay: delay }}>
              <circle r={7} fill="hsl(var(--primary))" fillOpacity={0.18} />
              <circle r={2.5} fill="hsl(var(--primary))" />
            </g>
          </g>
        );
      })}
    </svg>
  );
}

function VerticalConnector() {
  return (
    <div className="relative mx-auto h-12 w-px overflow-hidden bg-border lg:hidden" aria-hidden="true">
      <span className="absolute inset-x-0 top-0 h-4 animate-flow-down bg-primary motion-reduce:hidden" />
    </div>
  );
}

export function PipelineFlow() {
  return (
    <div className="lg:grid lg:grid-cols-[minmax(0,1fr)_112px_208px_112px_minmax(0,1.2fr)] lg:items-center">
      <ul className="grid gap-3 sm:grid-cols-2 lg:h-[440px] lg:grid-cols-1 lg:grid-rows-4 lg:gap-0">
        {INPUTS.map((s) => (
          <li key={s.label} className="flex items-center lg:py-2">
            <div className="flex w-full items-center gap-3 rounded-md border border-border bg-card p-4">
              <span className="shrink-0 text-muted-foreground">{s.icon}</span>
              <div className="min-w-0 flex-1">
                <p className="text-[14px] font-medium">{s.label}</p>
                <p className="mt-0.5 text-[12px] text-muted-foreground">{s.detail}</p>
              </div>
              {s.extra}
            </div>
          </li>
        ))}
      </ul>

      <Connector count={INPUTS.length} side="in" />
      <VerticalConnector />

      <div className="rounded-md border border-primary/40 bg-card p-5">
        <div className="flex items-center gap-2">
          <MurmurMark size={22} />
          <h3 className="text-[15px] font-semibold">Murmur engine</h3>
        </div>
        <ol className="mt-4 space-y-2.5 text-[13px] leading-snug text-muted-foreground">
          <li>Finds the tickers and themes in each source</li>
          <li>Reads the sentiment and what&apos;s new</li>
          <li>Groups matching mentions into one story</li>
          <li>Tracks the price against SPY</li>
        </ol>
      </div>

      <Connector count={OUTPUTS.length} side="out" />
      <VerticalConnector />

      <ul className="grid gap-3 lg:h-[440px] lg:grid-rows-3 lg:gap-0">
        {OUTPUTS.map((s) => (
          <li key={s.ticker} className="flex items-center lg:py-2">
            <div className="w-full rounded-md border border-border bg-card p-4">
              <div className="flex items-baseline justify-between gap-3">
                <span className="font-mono text-[13px] font-semibold">{s.ticker}</span>
                <ExcessBadge value={s.excess} />
              </div>
              <p className="mt-1.5 text-[14px] leading-snug">{s.headline}</p>
              <p className="mt-1.5 text-[12px] text-muted-foreground">
                {formatDay(s.date)} · {s.outlets} sources
              </p>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}
