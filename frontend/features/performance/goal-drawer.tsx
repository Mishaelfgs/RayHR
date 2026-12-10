"use client";

import { useState } from "react";
import { Pencil, X } from "lucide-react";

import { ErrorState } from "@/components/common/states";
import { FormError, FormField } from "@/components/forms/form-field";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { formatDate, timeAgo } from "@/lib/utils";
import { useGoalCheckIn, useGoalCheckIns } from "@/services/queries";
import type { Goal, GoalStatus } from "@/types/api";
import { GoalDialog } from "./goal-dialog";
import { GOAL_LABEL, GOAL_STATUSES, GoalStatusBadge, ProgressBar } from "./labels";

/** A goal's details, a check-in form and its progress history. */
export function GoalDrawer({ goal, canChooseOwner, onClose }: { goal: Goal | null; canChooseOwner: boolean; onClose: () => void }) {
  const [editing, setEditing] = useState(false);
  return (
    <>
      <Sheet open={!!goal} onOpenChange={(v) => !v && onClose()}>
        <SheetContent side="right" className="bg-card w-full overflow-y-auto sm:w-[30rem]" aria-describedby={undefined}>
          <div className="flex items-center justify-between gap-2 border-b px-5 py-4">
            <SheetTitle className="truncate text-base font-semibold">Goal</SheetTitle>
            <div className="flex gap-1">
              {goal?.can_edit && <Button size="sm" variant="ghost" onClick={() => setEditing(true)}><Pencil /> Edit</Button>}
              <Button size="icon-sm" variant="ghost" aria-label="Close" onClick={onClose}><X /></Button>
            </div>
          </div>
          {goal && <GoalBody key={goal.id + goal.updated_at} goal={goal} />}
        </SheetContent>
      </Sheet>
      <GoalDialog open={editing && !!goal} goal={goal} canChooseOwner={canChooseOwner} onClose={() => setEditing(false)} />
    </>
  );
}

function GoalBody({ goal }: { goal: Goal }) {
  const history = useGoalCheckIns(goal.id);
  const checkIn = useGoalCheckIn();
  const closed = goal.status === "completed" || goal.status === "cancelled";
  const [v, setV] = useState({ progress: goal.progress, status: goal.status as GoalStatus, note: "" });
  const reopening = closed && v.status !== "completed" && v.status !== "cancelled";
  const noteRequired = v.status === "cancelled" || reopening;
  const invalid = (v.status === "completed" && v.progress !== 100) || (noteRequired && !v.note.trim());
  const unchanged = v.progress === goal.progress && v.status === goal.status && !v.note.trim();

  return (
    <div className="space-y-6 p-5">
      <div>
        <h2 className="text-lg leading-snug font-semibold">{goal.title}</h2>
        <p className="text-muted-foreground mt-1 text-sm">
          {goal.employee.full_name}
          {goal.cycle && <> · {goal.cycle.name}</>}
          {goal.due_date && <> · due {formatDate(goal.due_date)}</>}
        </p>
        <div className="mt-3 flex items-center gap-3">
          <ProgressBar value={goal.progress} status={goal.status} className="flex-1" />
          <span className="text-sm tabular-nums">{goal.progress}%</span>
          <GoalStatusBadge status={goal.status} />
        </div>
        {goal.description && <p className="mt-3 text-sm whitespace-pre-wrap">{goal.description}</p>}
      </div>

      <form className="grid gap-3 rounded-lg border p-4" onSubmit={(e) => {
        e.preventDefault();
        checkIn.mutate({ id: goal.id, progress: v.progress, status: v.status, note: v.note.trim() || null });
      }}>
        <h3 className="text-sm font-medium">Check in</h3>
        <div className="grid grid-cols-[1fr_5rem] items-end gap-3">
          <FormField label="Progress" htmlFor="ci-range">
            <input id="ci-range" type="range" min={0} max={100} step={5} value={v.progress} className="accent-primary w-full"
                   onChange={(e) => setV({ ...v, progress: Number(e.target.value) })} />
          </FormField>
          <Input aria-label="Progress percent" type="number" min={0} max={100} value={v.progress}
                 onChange={(e) => setV({ ...v, progress: Math.max(0, Math.min(100, Number(e.target.value) || 0)) })} />
        </div>
        <FormField label="Status" htmlFor="ci-status">
          <Select value={v.status} onValueChange={(x) => setV({ ...v, status: x as GoalStatus, progress: x === "completed" ? 100 : v.progress })}>
            <SelectTrigger id="ci-status"><SelectValue /></SelectTrigger>
            <SelectContent>{GOAL_STATUSES.map((s) => <SelectItem key={s} value={s}>{GOAL_LABEL[s]}</SelectItem>)}</SelectContent>
          </Select>
        </FormField>
        <FormField label={noteRequired ? (reopening ? "Why is this reopening? (required)" : "Why is it cancelled? (required)") : "Note"}
                   htmlFor="ci-note">
          <Textarea id="ci-note" rows={2} maxLength={4000} value={v.note} required={noteRequired}
                    onChange={(e) => setV({ ...v, note: e.target.value })} />
        </FormField>
        {v.status === "completed" && v.progress !== 100 && <p className="text-muted-foreground text-xs">A completed goal is at 100%.</p>}
        <FormError message={checkIn.error?.message} />
        <div className="flex justify-end">
          <Button type="submit" size="sm" disabled={checkIn.isPending || invalid || unchanged}>
            {checkIn.isPending ? "Saving…" : "Save check-in"}
          </Button>
        </div>
      </form>

      <div>
        <h3 className="mb-2 text-sm font-medium">History</h3>
        {history.isLoading ? <Skeleton className="h-20" /> : history.isError ? (
          <ErrorState message={history.error.message} onRetry={() => history.refetch()} />
        ) : history.data!.length === 0 ? (
          <p className="text-muted-foreground text-sm">No check-ins yet.</p>
        ) : (
          <ol className="space-y-3 border-l pl-4">
            {history.data!.map((c) => (
              <li key={c.id} className="text-sm">
                <p><span className="font-medium tabular-nums">{c.progress}%</span> · {GOAL_LABEL[c.status]}</p>
                {c.note && <p className="mt-0.5 whitespace-pre-wrap">{c.note}</p>}
                <p className="text-muted-foreground text-xs">{c.recorded_by_label} · {timeAgo(c.recorded_at)}</p>
              </li>
            ))}
          </ol>
        )}
      </div>
    </div>
  );
}
