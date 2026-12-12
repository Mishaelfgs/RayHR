"use client";

import { useState } from "react";
import { BookOpen, CalendarClock, Download, FileWarning, Library, Loader2, Plus, RefreshCw, Search, Trash2 } from "lucide-react";

import { EmptyState, ErrorState } from "@/components/common/states";
import { FormError, FormField } from "@/components/forms/form-field";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { downloadUrl } from "@/lib/api";
import { formatDate } from "@/lib/utils";
import {
  useAddToLibrary, useDocuments, useLibrarySources, useLibrarySummary, usePolicySearch, useReindexSource, useRemoveFromLibrary,
  useSetEffectiveFrom,
} from "@/services/queries";
import type { KnowledgeSource, KnowledgeStatus, PolicyPassage } from "@/types/api";

const STATUS: Record<KnowledgeStatus, { label: string; variant: "muted" | "success" | "warning" | "destructive" }> = {
  queued: { label: "Reading…", variant: "muted" },
  ready: { label: "Searchable", variant: "success" },
  unsupported: { label: "Can't be read", variant: "warning" },
  failed: { label: "Failed", variant: "destructive" },
};

/** Where a passage comes from: "Staff handbook · Annual leave · page 3". */
export function passagePlace(p: PolicyPassage): string {
  return [p.title, p.heading, p.page ? `page ${p.page}` : null].filter(Boolean).join(" · ");
}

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
            Only policies in effect today are searched.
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
                  {h.effective_from && <p className="text-muted-foreground text-xs">In effect from {formatDate(h.effective_from)}</p>}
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

function LibrarySources() {
  const sources = useLibrarySources();
  const summary = useLibrarySummary();
  const [adding, setAdding] = useState(false);
  const [dating, setDating] = useState<KnowledgeSource | null>(null);
  const s = summary.data;
  return (
    <Card>
      <CardHeader className="flex-row flex-wrap items-start justify-between gap-3">
        <div className="min-w-64 flex-1">
          <CardTitle>Policy library</CardTitle>
          <CardDescription>
            Company documents that everyone can search and the AI assistant answers policy questions from, citing them.
            {s && (s.search_mode === "hybrid"
              ? ` Searches by keywords and by meaning (${s.embedding_model}).`
              : s.ai_allowed
                ? " Searches by keywords. Set RAYHR_AI_EMBEDDING_MODEL to also search by meaning."
                : " Searches by keywords: the AI is turned off for your organisation, so no document text is sent to the provider.")}
          </CardDescription>
        </div>
        <Button size="sm" onClick={() => setAdding(true)}><Plus /> Add a document</Button>
      </CardHeader>
      {sources.isLoading ? (
        <div className="space-y-2 px-6 pb-6">{[0, 1].map((i) => <Skeleton key={i} className="h-14" />)}</div>
      ) : sources.isError ? (
        <ErrorState message={sources.error.message} onRetry={() => sources.refetch()} />
      ) : !sources.data!.length ? (
        <EmptyState icon={Library} title="The library is empty"
                    description="Add the handbook and policies you've published as company documents. RayHR reads PDF, Word and text files." />
      ) : (
        <ul className="divide-y border-t">{sources.data!.map((src) => <SourceRow key={src.id} src={src} onDate={() => setDating(src)} />)}</ul>
      )}
      <AddDialog open={adding} inLibrary={new Set(sources.data?.map((x) => x.document_id))} onClose={() => setAdding(false)} />
      <EffectiveDialog src={dating} onClose={() => setDating(null)} />
    </Card>
  );
}

function SourceRow({ src, onDate }: { src: KnowledgeSource; onDate: () => void }) {
  const reindex = useReindexSource();
  const remove = useRemoveFromLibrary();
  const status = STATUS[src.status];
  const meta = [
    src.filename,
    src.status === "ready" ? `${src.chunk_count} passage${src.chunk_count === 1 ? "" : "s"}` : null,
    src.page_count ? `${src.page_count} page${src.page_count === 1 ? "" : "s"}` : null,
    src.indexed_at ? `Read ${formatDate(src.indexed_at)}` : null,
  ].filter(Boolean);
  return (
    <li className="grid gap-2 px-6 py-3.5 sm:grid-cols-[1fr_auto] sm:items-start">
      <div className="flex min-w-0 gap-3">
        {src.status === "unsupported" || src.status === "failed"
          ? <FileWarning className="text-warning mt-0.5 size-5 shrink-0" />
          : <BookOpen className="text-muted-foreground mt-0.5 size-5 shrink-0" />}
        <div className="min-w-0 space-y-1">
          <p className="flex flex-wrap items-center gap-2 text-sm">
            <span className="font-medium">{src.title}</span>
            <Badge variant={status.variant}>{status.label}</Badge>
            {src.effective_from && (
              <Badge variant={src.in_effect ? "outline" : "warning"}>
                {src.in_effect ? "In effect from" : "Takes effect"} {formatDate(src.effective_from)}
              </Badge>
            )}
            {src.status === "ready" && src.embedding_model && <Badge variant="muted">Meaning search</Badge>}
          </p>
          <p className="text-muted-foreground text-xs">{meta.join(" · ")}</p>
          {src.detail && <p className="text-xs">{src.detail}</p>}
          {src.embedding_error && (
            <p className="text-muted-foreground text-xs">Meaning-based search isn&apos;t available for it yet ({src.embedding_error}); keyword search works, and RayHR tries again hourly.</p>
          )}
          <FormError message={reindex.error?.message ?? remove.error?.message} />
        </div>
      </div>
      <div className="flex flex-wrap gap-2 sm:justify-end">
        <Button size="sm" variant="ghost" onClick={onDate}><CalendarClock /> Effective date</Button>
        <Button size="sm" variant="outline" disabled={src.status === "queued" || reindex.isPending} onClick={() => reindex.mutate(src.id)}>
          <RefreshCw /> Read again
        </Button>
        <Button size="icon-sm" variant="ghost" aria-label={`Remove ${src.title} from the library`} disabled={remove.isPending}
                onClick={() => remove.mutate(src.id)}><Trash2 /></Button>
      </div>
    </li>
  );
}

function AddDialog({ open, inLibrary, onClose }: { open: boolean; inLibrary: Set<string>; onClose: () => void }) {
  const docs = useDocuments({ scope: "company" }, open);
  const add = useAddToLibrary();
  const [doc, setDoc] = useState("");
  const [from, setFrom] = useState("");
  const options = (docs.data?.items ?? []).filter((d) => !inLibrary.has(d.id));
  const close = () => { setDoc(""); setFrom(""); add.reset(); onClose(); };
  return (
    <Dialog open={open} onOpenChange={(v) => !v && close()}>
      <DialogContent className="sm:max-w-lg">
        <form className="grid gap-4" onSubmit={(e) => {
          e.preventDefault();
          add.mutate({ document_id: doc, effective_from: from || null }, { onSuccess: close });
        }}>
          <DialogHeader>
            <DialogTitle>Add a document to the policy library</DialogTitle>
            <DialogDescription>
              Everyone can search the library, so only company documents can be added. RayHR reads the text in the background;
              scanned PDFs, images and spreadsheets can&apos;t be read.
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
          <FormField label="In effect from" htmlFor="lib-from" hint="Leave empty if it's in effect now. Until this date it isn't searched.">
            <Input id="lib-from" type="date" value={from} onChange={(e) => setFrom(e.target.value)} />
          </FormField>
          <FormError message={add.error?.message} />
          <DialogFooter>
            <Button type="button" variant="outline" onClick={close}>Cancel</Button>
            <Button type="submit" disabled={!doc || add.isPending}>Add to library</Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function EffectiveDialog({ src, onClose }: { src: KnowledgeSource | null; onClose: () => void }) {
  return (
    <Dialog open={!!src} onOpenChange={(v) => !v && onClose()}>
      <DialogContent className="sm:max-w-md">{src && <EffectiveForm src={src} onClose={onClose} />}</DialogContent>
    </Dialog>
  );
}

function EffectiveForm({ src, onClose }: { src: KnowledgeSource; onClose: () => void }) {
  const save = useSetEffectiveFrom();
  const [from, setFrom] = useState(src.effective_from ?? "");
  return (
    <form className="grid gap-4" onSubmit={(e) => {
      e.preventDefault();
      save.mutate({ id: src.id, effective_from: from || null }, { onSuccess: onClose });
    }}>
      <DialogHeader>
        <DialogTitle>When does {src.title} take effect?</DialogTitle>
        <DialogDescription>Search and the assistant use it only from this date. Leave empty if it&apos;s in effect now.</DialogDescription>
      </DialogHeader>
      <FormField label="In effect from" htmlFor="eff-from">
        <Input id="eff-from" type="date" value={from} onChange={(e) => setFrom(e.target.value)} />
      </FormField>
      <FormError message={save.error?.message} />
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
        <Button type="submit" disabled={save.isPending}>Save</Button>
      </DialogFooter>
    </form>
  );
}
