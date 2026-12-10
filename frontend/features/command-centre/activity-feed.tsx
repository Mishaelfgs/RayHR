"use client";

import { Bot, Cog, History, ShieldCheck, User, Workflow } from "lucide-react";

import { EmptyState, ErrorState, RestrictedState } from "@/components/common/states";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { cn, timeAgo } from "@/lib/utils";
import { useActivity } from "@/services/queries";
import type { ActorType } from "@/types/api";

const actorIcon: Record<ActorType, typeof User> = { user: User, system: Cog, workflow: Workflow, agent: Bot };

export function ActivityFeed({ canRead }: { canRead: boolean }) {
  const { data, isLoading, isError, error, refetch } = useActivity(canRead);
  return (
    <Card>
      <CardHeader>
        <div>
          <CardTitle>Recent activity</CardTitle>
          <CardDescription>From the organisation&apos;s audit trail</CardDescription>
        </div>
        <ShieldCheck className="text-muted-foreground size-4" aria-label="Audit-backed" />
      </CardHeader>
      <div className="mt-3">
        {!canRead ? (
          <RestrictedState permission="audit.read" />
        ) : isLoading ? (
          <div className="space-y-2 px-5 pb-5">{Array.from({ length: 5 }).map((_, i) => <Skeleton key={i} className="h-10" />)}</div>
        ) : isError ? (
          <ErrorState message={error.message} onRetry={() => refetch()} />
        ) : data!.length === 0 ? (
          <EmptyState icon={History} title="No activity yet" />
        ) : (
          <ol className="max-h-[420px] overflow-y-auto border-t px-5 py-2">
            {data!.map((e, i) => {
              const Icon = actorIcon[e.actor_type];
              return (
                <li key={e.id} className="relative flex gap-3 py-2.5">
                  {i < data!.length - 1 && <span aria-hidden className="bg-border absolute top-9 bottom-0 left-[13px] w-px" />}
                  <span className={cn("bg-muted text-muted-foreground relative flex size-7 shrink-0 items-center justify-center rounded-full",
                    e.category === "security" && "bg-primary/10 text-primary")}>
                    <Icon className="size-3.5" />
                  </span>
                  <div className="min-w-0 text-sm">
                    <p className="leading-snug">{e.summary}</p>
                    <p className="text-muted-foreground mt-0.5 text-xs">
                      {e.actor_label} · <span className="capitalize">{e.category}</span> · {timeAgo(e.occurred_at)}
                    </p>
                  </div>
                </li>
              );
            })}
          </ol>
        )}
      </div>
    </Card>
  );
}
