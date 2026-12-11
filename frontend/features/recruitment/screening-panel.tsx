"use client";

import { AlertTriangle, Info, Sparkles } from "lucide-react";

import { ErrorState } from "@/components/common/states";
import { FormError } from "@/components/forms/form-field";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { timeAgo } from "@/lib/utils";
import { useGenerateScreening, useScreening } from "@/services/queries";
import type { ScreeningContent, ScreeningEvidence, ScreeningOverview, ScreeningSummary } from "@/types/api";

const EVIDENCE: Record<ScreeningEvidence, { label: string; variant: "success" | "warning" | "muted" | "outline" }> = {
  shown: { label: "Shown", variant: "success" },
  partly_shown: { label: "Partly shown", variant: "warning" },
  not_shown: { label: "Not shown", variant: "muted" },
  unclear: { label: "Unclear", variant: "outline" },
};

/** An AI reading aid for one application. It never decides: no score, no ranking, no
 *  recommendation, and it can't move the application. */
export function ScreeningPanel({ appId }: { appId: string }) {
  const q = useScreening(appId);
  const gen = useGenerateScreening();
  if (q.isLoading) return <Skeleton className="h-24" />;
  if (q.isError) return <ErrorState message={q.error.message} onRetry={() => q.refetch()} />;
  const view = q.data!;
  const latest = view.summaries[0];
  const blocker = reasonUnavailable(view);
  if (!latest && !view.can_generate) return null;

  return (
    <section className="rounded-lg border p-3" aria-labelledby="screening-title">
      <div className="flex items-center justify-between gap-2">
        <h3 id="screening-title" className="flex items-center gap-1.5 text-sm font-semibold">
          <Sparkles className="text-primary size-4" /> AI screening summary
        </h3>
        <Badge variant="muted">Advisory</Badge>
      </div>
      <p className="text-muted-foreground mt-1 text-xs">
        A reading aid, not a decision. It never sees the candidate&apos;s name or contact details, gives no score
        or recommendation, and can&apos;t move this application. Check it against the application.
      </p>

      {latest && <Summary s={latest} />}

      {view.can_generate && (
        blocker ? (
          <p className="text-muted-foreground mt-3 flex gap-1.5 text-xs"><Info className="mt-0.5 size-3.5 shrink-0" />{blocker}</p>
        ) : (
          <div className="mt-3 space-y-2">
            <FormError message={gen.error?.message} />
            <Button size="sm" variant={latest ? "outline" : "default"} disabled={gen.isPending} onClick={() => gen.mutate(appId)}>
              <Sparkles /> {gen.isPending ? "Reading the application…" : latest ? "Summarise again" : "Summarise application"}
            </Button>
          </div>
        )
      )}
    </section>
  );
}

function reasonUnavailable(v: ScreeningOverview): string | null {
  if (!v.configured) return "AI summaries need an AI provider key on the server (RAYHR_AI_API_KEY). Nothing is simulated without one.";
  if (!v.enabled) return "AI features are switched off for your organisation. An admin can switch them on under AI Agents → Settings.";
  if (!v.has_information) return "There's nothing about the candidate to summarise yet. Add a profile summary or a note first.";
  return null;
}

function Summary({ s }: { s: ScreeningSummary }) {
  const by = `${s.requested_by ?? "Someone"} · ${timeAgo(s.created_at)}${s.model ? ` · ${s.model}` : ""}`;
  if (s.status !== "completed" || !s.content) {
    return (
      <div className="mt-3 space-y-1">
        <p className="border-warning/40 bg-warning/10 flex gap-2 rounded-md border px-3 py-2 text-sm">
          <AlertTriangle className="mt-0.5 size-4 shrink-0" />
          <span>{s.status === "running" ? "This summary didn't finish." : s.error}</span>
        </p>
        <p className="text-muted-foreground text-xs">Requested by {by}</p>
      </div>
    );
  }
  return (
    <div className="mt-3 space-y-3">
      {s.out_of_date && (
        <p className="flex items-start gap-2 text-xs"><Badge variant="warning" className="shrink-0">Out of date</Badge> The vacancy or the candidate&apos;s information has changed since this was written.</p>
      )}
      <Content c={s.content} />
      <p className="text-muted-foreground text-xs">Written by AI for {by}</p>
    </div>
  );
}

function Content({ c }: { c: ScreeningContent }) {
  return (
    <>
      <p className="text-sm">{c.overview}</p>
      {c.requirements.length > 0 && (
        <div>
          <h4 className="text-muted-foreground mb-1.5 text-xs font-medium tracking-wide uppercase">Against the requirements</h4>
          <ul className="space-y-2">
            {c.requirements.map((r, i) => (
              <li key={i} className="text-sm">
                <div className="flex items-start justify-between gap-2">
                  <span className="font-medium">{r.requirement}</span>
                  <Badge variant={EVIDENCE[r.evidence].variant} className="shrink-0">{EVIDENCE[r.evidence].label}</Badge>
                </div>
                <p className="text-muted-foreground">{r.detail}</p>
              </li>
            ))}
          </ul>
        </div>
      )}
      <List title="Relevant experience" items={c.relevant_experience} />
      <List title="Not stated" items={c.missing_information} />
      <List title="Questions to explore" items={c.questions_to_explore} />
    </>
  );
}

function List({ title, items }: { title: string; items: string[] }) {
  if (!items.length) return null;
  return (
    <div>
      <h4 className="text-muted-foreground mb-1 text-xs font-medium tracking-wide uppercase">{title}</h4>
      <ul className="list-disc space-y-0.5 pl-5 text-sm">{items.map((x, i) => <li key={i}>{x}</li>)}</ul>
    </div>
  );
}
