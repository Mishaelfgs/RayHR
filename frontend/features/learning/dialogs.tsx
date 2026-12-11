"use client";

import { useState } from "react";
import { X } from "lucide-react";

import { EmployeePicker, type PickedEmployee } from "@/components/forms/employee-picker";
import { FormError, FormField } from "@/components/forms/form-field";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { formatDate } from "@/lib/utils";
import {
  useAssignCourse, useAssignmentAction, useCourses, useDepartments, useRecordCompletion, useSaveCourse,
} from "@/services/queries";
import type { AssignResult, Course, CourseAssignment, CourseDelivery, CourseInput } from "@/types/api";
import { DELIVERIES, DELIVERY_LABEL } from "./labels";

const blankCourse: CourseInput & { code: string } = {
  code: "", title: "", description: null, category: null, delivery: "online", provider: null, url: null,
  duration_minutes: null, validity_months: null, verification_required: false, self_enrol: true, mandatory: false,
  mandatory_department_ids: [], due_days: 30,
};

function Check({ id, checked, onChange, label, hint }: { id: string; checked: boolean; onChange: (v: boolean) => void; label: string; hint?: string }) {
  return (
    <label htmlFor={id} className="flex cursor-pointer items-start gap-2.5 text-sm">
      <input id={id} type="checkbox" className="accent-primary mt-0.5 size-4" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      <span>
        {label}
        {hint && <span className="text-muted-foreground block text-xs">{hint}</span>}
      </span>
    </label>
  );
}

const num = (v: string) => (v.trim() === "" ? null : Number(v));

// --- Course --------------------------------------------------------------------------------

export function CourseDialog({ course, onClose }: { course: Course | "new" | null; onClose: () => void }) {
  return (
    <Dialog open={!!course} onOpenChange={(v) => !v && onClose()}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-xl">
        {course && <CourseForm key={course === "new" ? "new" : course.id} course={course} onClose={onClose} />}
      </DialogContent>
    </Dialog>
  );
}

function CourseForm({ course, onClose }: { course: Course | "new"; onClose: () => void }) {
  const isNew = course === "new";
  const [v, setV] = useState<CourseInput & { code: string }>(isNew ? blankCourse : { ...course });
  const [mins, setMins] = useState(isNew || !course.duration_minutes ? "" : String(course.duration_minutes));
  const [months, setMonths] = useState(isNew || !course.validity_months ? "" : String(course.validity_months));
  const depts = useDepartments();
  const save = useSaveCourse();
  const set = <K extends keyof typeof v>(k: K, val: (typeof v)[K]) => setV({ ...v, [k]: val });
  const text = (s: string | null) => (s && s.trim() ? s.trim() : null);

  return (
    <form className="grid gap-4" onSubmit={(e) => {
      e.preventDefault();
      save.mutate({
        ...v, id: isNew ? undefined : course.id, title: v.title.trim(), description: text(v.description),
        category: text(v.category), provider: text(v.provider), url: text(v.url),
        duration_minutes: num(mins), validity_months: num(months),
      }, { onSuccess: onClose });
    }}>
      <DialogHeader>
        <DialogTitle>{isNew ? "New course" : `Edit ${course.code}`}</DialogTitle>
        <DialogDescription>Changes are recorded in the audit trail. Existing completions keep the expiry date they were given.</DialogDescription>
      </DialogHeader>
      <div className="grid gap-4 sm:grid-cols-[9rem_1fr]">
        <FormField label="Code" htmlFor="c-code" required>
          <Input id="c-code" required disabled={!isNew} maxLength={32} pattern="[A-Za-z0-9][A-Za-z0-9_\-.]*" value={v.code}
                 onChange={(e) => set("code", e.target.value)} placeholder="SEC-101" />
        </FormField>
        <FormField label="Title" htmlFor="c-title" required>
          <Input id="c-title" required minLength={2} maxLength={200} value={v.title} onChange={(e) => set("title", e.target.value)} />
        </FormField>
      </div>
      <FormField label="Description" htmlFor="c-desc">
        <Textarea id="c-desc" rows={3} maxLength={5000} value={v.description ?? ""} onChange={(e) => set("description", e.target.value)} />
      </FormField>
      <div className="grid gap-4 sm:grid-cols-3">
        <FormField label="Delivery" htmlFor="c-delivery">
          <Select value={v.delivery} onValueChange={(x) => set("delivery", x as CourseDelivery)}>
            <SelectTrigger id="c-delivery"><SelectValue /></SelectTrigger>
            <SelectContent>{DELIVERIES.map((d) => <SelectItem key={d} value={d}>{DELIVERY_LABEL[d]}</SelectItem>)}</SelectContent>
          </Select>
        </FormField>
        <FormField label="Category" htmlFor="c-cat">
          <Input id="c-cat" maxLength={60} value={v.category ?? ""} onChange={(e) => set("category", e.target.value)} />
        </FormField>
        <FormField label="Duration (minutes)" htmlFor="c-mins">
          <Input id="c-mins" type="number" min={1} max={100000} value={mins} onChange={(e) => setMins(e.target.value)} />
        </FormField>
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="Provider" htmlFor="c-provider">
          <Input id="c-provider" maxLength={120} value={v.provider ?? ""} onChange={(e) => set("provider", e.target.value)} />
        </FormField>
        <FormField label="Link" htmlFor="c-url" hint="Where people take the course">
          <Input id="c-url" type="url" maxLength={500} value={v.url ?? ""} onChange={(e) => set("url", e.target.value)} placeholder="https://" />
        </FormField>
      </div>
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="Valid for (months)" htmlFor="c-valid" hint="Leave empty if it never expires">
          <Input id="c-valid" type="number" min={1} max={120} value={months} onChange={(e) => setMonths(e.target.value)} />
        </FormField>
        <FormField label="Days to complete" htmlFor="c-due" hint="Default due date when assigned">
          <Input id="c-due" type="number" min={1} max={365} required value={v.due_days} onChange={(e) => set("due_days", Number(e.target.value))} />
        </FormField>
      </div>
      <div className="grid gap-3 rounded-lg border p-3">
        <Check id="c-verify" checked={v.verification_required} onChange={(x) => set("verification_required", x)}
               label="Completion must be verified" hint="The line manager or HR confirms each completion." />
        <Check id="c-self" checked={v.self_enrol} onChange={(x) => set("self_enrol", x)}
               label="People can enrol themselves" hint="Otherwise it's by assignment only." />
        <Check id="c-mand" checked={v.mandatory} onChange={(x) => set("mandatory", x)}
               label="Mandatory" hint="Appears in the compliance report." />
        {v.mandatory && (
          <div className="ml-6 grid gap-1.5">
            <p className="text-muted-foreground text-xs">Mandatory for (none ticked = everyone):</p>
            <div className="grid max-h-36 gap-1.5 overflow-y-auto sm:grid-cols-2">
              {(depts.data ?? []).map((d) => (
                <Check key={d.id} id={`c-d-${d.id}`} label={d.name} checked={v.mandatory_department_ids.includes(d.id)}
                       onChange={(x) => set("mandatory_department_ids", x ? [...v.mandatory_department_ids, d.id]
                         : v.mandatory_department_ids.filter((i) => i !== d.id))} />
              ))}
            </div>
          </div>
        )}
      </div>
      <FormError message={save.error?.message} />
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
        <Button type="submit" disabled={save.isPending}>{save.isPending ? "Saving…" : isNew ? "Add course" : "Save changes"}</Button>
      </DialogFooter>
    </form>
  );
}

// --- Assign --------------------------------------------------------------------------------

export function AssignDialog({ course, reports, canPickAnyone, today, onClose }: {
  course: Course | null; reports: PickedEmployee[]; canPickAnyone: boolean; today: string; onClose: () => void;
}) {
  return (
    <Dialog open={!!course} onOpenChange={(v) => !v && onClose()}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-lg">
        {course && <AssignForm key={course.id} course={course} reports={reports} canPickAnyone={canPickAnyone} today={today} onClose={onClose} />}
      </DialogContent>
    </Dialog>
  );
}

function AssignForm({ course, reports, canPickAnyone, today, onClose }: {
  course: Course; reports: PickedEmployee[]; canPickAnyone: boolean; today: string; onClose: () => void;
}) {
  const [people, setPeople] = useState<PickedEmployee[]>([]);
  const [due, setDue] = useState("");
  const [note, setNote] = useState("");
  const [result, setResult] = useState<AssignResult | null>(null);
  const assign = useAssignCourse();
  const toggle = (p: PickedEmployee, on: boolean) => setPeople(on ? [...people, p] : people.filter((x) => x.id !== p.id));

  if (result) {
    return (
      <div className="grid gap-4">
        <DialogHeader>
          <DialogTitle>Assigned {course.title}</DialogTitle>
          <DialogDescription>{result.created.length} {result.created.length === 1 ? "person was" : "people were"} assigned and notified.</DialogDescription>
        </DialogHeader>
        {result.skipped.length > 0 && (
          <div className="text-sm">
            <p className="font-medium">Skipped</p>
            <ul className="text-muted-foreground mt-1 space-y-0.5">
              {result.skipped.map((s) => <li key={s.employee.id}>{s.employee.full_name}: {s.reason.toLowerCase()}</li>)}
            </ul>
          </div>
        )}
        <DialogFooter><Button onClick={onClose}>Done</Button></DialogFooter>
      </div>
    );
  }
  return (
    <form className="grid gap-4" onSubmit={(e) => {
      e.preventDefault();
      assign.mutate({ course_id: course.id, employee_ids: people.map((p) => p.id), due_date: due || null, note: note.trim() || null },
        { onSuccess: setResult });
    }}>
      <DialogHeader>
        <DialogTitle>Assign {course.title}</DialogTitle>
        <DialogDescription>People are notified. Anyone who already has this course open is skipped.</DialogDescription>
      </DialogHeader>
      {canPickAnyone ? (
        <FormField label="People" htmlFor="as-pick">
          <EmployeePicker id="as-pick" value={null} allowClear={false} placeholder="Add a person"
                          onChange={(p) => p && !people.some((x) => x.id === p.id) && setPeople([...people, p])} />
          {people.length > 0 && (
            <div className="flex flex-wrap gap-1.5">
              {people.map((p) => (
                <span key={p.id} className="bg-muted inline-flex items-center gap-1 rounded-md py-0.5 pr-1 pl-2 text-xs">
                  {p.full_name}
                  <button type="button" aria-label={`Remove ${p.full_name}`} onClick={() => toggle(p, false)}
                          className="hover:bg-background rounded p-0.5"><X className="size-3" /></button>
                </span>
              ))}
            </div>
          )}
        </FormField>
      ) : (
        <fieldset className="grid gap-2">
          <legend className="mb-1.5 flex w-full items-center justify-between text-sm font-medium">
            Your direct reports
            <Button type="button" size="sm" variant="link" className="h-auto px-0"
                    onClick={() => setPeople(people.length === reports.length ? [] : reports)}>
              {people.length === reports.length ? "Clear" : "Select all"}
            </Button>
          </legend>
          <div className="grid max-h-60 gap-1.5 overflow-y-auto rounded-md border p-2.5">
            {reports.map((r) => (
              <Check key={r.id} id={`as-${r.id}`} label={r.full_name} hint={r.job_title} checked={people.some((p) => p.id === r.id)}
                     onChange={(on) => toggle(r, on)} />
            ))}
          </div>
        </fieldset>
      )}
      <FormField label="Due date" htmlFor="as-due" hint={`Leave empty for ${course.due_days} days from today`}>
        <Input id="as-due" type="date" min={today} className="w-48" value={due} onChange={(e) => setDue(e.target.value)} />
      </FormField>
      <FormField label="Message" htmlFor="as-note">
        <Textarea id="as-note" rows={2} maxLength={1000} value={note} onChange={(e) => setNote(e.target.value)} />
      </FormField>
      <FormError message={assign.error?.message} />
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
        <Button type="submit" disabled={assign.isPending || people.length === 0}>
          {assign.isPending ? "Assigning…" : `Assign${people.length ? ` to ${people.length}` : ""}`}
        </Button>
      </DialogFooter>
    </form>
  );
}

// --- Progress, verification and withdrawal -------------------------------------------------

export type ActionState =
  | { kind: "complete"; a: CourseAssignment }
  | { kind: "verify"; a: CourseAssignment; decision: "approve" | "reject" }
  | { kind: "cancel"; a: CourseAssignment };

export function ActionDialog({ state, today, onClose }: { state: ActionState | null; today: string; onClose: () => void }) {
  return (
    <Dialog open={!!state} onOpenChange={(v) => !v && onClose()}>
      <DialogContent className="sm:max-w-md">
        {state && <ActionForm key={state.a.id + state.kind} state={state} today={today} onClose={onClose} />}
      </DialogContent>
    </Dialog>
  );
}

function ActionForm({ state, today, onClose }: { state: ActionState; today: string; onClose: () => void }) {
  const act = useAssignmentAction();
  const [date, setDate] = useState(today);
  const [text, setText] = useState("");
  const { a } = state;
  const reject = state.kind === "verify" && state.decision === "reject";
  const needsText = state.kind === "cancel" || reject;
  const copy = state.kind === "complete" ? {
    title: `Mark ${a.course.title} complete`,
    desc: a.course.verification_required ? "Your line manager or HR confirms it before it counts." : "It counts straight away.",
    label: "Note", button: "Mark complete",
  } : state.kind === "verify" ? {
    title: `${reject ? "Don't confirm" : "Confirm"} ${a.employee.full_name}'s completion?`,
    desc: reject ? "The course goes back to in progress so they can complete it again." :
      `Completed ${a.completed_on ? formatDate(a.completed_on) : ""}.${a.completion_note ? ` Their note: “${a.completion_note}”` : ""}`,
    label: reject ? "Reason (required)" : "Note", button: reject ? "Don't confirm" : "Confirm completion",
  } : {
    title: `Withdraw ${a.course.title}?`,
    desc: a.employee.full_name + (a.source === "self" ? "'s enrolment is withdrawn." : " is notified."),
    label: "Reason (required)", button: "Withdraw",
  };
  return (
    <form className="grid gap-4" onSubmit={(e) => {
      e.preventDefault();
      const body = state.kind === "complete" ? { completed_on: date, note: text.trim() || null }
        : state.kind === "verify" ? { decision: state.decision, note: text.trim() || null } : { reason: text.trim() };
      act.mutate({ id: a.id, action: state.kind, body }, { onSuccess: onClose });
    }}>
      <DialogHeader>
        <DialogTitle>{copy.title}</DialogTitle>
        <DialogDescription>{copy.desc}</DialogDescription>
      </DialogHeader>
      {state.kind === "complete" && (
        <FormField label="Completed on" htmlFor="ad-date">
          <Input id="ad-date" type="date" required max={today} className="w-48" value={date} onChange={(e) => setDate(e.target.value)} />
        </FormField>
      )}
      <FormField label={copy.label} htmlFor="ad-text">
        <Textarea id="ad-text" rows={2} maxLength={2000} required={needsText} minLength={needsText ? 3 : undefined}
                  value={text} onChange={(e) => setText(e.target.value)} />
      </FormField>
      <FormError message={act.error?.message} />
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
        <Button type="submit" variant={state.kind === "cancel" || reject ? "destructive" : "default"}
                disabled={act.isPending || (needsText && text.trim().length < 3)}>
          {act.isPending ? "Saving…" : copy.button}
        </Button>
      </DialogFooter>
    </form>
  );
}

// --- HR: record a completion ---------------------------------------------------------------

export function RecordDialog({ open, today, onClose }: { open: boolean; today: string; onClose: () => void }) {
  return (
    <Dialog open={open} onOpenChange={(v) => !v && onClose()}>
      <DialogContent className="sm:max-w-md">{open && <RecordForm today={today} onClose={onClose} />}</DialogContent>
    </Dialog>
  );
}

function RecordForm({ today, onClose }: { today: string; onClose: () => void }) {
  const courses = useCourses({ include_archived: true });
  const record = useRecordCompletion();
  const [courseId, setCourseId] = useState("");
  const [person, setPerson] = useState<PickedEmployee | null>(null);
  const [date, setDate] = useState(today);
  const [note, setNote] = useState("");
  return (
    <form className="grid gap-4" onSubmit={(e) => {
      e.preventDefault();
      if (person) record.mutate({ course_id: courseId, employee_id: person.id, completed_on: date, note: note.trim() }, { onSuccess: onClose });
    }}>
      <DialogHeader>
        <DialogTitle>Record a completion</DialogTitle>
        <DialogDescription>For learning done outside RayHR, such as an external certificate. It counts as verified by you and is audited.</DialogDescription>
      </DialogHeader>
      <FormField label="Course" htmlFor="rc-course">
        <Select value={courseId} onValueChange={setCourseId}>
          <SelectTrigger id="rc-course"><SelectValue placeholder="Choose a course" /></SelectTrigger>
          <SelectContent>{(courses.data ?? []).map((c) => <SelectItem key={c.id} value={c.id}>{c.code} · {c.title}</SelectItem>)}</SelectContent>
        </Select>
      </FormField>
      <FormField label="Person" htmlFor="rc-person">
        <EmployeePicker id="rc-person" value={person} onChange={setPerson} />
      </FormField>
      <FormField label="Completed on" htmlFor="rc-date">
        <Input id="rc-date" type="date" required max={today} className="w-48" value={date} onChange={(e) => setDate(e.target.value)} />
      </FormField>
      <FormField label="Evidence (required)" htmlFor="rc-note" hint="What you saw, e.g. certificate number">
        <Textarea id="rc-note" rows={2} required minLength={3} maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} />
      </FormField>
      <FormError message={record.error?.message} />
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
        <Button type="submit" disabled={record.isPending || !courseId || !person || note.trim().length < 3}>
          {record.isPending ? "Saving…" : "Record completion"}
        </Button>
      </DialogFooter>
    </form>
  );
}
