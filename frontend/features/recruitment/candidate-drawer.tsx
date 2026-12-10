"use client";

import { useState } from "react";
import Link from "next/link";
import { ExternalLink, Mail, MapPin, Pencil, Phone, X } from "lucide-react";

import { ErrorState } from "@/components/common/states";
import { FormError } from "@/components/forms/form-field";
import { Avatar } from "@/components/ui/avatar";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { formatDate } from "@/lib/utils";
import { useCandidate, useSaveCandidate } from "@/services/queries";
import type { CandidateDetail } from "@/types/api";
import { CandidateFields, emptyCandidate, toCandidateInput } from "./candidate-form";
import { SOURCE_LABEL, StageBadge } from "./labels";

export function CandidateDrawer({ candidateId, onClose }: { candidateId: string | null; onClose: () => void }) {
  const q = useCandidate(candidateId);
  const [editing, setEditing] = useState(false);
  return (
    <Sheet open={!!candidateId} onOpenChange={(v) => { if (!v) { setEditing(false); onClose(); } }}>
      <SheetContent side="right" className="bg-card w-full overflow-y-auto sm:w-[30rem]" aria-describedby={undefined}>
        <div className="flex items-center justify-between border-b px-5 py-4">
          <SheetTitle className="text-base font-semibold">Candidate</SheetTitle>
          <Button size="icon-sm" variant="ghost" aria-label="Close" onClick={onClose}><X /></Button>
        </div>
        <div className="p-5">
          {q.isLoading ? <Skeleton className="h-40" /> : q.isError ? <ErrorState message={q.error.message} onRetry={() => q.refetch()} /> :
            q.data && (editing ? <EditCandidate c={q.data} onDone={() => setEditing(false)} /> : <CandidateView c={q.data} onEdit={() => setEditing(true)} />)}
        </div>
      </SheetContent>
    </Sheet>
  );
}

export function CandidateSummary({ c }: { c: Omit<CandidateDetail, "applications"> }) {
  return (
    <div className="space-y-3">
      <div className="flex items-center gap-3">
        <Avatar name={c.full_name} className="size-11 text-sm" />
        <div className="min-w-0">
          <p className="font-semibold">{c.full_name}</p>
          <p className="text-muted-foreground text-xs">{SOURCE_LABEL[c.source]} · added {formatDate(c.created_at)}</p>
        </div>
      </div>
      <ul className="text-muted-foreground space-y-1 text-sm">
        <li className="flex items-center gap-2"><Mail className="size-4" /><a className="text-foreground hover:underline" href={`mailto:${c.email}`}>{c.email}</a></li>
        {c.phone && <li className="flex items-center gap-2"><Phone className="size-4" />{c.phone}</li>}
        {c.location && <li className="flex items-center gap-2"><MapPin className="size-4" />{c.location}</li>}
        {c.linkedin_url && (
          <li className="flex items-center gap-2"><ExternalLink className="size-4" />
            <a className="text-primary truncate hover:underline" href={c.linkedin_url} target="_blank" rel="noopener noreferrer nofollow">Profile link</a>
          </li>
        )}
      </ul>
      {c.summary && <p className="text-sm whitespace-pre-wrap">{c.summary}</p>}
    </div>
  );
}

function CandidateView({ c, onEdit }: { c: CandidateDetail; onEdit: () => void }) {
  return (
    <div className="space-y-6">
      <CandidateSummary c={c} />
      <Button size="sm" variant="outline" onClick={onEdit}><Pencil /> Edit details</Button>
      <div>
        <h3 className="mb-2 text-sm font-semibold">Applications</h3>
        {c.applications.length === 0 ? <p className="text-muted-foreground text-sm">None.</p> : (
          <ul className="divide-y rounded-lg border">
            {c.applications.map((a) => (
              <li key={a.id}>
                <Link href={`/recruitment/vacancies/${a.vacancy.id}?application=${a.id}`}
                      className="hover:bg-muted/40 flex items-center justify-between gap-3 px-3 py-2.5 text-sm">
                  <span className="min-w-0 truncate">{a.vacancy.title}</span>
                  <StageBadge stage={a.stage} />
                </Link>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

function EditCandidate({ c, onDone }: { c: CandidateDetail; onDone: () => void }) {
  const save = useSaveCandidate();
  const [d, setD] = useState(() => emptyCandidate(c));
  return (
    <form className="grid gap-4" onSubmit={(e) => { e.preventDefault(); save.mutate({ id: c.id, ...toCandidateInput(d) }, { onSuccess: onDone }); }}>
      <CandidateFields value={d} onChange={setD} idPrefix="cd" />
      <FormError message={save.error?.message} />
      <div className="flex justify-end gap-2">
        <Button type="button" variant="outline" onClick={onDone}>Cancel</Button>
        <Button type="submit" disabled={save.isPending}>{save.isPending ? "Saving…" : "Save"}</Button>
      </div>
    </form>
  );
}
