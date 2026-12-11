"use client";

import { useState } from "react";
import Link from "next/link";
import { ArrowRight, MessageSquare, UserCheck, X } from "lucide-react";

import { ErrorState } from "@/components/common/states";
import { FormError, FormField } from "@/components/forms/form-field";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { isoDate, timeAgo } from "@/lib/utils";
import {
  useAddApplicationNote, useApplication, useApplicationEvents, useHire, useMoveApplication,
} from "@/services/queries";
import type { Application, ApplicationStage, Vacancy } from "@/types/api";
import { CandidateSummary } from "./candidate-drawer";
import { MOVE_LABEL, STAGE_LABEL, StageBadge } from "./labels";
import { ScreeningPanel } from "./screening-panel";

export function ApplicationDrawer({ applicationId, vacancy, onClose }: {
  applicationId: string | null; vacancy: Vacancy; onClose: () => void;
}) {
  const q = useApplication(applicationId);
  return (
    <Sheet open={!!applicationId} onOpenChange={(v) => !v && onClose()}>
      <SheetContent side="right" className="bg-card w-full overflow-y-auto sm:w-[32rem]" aria-describedby={undefined}>
        <div className="flex items-center justify-between border-b px-5 py-4">
          <SheetTitle className="text-base font-semibold">Application · {vacancy.title}</SheetTitle>
          <Button size="icon-sm" variant="ghost" aria-label="Close" onClick={onClose}><X /></Button>
        </div>
        <div className="p-5">
          {q.isLoading ? <Skeleton className="h-48" /> : q.isError ? <ErrorState message={q.error.message} onRetry={() => q.refetch()} /> :
            q.data && <ApplicationBody key={q.data.id + q.data.stage} app={q.data} vacancy={vacancy} />}
        </div>
      </SheetContent>
    </Sheet>
  );
}

function ApplicationBody({ app, vacancy }: { app: Application; vacancy: Vacancy }) {
  const [action, setAction] = useState<ApplicationStage | "hire" | null>(null);
  const forward = app.allowed_moves.filter((s) => s !== "rejected" && s !== "withdrawn");
  const closing = app.allowed_moves.filter((s) => s === "rejected" || s === "withdrawn");
  return (
    <div className="space-y-6">
      <CandidateSummary c={app.candidate} />
      <div className="rounded-lg border p-3">
        <div className="flex items-center justify-between gap-2">
          <span className="text-sm">Stage</span>
          <StageBadge stage={app.stage} />
        </div>
        <p className="text-muted-foreground mt-1 text-xs">Since {timeAgo(app.stage_changed_at)}</p>
        {app.rejection_reason && <p className="mt-2 text-sm"><span className="text-muted-foreground">Reason: </span>{app.rejection_reason}</p>}
        {app.employee_id && (
          <Button asChild size="sm" variant="outline" className="mt-3"><Link href={`/people/${app.employee_id}`}><UserCheck /> View employee record</Link></Button>
        )}
        {(forward.length > 0 || closing.length > 0 || app.can_hire) && !action && (
          <div className="mt-3 flex flex-wrap gap-2">
            {app.can_hire && <Button size="sm" onClick={() => setAction("hire")}><UserCheck /> Hire…</Button>}
            {forward.map((s) => <Button key={s} size="sm" variant="outline" onClick={() => setAction(s)}>{MOVE_LABEL[s]} <ArrowRight /></Button>)}
            {closing.map((s) => (
              <Button key={s} size="sm" variant="ghost" className={s === "rejected" ? "text-destructive" : undefined} onClick={() => setAction(s)}>
                {MOVE_LABEL[s]}…
              </Button>
            ))}
          </div>
        )}
        {app.stage === "offer" && !app.can_hire && vacancy.can_manage && !action && (
          <p className="text-muted-foreground mt-3 text-xs">
            {vacancy.hired >= vacancy.requisition.headcount ? "All approved positions are filled." : "Only roles with the recruitment.hire permission can make the final hiring decision."}
          </p>
        )}
        {action === "hire" && <HireForm app={app} vacancy={vacancy} onDone={() => setAction(null)} />}
        {action && action !== "hire" && <MoveForm app={app} to={action} onDone={() => setAction(null)} />}
      </div>
      <ScreeningPanel appId={app.id} />
      <NoteForm appId={app.id} />
      <History appId={app.id} />
    </div>
  );
}

function MoveForm({ app, to, onDone }: { app: Application; to: ApplicationStage; onDone: () => void }) {
  const move = useMoveApplication();
  const [note, setNote] = useState("");
  const reopening = app.stage === "rejected" || app.stage === "withdrawn";
  const required = to === "rejected" || reopening;
  return (
    <form className="mt-3 grid gap-3" onSubmit={(e) => { e.preventDefault(); move.mutate({ id: app.id, to_stage: to, note: note.trim() || null }, { onSuccess: onDone }); }}>
      <FormField label={to === "rejected" ? "Reason for rejecting (required)" : reopening ? "Why is this being reopened? (required)" : "Note (optional)"}
                 htmlFor="mv-note" hint={to === "rejected" ? "Keep it job-related. It is stored with the application and in the audit trail." : undefined}>
        <Textarea id="mv-note" rows={2} maxLength={4000} required={required} value={note} onChange={(e) => setNote(e.target.value)} />
      </FormField>
      <FormError message={move.error?.message} />
      <div className="flex justify-end gap-2">
        <Button type="button" size="sm" variant="outline" onClick={onDone}>Back</Button>
        <Button type="submit" size="sm" variant={to === "rejected" ? "destructive" : "default"}
                disabled={move.isPending || (required && !note.trim())}>
          {move.isPending ? "Saving…" : `${MOVE_LABEL[to]}`}
        </Button>
      </div>
    </form>
  );
}

function HireForm({ app, vacancy, onDone }: { app: Application; vacancy: Vacancy; onDone: () => void }) {
  const hire = useHire();
  const [v, setV] = useState({ employee_number: "", work_email: "", hire_date: isoDate(new Date()), job_title: vacancy.title, note: "" });
  return (
    <form className="mt-3 grid gap-3" onSubmit={(e) => {
      e.preventDefault();
      hire.mutate({ id: app.id, employee_number: v.employee_number.trim(), work_email: v.work_email.trim(), hire_date: v.hire_date,
                    job_title: v.job_title.trim() || null, note: v.note.trim() || null }, { onSuccess: onDone });
    }}>
      <p className="text-sm">
        This is the final hiring decision. It creates an employee record for {app.candidate.full_name} with status
        <em> onboarding</em>, in {vacancy.requisition.department?.name ?? "no department"}, reporting to
        {" "}{vacancy.requisition.hiring_manager?.full_name ?? "no manager"}.
      </p>
      <div className="grid gap-3 sm:grid-cols-2">
        <FormField label="Employee number" htmlFor="hr-num" required>
          <Input id="hr-num" required maxLength={30} pattern="[A-Za-z0-9_\/\-]+" value={v.employee_number} onChange={(e) => setV({ ...v, employee_number: e.target.value })} />
        </FormField>
        <FormField label="Start date" htmlFor="hr-start" required>
          <Input id="hr-start" type="date" required value={v.hire_date} onChange={(e) => setV({ ...v, hire_date: e.target.value })} />
        </FormField>
        <FormField label="Work email" htmlFor="hr-email" required className="sm:col-span-2">
          <Input id="hr-email" type="email" required value={v.work_email} onChange={(e) => setV({ ...v, work_email: e.target.value })} />
        </FormField>
        <FormField label="Job title" htmlFor="hr-title" className="sm:col-span-2">
          <Input id="hr-title" maxLength={160} value={v.job_title} onChange={(e) => setV({ ...v, job_title: e.target.value })} />
        </FormField>
      </div>
      <FormField label="Note" htmlFor="hr-note">
        <Textarea id="hr-note" rows={2} maxLength={4000} value={v.note} onChange={(e) => setV({ ...v, note: e.target.value })} />
      </FormField>
      <FormError message={hire.error?.message} />
      <div className="flex justify-end gap-2">
        <Button type="button" size="sm" variant="outline" onClick={onDone}>Back</Button>
        <Button type="submit" size="sm" disabled={hire.isPending}>{hire.isPending ? "Recording…" : "Confirm hire"}</Button>
      </div>
    </form>
  );
}

function NoteForm({ appId }: { appId: string }) {
  const add = useAddApplicationNote();
  const [note, setNote] = useState("");
  return (
    <form className="grid gap-2" onSubmit={(e) => { e.preventDefault(); add.mutate({ id: appId, note: note.trim() }, { onSuccess: () => setNote("") }); }}>
      <FormField label="Add a note" htmlFor="ap-note" hint="Interview feedback or follow-ups. Visible to recruiters and the hiring manager.">
        <Textarea id="ap-note" rows={2} maxLength={4000} value={note} onChange={(e) => setNote(e.target.value)} />
      </FormField>
      <FormError message={add.error?.message} />
      <div className="flex justify-end">
        <Button type="submit" size="sm" variant="outline" disabled={add.isPending || !note.trim()}><MessageSquare /> {add.isPending ? "Saving…" : "Add note"}</Button>
      </div>
    </form>
  );
}

function History({ appId }: { appId: string }) {
  const q = useApplicationEvents(appId);
  return (
    <div>
      <h3 className="mb-3 text-sm font-semibold">History</h3>
      {q.isLoading ? <Skeleton className="h-20" /> : q.isError ? <ErrorState message={q.error.message} /> : (
        <ol className="space-y-3 border-l pl-4">
          {q.data?.map((e) => (
            <li key={e.id} className="text-sm">
              {e.kind === "note" ? (
                <p className="whitespace-pre-wrap">{e.note}</p>
              ) : e.kind === "ai_summary" ? (
                <p className="text-muted-foreground">AI screening summary requested (advisory)</p>
              ) : (
                <p>
                  {e.from_stage ? <>{STAGE_LABEL[e.from_stage]} → </> : "Applied as "}
                  <span className="font-medium">{e.to_stage ? STAGE_LABEL[e.to_stage] : ""}</span>
                  {e.note && <span className="text-muted-foreground block whitespace-pre-wrap">{e.note}</span>}
                </p>
              )}
              <p className="text-muted-foreground text-xs">{e.kind === "note" ? "Note by " : ""}{e.recorded_by_label} · {timeAgo(e.recorded_at)}</p>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}
