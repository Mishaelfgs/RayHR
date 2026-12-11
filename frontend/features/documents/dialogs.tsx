"use client";

import { useState } from "react";
import { CheckCircle2, Circle } from "lucide-react";

import { EmployeePicker, type PickedEmployee } from "@/components/forms/employee-picker";
import { FormError, FormField } from "@/components/forms/form-field";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { formatDate } from "@/lib/utils";
import {
  useAckStatus, useDeleteDocument, useGenerateDocument, usePlaceholders, usePreviewTemplate, useSaveTemplate, useUploadDocument,
} from "@/services/queries";
import type { DocTemplate, DocumentCategory, DocumentVisibility, HRDocument } from "@/types/api";
import { ACCEPT, CATEGORIES, CATEGORY_LABEL, MAX_BYTES, VISIBILITY, formatBytes } from "./labels";

function Check({ id, checked, onChange, label, hint }: { id: string; checked: boolean; onChange: (v: boolean) => void; label: string; hint?: string }) {
  return (
    <label htmlFor={id} className="flex cursor-pointer items-start gap-2.5 text-sm">
      <input id={id} type="checkbox" className="accent-primary mt-0.5 size-4" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      <span>{label}{hint && <span className="text-muted-foreground block text-xs">{hint}</span>}</span>
    </label>
  );
}

// --- Upload --------------------------------------------------------------------------------

export type UploadTarget = { kind: "mine" } | { kind: "company" } | { kind: "employee"; employee: PickedEmployee | null };

export function UploadDialog({ target, manage, onClose }: { target: UploadTarget | null; manage: boolean; onClose: () => void }) {
  return (
    <Dialog open={!!target} onOpenChange={(v) => !v && onClose()}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-lg">
        {target && <UploadForm target={target} manage={manage} onClose={onClose} />}
      </DialogContent>
    </Dialog>
  );
}

function UploadForm({ target, manage, onClose }: { target: UploadTarget; manage: boolean; onClose: () => void }) {
  const company = target.kind === "company";
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState("");
  const [category, setCategory] = useState<DocumentCategory>(company ? "policy" : "other");
  const [visibility, setVisibility] = useState<DocumentVisibility>(company ? "company" : manage ? "private" : "shared");
  const [person, setPerson] = useState<PickedEmployee | null>(target.kind === "employee" ? target.employee : null);
  const [ack, setAck] = useState(false);
  const [expires, setExpires] = useState("");
  const [description, setDescription] = useState("");
  const [localError, setLocalError] = useState<string | null>(null);
  const upload = useUploadDocument();
  const options: DocumentVisibility[] = company ? ["company"] : manage ? ["shared", "private", "hr_only"] : ["shared", "private"];

  return (
    <form className="grid gap-4" onSubmit={(e) => {
      e.preventDefault();
      if (!file) return;
      const form = new FormData();
      form.append("file", file);
      form.append("title", title.trim());
      form.append("category", category);
      form.append("visibility", visibility);
      if (target.kind === "employee" && person) form.append("employee_id", person.id);
      if (description.trim()) form.append("description", description.trim());
      if (ack) form.append("requires_acknowledgement", "true");
      if (expires) form.append("expires_on", expires);
      upload.mutate(form, { onSuccess: onClose });
    }}>
      <DialogHeader>
        <DialogTitle>{company ? "Publish a company document" : target.kind === "mine" ? "Upload to my record" : "Upload to an employee's record"}</DialogTitle>
        <DialogDescription>PDF, images, Word, Excel, text or CSV, up to 10 MB. The file is checked and stored securely; every download of an employee document is recorded.</DialogDescription>
      </DialogHeader>
      {target.kind === "employee" && (
        <FormField label="Employee" htmlFor="up-person" required>
          <EmployeePicker id="up-person" value={person} onChange={setPerson} />
        </FormField>
      )}
      <FormField label="File" htmlFor="up-file" required>
        <Input id="up-file" type="file" accept={ACCEPT} required className="file:mr-3 file:border-0 file:bg-transparent file:text-sm file:font-medium"
               onChange={(e) => {
                 const f = e.target.files?.[0] ?? null;
                 setLocalError(f && f.size > MAX_BYTES ? `That file is ${formatBytes(f.size)}; the limit is 10 MB.` : null);
                 setFile(f && f.size <= MAX_BYTES ? f : null);
                 if (f && !title) setTitle(f.name.replace(/\.[^.]+$/, "").replace(/[-_]+/g, " ").slice(0, 200));
               }} />
      </FormField>
      <FormField label="Title" htmlFor="up-title" required>
        <Input id="up-title" required minLength={2} maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} />
      </FormField>
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="Category" htmlFor="up-cat">
          <Select value={category} onValueChange={(v) => setCategory(v as DocumentCategory)}>
            <SelectTrigger id="up-cat"><SelectValue /></SelectTrigger>
            <SelectContent>{CATEGORIES.map((c) => <SelectItem key={c} value={c}>{CATEGORY_LABEL[c]}</SelectItem>)}</SelectContent>
          </Select>
        </FormField>
        <FormField label="Expires on" htmlFor="up-exp" hint="For visas, certificates and checks">
          <Input id="up-exp" type="date" value={expires} onChange={(e) => setExpires(e.target.value)} />
        </FormField>
      </div>
      {!company && (
        <FormField label="Who can see it" htmlFor="up-vis" hint={VISIBILITY[visibility].hint}>
          <Select value={visibility} onValueChange={(v) => { setVisibility(v as DocumentVisibility); if (v === "hr_only") setAck(false); }}>
            <SelectTrigger id="up-vis"><SelectValue /></SelectTrigger>
            <SelectContent>{options.map((v) => <SelectItem key={v} value={v}>{VISIBILITY[v].label}</SelectItem>)}</SelectContent>
          </Select>
        </FormField>
      )}
      <FormField label="Description" htmlFor="up-desc">
        <Textarea id="up-desc" rows={2} maxLength={2000} value={description} onChange={(e) => setDescription(e.target.value)} />
      </FormField>
      {manage && visibility !== "hr_only" && (
        <Check id="up-ack" checked={ack} onChange={setAck} label="Ask for an acknowledgement"
               hint={company ? "Everyone is notified and asked to confirm they've read it." : "The employee is asked to confirm they've read it."} />
      )}
      <FormError message={localError ?? upload.error?.message} />
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
        <Button type="submit" disabled={upload.isPending || !file || title.trim().length < 2 || (target.kind === "employee" && !person)}>
          {upload.isPending ? "Uploading…" : "Upload"}
        </Button>
      </DialogFooter>
    </form>
  );
}

// --- Delete --------------------------------------------------------------------------------

export function DeleteDialog({ doc, onClose }: { doc: HRDocument | null; onClose: () => void }) {
  const del = useDeleteDocument();
  const [reason, setReason] = useState("");
  return (
    <Dialog open={!!doc} onOpenChange={(v) => { if (!v) { onClose(); setReason(""); del.reset(); } }}>
      <DialogContent className="sm:max-w-md">
        {doc && (
          <form className="grid gap-4" onSubmit={(e) => {
            e.preventDefault();
            del.mutate({ id: doc.id, reason: reason.trim() }, { onSuccess: () => { setReason(""); onClose(); } });
          }}>
            <DialogHeader>
              <DialogTitle>Delete {doc.title}?</DialogTitle>
              <DialogDescription>The file is removed. A record of who deleted it, when and why stays in the audit trail.</DialogDescription>
            </DialogHeader>
            <FormField label="Reason (required)" htmlFor="del-reason">
              <Textarea id="del-reason" rows={2} required minLength={3} maxLength={1000} value={reason} onChange={(e) => setReason(e.target.value)} />
            </FormField>
            <FormError message={del.error?.message} />
            <DialogFooter>
              <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
              <Button type="submit" variant="destructive" disabled={del.isPending || reason.trim().length < 3}>{del.isPending ? "Deleting…" : "Delete"}</Button>
            </DialogFooter>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
}

// --- Acknowledgement status ----------------------------------------------------------------

export function AckDialog({ doc, onClose }: { doc: HRDocument | null; onClose: () => void }) {
  const q = useAckStatus(doc?.id ?? null);
  const [showAll, setShowAll] = useState(false);
  const rows = q.data?.rows ?? [];
  const shown = showAll ? rows : rows.filter((r) => !r.acknowledged_at);
  return (
    <Dialog open={!!doc} onOpenChange={(v) => !v && onClose()}>
      <DialogContent className="max-h-[85vh] overflow-y-auto sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Acknowledgements: {doc?.title}</DialogTitle>
          <DialogDescription>
            {q.data ? `${q.data.acknowledged} of ${q.data.total} ${doc?.employee ? "" : "current staff "}have confirmed they've read it.` : "Loading…"}
          </DialogDescription>
        </DialogHeader>
        {q.isLoading ? <Skeleton className="h-40" /> : (
          <>
            <Button size="sm" variant="link" className="h-auto w-fit px-0" onClick={() => setShowAll(!showAll)}>
              {showAll ? "Show only outstanding" : "Show everyone"}
            </Button>
            {shown.length === 0 ? <p className="text-muted-foreground text-sm">Everyone has acknowledged it.</p> : (
              <ul className="divide-y rounded-md border">
                {shown.map((r) => (
                  <li key={r.employee.id} className="flex items-center gap-2 px-3 py-2 text-sm">
                    {r.acknowledged_at ? <CheckCircle2 className="text-success size-4" /> : <Circle className="text-muted-foreground size-4" />}
                    <span className="flex-1">{r.employee.full_name} <span className="text-muted-foreground text-xs">{r.employee.job_title}</span></span>
                    <span className="text-muted-foreground text-xs">{r.acknowledged_at ? formatDate(r.acknowledged_at) : "Outstanding"}</span>
                  </li>
                ))}
              </ul>
            )}
          </>
        )}
        <DialogFooter><Button variant="outline" onClick={onClose}>Close</Button></DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

// --- Templates -----------------------------------------------------------------------------

export function TemplateDialog({ template, onClose }: { template: DocTemplate | "new" | null; onClose: () => void }) {
  return (
    <Dialog open={!!template} onOpenChange={(v) => !v && onClose()}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-2xl">
        {template && <TemplateForm key={template === "new" ? "new" : template.id} template={template} onClose={onClose} />}
      </DialogContent>
    </Dialog>
  );
}

function TemplateForm({ template, onClose }: { template: DocTemplate | "new"; onClose: () => void }) {
  const isNew = template === "new";
  const [name, setName] = useState(isNew ? "" : template.name);
  const [category, setCategory] = useState<DocumentCategory>(isNew ? "letter" : template.category);
  const [description, setDescription] = useState(isNew ? "" : template.description ?? "");
  const [body, setBody] = useState(isNew ? "" : template.body);
  const placeholders = usePlaceholders();
  const save = useSaveTemplate();
  const insert = (key: string) => {
    const el = document.getElementById("tp-body") as HTMLTextAreaElement | null;
    const token = `{{${key}}}`;
    if (!el) return setBody(body + token);
    const { selectionStart: a, selectionEnd: b } = el;
    setBody(body.slice(0, a) + token + body.slice(b));
    requestAnimationFrame(() => { el.focus(); el.setSelectionRange(a + token.length, a + token.length); });
  };
  return (
    <form className="grid gap-4" onSubmit={(e) => {
      e.preventDefault();
      save.mutate({ id: isNew ? undefined : template.id, name: name.trim(), category, description: description.trim() || null, body },
        { onSuccess: onClose });
    }}>
      <DialogHeader>
        <DialogTitle>{isNew ? "New letter template" : `Edit ${template.name}`}</DialogTitle>
        <DialogDescription>Plain text. Placeholders are filled from the employee&apos;s record when a letter is generated; if a value is missing, generation stops so nothing goes out with a blank.</DialogDescription>
      </DialogHeader>
      <div className="grid gap-4 sm:grid-cols-[1fr_12rem]">
        <FormField label="Name" htmlFor="tp-name" required>
          <Input id="tp-name" required minLength={2} maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />
        </FormField>
        <FormField label="Category" htmlFor="tp-cat">
          <Select value={category} onValueChange={(v) => setCategory(v as DocumentCategory)}>
            <SelectTrigger id="tp-cat"><SelectValue /></SelectTrigger>
            <SelectContent>{CATEGORIES.map((c) => <SelectItem key={c} value={c}>{CATEGORY_LABEL[c]}</SelectItem>)}</SelectContent>
          </Select>
        </FormField>
      </div>
      <FormField label="Description" htmlFor="tp-desc">
        <Input id="tp-desc" maxLength={1000} value={description} onChange={(e) => setDescription(e.target.value)} />
      </FormField>
      <FormField label="Text" htmlFor="tp-body" required>
        <Textarea id="tp-body" rows={12} required minLength={10} maxLength={20000} className="font-mono text-xs" value={body} onChange={(e) => setBody(e.target.value)} />
      </FormField>
      <div className="grid gap-1.5">
        <p className="text-muted-foreground text-xs">Insert a placeholder:</p>
        <div className="flex flex-wrap gap-1.5">
          {(placeholders.data ?? []).map((p) => (
            <button key={p.key} type="button" title={p.description} onClick={() => insert(p.key)}
                    className="bg-muted hover:bg-accent rounded px-1.5 py-0.5 font-mono text-[11px]">{p.key}</button>
          ))}
        </div>
      </div>
      <FormError message={save.error?.message} />
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
        <Button type="submit" disabled={save.isPending}>{save.isPending ? "Saving…" : isNew ? "Add template" : "Save changes"}</Button>
      </DialogFooter>
    </form>
  );
}

export function GenerateDialog({ template, onClose }: { template: DocTemplate | null; onClose: () => void }) {
  return (
    <Dialog open={!!template} onOpenChange={(v) => !v && onClose()}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-2xl">
        {template && <GenerateForm key={template.id} template={template} onClose={onClose} />}
      </DialogContent>
    </Dialog>
  );
}

function GenerateForm({ template, onClose }: { template: DocTemplate; onClose: () => void }) {
  const [person, setPerson] = useState<PickedEmployee | null>(null);
  const [visibility, setVisibility] = useState<DocumentVisibility>("private");
  const [ack, setAck] = useState(false);
  const [title, setTitle] = useState("");
  const preview = usePreviewTemplate();
  const generate = useGenerateDocument();
  const pick = (p: PickedEmployee | null) => {
    setPerson(p);
    generate.reset();
    if (p) preview.mutate({ id: template.id, employee_id: p.id }, { onSuccess: (r) => setTitle(r.title) });
    else preview.reset();
  };
  const done = generate.data;
  return (
    <form className="grid gap-4" onSubmit={(e) => {
      e.preventDefault();
      if (person) generate.mutate({ id: template.id, employee_id: person.id, title: title.trim() || null, visibility, requires_acknowledgement: ack });
    }}>
      <DialogHeader>
        <DialogTitle>Generate: {template.name}</DialogTitle>
        <DialogDescription>Check the preview, then generate. The letter is saved as a PDF on the employee&apos;s record; you send or print it.</DialogDescription>
      </DialogHeader>
      <FormField label="Employee" htmlFor="gen-person" required>
        <EmployeePicker id="gen-person" value={person} onChange={pick} />
      </FormField>
      {preview.isPending && <Skeleton className="h-48" />}
      <FormError message={preview.error?.message} />
      {preview.data && (
        <>
          <div className="bg-muted/40 max-h-72 overflow-y-auto rounded-md border p-4">
            <p className="mb-3 font-semibold">{title || preview.data.title}</p>
            <p className="text-sm whitespace-pre-wrap">{preview.data.text}</p>
          </div>
          <div className="grid gap-4 sm:grid-cols-2">
            <FormField label="Title" htmlFor="gen-title">
              <Input id="gen-title" maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} />
            </FormField>
            <FormField label="Who can see it" htmlFor="gen-vis" hint={VISIBILITY[visibility].hint}>
              <Select value={visibility} onValueChange={(v) => { setVisibility(v as DocumentVisibility); if (v === "hr_only") setAck(false); }}>
                <SelectTrigger id="gen-vis"><SelectValue /></SelectTrigger>
                <SelectContent>{(["shared", "private", "hr_only"] as DocumentVisibility[]).map((v) => <SelectItem key={v} value={v}>{VISIBILITY[v].label}</SelectItem>)}</SelectContent>
              </Select>
            </FormField>
          </div>
          {visibility !== "hr_only" && <Check id="gen-ack" checked={ack} onChange={setAck} label="Ask the employee to acknowledge it" />}
        </>
      )}
      <FormError message={generate.error?.message} />
      {done && (
        <p className="text-sm" role="status">
          <Badge variant="success">Saved</Badge> {done.title} is on {done.employee?.full_name}&apos;s record ({formatBytes(done.size_bytes)}).
        </p>
      )}
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>{done ? "Done" : "Cancel"}</Button>
        {!done && <Button type="submit" disabled={!preview.data || generate.isPending}>{generate.isPending ? "Generating…" : "Generate PDF"}</Button>}
      </DialogFooter>
    </form>
  );
}
