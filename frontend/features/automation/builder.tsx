"use client";

import { useState } from "react";
import { ArrowDown, ArrowUp, FileText, Plus, Trash2, X } from "lucide-react";

import { FormError, FormField } from "@/components/forms/form-field";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";
import { useEmailStatus, useSaveWorkflow } from "@/services/queries";
import type { AutomationCatalogue, Option, WfCondition, WfRecipient, WfStep, Workflow, WorkflowInput, WorkflowTrigger } from "@/types/api";
import { TRIGGER_ICON, WEEKDAYS, describeStep, describeTrigger, ordinal, toInput } from "./labels";

const BLANK: WorkflowInput = {
  name: "", description: "", trigger_type: "event", trigger_event: "employee.created", schedule: null,
  conditions: [], steps: [], max_attempts: 3,
};

const TRIGGERS: { key: WorkflowTrigger; label: string; hint: string }[] = [
  { key: "event", label: "When something happens", hint: "An HR event, e.g. leave approved" },
  { key: "schedule", label: "On a schedule", hint: "Daily, weekly or monthly" },
  { key: "manual", label: "By hand", hint: "HR starts it, optionally for one employee" },
];

export function fieldsFor(cat: AutomationCatalogue, d: Pick<WorkflowInput, "trigger_type" | "trigger_event">): Option[] {
  if (d.trigger_type === "event") return [...(cat.events.find((e) => e.key === d.trigger_event)?.fields ?? []), ...cat.common_fields];
  if (d.trigger_type === "manual") return [...cat.manual_fields, ...cat.common_fields];
  return cat.common_fields;
}

function aboutEmployee(cat: AutomationCatalogue, d: Pick<WorkflowInput, "trigger_type" | "trigger_event">) {
  if (d.trigger_type === "event") return !!cat.events.find((e) => e.key === d.trigger_event)?.has_employee;
  return d.trigger_type === "manual";
}

function newStep(type: WfStep["type"], cat: AutomationCatalogue, d: WorkflowInput): WfStep {
  switch (type) {
    case "notify":
      return { type, recipients: [{ kind: "role", role: "hr_manager" }], title: "", body: "", link: "" };
    case "request_approval":
      return { type, title: "", description: "", approver: aboutEmployee(cat, d) ? "manager" : "hr", on_reject: "stop" };
    case "wait":
      return { type, days: 1, hours: 0 };
    case "condition":
      return { type, conditions: [{ field: fieldsFor(cat, d)[0]?.key ?? "today", op: "equals", value: "" }], match: "all" };
  }
}

/** Strip what doesn't apply to the chosen trigger and blank optional text, as the API expects. */
function payload(d: WorkflowInput): WorkflowInput {
  const steps = d.steps.map((s): WfStep => {
    if (s.type === "notify") return { ...s, body: s.body?.trim() || null, link: s.link?.trim() || null };
    if (s.type === "request_approval") return { ...s, description: s.description?.trim() || null };
    if (s.type === "condition") return { ...s, conditions: s.conditions.map(cleanCondition) };
    return s;
  });
  return {
    ...d, name: d.name.trim(), description: d.description?.trim() || null, steps,
    trigger_event: d.trigger_type === "event" ? d.trigger_event : null,
    schedule: d.trigger_type === "schedule" ? d.schedule : null,
    conditions: d.trigger_type === "event" ? d.conditions.map(cleanCondition) : [],
  };
}

const cleanCondition = (c: WfCondition): WfCondition =>
  ({ ...c, value: c.op === "is_empty" || c.op === "is_not_empty" ? null : c.value?.trim() || null });

export function WorkflowBuilder({ open, workflow, catalogue, onClose, onSaved }: {
  open: boolean; workflow: Workflow | null; catalogue: AutomationCatalogue | undefined; onClose: () => void; onSaved: () => void;
}) {
  return (
    <Sheet open={open} onOpenChange={(v) => !v && onClose()}>
      <SheetContent side="right" className="bg-card w-full overflow-y-auto sm:w-[46rem]" aria-describedby={undefined}>
        <div className="bg-card sticky top-0 z-10 flex items-center justify-between gap-2 border-b px-5 py-4">
          <SheetTitle className="truncate text-base font-semibold">{workflow ? `Edit ${workflow.name}` : "New workflow"}</SheetTitle>
          <Button size="icon-sm" variant="ghost" aria-label="Close" onClick={onClose}><X /></Button>
        </div>
        {open && catalogue && <Builder key={workflow?.id ?? "new"} workflow={workflow} cat={catalogue} onClose={onClose} onSaved={onSaved} />}
      </SheetContent>
    </Sheet>
  );
}

function Builder({ workflow, cat, onClose, onSaved }: { workflow: Workflow | null; cat: AutomationCatalogue; onClose: () => void; onSaved: () => void }) {
  const [draft, setDraft] = useState<WorkflowInput | null>(workflow ? toInput(workflow) : null);
  // Templates only list what they set; fill in the rest from the blank workflow.
  if (!draft) return <TemplatePicker cat={cat} onPick={(t) => setDraft({ ...structuredClone(BLANK), ...structuredClone(t) })} />;
  return <Editor workflow={workflow} draft={draft} setDraft={setDraft} cat={cat} onClose={onClose} onSaved={onSaved} />;
}

function TemplatePicker({ cat, onPick }: { cat: AutomationCatalogue; onPick: (t: WorkflowInput) => void }) {
  return (
    <div className="space-y-3 p-5">
      <p className="text-muted-foreground text-sm">Start from a template and adjust it, or start blank. Nothing runs until you switch the workflow on.</p>
      <button onClick={() => onPick(BLANK)} className="hover:bg-accent flex w-full items-start gap-3 rounded-lg border border-dashed p-4 text-left transition-colors">
        <Plus className="text-muted-foreground mt-0.5 size-5" />
        <div><p className="text-sm font-medium">Blank workflow</p><p className="text-muted-foreground text-xs">Choose a trigger and add steps yourself.</p></div>
      </button>
      {cat.templates.map((t) => {
        const Icon = TRIGGER_ICON[t.trigger_type];
        return (
          <button key={t.name} onClick={() => onPick(t)} className="hover:bg-accent flex w-full items-start gap-3 rounded-lg border p-4 text-left transition-colors">
            <Icon className="text-primary mt-0.5 size-5 shrink-0" />
            <div className="min-w-0 space-y-1">
              <p className="text-sm font-medium">{t.name}</p>
              <p className="text-muted-foreground text-xs">{t.description}</p>
              <p className="flex flex-wrap gap-1.5 pt-1">
                <Badge variant="outline">{describeTrigger(t, cat)}</Badge>
                {t.steps.map((s, i) => <Badge key={i} variant="muted">{describeStep(s)}</Badge>)}
              </p>
            </div>
          </button>
        );
      })}
    </div>
  );
}

function Editor({ workflow, draft, setDraft, cat, onClose, onSaved }: {
  workflow: Workflow | null; draft: WorkflowInput; setDraft: (d: WorkflowInput) => void; cat: AutomationCatalogue; onClose: () => void; onSaved: () => void;
}) {
  const save = useSaveWorkflow();
  const fields = fieldsFor(cat, draft);
  const employee = aboutEmployee(cat, draft);
  const set = (patch: Partial<WorkflowInput>) => setDraft({ ...draft, ...patch });
  const setStep = (i: number, s: WfStep) => set({ steps: draft.steps.map((x, j) => (j === i ? s : x)) });
  const move = (i: number, by: number) => {
    const steps = [...draft.steps];
    [steps[i], steps[i + by]] = [steps[i + by], steps[i]];
    set({ steps });
  };
  const event = cat.events.find((e) => e.key === draft.trigger_event);

  return (
    <form className="space-y-6 p-5" onSubmit={(e) => {
      e.preventDefault();
      save.mutate({ id: workflow?.id, ...payload(draft) }, { onSuccess: onSaved });
    }}>
      {workflow?.is_active && (
        <p className="bg-warning/12 rounded-md px-3 py-2 text-xs">
          This workflow is on. Saving creates version {workflow.version + 1}; runs already in progress finish with version {workflow.version}.
        </p>
      )}
      <section className="grid gap-4 sm:grid-cols-2">
        <FormField label="Name" htmlFor="wf-name" required>
          <Input id="wf-name" value={draft.name} maxLength={120} onChange={(e) => set({ name: e.target.value })} />
        </FormField>
        <FormField label="If a step fails" htmlFor="wf-attempts" hint="Retries wait 1, 5, 15 then 60 minutes">
          <Select value={String(draft.max_attempts)} onValueChange={(v) => set({ max_attempts: Number(v) })}>
            <SelectTrigger id="wf-attempts"><SelectValue /></SelectTrigger>
            <SelectContent>
              {[1, 2, 3, 4, 5].map((n) => <SelectItem key={n} value={String(n)}>{n === 1 ? "Don't retry" : `Try up to ${n} times`}</SelectItem>)}
            </SelectContent>
          </Select>
        </FormField>
        <FormField label="Description" htmlFor="wf-desc" className="sm:col-span-2">
          <Textarea id="wf-desc" rows={2} maxLength={1000} value={draft.description ?? ""} onChange={(e) => set({ description: e.target.value })} />
        </FormField>
      </section>

      <section className="space-y-3">
        <h3 className="text-sm font-semibold">1. Start</h3>
        <div className="grid gap-2 sm:grid-cols-3" role="radiogroup" aria-label="How it starts">
          {TRIGGERS.map((t) => {
            const Icon = TRIGGER_ICON[t.key];
            const on = draft.trigger_type === t.key;
            return (
              <button key={t.key} type="button" role="radio" aria-checked={on}
                      onClick={() => set({ trigger_type: t.key, schedule: t.key === "schedule" ? draft.schedule ?? { frequency: "weekly", time: "09:00", weekday: 0 } : draft.schedule })}
                      className={cn("rounded-lg border p-3 text-left transition-colors", on ? "border-primary bg-primary/5" : "hover:bg-accent")}>
                <Icon className={cn("mb-1.5 size-4", on ? "text-primary" : "text-muted-foreground")} />
                <p className="text-sm font-medium">{t.label}</p>
                <p className="text-muted-foreground text-xs">{t.hint}</p>
              </button>
            );
          })}
        </div>
        {draft.trigger_type === "event" && (
          <>
            <FormField label="Event" htmlFor="wf-event" hint={event?.description}>
              <Select value={draft.trigger_event ?? ""} onValueChange={(v) => set({ trigger_event: v, conditions: [] })}>
                <SelectTrigger id="wf-event"><SelectValue placeholder="Choose an event" /></SelectTrigger>
                <SelectContent>{cat.events.map((e) => <SelectItem key={e.key} value={e.key}>{e.label}</SelectItem>)}</SelectContent>
              </Select>
            </FormField>
            <div className="space-y-2">
              <p className="text-sm font-medium">Only start if <span className="text-muted-foreground font-normal">(optional)</span></p>
              <ConditionsEditor id="wf-cond" conditions={draft.conditions} fields={fields} operators={cat.operators}
                                onChange={(conditions) => set({ conditions })} allowEmpty />
            </div>
          </>
        )}
        {draft.trigger_type === "schedule" && draft.schedule && (
          <div className="grid gap-4 sm:grid-cols-3">
            <FormField label="Repeats" htmlFor="wf-freq">
              <Select value={draft.schedule.frequency} onValueChange={(v) => set({ schedule: { ...draft.schedule!, frequency: v as "daily", weekday: draft.schedule!.weekday ?? 0, day: draft.schedule!.day ?? 1 } })}>
                <SelectTrigger id="wf-freq"><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="daily">Every day</SelectItem>
                  <SelectItem value="weekly">Every week</SelectItem>
                  <SelectItem value="monthly">Every month</SelectItem>
                </SelectContent>
              </Select>
            </FormField>
            {draft.schedule.frequency === "weekly" && (
              <FormField label="On" htmlFor="wf-weekday">
                <Select value={String(draft.schedule.weekday ?? 0)} onValueChange={(v) => set({ schedule: { ...draft.schedule!, weekday: Number(v) } })}>
                  <SelectTrigger id="wf-weekday"><SelectValue /></SelectTrigger>
                  <SelectContent>{WEEKDAYS.map((d, i) => <SelectItem key={d} value={String(i)}>{d}</SelectItem>)}</SelectContent>
                </Select>
              </FormField>
            )}
            {draft.schedule.frequency === "monthly" && (
              <FormField label="On the" htmlFor="wf-day" hint="Up to the 28th, so every month has it">
                <Select value={String(draft.schedule.day ?? 1)} onValueChange={(v) => set({ schedule: { ...draft.schedule!, day: Number(v) } })}>
                  <SelectTrigger id="wf-day"><SelectValue /></SelectTrigger>
                  <SelectContent>{Array.from({ length: 28 }, (_, i) => <SelectItem key={i} value={String(i + 1)}>{ordinal(i + 1)}</SelectItem>)}</SelectContent>
                </Select>
              </FormField>
            )}
            <FormField label="At" htmlFor="wf-time" hint="Organisation time zone">
              <Input id="wf-time" type="time" value={draft.schedule.time} onChange={(e) => set({ schedule: { ...draft.schedule!, time: e.target.value } })} />
            </FormField>
          </div>
        )}
        {draft.trigger_type === "manual" && (
          <p className="text-muted-foreground text-xs">Someone with permission to manage workflows starts each run from the Studio. If the steps mention an employee, they choose who.</p>
        )}
      </section>

      <section className="space-y-3">
        <h3 className="text-sm font-semibold">2. Steps <span className="text-muted-foreground font-normal">({draft.steps.length} of 10)</span></h3>
        {!draft.steps.length && <p className="text-muted-foreground rounded-lg border border-dashed p-4 text-center text-sm">Add the first step.</p>}
        <ol className="space-y-3">
          {draft.steps.map((s, i) => (
            <StepCard key={i} index={i} step={s} count={draft.steps.length} cat={cat} fields={fields} employee={employee}
                      onChange={(x) => setStep(i, x)} onMove={(by) => move(i, by)}
                      onRemove={() => set({ steps: draft.steps.filter((_, j) => j !== i) })} />
          ))}
        </ol>
        {draft.steps.length < 10 && (
          <DropdownMenu>
            <DropdownMenuTrigger asChild><Button type="button" variant="outline" size="sm"><Plus /> Add a step</Button></DropdownMenuTrigger>
            <DropdownMenuContent align="start">
              {cat.step_types.map((t) => (
                <DropdownMenuItem key={t.key} onSelect={() => set({ steps: [...draft.steps, newStep(t.key as WfStep["type"], cat, draft)] })}>{t.label}</DropdownMenuItem>
              ))}
            </DropdownMenuContent>
          </DropdownMenu>
        )}
      </section>

      <FormError message={save.error?.message} />
      <div className="bg-card sticky bottom-0 -mx-5 flex justify-end gap-2 border-t px-5 py-3">
        <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
        <Button type="submit" disabled={save.isPending || !draft.steps.length}>
          {save.isPending ? "Saving…" : workflow ? "Save changes" : "Save (switched off)"}
        </Button>
      </div>
    </form>
  );
}

function FieldInsert({ id, fields, onInsert }: { id: string; fields: Option[]; onInsert: (token: string) => void }) {
  return (
    <Select value="" onValueChange={(v) => onInsert(`{{${v}}}`)}>
      <SelectTrigger id={id} className="h-7 w-auto gap-1 px-2 text-xs" aria-label="Insert a field"><FileText className="size-3.5" /> Insert field</SelectTrigger>
      <SelectContent>{fields.map((f) => <SelectItem key={f.key} value={f.key}>{f.label}</SelectItem>)}</SelectContent>
    </Select>
  );
}

function TextWithFields({ id, label, value, onChange, fields, multiline, required, max }: {
  id: string; label: string; value: string; onChange: (v: string) => void; fields: Option[]; multiline?: boolean; required?: boolean; max: number;
}) {
  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between gap-2">
        <label htmlFor={id} className="text-sm font-medium">{label}{required && <span className="text-destructive"> *</span>}</label>
        <FieldInsert id={`${id}-field`} fields={fields} onInsert={(t) => onChange(value + (value && !value.endsWith(" ") ? " " : "") + t)} />
      </div>
      {multiline
        ? <Textarea id={id} rows={2} maxLength={max} value={value} onChange={(e) => onChange(e.target.value)} />
        : <Input id={id} maxLength={max} value={value} onChange={(e) => onChange(e.target.value)} />}
    </div>
  );
}

function StepCard({ index, step, count, cat, fields, employee, onChange, onMove, onRemove }: {
  index: number; step: WfStep; count: number; cat: AutomationCatalogue; fields: Option[]; employee: boolean;
  onChange: (s: WfStep) => void; onMove: (by: number) => void; onRemove: () => void;
}) {
  const id = `st${index}`;
  return (
    <li className="rounded-lg border" aria-label={`Step ${index + 1}`}>
      <div className="bg-muted/40 flex items-center gap-2 border-b px-3 py-2">
        <span className="bg-primary text-primary-foreground grid size-5 place-items-center rounded-full text-xs font-medium">{index + 1}</span>
        <span className="min-w-0 flex-1 truncate text-sm font-medium">{cat.step_types.find((t) => t.key === step.type)?.label}</span>
        <Button type="button" size="icon-sm" variant="ghost" aria-label={`Move step ${index + 1} up`} disabled={index === 0} onClick={() => onMove(-1)}><ArrowUp /></Button>
        <Button type="button" size="icon-sm" variant="ghost" aria-label={`Move step ${index + 1} down`} disabled={index === count - 1} onClick={() => onMove(1)}><ArrowDown /></Button>
        <Button type="button" size="icon-sm" variant="ghost" aria-label={`Remove step ${index + 1}`} onClick={onRemove}><Trash2 /></Button>
      </div>
      <div className="space-y-3 p-3">
        {step.type === "notify" && (
          <>
            <Recipients id={id} recipients={step.recipients} roles={cat.roles} employee={employee} onChange={(recipients) => onChange({ ...step, recipients })} />
            <TextWithFields id={`${id}-title`} label="Title" required max={200} fields={fields} value={step.title} onChange={(title) => onChange({ ...step, title })} />
            <TextWithFields id={`${id}-body`} label="Message" multiline max={2000} fields={fields} value={step.body ?? ""} onChange={(body) => onChange({ ...step, body })} />
            <FormField label="Link to a RayHR page" htmlFor={`${id}-link`} hint="Optional, e.g. /leave">
              <Input id={`${id}-link`} maxLength={300} placeholder="/" value={step.link ?? ""} onChange={(e) => onChange({ ...step, link: e.target.value })} />
            </FormField>
            <EmailOption id={`${id}-email`} checked={!!step.email} onChange={(email) => onChange({ ...step, email })} />
          </>
        )}
        {step.type === "request_approval" && (
          <>
            <TextWithFields id={`${id}-title`} label="What to approve" required max={200} fields={fields} value={step.title} onChange={(title) => onChange({ ...step, title })} />
            <TextWithFields id={`${id}-desc`} label="Details" multiline max={2000} fields={fields} value={step.description ?? ""} onChange={(description) => onChange({ ...step, description })} />
            <div className="grid gap-3 sm:grid-cols-2">
              <FormField label="Who approves" htmlFor={`${id}-approver`}>
                <Select value={step.approver} onValueChange={(v) => onChange({ ...step, approver: v as "hr" })}>
                  <SelectTrigger id={`${id}-approver`}><SelectValue /></SelectTrigger>
                  <SelectContent>
                    {cat.approvers.filter((a) => employee || a.key !== "manager").map((a) => <SelectItem key={a.key} value={a.key}>{a.label}</SelectItem>)}
                  </SelectContent>
                </Select>
              </FormField>
              <FormField label="If rejected" htmlFor={`${id}-reject`}>
                <Select value={step.on_reject} onValueChange={(v) => onChange({ ...step, on_reject: v as "stop" })}>
                  <SelectTrigger id={`${id}-reject`}><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="stop">Stop the workflow</SelectItem>
                    <SelectItem value="continue">Carry on with the next step</SelectItem>
                  </SelectContent>
                </Select>
              </FormField>
            </div>
            <p className="text-muted-foreground text-xs">The request appears in the Approval Centre. The workflow waits until a person decides; it can&apos;t approve anything itself.</p>
          </>
        )}
        {step.type === "wait" && (
          <div className="flex flex-wrap items-end gap-3">
            <FormField label="Days" htmlFor={`${id}-days`}>
              <Input id={`${id}-days`} type="number" min={0} max={90} className="w-24" value={step.days} onChange={(e) => onChange({ ...step, days: Number(e.target.value) })} />
            </FormField>
            <FormField label="Hours" htmlFor={`${id}-hours`}>
              <Input id={`${id}-hours`} type="number" min={0} max={23} className="w-24" value={step.hours} onChange={(e) => onChange({ ...step, hours: Number(e.target.value) })} />
            </FormField>
          </div>
        )}
        {step.type === "condition" && (
          <>
            <ConditionsEditor id={`${id}-cond`} conditions={step.conditions} fields={fields} operators={cat.operators}
                              onChange={(conditions) => onChange({ ...step, conditions })} />
            {step.conditions.length > 1 && (
              <FormField label="Continue when" htmlFor={`${id}-match`}>
                <Select value={step.match} onValueChange={(v) => onChange({ ...step, match: v as "all" })}>
                  <SelectTrigger id={`${id}-match`} className="w-60"><SelectValue /></SelectTrigger>
                  <SelectContent>
                    <SelectItem value="all">All conditions hold</SelectItem>
                    <SelectItem value="any">Any condition holds</SelectItem>
                  </SelectContent>
                </Select>
              </FormField>
            )}
            <p className="text-muted-foreground text-xs">If they don&apos;t hold, the run stops here and later steps are skipped.</p>
          </>
        )}
      </div>
    </li>
  );
}

function EmailOption({ id, checked, onChange }: { id: string; checked: boolean; onChange: (v: boolean) => void }) {
  const { data: status } = useEmailStatus();
  return (
    <div className="space-y-1">
      <label htmlFor={id} className="flex items-center gap-2 text-sm">
        <input id={id} type="checkbox" className="accent-primary size-4" checked={checked} onChange={(e) => onChange(e.target.checked)} /> Also send by email
      </label>
      <p className="text-muted-foreground pl-6 text-xs">
        {status?.mode === "not_configured"
          ? "Email delivery isn't set up yet, so for now this step notifies in RayHR only."
          : "People who have switched email off in their settings get the in-app notification only."}
      </p>
    </div>
  );
}

function Recipients({ id, recipients, roles, employee, onChange }: {
  id: string; recipients: WfRecipient[]; roles: Option[]; employee: boolean; onChange: (r: WfRecipient[]) => void;
}) {
  const has = (r: WfRecipient) => recipients.some((x) => x.kind === r.kind && (r.kind !== "role" || x.role === r.role));
  const toggle = (r: WfRecipient) => onChange(has(r) ? recipients.filter((x) => !(x.kind === r.kind && (r.kind !== "role" || x.role === r.role))) : [...recipients, r]);
  const options: { r: WfRecipient; label: string }[] = [
    ...(employee ? [{ r: { kind: "employee" } as WfRecipient, label: "The employee" }, { r: { kind: "manager" } as WfRecipient, label: "Their line manager" }] : []),
    ...roles.map((o) => ({ r: { kind: "role", role: o.key } as WfRecipient, label: `Everyone: ${o.label}` })),
  ];
  return (
    <fieldset className="space-y-1.5">
      <legend className="text-sm font-medium">Send to <span className="text-destructive">*</span></legend>
      <div className="grid gap-1.5 sm:grid-cols-2">
        {options.map(({ r, label }, i) => (
          <label key={i} htmlFor={`${id}-to-${i}`} className="flex items-center gap-2 text-sm">
            <input id={`${id}-to-${i}`} type="checkbox" className="accent-primary size-4" checked={has(r)} onChange={() => toggle(r)} /> {label}
          </label>
        ))}
      </div>
      {recipients.some((r) => r.kind === "user") && <p className="text-muted-foreground text-xs">Also sends to specific people chosen through the API.</p>}
    </fieldset>
  );
}

function ConditionsEditor({ id, conditions, fields, operators, onChange, allowEmpty }: {
  id: string; conditions: WfCondition[]; fields: Option[]; operators: Option[]; onChange: (c: WfCondition[]) => void; allowEmpty?: boolean;
}) {
  const set = (i: number, patch: Partial<WfCondition>) => onChange(conditions.map((c, j) => (j === i ? { ...c, ...patch } : c)));
  return (
    <div className="space-y-2">
      {conditions.map((c, i) => (
        <div key={i} className="flex flex-wrap items-center gap-2">
          <Select value={c.field} onValueChange={(v) => set(i, { field: v })}>
            <SelectTrigger className="w-48" aria-label={`Condition ${i + 1} field`} id={`${id}-${i}-field`}><SelectValue /></SelectTrigger>
            <SelectContent>{fields.map((f) => <SelectItem key={f.key} value={f.key}>{f.label}</SelectItem>)}</SelectContent>
          </Select>
          <Select value={c.op} onValueChange={(v) => set(i, { op: v as WfCondition["op"] })}>
            <SelectTrigger className="w-36" aria-label={`Condition ${i + 1} test`}><SelectValue /></SelectTrigger>
            <SelectContent>{operators.map((o) => <SelectItem key={o.key} value={o.key}>{o.label}</SelectItem>)}</SelectContent>
          </Select>
          {c.op !== "is_empty" && c.op !== "is_not_empty" && (
            <Input className="w-44" aria-label={`Condition ${i + 1} value`} maxLength={200} value={c.value ?? ""} onChange={(e) => set(i, { value: e.target.value })} />
          )}
          {(allowEmpty || conditions.length > 1) && (
            <Button type="button" size="icon-sm" variant="ghost" aria-label={`Remove condition ${i + 1}`} onClick={() => onChange(conditions.filter((_, j) => j !== i))}><X /></Button>
          )}
        </div>
      ))}
      {conditions.length < 5 && (
        <Button type="button" size="sm" variant="ghost" onClick={() => onChange([...conditions, { field: fields[0]?.key ?? "today", op: "equals", value: "" }])}>
          <Plus /> Add a condition
        </Button>
      )}
      {!!conditions.length && <p className="text-muted-foreground text-xs">Text comparisons ignore upper and lower case.</p>}
    </div>
  );
}
