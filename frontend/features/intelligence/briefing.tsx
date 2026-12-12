"use client";

import { useState } from "react";
import { AlertTriangle, History, Info, Sparkles } from "lucide-react";

import { ErrorState } from "@/components/common/states";
import { FormError } from "@/components/forms/form-field";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { cn, formatDate, timeAgo } from "@/lib/utils";
import { useBriefings, useGenerateBriefing, type AnalyticsView } from "@/services/queries";
import type { Briefing } from "@/types/api";

function viewLabel(b: Briefing) {
  return `${b.months} months · ${b.department ?? "all departments"}`;
}

function sameView(b: Briefing, view: AnalyticsView) {
  return b.months === view.months && (b.department_id ?? undefined) === view.department_id;
}

/** An optional AI narrative over this view's figures. The AI sees only the aggregated
 *  figures and rule-based insights, must cite them, and is withheld if it states a number
 *  RayHR didn't work out or recommends a decision about people. */
export function BriefingPanel({ view, className }: { view: AnalyticsView; className?: string }) {
  const q = useBriefings(view);
  const gen = useGenerateBriefing();
  const [picked, setPicked] = useState<string | null>(null);

  const ov = q.data;
  const list = ov?.briefings ?? [];
  const current = list.find((b) => b.id === picked) ?? list.find((b) => sameView(b, view) && b.out_of_date === false)
    ?? list.find((b) => sameView(b, view));
  const others = list.filter((b) => b.id !== current?.id).slice(0, 4);

  return (
    <Card className={className}>
      <CardHeader>
        <div>
          <CardTitle className="flex items-center gap-1.5"><Sparkles className="text-primary size-4" /> AI briefing</CardTitle>
          <CardDescription>
            A written summary of these figures. The AI sees only the aggregated figures and insights, cites them, and its
            briefing is withheld if it states a number RayHR didn&apos;t work out.
          </CardDescription>
        </div>
        <Badge variant="muted">Advisory</Badge>
      </CardHeader>
      <CardContent className="space-y-4 pt-1">
        {q.isLoading ? <Skeleton className="h-32" /> : q.isError ? (
          <ErrorState message={q.error.message} onRetry={() => q.refetch()} />
        ) : (
          <>
            {current ? <BriefingView b={current} /> : (
              <p className="text-muted-foreground text-sm">No briefing has been written for this view yet.</p>
            )}

            {ov && (ov.can_generate ? (
              <div className="space-y-2">
                <FormError message={gen.error?.message} />
                <Button size="sm" variant={current && !current.out_of_date ? "outline" : "default"} disabled={gen.isPending}
                        onClick={() => gen.mutate(view, { onSuccess: (b) => setPicked(b.id) })}>
                  <Sparkles /> {gen.isPending ? "Writing the briefing…" : current ? "Write a new briefing" : "Write a briefing"}
                </Button>
              </div>
            ) : ov.reason && (
              <p className="text-muted-foreground flex gap-1.5 text-xs"><Info className="mt-0.5 size-3.5 shrink-0" />{ov.reason}</p>
            ))}

            {others.length > 0 && (
              <div>
                <p className="text-muted-foreground mb-1.5 flex items-center gap-1.5 text-xs font-medium"><History className="size-3.5" /> Earlier briefings</p>
                <ul className="space-y-1">
                  {others.map((b) => (
                    <li key={b.id}>
                      <button type="button" onClick={() => setPicked(b.id)}
                              className="hover:bg-muted/60 flex w-full items-center justify-between gap-2 rounded-md px-2 py-1 text-left text-xs">
                        <span className="truncate">{formatDate(b.created_at)} · {viewLabel(b)}</span>
                        <span className="text-muted-foreground shrink-0">{b.status === "completed" ? b.requested_by ?? "" : b.status}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </>
        )}
      </CardContent>
    </Card>
  );
}

function BriefingView({ b }: { b: Briefing }) {
  const [focus, setFocus] = useState<string | null>(null);
  const meta = `${b.requested_by ?? "Someone"} · ${timeAgo(b.created_at)}${b.model ? ` · ${b.model}` : ""}`;
  if (b.status !== "completed" || !b.content) {
    return (
      <div className="space-y-1">
        <p className="border-warning/40 bg-warning/10 flex gap-2 rounded-md border px-3 py-2 text-sm">
          <AlertTriangle className="mt-0.5 size-4 shrink-0" />
          <span>{b.status === "running" ? "This briefing didn't finish." : b.error}</span>
        </p>
        <p className="text-muted-foreground text-xs">{viewLabel(b)} · {meta}</p>
      </div>
    );
  }
  const cited = new Set(b.content.points.flatMap((p) => p.refs));
  const sources = b.sources.filter((s) => cited.has(s.ref));
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2 text-xs">
        <span className="text-muted-foreground">{viewLabel(b)} · {meta}</span>
        {b.out_of_date && <Badge variant="warning">Figures have changed since</Badge>}
      </div>
      <p className="text-sm">{b.content.summary}</p>
      <ul className="space-y-2">
        {b.content.points.map((p, n) => (
          <li key={n} className="flex gap-2 text-sm">
            <span className="bg-primary/60 mt-2 size-1.5 shrink-0 rounded-full" aria-hidden />
            <span>
              {p.text}{" "}
              {p.refs.map((r) => (
                <button key={r} type="button" onClick={() => setFocus(focus === r ? null : r)}
                        aria-label={`Show source ${r}`}
                        className={cn("bg-muted text-muted-foreground hover:text-foreground mr-1 rounded px-1.5 py-0.5 align-baseline font-mono text-[11px]",
                          focus === r && "bg-primary/15 text-primary")}>
                  {r}
                </button>
              ))}
            </span>
          </li>
        ))}
      </ul>
      {b.content.questions.length > 0 && (
        <div>
          <p className="text-muted-foreground text-xs font-medium">Questions to look into</p>
          <ul className="mt-1 list-disc space-y-0.5 pl-5 text-sm">
            {b.content.questions.map((x, n) => <li key={n}>{x}</li>)}
          </ul>
        </div>
      )}
      {sources.length > 0 && (
        <div className="border-t pt-3">
          <p className="text-muted-foreground mb-1.5 text-xs font-medium">Figures cited, as they were when it was written</p>
          <ul className="space-y-1.5">
            {sources.map((s) => (
              <li key={s.ref} className={cn("rounded-md px-2 py-1.5 text-xs transition-colors", focus === s.ref ? "bg-primary/10" : "bg-muted/40")}>
                <span className="mr-1.5 font-mono text-[11px]">{s.ref}</span>
                <span className="font-medium">{s.title}.</span> <span className="text-muted-foreground">{s.detail}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
