"use client";

import { useState } from "react";
import { Check, ClipboardCheck, Loader2, X } from "lucide-react";

import { EmptyState, ErrorState, RestrictedState } from "@/components/common/states";
import { ApprovalStatusBadge, RiskBadge } from "@/components/common/status-badges";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { humanize, timeAgo } from "@/lib/utils";
import { useApprovals, useDecideApproval } from "@/services/queries";
import type { Approval } from "@/types/api";

type Tab = "pending" | "all";

export function ApprovalCentre({ canRead }: { canRead: boolean }) {
  const [tab, setTab] = useState<Tab>("pending");
  const { data, isLoading, isError, error, refetch } = useApprovals(tab === "pending" ? "pending" : undefined, canRead);
  const [target, setTarget] = useState<{ approval: Approval; decision: "approve" | "reject" } | null>(null);

  return (
    <Card id="approvals" className="scroll-mt-20">
      <CardHeader>
        <div>
          <CardTitle>Approval centre</CardTitle>
          <CardDescription>Requests that need a human decision</CardDescription>
        </div>
        <div className="bg-muted flex rounded-md p-0.5 text-xs" role="tablist">
          {(["pending", "all"] as Tab[]).map((t) => (
            <button
              key={t}
              role="tab"
              aria-selected={tab === t}
              onClick={() => setTab(t)}
              className={`rounded px-2.5 py-1 font-medium transition-colors ${tab === t ? "bg-card shadow-xs" : "text-muted-foreground"}`}
            >
              {t === "pending" ? "Pending" : "All"}
            </button>
          ))}
        </div>
      </CardHeader>
      <div className="mt-3">
        {!canRead ? (
          <RestrictedState permission="approvals.read" />
        ) : isLoading ? (
          <div className="space-y-2 px-5 pb-5">{Array.from({ length: 3 }).map((_, i) => <Skeleton key={i} className="h-16" />)}</div>
        ) : isError ? (
          <ErrorState message={error.message} onRetry={() => refetch()} />
        ) : data!.items.length === 0 ? (
          <EmptyState icon={ClipboardCheck} title={tab === "pending" ? "Nothing awaiting a decision" : "No approval requests yet"}
                      description="Workflows and agents will route sensitive actions here for human sign-off." />
        ) : (
          <ul className="divide-y border-t">
            {data!.items.map((a) => (
              <li key={a.id} className="flex flex-col gap-3 px-5 py-3.5 sm:flex-row sm:items-center">
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <p className="truncate text-sm font-medium">{a.title}</p>
                    {Boolean(a.payload?.dev_fixture) && <Badge variant="outline" className="text-[10px]">Fixture</Badge>}
                  </div>
                  <p className="text-muted-foreground mt-1 text-xs">
                    {humanize(a.approval_type)} · {a.requested_by?.full_name ?? humanize(a.requested_by_type)} · {timeAgo(a.created_at)}
                    {a.assignee && a.status === "pending" && <> · assigned to {a.assignee.full_name}</>}
                  </p>
                </div>
                <div className="flex shrink-0 items-center gap-2">
                  <RiskBadge level={a.risk_level} />
                  {a.status !== "pending" ? (
                    <ApprovalStatusBadge status={a.status} />
                  ) : a.can_decide ? (
                    <>
                      <Button size="sm" variant="outline" onClick={() => setTarget({ approval: a, decision: "reject" })}>
                        <X /> Reject
                      </Button>
                      <Button size="sm" onClick={() => setTarget({ approval: a, decision: "approve" })}>
                        <Check /> Approve
                      </Button>
                    </>
                  ) : (
                    <span className="text-muted-foreground text-xs" title="You raised this request, or it needs a permission your role does not hold.">
                      Awaiting another approver
                    </span>
                  )}
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
      {target && <DecisionDialog target={target} onClose={() => setTarget(null)} />}
    </Card>
  );
}

function DecisionDialog({
  target, onClose,
}: { target: { approval: Approval; decision: "approve" | "reject" }; onClose: () => void }) {
  const [note, setNote] = useState("");
  const decide = useDecideApproval();
  const { approval, decision } = target;
  const rejecting = decision === "reject";

  return (
    <Dialog open onOpenChange={(o) => !o && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{rejecting ? "Reject request" : "Approve request"}</DialogTitle>
          <DialogDescription>
            {approval.title}. This decision is final and will be recorded in the audit trail.
          </DialogDescription>
        </DialogHeader>
        {approval.description && <p className="bg-muted/60 rounded-md p-3 text-sm">{approval.description}</p>}
        <div className="flex items-center gap-2"><RiskBadge level={approval.risk_level} /></div>
        <div className="space-y-2">
          <Label htmlFor="note">{rejecting ? "Reason (required)" : "Note (optional)"}</Label>
          <Textarea id="note" value={note} onChange={(e) => setNote(e.target.value)} maxLength={2000}
                    placeholder={rejecting ? "Explain why this request is rejected" : "Add context for the requester"} />
        </div>
        {decide.isError && <p role="alert" className="text-destructive text-sm">{decide.error.message}</p>}
        <DialogFooter>
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button
            variant={rejecting ? "destructive" : "default"}
            disabled={decide.isPending || (rejecting && !note.trim())}
            onClick={() => decide.mutate({ id: approval.id, decision, note }, { onSuccess: onClose })}
          >
            {decide.isPending && <Loader2 className="animate-spin" />}
            {rejecting ? "Reject" : "Approve"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
