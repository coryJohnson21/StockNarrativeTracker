import Link from "next/link";
import { ExternalLink } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { formatLargeNumber } from "@/lib/utils";
import type { StockFiling } from "@/types";

function filingPeriodLabel(f: StockFiling): string {
  if (f.period) return f.period;
  if (f.published_at) return new Date(f.published_at).toLocaleDateString("en-US", { month: "short", year: "numeric" });
  return f.type;
}

function filingSnippet(f: StockFiling): string | undefined {
  if (f.teaser) return f.teaser;
  return f.summary?.split(/(?<=[.!?])\s/)[0];
}

function pctLabel(pct?: number): string | undefined {
  if (pct === undefined || pct === null) return undefined;
  return `${pct >= 0 ? "+" : ""}${pct.toFixed(1)}%`;
}

const GUIDANCE_VARIANT: Record<string, "bullish" | "bearish" | "neutral" | "secondary"> = {
  raised: "bullish",
  lowered: "bearish",
  maintained: "neutral",
  initiated: "secondary",
};

function Change({ pct, label }: { pct?: number; label: string }) {
  if (pct == null) return null;
  return (
    <span className={pct >= 0 ? "text-green-400" : "text-red-400"}>
      {pctLabel(pct)} {label}
    </span>
  );
}

/** One 10-Q/10-K/8-K: headline linking to the document on EDGAR, headline
 *  metrics, callouts, and the AI summary. `ticker`/`company` add a line naming
 *  whose filing it is, for lists that span companies. */
export function FilingEntry({
  filing: f,
  ticker,
  company,
}: {
  filing: StockFiling;
  ticker?: string | null;
  company?: string | null;
}) {
  const snippet = filingSnippet(f);
  return (
    <>
      {ticker && (
        <p className="text-xs mb-1 pl-[22px]">
          <Link href={`/stocks/${ticker}`} className="font-semibold text-primary hover:underline">
            {ticker}
          </Link>
          {company && <span className="text-muted-foreground"> · {company}</span>}
        </p>
      )}
      <a
        href={f.url}
        target="_blank"
        rel="noopener noreferrer"
        className="group flex items-start gap-2 hover:underline"
      >
        <ExternalLink className="h-3.5 w-3.5 shrink-0 mt-0.5 text-muted-foreground group-hover:text-foreground" />
        <span className="text-sm font-semibold text-foreground leading-snug">
          {filingPeriodLabel(f)}
          {snippet && <>: {snippet}</>}
        </span>
      </a>
      <p className="text-[11px] text-muted-foreground mt-0.5 pl-[22px]">
        {f.type}
        {f.published_at ? ` · ${new Date(f.published_at).toLocaleDateString()}` : ""}
      </p>
      {(f.revenue != null || f.eps != null || f.guidance_direction) && (
        <div className="flex flex-wrap items-start gap-x-6 gap-y-1.5 mt-2 pl-[22px] text-xs">
          {f.revenue != null && (
            <div className="flex items-start gap-1.5">
              <span>
                <span className="text-muted-foreground">Revenue </span>
                <span className="font-medium text-foreground">${formatLargeNumber(f.revenue)}</span>
              </span>
              {(f.revenue_yoy_pct != null || f.revenue_qoq_pct != null) && (
                <div className="flex flex-col leading-tight">
                  <Change pct={f.revenue_yoy_pct} label="YoY" />
                  <Change pct={f.revenue_qoq_pct} label="QoQ" />
                </div>
              )}
            </div>
          )}
          {f.eps != null && (
            <div className="flex items-start gap-1.5">
              <span>
                <span className="text-muted-foreground">EPS </span>
                <span className="font-medium text-foreground">${f.eps.toFixed(2)}</span>
              </span>
              {(f.eps_yoy_pct != null || f.eps_qoq_pct != null) && (
                <div className="flex flex-col leading-tight">
                  <Change pct={f.eps_yoy_pct} label="YoY" />
                  <Change pct={f.eps_qoq_pct} label="QoQ" />
                </div>
              )}
            </div>
          )}
          {f.guidance_direction && (
            <Badge variant={GUIDANCE_VARIANT[f.guidance_direction]} className="capitalize">
              Guidance {f.guidance_direction}
            </Badge>
          )}
        </div>
      )}
      {f.capital_returns && (
        <p className="text-[11px] text-muted-foreground mt-1.5 pl-[22px]">
          <span className="text-foreground font-medium">Capital returns — </span>
          {f.capital_returns}
        </p>
      )}
      {f.strategic_actions && (
        <p className="text-[11px] text-muted-foreground mt-1 pl-[22px]">
          <span className="text-foreground font-medium">Strategic — </span>
          {f.strategic_actions}
        </p>
      )}
      {(f.filing_summary || f.summary) && (
        <p className="text-xs text-muted-foreground leading-relaxed mt-1.5 pl-[22px]">
          {f.filing_summary || f.summary}
        </p>
      )}
    </>
  );
}
