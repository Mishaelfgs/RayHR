"use client";

import { useEffect, useState } from "react";
import { Search } from "lucide-react";

import { FormError, FormField } from "@/components/forms/form-field";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";
import { useAddApplication, useCandidates } from "@/services/queries";
import type { Candidate } from "@/types/api";
import { CandidateFields, emptyCandidate, toCandidateInput } from "./candidate-form";

export function AddCandidateDialog({ vacancyId, open, onOpenChange, onAdded }: {
  vacancyId: string; open: boolean; onOpenChange: (v: boolean) => void; onAdded: (applicationId: string) => void;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[92vh] overflow-y-auto sm:max-w-2xl">
        {open && <AddForm vacancyId={vacancyId} onDone={() => onOpenChange(false)} onAdded={onAdded} />}
      </DialogContent>
    </Dialog>
  );
}

function AddForm({ vacancyId, onDone, onAdded }: { vacancyId: string; onDone: () => void; onAdded: (id: string) => void }) {
  const add = useAddApplication(vacancyId);
  const [mode, setMode] = useState<"new" | "existing">("new");
  const [draft, setDraft] = useState(() => emptyCandidate());
  const [picked, setPicked] = useState<Candidate | null>(null);
  const [q, setQ] = useState("");
  const [debounced, setDebounced] = useState("");
  const [note, setNote] = useState("");
  useEffect(() => {
    const t = setTimeout(() => setDebounced(q), 250);
    return () => clearTimeout(t);
  }, [q]);
  const pool = useCandidates(debounced, 1, mode === "existing");

  function submit(e: React.FormEvent) {
    e.preventDefault();
    const body = mode === "new" ? { candidate: toCandidateInput(draft), note: note.trim() || null }
      : { candidate_id: picked!.id, note: note.trim() || null };
    add.mutate(body, { onSuccess: (a) => { onDone(); onAdded(a.id); } });
  }

  return (
    <form onSubmit={submit} className="grid gap-4">
      <DialogHeader>
        <DialogTitle>Add candidate</DialogTitle>
        <DialogDescription>Adds an application at the <em>Applied</em> stage.</DialogDescription>
      </DialogHeader>
      <div className="bg-muted inline-flex w-fit rounded-lg p-1 text-sm" role="tablist">
        {(["new", "existing"] as const).map((m) => (
          <button key={m} type="button" role="tab" aria-selected={mode === m} onClick={() => setMode(m)}
                  className={cn("rounded-md px-3 py-1", mode === m ? "bg-card shadow-xs font-medium" : "text-muted-foreground")}>
            {m === "new" ? "New candidate" : "From talent pool"}
          </button>
        ))}
      </div>
      {mode === "new" ? <CandidateFields value={draft} onChange={setDraft} idPrefix="ac" /> : (
        <div className="grid gap-2">
          <div className="relative">
            <Search className="text-muted-foreground absolute top-1/2 left-3 size-4 -translate-y-1/2" />
            <Input autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search by name or email" className="pl-9" aria-label="Search candidates" />
          </div>
          <ul className="max-h-60 divide-y overflow-y-auto rounded-lg border" role="listbox">
            {pool.isLoading && <li className="text-muted-foreground px-3 py-3 text-sm">Searching…</li>}
            {pool.data?.items.length === 0 && <li className="text-muted-foreground px-3 py-3 text-sm">No matches</li>}
            {pool.data?.items.map((c) => (
              <li key={c.id} role="option" aria-selected={picked?.id === c.id}>
                <button type="button" onClick={() => setPicked(c)}
                        className={cn("hover:bg-accent w-full px-3 py-2 text-left text-sm", picked?.id === c.id && "bg-accent")}>
                  <span className="block font-medium">{c.full_name}</span>
                  <span className="text-muted-foreground block text-xs">{c.email}</span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
      <FormField label="Note" htmlFor="ac-note" hint="Optional, e.g. how they applied.">
        <Textarea id="ac-note" rows={2} maxLength={4000} value={note} onChange={(e) => setNote(e.target.value)} />
      </FormField>
      <FormError message={add.error?.message} />
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onDone}>Cancel</Button>
        <Button type="submit" disabled={add.isPending || (mode === "existing" && !picked)}>{add.isPending ? "Adding…" : "Add to pipeline"}</Button>
      </DialogFooter>
    </form>
  );
}
