"use client";

import { useState } from "react";
import {
  BookOpen, CalendarClock, Download, FileWarning, FolderInput, Library, Loader2, MoreHorizontal, Pencil, Plus, RefreshCw, ScanText, Search,
  Trash2,
} from "lucide-react";

import { EmptyState, ErrorState } from "@/components/common/states";
import { FormError, FormField } from "@/components/forms/form-field";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { downloadUrl } from "@/lib/api";
import { formatDate } from "@/lib/utils";
import {
  useAddToLibrary, useDocuments, useLibraryPolicies, useLibrarySummary, useMoveVersion, usePolicySearch, useReindexSource,
  useRemoveFromLibrary, useRenamePolicy, useSetEffectiveFrom,
} from "@/services/queries";
import type { KnowledgePolicy, KnowledgeSource, KnowledgeStatus, LibrarySummary, PolicyPassage } from "@/types/api";

const STATUS: Record<KnowledgeStatus, { label: string; variant: "muted" | "success" | "warning" | "destructive" }> = {
  queued: { label: "Reading…", variant: "muted" },
  ready: { label: "Searchable", variant: "success" },
  unsupported: { label: "Can't be read", variant: "warning" },
  failed: { label: "Failed", variant: "destructive" },
};

/** Where a passage comes from: "Staff handbook 2026 · Annual leave · page 3", led by the policy's name when the title doesn't say it. */
export function passagePlace(p: PolicyPassage): string {
  const policy = p.policy && !p.title.toLowerCase().includes(p.policy.toLowerCase()) ? p.policy : null;
  return [policy, p.title, p.heading, p.page ? `page ${p.page}` : null].filter(Boolean).join(" · ");
}

/** Said under a passage recognised from a scanned page. */
export const RECOGNISED_NOTE = "Recognised from a scanned page: check figures and dates against the document.";

function Highlighted({ text, query }: { text: string; query: string }) {
  const words = [...new Set(query.toLowerCase().match(/[\p{L}\p{N}]{3,}/gu) ?? [])];
  if (!words.length) return <>{text}</>;
  const pattern = new RegExp(`(${words.map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})`, "giu");
  return <>{text.split(pattern).map((part, i) => (i % 2 ? <mark key={i} className="bg-warning/25 rounded-sm px-0.5 text-inherit">{part}</mark> : part))}</>;
}

export function PolicyLibrary({ manage }: { manage: boolean }) {
  return (
    <div className="space-y-5">
      <PolicySearch manage={manage} />
      {manage && <LibrarySources />}
    </div>
  );
}

// --- Search (everyone) -----------------------------------------------------------------------

function PolicySearch({ manage }: { manage: boolean }) {
  const [input, setInput] = useState("");
  const [query, setQuery] = useState("");
  const results = usePolicySearch(query);
  const data = results.data;
  return (
    <Card>
      <CardHeader className="flex-col items-stretch gap-3">
        <div>
          <CardTitle>Search company policies</CardTitle>
          <CardDescription>
            Finds the passages in the handbook and policies that HR has added to the library, with where each one comes from.
            Only the version of each policy in effect today is searched.
          </CardDescription>
        </div>
        <form className="flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); setQuery(input.trim()); }}>
          <div className="relative min-w-64 flex-1">
            <Search className="text-muted-foreground absolute top-2.5 left-2.5 size-4" />
            <Input aria-label="Search policies" placeholder="e.g. carry over annual leave" className="pl-8" value={input}
                   maxLength={500} onChange={(e) => setInput(e.target.value)} />
          </div>
          <Button type="submit" disabled={input.trim().length < 2 || results.isFetching}>
            {results.isFetching ? <Loader2 className="animate-spin" /> : <Search />} Search
          </Button>
        </form>
      </CardHeader>
      {!query ? null : results.isError ? (
        <ErrorState message={results.error.message} onRetry={() => results.refetch()} />
      ) : !data ? (
        <div className="space-y-2 px-6 pb-6">{[0, 1].map((i) => <Skeleton key={i} className="h-20" />)}</div>
      ) : (
        <div className="border-t">
          <p className="text-muted-foreground flex flex-wrap items-center gap-2 px-6 py-2.5 text-xs">
            {data.hits.length ? `${data.hits.length} passage${data.hits.length === 1 ? "" : "s"}` : "No passages"} for “{data.query}”
            <Badge variant="muted">{data.mode === "hybrid" ? "Keywords and meaning" : "Keywords"}</Badge>
          </p>
          {data.note && <p className="text-muted-foreground border-t px-6 py-2.5 text-xs">{data.note}</p>}
          {data.hits.length ? (
            <ul className="divide-y border-t">
              {data.hits.map((h, i) => (
                <li key={`${h.document_id}-${i}`} className="space-y-1.5 px-6 py-3.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <p className="text-sm font-medium">{passagePlace(h)}</p>
                    <Button size="sm" variant="ghost" asChild>
                      <a href={downloadUrl(`/documents/${h.document_id}/download`)} download><Download /> Document</a>
                    </Button>
                  </div>
                  <p className="text-sm leading-relaxed whitespace-pre-line"><Highlighted text={h.text} query={data.query} /></p>
                  {(h.effective_from || h.changes_on || h.ocr) && (
                    <p className="text-muted-foreground flex flex-wrap gap-x-4 gap-y-1 text-xs">
                      {h.effective_from && <span>In effect from {formatDate(h.effective_from)}</span>}
                      {h.ocr && <span className="inline-flex items-center gap-1"><ScanText className="size-3.5" /> {RECOGNISED_NOTE}</span>}
                      {h.changes_on && (
                        <span className="text-foreground inline-flex items-center gap-1">
                          <CalendarClock className="text-warning size-3.5" /> A new version of {h.policy} takes effect on {formatDate(h.changes_on)}
                        </span>
                      )}
                    </p>
                  )}
                </li>
              ))}
            </ul>
          ) : (
            <EmptyState icon={BookOpen} title="Nothing found"
                        description={manage ? "Try other words, or add the policy that covers this to the library." : "Try other words, or ask HR."} />
          )}
        </div>
      )}
    </Card>
  );
}


// --- Managing the library (HR) ---------------------------------------------------------------
//
// The library holds policies, each with one or more versions: company documents that replace one another on the dates they
// take effect. Search and the assistant use the version in effect today, so a new version comes in on its date by itself.

type LibraryDialog =
  | { kind: "add"; policy?: KnowledgePolicy }
  | { kind: "date" | "move" | "remove"; src: KnowledgeSource; policy: KnowledgePolicy }
  | { kind: "rename"; policy: KnowledgePolicy };

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;
const unreadable = (v: KnowledgeSource) => v.status === "unsupported" || v.status === "failed";

function LibrarySources() {
  const policies = useLibraryPolicies();
  const summary = useLibrarySummary();
  const [dialog, setDialog] = useState<LibraryDialog | null>(null);
  const s = summary.data;
  const close = () => setDialog(null);
  const list = policies.data ?? [];
  return (
    <Card>
      <CardHeader className="flex-row flex-wrap items-start justify-between gap-3">
        <div className="min-w-64 flex-1">
          <CardTitle>Policy library</CardTitle>
          <CardDescription>
            Company documents that everyone can search and the AI assistant answers policy questions from, citing them. When a
            policy changes, add the new document as a version of it with the date it takes effect: until then the current version
            is used, and from that date the new one, with HR told the day it happens.
            {s && (s.search_mode === "hybrid"
              ? ` Searches by keywords and by meaning (${s.embedding_model}).`
              : s.ai_allowed
                ? " Searches by keywords. Set RAYHR_AI_EMBEDDING_MODEL to also search by meaning."
                : " Searches by keywords: the AI is turned off for your organisation, so no document text is sent to the provider.")}
            {s && ` ${scanSentence(s)}`}
          </CardDescription>
        </div>
        <Button size="sm" onClick={() => setDialog({ kind: "add" })}><Plus /> Add a document</Button>
      </CardHeader>
      {policies.isLoading ? (
        <div className="space-y-2 px-6 pb-6">{[0, 1].map((i) => <Skeleton key={i} className="h-20" />)}</div>
      ) : policies.isError ? (
        <ErrorState message={policies.error.message} onRetry={() => policies.refetch()} />
      ) : !list.length ? (
        <EmptyState icon={Library} title="The library is empty"
                    description={`Add the handbook and policies you've published as company documents. RayHR reads PDF, Word and text files${s?.ocr.available ? ", and scans and images by text recognition" : ""}.`} />
      ) : (
        <ul className="divide-y border-t">{list.map((p) => <PolicyBlock key={p.id} policy={p} open={setDialog} />)}</ul>
      )}
      <AddDialog open={dialog?.kind === "add"} preset={dialog?.kind === "add" ? dialog.policy : undefined} policies={list} summary={s}
                 inLibrary={new Set(list.flatMap((p) => p.versions.map((v) => v.document_id)))} onClose={close} />
      <Dialog open={!!dialog && dialog.kind !== "add"} onOpenChange={(v) => !v && close()}>
        <DialogContent className="sm:max-w-md">
          {dialog?.kind === "date" && <EffectiveForm src={dialog.src} policy={dialog.policy} onClose={close} />}
          {dialog?.kind === "move" && <MoveForm src={dialog.src} policy={dialog.policy} policies={list} onClose={close} />}
          {dialog?.kind === "remove" && <RemoveForm src={dialog.src} policy={dialog.policy} onClose={close} />}
          {dialog?.kind === "rename" && <RenameForm policy={dialog.policy} onClose={close} />}
        </DialogContent>
      </Dialog>
    </Card>
  );
}

/** How scans are read here, in a sentence. */
function scanSentence(s: LibrarySummary): string {
  return s.ocr.available
    ? "Scanned PDFs and PNG or JPEG images are read by text recognition on this server, so nothing is sent anywhere."
    : `Scanned PDFs and images can't be read yet. ${s.ocr.reason ?? ""}`.trim();
}

/** What text recognition read, for a version's details: "2 pages read from a scan, 94% confident". */
function recognised(src: KnowledgeSource): string | null {
  if (!src.ocr_pages) return null;
  const what = src.page_count ? `${plural(src.ocr_pages, "page")} read from a scan` : "Read from an image";
  return src.ocr_confidence != null ? `${what}, ${src.ocr_confidence}% confident` : what;
}

/** What HR needs to fix so the policy can be searched now, or after its next version comes in. */
function policyWarning(policy: KnowledgePolicy): string | null {
  const current = policy.versions.find((v) => v.state === "current");
  if (current && unreadable(current)) {
    return "Search and the assistant find nothing from this policy, because the version in effect can't be read. Add a readable copy as a new version.";
  }
  const next = policy.versions.find((v) => v.state === "scheduled" && unreadable(v));
  if (next?.effective_from) {
    return `From ${formatDate(next.effective_from)} search and the assistant will find nothing from this policy, because the new version can't be read. Add a readable copy in its place before then.`;
  }
  return null;
}

function PolicyBlock({ policy, open }: { policy: KnowledgePolicy; open: (d: LibraryDialog) => void }) {
  const [showEarlier, setShowEarlier] = useState(false);
  const earlier = policy.versions.filter((v) => v.state === "superseded").length;
  const shown = policy.versions.filter((v) => showEarlier || v.state !== "superseded");
  const warning = policyWarning(policy);
  return (
    <li className="space-y-3 px-6 py-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex min-w-0 flex-wrap items-baseline gap-x-2">
          <h3 className="text-sm font-semibold">{policy.name}</h3>
          <span className="text-muted-foreground text-xs">{plural(policy.versions.length, "version")}</span>
          {earlier > 0 && (
            <button type="button" className="text-muted-foreground hover:text-foreground text-xs underline underline-offset-2"
                    aria-expanded={showEarlier} onClick={() => setShowEarlier(!showEarlier)}>
              {showEarlier ? "Hide earlier versions" : `Show ${plural(earlier, "earlier version")}`}
            </button>
          )}
        </div>
        <div className="flex flex-wrap gap-2">
          <Button size="sm" variant="ghost" onClick={() => open({ kind: "rename", policy })}><Pencil /> Rename</Button>
          <Button size="sm" variant="outline" onClick={() => open({ kind: "add", policy })}><Plus /> New version</Button>
        </div>
      </div>
      {warning && (
        <p className="border-warning/40 bg-warning/10 flex items-start gap-2 rounded-md border px-3 py-2 text-xs">
          <FileWarning className="text-warning mt-px size-4 shrink-0" /> {warning}
        </p>
      )}
      <ul className="divide-y rounded-md border">
        {shown.map((v) => <VersionRow key={v.id} src={v} policy={policy} open={open} />)}
      </ul>
    </li>
  );
}

function StateBadge({ src }: { src: KnowledgeSource }) {
  if (src.state === "superseded") {
    return <Badge variant="muted">Replaced{src.replaced_on ? ` ${formatDate(src.replaced_on)}` : ""}</Badge>;
  }
  if (src.state === "scheduled") return <Badge variant="warning">Takes effect {formatDate(src.effective_from!)}</Badge>;
  return <Badge variant="outline">In effect{src.effective_from ? ` from ${formatDate(src.effective_from)}` : ""}</Badge>;
}

function VersionRow({ src, policy, open }: { src: KnowledgePolicy["versions"][number]; policy: KnowledgePolicy; open: (d: LibraryDialog) => void }) {
  const reindex = useReindexSource();
  const status = STATUS[src.status];
  // A version that's been replaced isn't searched, so whether it's readable no longer matters.
  const showStatus = src.state !== "superseded" || src.status !== "ready";
  const meta = [
    src.filename,
    src.status === "ready" ? plural(src.chunk_count, "passage") : null,
    src.page_count ? plural(src.page_count, "page") : null,
    src.status === "ready" ? recognised(src) : null,
    src.indexed_at ? `Read ${formatDate(src.indexed_at)}` : null,
  ].filter(Boolean);
  return (
    <li className="grid gap-2 px-4 py-3 sm:grid-cols-[1fr_auto] sm:items-start">
      <div className="flex min-w-0 gap-3">
        {unreadable(src)
          ? <FileWarning className="text-warning mt-0.5 size-5 shrink-0" />
          : <BookOpen className="text-muted-foreground mt-0.5 size-5 shrink-0" />}
        <div className="min-w-0 space-y-1">
          <p className="flex flex-wrap items-center gap-2 text-sm">
            <span className="text-muted-foreground text-xs">Version {src.version}</span>
            <span className="font-medium">{src.title}</span>
            <StateBadge src={src} />
            {showStatus && <Badge variant={status.variant}>{src.state === "scheduled" && src.status === "ready" ? "Read" : status.label}</Badge>}
            {src.state !== "superseded" && src.status === "ready" && src.embedding_model && <Badge variant="muted">Meaning search</Badge>}
            {src.status === "ready" && src.ocr_pages > 0 && <Badge variant="muted"><ScanText /> Text recognition</Badge>}
          </p>
          <p className="text-muted-foreground text-xs">{meta.join(" · ")}</p>
          {src.detail && <p className="text-xs">{src.detail}</p>}
          {src.embedding_error && src.state !== "superseded" && (
            <p className="text-muted-foreground text-xs">Meaning-based search isn&apos;t available for it yet ({src.embedding_error}); keyword search works, and RayHR tries again hourly.</p>
          )}
          <FormError message={reindex.error?.message} />
        </div>
      </div>
      <div className="flex gap-2 sm:justify-end">
        <Button size="sm" variant="ghost" onClick={() => open({ kind: "date", src, policy })}><CalendarClock /> Date</Button>
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button size="icon-sm" variant="ghost" aria-label={`More for ${src.title}`}><MoreHorizontal /></Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            <DropdownMenuItem disabled={src.status === "queued" || reindex.isPending} onSelect={() => reindex.mutate(src.id)}>
              <RefreshCw /> Read again
            </DropdownMenuItem>
            <DropdownMenuItem onSelect={() => open({ kind: "move", src, policy })}><FolderInput /> Move to another policy</DropdownMenuItem>
            <DropdownMenuSeparator />
            <DropdownMenuItem variant="destructive" onSelect={() => open({ kind: "remove", src, policy })}>
              <Trash2 /> Remove from the library
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
    </li>
  );
}

function AddDialog({ open, preset, policies, summary, inLibrary, onClose }: {
  open: boolean; preset?: KnowledgePolicy; policies: KnowledgePolicy[]; summary?: LibrarySummary; inLibrary: Set<string>;
  onClose: () => void;
}) {
  return (
    <Dialog open={open} onOpenChange={(v) => !v && onClose()}>
      <DialogContent className="sm:max-w-lg">
        {open && <AddForm key={preset?.id ?? "new"} preset={preset} policies={policies} summary={summary} inLibrary={inLibrary}
                          onClose={onClose} />}
      </DialogContent>
    </Dialog>
  );
}

function AddForm({ preset, policies, summary, inLibrary, onClose }: {
  preset?: KnowledgePolicy; policies: KnowledgePolicy[]; summary?: LibrarySummary; inLibrary: Set<string>; onClose: () => void;
}) {
  const docs = useDocuments({ scope: "company" });
  const add = useAddToLibrary();
  const [doc, setDoc] = useState("");
  const [asVersion, setAsVersion] = useState(!!preset);
  const [policyId, setPolicyId] = useState(preset?.id ?? "");
  const [name, setName] = useState("");
  const [from, setFrom] = useState("");
  const options = (docs.data?.items ?? []).filter((d) => !inLibrary.has(d.id));
  const chosen = options.find((d) => d.id === doc);
  const policy = policies.find((p) => p.id === policyId);
  const current = policy?.versions.find((v) => v.state === "current");
  const ready = !!doc && (asVersion ? !!policyId && !!from : true);
  return (
    <form className="grid gap-4" onSubmit={(e) => {
      e.preventDefault();
      add.mutate(asVersion
        ? { document_id: doc, effective_from: from, policy_id: policyId }
        : { document_id: doc, effective_from: from || null, policy_name: name.trim() || undefined }, { onSuccess: onClose });
    }}>
      <DialogHeader>
        <DialogTitle className="pr-6">{preset ? `New version of ${preset.name}` : "Add a document to the policy library"}</DialogTitle>
        <DialogDescription>
          Everyone can search the library, so only company documents can be added. RayHR reads the text in the background.
          {summary && ` ${scanSentence(summary)}`} Spreadsheets can&apos;t be read.
        </DialogDescription>
      </DialogHeader>
      <FormField label="Company document" htmlFor="lib-doc" required>
        {docs.isLoading ? <Skeleton className="h-9" /> : options.length ? (
          <Select value={doc} onValueChange={setDoc}>
            <SelectTrigger id="lib-doc"><SelectValue placeholder="Choose a document" /></SelectTrigger>
            <SelectContent>{options.map((d) => <SelectItem key={d.id} value={d.id}>{d.title} ({d.filename})</SelectItem>)}</SelectContent>
          </Select>
        ) : (
          <p className="text-muted-foreground text-sm">Every company document is already in the library. Publish one on the Company tab first.</p>
        )}
      </FormField>
      {!preset && (
        <fieldset className="grid gap-2">
          <legend className="mb-2 text-sm font-medium">Add it as</legend>
          <label className="flex items-center gap-2 text-sm">
            <input type="radio" name="lib-as" className="accent-primary" checked={!asVersion} onChange={() => setAsVersion(false)} />
            A new policy
          </label>
          <label className="flex items-center gap-2 text-sm">
            <input type="radio" name="lib-as" className="accent-primary" checked={asVersion} disabled={!policies.length}
                   onChange={() => setAsVersion(true)} />
            A new version of a policy in the library, replacing it on a date
          </label>
        </fieldset>
      )}
      {asVersion ? (
        <>
          {!preset && (
            <FormField label="Policy" htmlFor="lib-policy" required>
              <Select value={policyId} onValueChange={setPolicyId}>
                <SelectTrigger id="lib-policy"><SelectValue placeholder="Choose a policy" /></SelectTrigger>
                <SelectContent>{policies.map((p) => <SelectItem key={p.id} value={p.id}>{p.name}</SelectItem>)}</SelectContent>
              </Select>
            </FormField>
          )}
          <FormField label="Takes effect on" htmlFor="lib-from" required
                     hint={`${current ? `Until then ${current.title} stays in effect. ` : ""}Today's date brings it in now.`}>
            <Input id="lib-from" type="date" value={from} onChange={(e) => setFrom(e.target.value)} required />
          </FormField>
        </>
      ) : (
        <>
          <FormField label="Policy name" htmlFor="lib-name" hint="Leave empty to name it after the document.">
            <Input id="lib-name" value={name} maxLength={200} placeholder={chosen?.title ?? ""} onChange={(e) => setName(e.target.value)} />
          </FormField>
          <FormField label="In effect from" htmlFor="lib-from" hint="Leave empty if it's in effect now. Until this date it isn't searched.">
            <Input id="lib-from" type="date" value={from} onChange={(e) => setFrom(e.target.value)} />
          </FormField>
        </>
      )}
      <FormError message={add.error?.message} />
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
        <Button type="submit" disabled={!ready || add.isPending}>{asVersion ? "Add version" : "Add to library"}</Button>
      </DialogFooter>
    </form>
  );
}

function EffectiveForm({ src, policy, onClose }: { src: KnowledgeSource; policy: KnowledgePolicy; onClose: () => void }) {
  const save = useSetEffectiveFrom();
  const [from, setFrom] = useState(src.effective_from ?? "");
  const first = src.version === 1;
  const several = policy.versions.length > 1;
  return (
    <form className="grid gap-4" onSubmit={(e) => {
      e.preventDefault();
      save.mutate({ id: src.id, effective_from: from || null }, { onSuccess: onClose });
    }}>
      <DialogHeader>
        <DialogTitle className="pr-6">When does {src.title} take effect?</DialogTitle>
        <DialogDescription>
          Search and the assistant use it from this date{several ? `, in place of the version of ${policy.name} before it` : ""}.
          {first ? " Leave empty if it's in effect now." : " Today's date brings it in now."}
        </DialogDescription>
      </DialogHeader>
      <FormField label={first ? "In effect from" : "Takes effect on"} htmlFor="eff-from" required={!first}
                 hint={first && several ? "Only the first version of a policy can be in effect from the start." : undefined}>
        <Input id="eff-from" type="date" value={from} required={!first} onChange={(e) => setFrom(e.target.value)} />
      </FormField>
      <FormError message={save.error?.message} />
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
        <Button type="submit" disabled={save.isPending || (!first && !from)}>Save</Button>
      </DialogFooter>
    </form>
  );
}

function MoveForm({ src, policy, policies, onClose }: {
  src: KnowledgeSource; policy: KnowledgePolicy; policies: KnowledgePolicy[]; onClose: () => void;
}) {
  const move = useMoveVersion();
  const others = policies.filter((p) => p.id !== policy.id);
  const alone = policy.versions.length === 1;
  const [own, setOwn] = useState(!others.length);
  const [target, setTarget] = useState("");
  const [name, setName] = useState(alone ? "" : src.title);
  return (
    <form className="grid gap-4" onSubmit={(e) => {
      e.preventDefault();
      move.mutate(own ? { id: src.id, name: name.trim() } : { id: src.id, policy_id: target }, { onSuccess: onClose });
    }}>
      <DialogHeader>
        <DialogTitle className="pr-6">Move {src.title}</DialogTitle>
        <DialogDescription>
          It takes its place among the other policy&apos;s versions by the date it takes effect.
          {alone ? ` ${policy.name} has no other version, so it's removed from the library once this is moved.` : ""}
        </DialogDescription>
      </DialogHeader>
      <fieldset className="grid gap-2">
        <legend className="sr-only">Move it to</legend>
        <label className="flex items-center gap-2 text-sm">
          <input type="radio" name="move-to" className="accent-primary" checked={!own} disabled={!others.length} onChange={() => setOwn(false)} />
          Another policy, as a version of it
        </label>
        <label className="flex items-center gap-2 text-sm">
          <input type="radio" name="move-to" className="accent-primary" checked={own} disabled={alone} onChange={() => setOwn(true)} />
          A policy of its own
        </label>
      </fieldset>
      {own ? (
        <FormField label="Policy name" htmlFor="move-name" required>
          <Input id="move-name" value={name} maxLength={200} onChange={(e) => setName(e.target.value)} />
        </FormField>
      ) : (
        <FormField label="Policy" htmlFor="move-policy" required>
          <Select value={target} onValueChange={setTarget}>
            <SelectTrigger id="move-policy"><SelectValue placeholder="Choose a policy" /></SelectTrigger>
            <SelectContent>{others.map((p) => <SelectItem key={p.id} value={p.id}>{p.name}</SelectItem>)}</SelectContent>
          </Select>
        </FormField>
      )}
      <FormError message={move.error?.message} />
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
        <Button type="submit" disabled={move.isPending || (own ? !name.trim() : !target)}>Move</Button>
      </DialogFooter>
    </form>
  );
}

function RenameForm({ policy, onClose }: { policy: KnowledgePolicy; onClose: () => void }) {
  const rename = useRenamePolicy();
  const [name, setName] = useState(policy.name);
  return (
    <form className="grid gap-4" onSubmit={(e) => {
      e.preventDefault();
      rename.mutate({ id: policy.id, name: name.trim() }, { onSuccess: onClose });
    }}>
      <DialogHeader>
        <DialogTitle className="pr-6">Rename {policy.name}</DialogTitle>
        <DialogDescription>The name search results and the assistant give the policy. Its documents keep their titles.</DialogDescription>
      </DialogHeader>
      <FormField label="Policy name" htmlFor="policy-name" required>
        <Input id="policy-name" value={name} maxLength={200} onChange={(e) => setName(e.target.value)} />
      </FormField>
      <FormError message={rename.error?.message} />
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
        <Button type="submit" disabled={rename.isPending || !name.trim() || name.trim() === policy.name}>Rename</Button>
      </DialogFooter>
    </form>
  );
}

/** What removing this version changes, so HR sees it before confirming. */
function removalEffect(src: KnowledgeSource, policy: KnowledgePolicy): string {
  if (policy.versions.length === 1) return `${policy.name} has no other version, so it leaves the library too.`;
  const i = policy.versions.findIndex((v) => v.id === src.id);
  if (src.state === "superseded") return "It's no longer in effect, so search and the assistant's answers don't change.";
  if (src.state === "scheduled") {
    const current = policy.versions.find((v) => v.state === "current");
    return current ? `It won't take effect, and ${current.title} stays in effect.` : "It won't take effect.";
  }
  const before = policy.versions[i - 1];
  if (before) return `${before.title} (version ${before.version}) will be in effect again from now, and search and the assistant use it.`;
  const next = policy.versions[i + 1];
  return `Nothing from ${policy.name} is searched until ${next?.title} takes effect${next?.effective_from ? ` on ${formatDate(next.effective_from)}` : ""}.`;
}

function RemoveForm({ src, policy, onClose }: { src: KnowledgeSource; policy: KnowledgePolicy; onClose: () => void }) {
  const remove = useRemoveFromLibrary();
  return (
    <form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); remove.mutate(src.id, { onSuccess: onClose }); }}>
      <DialogHeader>
        <DialogTitle className="pr-6">Remove {src.title} from the library?</DialogTitle>
        <DialogDescription>{removalEffect(src, policy)} The document itself stays in company documents.</DialogDescription>
      </DialogHeader>
      <FormError message={remove.error?.message} />
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
        <Button type="submit" variant="destructive" disabled={remove.isPending}>Remove</Button>
      </DialogFooter>
    </form>
  );
}
