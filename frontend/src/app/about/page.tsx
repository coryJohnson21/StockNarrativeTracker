import Link from "next/link";
import type { Metadata } from "next";
import { BacktestEvidence, SourceEvidence, StoryEvidence } from "@/components/about/Evidence";

export const metadata: Metadata = {
  title: "About — Murmur",
  description: "Murmur doesn't just summarise the chatter. It measures whether the chatter moves the stock.",
};

export default function AboutPage() {
  return (
    <div className="mx-auto max-w-4xl space-y-10 py-4">
      <header>
        <h1 className="text-3xl font-semibold leading-tight tracking-tight text-balance sm:text-4xl">
          We measure whether chatter moves the stock.
        </h1>
        <p className="mt-4 max-w-[62ch] text-[15px] leading-relaxed text-muted-foreground">
          Plenty of tools will summarise what the market is saying. Murmur also keeps score: every momentum reading,
          every buy or sell call and every spreading story is checked against what the price did next. The results
          below are live, and they are shown whether or not they flatter us.
        </p>
      </header>

      <BacktestEvidence />
      <SourceEvidence />
      <StoryEvidence />

      <footer className="flex flex-col gap-3 border-t border-border pt-6 text-sm text-muted-foreground sm:flex-row sm:items-start sm:justify-between">
        <p className="max-w-[60ch] text-xs leading-relaxed">
          Murmur is a research tool. Nothing here is investment advice, and past results do not predict future returns.
        </p>
        <Link href="/research" className="shrink-0 text-primary hover:underline">
          Full research page →
        </Link>
      </footer>
    </div>
  );
}
