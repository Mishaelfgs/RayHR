"use client";

import { useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { ArrowLeft, Check, Lock } from "lucide-react";

import { EmptyState, ErrorState } from "@/components/common/states";
import { EmployeePicker, type PickedEmployee } from "@/components/forms/employee-picker";
import { FormError, FormField } from "@/components/forms/form-field";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { ApiError } from "@/lib/api";
import { cn, formatDate, humanize, timeAgo } from "@/lib/utils";
import {
  useAcknowledgeReview, useGoals, useReassignReviewer, useReview, useReviewEvents, useReviewIntervention,
  useSaveManagerAssessment, useSaveSelfAssessment,
} from "@/services/queries";
import type { Review } from "@/types/api";
import { GoalStatusBadge, ProgressBar, RATINGS, REVIEW_LABEL, REVIEW_STEPS, ReviewStatusBadge, ratingLabel } from "./labels";

export function ReviewDetailRoute() {
  const { id } = useParams<{ id: string }>();
  const q = useReview(id);
  if (q.isLoading) return <div className="space-y-4"><Skeleton className="h-32 rounded-xl" /><Skeleton className="h-72 rounded-xl" /></div>;
  if (q.error) {
    return q.error instanceof ApiError && q.error.status === 404 ? (
      <Card><EmptyState icon={Lock} title="Review not found" description="It doesn't exist or isn't one you can see.">
        <Button asChild variant="outline" size="sm"><Link href="/performance?tab=reviews">Back to reviews</Link></Button>
      </EmptyState></Card>
    ) : <Card><ErrorState message={q.error.message} onRetry={() => q.refetch()} /></Card>;
  }
  return <ReviewDetail key={q.data!.id + q.data!.status} r={q.data!} />;
}

function ReviewDetail({ r }: { r: Review }) {
  const [hrAction, setHrAction] = useState<"reopen" | "skip-self" | "reviewer" | null>(null);
  const step = REVIEW_STEPS.indexOf(r.status);
  const readOnly = r.cycle.status !== "active";
  return (
    <div className="space-y-4">
      <Button asChild variant="ghost" size="sm" className="-ml-2"><Link href="/performance?tab=reviews"><ArrowLeft /> Performance</Link></Button>
      <Card className="p-5">
        <div className="flex flex-col gap-4 md:flex-row md:items-start">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-xl font-semibold tracking-tight">{r.employee.full_name}</h1>
              <ReviewStatusBadge status={r.status} />
            </div>
            <p className="text-muted-foreground mt-1 text-sm">
              {r.employee.job_title} · {r.cycle.name} ({formatDate(r.cycle.starts_on)} – {formatDate(r.cycle.ends_on)})
            </p>
            <p className="text-muted-foreground mt-1 text-xs">
              Reviewer: {r.reviewer?.full_name ?? "none assigned (HR completes the review)"}
            </p>
          </div>
          {(r.can_skip_self || r.can_reopen || r.can_reassign) && (
            <div className="flex flex-wrap gap-2">
              {r.can_reassign && <Button size="sm" variant="outline" onClick={() => setHrAction("reviewer")}>Change reviewer…</Button>}
              {r.can_skip_self && <Button size="sm" variant="outline" onClick={() => setHrAction("skip-self")}>Skip self-assessment…</Button>}
              {r.can_reopen && <Button size="sm" variant="outline" onClick={() => setHrAction("reopen")}>Reopen…</Button>}
            </div>
          )}
        </div>
        <ol className="mt-5 grid grid-cols-2 gap-2 sm:grid-cols-4" aria-label="Review progress">
          {REVIEW_STEPS.map((s, i) => (
            <li key={s} className="flex items-center gap-2 text-xs" aria-current={i === step ? "step" : undefined}>
              <span className={cn("flex size-5 shrink-0 items-center justify-center rounded-full border text-[10px]",
                i < step || r.status === "completed" ? "bg-success border-success text-white"
                  : i === step ? "border-primary text-primary" : "text-muted-foreground")}>
                {i < step || r.status === "completed" ? <Check className="size-3" /> : i + 1}
              </span>
              <span className={i === step ? "font-medium" : "text-muted-foreground"}>{REVIEW_LABEL[s]}</span>
            </li>
          ))}
        </ol>
        {readOnly && (
          <p className="bg-muted/60 text-muted-foreground mt-4 rounded-md px-3 py-2 text-xs">
            This cycle is {r.cycle.status}, so the review is read-only.
          </p>
        )}
      </Card>

      <div className="grid gap-4 lg:grid-cols-[1fr_20rem]">
        <div className="space-y-4">
          <SelfSection r={r} />
          <ManagerSection r={r} />
          <AckSection r={r} />
        </div>
        <div className="space-y-4">
          <CycleGoals r={r} />
          <History id={r.id} />
        </div>
      </div>
      <HrDialog r={r} action={hrAction} onClose={() => setHrAction(null)} />
    </div>
  );
}

function RatingSelect({ id, value, onChange, optional }: { id: string; value: number | null; onChange: (v: number | null) => void; optional?: boolean }) {
  return (
    <Select value={value ? String(value) : "none"} onValueChange={(x) => onChange(x === "none" ? null : Number(x))}>
      <SelectTrigger id={id} className="w-64"><SelectValue placeholder="Choose a rating" /></SelectTrigger>
      <SelectContent>
        {optional ? <SelectItem value="none">No self-rating</SelectItem> : <SelectItem value="none" disabled>Choose a rating</SelectItem>}
        {RATINGS.map((x) => <SelectItem key={x.value} value={String(x.value)}>{x.value} · {x.label}</SelectItem>)}
      </SelectContent>
    </Select>
  );
}

function Written({ text, rating, label, at }: { text: string | null; rating: number | null; label: string; at: string | null }) {
  return (
    <div className="space-y-3 text-sm">
      {rating != null && <p><span className="text-muted-foreground">{label}: </span><span className="font-medium">{rating} · {ratingLabel(rating)}</span></p>}
      {text ? <p className="whitespace-pre-wrap">{text}</p> : <p className="text-muted-foreground">Nothing written.</p>}
      {at && <p className="text-muted-foreground text-xs">Submitted {formatDate(at)}</p>}
    </div>
  );
}

function SelfSection({ r }: { r: Review }) {
  const save = useSaveSelfAssessment();
  const [text, setText] = useState(r.self_assessment ?? "");
  const [rating, setRating] = useState<number | null>(r.self_rating);
  const [confirm, setConfirm] = useState(false);
  const [saved, setSaved] = useState(false);
  const mine = r.viewer === "employee";

  let body: React.ReactNode;
  if (r.can_edit_self) {
    body = (
      <form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); setConfirm(true); }}>
        <FormField label="Your reflection on the period" htmlFor="sa-text" hint="What went well, what didn't, and what you want to focus on next.">
          <Textarea id="sa-text" rows={8} maxLength={10000} value={text} onChange={(e) => { setText(e.target.value); setSaved(false); }} />
        </FormField>
        <FormField label="Self-rating (optional)" htmlFor="sa-rating">
          <RatingSelect id="sa-rating" value={rating} onChange={(v) => { setRating(v); setSaved(false); }} optional />
        </FormField>
        <FormError message={save.error?.message} />
        {confirm ? (
          <div className="bg-muted/60 flex flex-wrap items-center gap-2 rounded-md p-3 text-sm">
            <span className="mr-auto">Submit? Your reviewer will see it and you won&apos;t be able to change it.</span>
            <Button type="button" size="sm" variant="outline" onClick={() => setConfirm(false)}>Back</Button>
            <Button type="button" size="sm" disabled={save.isPending}
                    onClick={() => save.mutate({ id: r.id, text: text.trim() || null, self_rating: rating, submit: true })}>
              {save.isPending ? "Submitting…" : "Submit self-assessment"}
            </Button>
          </div>
        ) : (
          <div className="flex flex-wrap items-center justify-end gap-2">
            {saved && <span className="text-muted-foreground mr-auto text-xs" role="status">Draft saved. Only you can see it.</span>}
            <Button type="button" variant="outline" disabled={save.isPending}
                    onClick={() => save.mutate({ id: r.id, text: text.trim() || null, self_rating: rating, submit: false }, { onSuccess: () => setSaved(true) })}>
              Save draft
            </Button>
            <Button type="submit" disabled={!text.trim()}>Submit…</Button>
          </div>
        )}
      </form>
    );
  } else if (r.self_submitted_at || (mine && r.self_assessment)) {
    body = <Written text={r.self_assessment} rating={r.self_rating} label="Self-rating" at={r.self_submitted_at} />;
  } else if (r.status !== "self_assessment") {
    body = <p className="text-muted-foreground text-sm">No self-assessment was submitted for this review.</p>;
  } else {
    body = <p className="text-muted-foreground text-sm">{mine ? "Not started." : "Not submitted yet. Drafts are private to the employee."}</p>;
  }
  return (
    <Card>
      <CardHeader>
        <CardTitle>Self-assessment</CardTitle>
        {mine && r.status === "self_assessment" && <CardDescription>Written by you, shared with your reviewer when you submit.</CardDescription>}
      </CardHeader>
      <CardContent>{body}</CardContent>
    </Card>
  );
}

function ManagerSection({ r }: { r: Review }) {
  const save = useSaveManagerAssessment();
  const [text, setText] = useState(r.manager_assessment ?? "");
  const [rating, setRating] = useState<number | null>(r.rating);
  const [confirm, setConfirm] = useState(false);
  const [saved, setSaved] = useState(false);

  let body: React.ReactNode;
  if (r.can_edit_manager) {
    body = (
      <form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); setConfirm(true); }}>
        <FormField label="Assessment" htmlFor="ma-text" hint="Base it on documented work and the goals for the period.">
          <Textarea id="ma-text" rows={8} maxLength={10000} value={text} onChange={(e) => { setText(e.target.value); setSaved(false); }} />
        </FormField>
        <FormField label="Rating" htmlFor="ma-rating" hint="Your judgement. RayHR doesn't calculate or suggest ratings.">
          <RatingSelect id="ma-rating" value={rating} onChange={(v) => { setRating(v); setSaved(false); }} />
        </FormField>
        <FormError message={save.error?.message} />
        {confirm ? (
          <div className="bg-muted/60 flex flex-wrap items-center gap-2 rounded-md p-3 text-sm">
            <span className="mr-auto">Share with {r.employee.full_name}? They will be asked to acknowledge it.</span>
            <Button type="button" size="sm" variant="outline" onClick={() => setConfirm(false)}>Back</Button>
            <Button type="button" size="sm" disabled={save.isPending}
                    onClick={() => save.mutate({ id: r.id, text: text.trim() || null, rating, submit: true })}>
              {save.isPending ? "Sharing…" : "Submit and share"}
            </Button>
          </div>
        ) : (
          <div className="flex flex-wrap items-center justify-end gap-2">
            {saved && <span className="text-muted-foreground mr-auto text-xs" role="status">Draft saved. The employee can&apos;t see it yet.</span>}
            <Button type="button" variant="outline" disabled={save.isPending}
                    onClick={() => save.mutate({ id: r.id, text: text.trim() || null, rating, submit: false }, { onSuccess: () => setSaved(true) })}>
              Save draft
            </Button>
            <Button type="submit" disabled={!text.trim() || rating == null}>Submit…</Button>
          </div>
        )}
      </form>
    );
  } else if (r.manager_assessment || r.rating != null) {
    body = <Written text={r.manager_assessment} rating={r.rating} label="Rating" at={r.manager_submitted_at} />;
  } else {
    body = <p className="text-muted-foreground text-sm">
      {r.status === "self_assessment" ? "Starts once the self-assessment is submitted." : "Not shared yet. Drafts are private to the reviewer."}
    </p>;
  }
  return (
    <Card>
      <CardHeader><CardTitle>Manager review</CardTitle></CardHeader>
      <CardContent>{body}</CardContent>
    </Card>
  );
}

function AckSection({ r }: { r: Review }) {
  const ack = useAcknowledgeReview();
  const [comment, setComment] = useState("");
  if (!r.can_acknowledge && !r.acknowledged_at) return null;
  return (
    <Card>
      <CardHeader>
        <CardTitle>Acknowledgement</CardTitle>
        {r.can_acknowledge && (
          <CardDescription>Acknowledging confirms you&apos;ve read the review, not that you agree with it. Add a comment if you disagree.</CardDescription>
        )}
      </CardHeader>
      <CardContent>
        {r.can_acknowledge ? (
          <form className="grid gap-3" onSubmit={(e) => { e.preventDefault(); ack.mutate({ id: r.id, comment: comment.trim() || null }); }}>
            <FormField label="Your comment (optional)" htmlFor="ak-comment">
              <Textarea id="ak-comment" rows={3} maxLength={4000} value={comment} onChange={(e) => setComment(e.target.value)} />
            </FormField>
            <FormError message={ack.error?.message} />
            <div className="flex justify-end"><Button type="submit" disabled={ack.isPending}>{ack.isPending ? "Saving…" : "Acknowledge review"}</Button></div>
          </form>
        ) : (
          <div className="space-y-2 text-sm">
            <p className="text-muted-foreground text-xs">Acknowledged {formatDate(r.acknowledged_at!)}</p>
            {r.employee_comment ? <p className="whitespace-pre-wrap">{r.employee_comment}</p> : <p className="text-muted-foreground">No comment.</p>}
          </div>
        )}
      </CardContent>
    </Card>
  );
}

function CycleGoals({ r }: { r: Review }) {
  const q = useGoals({ employee_id: r.employee.id, cycle_id: r.cycle.id });
  return (
    <Card>
      <CardHeader><CardTitle>Goals this cycle</CardTitle></CardHeader>
      <CardContent>
        {q.isLoading ? <Skeleton className="h-16" /> : q.isError ? <p className="text-muted-foreground text-sm">Goals couldn&apos;t be loaded.</p>
          : q.data!.length === 0 ? <p className="text-muted-foreground text-sm">No goals linked to this cycle.</p> : (
            <ul className="space-y-3">
              {q.data!.map((g) => (
                <li key={g.id} className="text-sm">
                  <div className="flex items-start justify-between gap-2">
                    <span className="font-medium">{g.title}</span>
                    <GoalStatusBadge status={g.status} />
                  </div>
                  <div className="mt-1.5 flex items-center gap-2">
                    <ProgressBar value={g.progress} status={g.status} className="flex-1" />
                    <span className="text-muted-foreground text-xs tabular-nums">{g.progress}%</span>
                  </div>
                </li>
              ))}
            </ul>
          )}
      </CardContent>
    </Card>
  );
}

function History({ id }: { id: string }) {
  const q = useReviewEvents(id);
  return (
    <Card>
      <CardHeader><CardTitle>History</CardTitle></CardHeader>
      <CardContent>
        {q.isLoading ? <Skeleton className="h-20" /> : q.isError ? <ErrorState message={q.error.message} onRetry={() => q.refetch()} /> : (
          <ol className="space-y-3 border-l pl-4">
            {q.data!.map((e) => (
              <li key={e.id} className="text-sm">
                <p className="font-medium">{humanize(e.kind)}</p>
                {e.note && <p className="mt-0.5 whitespace-pre-wrap">{e.note}</p>}
                <p className="text-muted-foreground text-xs">{e.recorded_by_label} · {timeAgo(e.recorded_at)}</p>
              </li>
            ))}
          </ol>
        )}
      </CardContent>
    </Card>
  );
}

function HrDialog({ r, action, onClose }: { r: Review; action: "reopen" | "skip-self" | "reviewer" | null; onClose: () => void }) {
  const intervene = useReviewIntervention();
  const reassign = useReassignReviewer();
  const [note, setNote] = useState("");
  const [who, setWho] = useState<PickedEmployee | null>(null);
  const close = () => { setNote(""); setWho(null); intervene.reset(); reassign.reset(); onClose(); };
  const copy = {
    reopen: { title: "Reopen this review?", desc: "It goes back to the reviewer as a draft, and the employee's acknowledgement is cleared. The reason is kept in the history.", button: "Reopen review" },
    "skip-self": { title: "Skip the self-assessment?", desc: "Use this when the employee can't take part (for example, long-term absence). Their draft, if any, is discarded and the reviewer can start.", button: "Skip self-assessment" },
    reviewer: { title: "Change the reviewer", desc: "The new reviewer starts from a blank manager review; the previous reviewer's draft is not handed over.", button: "Change reviewer" },
  } as const;
  const c = action ? copy[action] : null;
  const pending = intervene.isPending || reassign.isPending;
  return (
    <Dialog open={!!action} onOpenChange={(v) => !v && close()}>
      <DialogContent className="sm:max-w-md">
        {c && action && (
          <form className="grid gap-4" onSubmit={(e) => {
            e.preventDefault();
            if (action === "reviewer") {
              if (who) reassign.mutate({ id: r.id, reviewer_id: who.id, note: note.trim() || null }, { onSuccess: close });
            } else {
              intervene.mutate({ id: r.id, action, note: note.trim() }, { onSuccess: close });
            }
          }}>
            <DialogHeader>
              <DialogTitle>{c.title}</DialogTitle>
              <DialogDescription>{c.desc}</DialogDescription>
            </DialogHeader>
            {action === "reviewer" && (
              <FormField label="New reviewer" htmlFor="hr-reviewer" required>
                <EmployeePicker id="hr-reviewer" value={who} onChange={setWho} excludeId={r.employee.id} allowClear={false} />
              </FormField>
            )}
            <FormField label={action === "reviewer" ? "Note" : "Reason (required)"} htmlFor="hr-note">
              <Textarea id="hr-note" rows={3} maxLength={4000} required={action !== "reviewer"} minLength={action !== "reviewer" ? 3 : undefined}
                        value={note} onChange={(e) => setNote(e.target.value)} />
            </FormField>
            <FormError message={intervene.error?.message ?? reassign.error?.message} />
            <DialogFooter>
              <Button type="button" variant="outline" onClick={close}>Cancel</Button>
              <Button type="submit" disabled={pending || (action === "reviewer" ? !who : note.trim().length < 3)}>
                {pending ? "Saving…" : c.button}
              </Button>
            </DialogFooter>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
}
