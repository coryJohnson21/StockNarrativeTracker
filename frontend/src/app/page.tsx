import Link from "next/link";
import type { Metadata } from "next";
import { MurmurLogo } from "@/components/brand/MurmurLogo";
import { MurmurMark } from "@/components/brand/MurmurMark";
import { EarlyAccessForm } from "@/components/landing/EarlyAccessForm";
import { NarrativePriceChart } from "@/components/landing/NarrativePriceChart";
import { PipelineFlow } from "@/components/landing/PipelineFlow";
import { StoryMarquee } from "@/components/landing/StoryMarquee";

export const metadata: Metadata = {
  title: "Murmur — Hear what the market is saying. See if it mattered.",
  description:
    "Murmur ingests SEC filings, earnings releases, podcasts and X to surface breaking investment narratives, then tracks what happened next against SPY.",
};

/** Figures quoted on the page. Hard-coded rather than fetched: this is a public
 *  marketing page that must render instantly and identically for everyone, and a
 *  live count would make the page jump on load and break when the API is down.
 *  They are real values from the running instance (sources excludes Reddit, which the
 *  app hides) -- update them when they drift. */
const CORPUS = {
  sources: "3,248",
  tickers: "1,587",
  themes: "211",
};

/** The product's five narrative stages, weakest to strongest. This ordering is
 *  the page's structural device: the stage rail below is a real sequence a stock
 *  moves through, not decorative numbering. */
const STAGES = [
  { name: "Fading", color: "var(--stage-fading)", blurb: "Coverage is drying up." },
  { name: "Emerging", color: "var(--stage-emerging)", blurb: "First mentions appear." },
  { name: "Building", color: "var(--stage-building)", blurb: "Attention is accumulating." },
  { name: "Mixed", color: "var(--stage-mixed)", blurb: "The story splits." },
  { name: "Positive", color: "var(--stage-positive)", blurb: "Consensus forms." },
];

const SOURCES = [
  { label: "SEC filings", detail: "10-K · 10-Q · 8-K · Form 4" },
  { label: "Earnings releases", detail: "Filed with the SEC as 8-Ks" },
  { label: "Financial media", detail: "CNBC, Bloomberg, YouTube" },
  { label: "Podcasts", detail: "Transcribed on ingest" },
  { label: "X", detail: "Tracked accounts and searches" },
  { label: "News", detail: "Wires and trade press" },
];

const NAV_LINK = "hidden text-[13px] text-muted-foreground transition-colors hover:text-foreground md:block";

export default function LandingPage() {
  return (
    <div className="min-h-screen bg-[#0b0b0c] text-[#e8e6e3]">
      {/* Marketing header. Deliberately not the app's Navbar: a visitor has no
          use for Watchlist or Insiders until they are inside the product. */}
      <header className="sticky top-0 z-50 border-b border-white/[0.07] bg-[#0b0b0c]/70 backdrop-blur-md">
        <div className="mx-auto flex h-14 max-w-[1120px] items-center gap-6 px-6">
          <Link href="/" className="logo-link flex items-center">
            <MurmurLogo markSize={20} />
          </Link>
          <nav className="ml-auto flex items-center gap-5">
            <a href="#how" className={NAV_LINK}>How it works</a>
            <Link href="/about" className={NAV_LINK}>Backtesting</Link>
            <Link href="/research" className={NAV_LINK}>Methodology</Link>
            <Link
              href="/dashboard"
              className="whitespace-nowrap text-[13px] text-muted-foreground transition-colors hover:text-foreground"
            >
              Open app
            </Link>
            <a
              href="#early-access"
              className="whitespace-nowrap rounded-sm bg-[#e8e6e3] px-3 py-1.5 text-[13px] font-medium text-[#0b0b0c] transition-colors hover:bg-white"
            >
              <span className="sm:hidden">Early access</span>
              <span className="hidden sm:inline">Request early access</span>
            </a>
          </nav>
        </div>
      </header>

      <section className="relative overflow-hidden border-b border-[#1c1c1f]">
        <div
          aria-hidden="true"
          className="pointer-events-none absolute -top-24 left-0 h-[680px] w-[900px] max-w-full bg-[radial-gradient(closest-side,hsl(var(--primary)/0.11),transparent)]"
        />
        <div className="relative mx-auto grid max-w-[1120px] gap-12 px-6 py-14 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.05fr)] lg:items-center lg:py-20">
          <div>
            <h1 className="text-[36px] font-semibold leading-[1.1] tracking-[-0.02em] text-balance sm:text-[46px]">
              Hear what the market is saying. See if it mattered.
            </h1>
            <p className="mt-5 max-w-[48ch] text-[16px] leading-[1.6] text-[#a9a7a3]">
              Murmur ingests SEC filings, earnings releases, podcasts and X to surface breaking investment
              narratives, then tracks what happened next against SPY.
            </p>
            <div className="mt-8">
              <EarlyAccessForm />
            </div>
          </div>
          <NarrativePriceChart />
        </div>
      </section>

      <StoryMarquee />

      <section id="how" className="scroll-mt-14 border-b border-[#1c1c1f]">
        <div className="mx-auto max-w-[1120px] px-6 py-16">
          <h2 className="text-[26px] font-semibold leading-[1.25] tracking-[-0.015em] text-balance sm:text-[30px]">
            How Murmur works
          </h2>
          <p className="mt-4 max-w-[62ch] text-[15px] leading-[1.65] text-[#a9a7a3]">
            Filings, earnings releases, podcasts and posts go in. Out come stories, each with its sources and what the stock did next.
          </p>
          <div className="mt-10">
            <PipelineFlow />
          </div>
        </div>
      </section>

      {/* The differentiator. No results quoted here: they move daily and this page
          is static, so it links to /about, which reads them live. */}
      <section className="border-b border-border">
        <div className="mx-auto max-w-[1120px] px-6 py-16">
          <div className="max-w-[62ch]">
            <h2 className="text-[26px] font-semibold leading-[1.25] tracking-[-0.015em] text-balance sm:text-[30px]">
              We measure whether chatter moves the stock.
            </h2>
            <p className="mt-4 text-[15px] leading-[1.65] text-muted-foreground">
              A summary tells you what was said. Murmur also checks what happened next: whether high-scoring stocks
              went on to beat SPY, which sources&apos; calls held up, and how the price moved after a story broke. The
              results are open, including the ones that don&apos;t go our way.
            </p>
            <Link href="/about" className="mt-6 inline-block text-[14px] font-medium text-primary hover:underline">
              See the evidence →
            </Link>
          </div>
        </div>
      </section>

      {/* The stage rail: the product's own vocabulary, and a real ordering. */}
      <section className="border-b border-[#1c1c1f]">
        <div className="mx-auto max-w-[1120px] px-6 py-16">
          <div className="max-w-[62ch]">
            <h2 className="text-[26px] font-semibold leading-[1.25] tracking-[-0.015em] text-balance sm:text-[30px]">
              Every stock sits somewhere on the arc.
            </h2>
            <p className="mt-4 text-[15px] leading-[1.65] text-[#a9a7a3]">
              A narrative has a shape. Murmur places each ticker on it and records the date
              it moved, so you can see a story forming rather than guessing from a price.
            </p>
          </div>

          <ol className="mt-10 grid gap-px overflow-hidden rounded-md border border-[#1c1c1f] bg-[#1c1c1f] sm:grid-cols-5">
            {STAGES.map((s) => (
              <li key={s.name} className="bg-[#0e0e10] p-5">
                <div className="flex items-center gap-2">
                  <span
                    aria-hidden="true"
                    className="h-2 w-2 shrink-0 rounded-full"
                    style={{ background: s.color }}
                  />
                  <span className="text-[14px] font-medium" style={{ color: s.color }}>
                    {s.name}
                  </span>
                </div>
                <p className="mt-2 text-[12.5px] leading-[1.5] text-[#8a8a90]">{s.blurb}</p>
              </li>
            ))}
          </ol>
        </div>
      </section>

      {/* Sources. Concrete and checkable, not a vague "millions of data points". */}
      <section id="sources" className="scroll-mt-16 border-b border-[#1c1c1f]">
        <div className="mx-auto max-w-[1120px] px-6 py-16">
          <div className="max-w-[62ch]">
            <h2 className="text-[26px] font-semibold leading-[1.25] tracking-[-0.015em] text-balance sm:text-[30px]">
              Primary documents, not aggregated headlines.
            </h2>
          </div>

          <div className="mt-8 grid gap-px overflow-hidden rounded-md border border-[#1c1c1f] bg-[#1c1c1f] sm:grid-cols-2 lg:grid-cols-3">
            {SOURCES.map((s) => (
              <div key={s.label} className="bg-[#0e0e10] p-5">
                <div className="text-[14px] font-medium text-[#e8e6e3]">{s.label}</div>
                <div className="mt-1 font-mono text-[11.5px] text-[#6f6f75]">{s.detail}</div>
              </div>
            ))}
          </div>
          <dl className="mt-10 flex flex-wrap gap-x-10 gap-y-4">
            {[
              { v: CORPUS.sources, k: "sources ingested" },
              { v: CORPUS.tickers, k: "tickers tracked" },
              { v: CORPUS.themes, k: "themes followed" },
            ].map(({ v, k }) => (
              <div key={k} className="flex flex-col-reverse">
                <dt className="mt-0.5 text-[12px] text-muted-foreground">{k}</dt>
                <dd className="font-mono text-[20px] tabular-nums text-[#e8e6e3]">{v}</dd>
              </div>
            ))}
          </dl>
        </div>
      </section>

      <section id="early-access" className="scroll-mt-14 border-b border-[#1c1c1f]">
        <div className="mx-auto flex max-w-[1120px] flex-col gap-6 px-6 py-16 lg:flex-row lg:items-center lg:justify-between">
          <div>
            <h2 className="text-[24px] font-semibold tracking-[-0.015em] text-balance sm:text-[28px]">
              Request early access
            </h2>
            <p className="mt-2 text-[14px] text-[#a9a7a3]">Leave your email and we&apos;ll let you know when there&apos;s a spot.</p>
          </div>
          <EarlyAccessForm />
        </div>
      </section>

      <footer className="mx-auto flex max-w-[1120px] flex-col gap-4 px-6 py-10 sm:flex-row sm:items-center sm:justify-between">
        <div className="flex items-center gap-2 text-[#6f6f75]">
          <MurmurMark size={16} />
          <span className="font-mono text-[12px]">murmur</span>
        </div>
        <p className="max-w-[60ch] text-[11.5px] leading-[1.5] text-[#6f6f75]">
          Murmur is a research tool. Nothing here is investment advice, and narrative
          momentum is not a prediction of price.
        </p>
      </footer>
    </div>
  );
}
