"use client";

import { FormField } from "@/components/forms/form-field";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import type { Candidate, CandidateInput, CandidateSource } from "@/types/api";
import { SOURCE_LABEL } from "./labels";

export type CandidateDraft = {
  first_name: string; last_name: string; email: string; phone: string; location: string;
  linkedin_url: string; source: CandidateSource; summary: string;
};

export const emptyCandidate = (c?: Candidate): CandidateDraft => ({
  first_name: c?.first_name ?? "", last_name: c?.last_name ?? "", email: c?.email ?? "", phone: c?.phone ?? "",
  location: c?.location ?? "", linkedin_url: c?.linkedin_url ?? "", source: c?.source ?? "careers_site",
  summary: c?.summary ?? "",
});

export const toCandidateInput = (d: CandidateDraft): CandidateInput => ({
  first_name: d.first_name.trim(), last_name: d.last_name.trim(), email: d.email.trim(),
  phone: d.phone.trim() || null, location: d.location.trim() || null, linkedin_url: d.linkedin_url.trim() || null,
  source: d.source, summary: d.summary.trim() || null,
});

/** Job-related candidate facts only; no protected characteristics are collected. */
export function CandidateFields({ value: v, onChange, idPrefix }: {
  value: CandidateDraft; onChange: (d: CandidateDraft) => void; idPrefix: string;
}) {
  const set = <K extends keyof CandidateDraft>(k: K, x: CandidateDraft[K]) => onChange({ ...v, [k]: x });
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      <FormField label="First name" htmlFor={`${idPrefix}-first`} required>
        <Input id={`${idPrefix}-first`} required maxLength={100} value={v.first_name} onChange={(e) => set("first_name", e.target.value)} />
      </FormField>
      <FormField label="Last name" htmlFor={`${idPrefix}-last`} required>
        <Input id={`${idPrefix}-last`} required maxLength={100} value={v.last_name} onChange={(e) => set("last_name", e.target.value)} />
      </FormField>
      <FormField label="Email" htmlFor={`${idPrefix}-email`} required>
        <Input id={`${idPrefix}-email`} type="email" required value={v.email} onChange={(e) => set("email", e.target.value)} />
      </FormField>
      <FormField label="Phone" htmlFor={`${idPrefix}-phone`}>
        <Input id={`${idPrefix}-phone`} type="tel" maxLength={40} value={v.phone} onChange={(e) => set("phone", e.target.value)} />
      </FormField>
      <FormField label="Location" htmlFor={`${idPrefix}-loc`}>
        <Input id={`${idPrefix}-loc`} maxLength={120} value={v.location} onChange={(e) => set("location", e.target.value)} />
      </FormField>
      <FormField label="Source" htmlFor={`${idPrefix}-source`}>
        <Select value={v.source} onValueChange={(x) => set("source", x as CandidateSource)}>
          <SelectTrigger id={`${idPrefix}-source`}><SelectValue /></SelectTrigger>
          <SelectContent>
            {(Object.keys(SOURCE_LABEL) as CandidateSource[]).map((s) => <SelectItem key={s} value={s}>{SOURCE_LABEL[s]}</SelectItem>)}
          </SelectContent>
        </Select>
      </FormField>
      <FormField label="Profile link" htmlFor={`${idPrefix}-url`} className="sm:col-span-2" hint="e.g. a LinkedIn or portfolio URL (https://…)">
        <Input id={`${idPrefix}-url`} type="url" maxLength={300} value={v.linkedin_url} onChange={(e) => set("linkedin_url", e.target.value)} />
      </FormField>
      <FormField label="Summary" htmlFor={`${idPrefix}-summary`} className="sm:col-span-2" hint="Job-related experience and skills only.">
        <Textarea id={`${idPrefix}-summary`} rows={3} maxLength={10000} value={v.summary} onChange={(e) => set("summary", e.target.value)} />
      </FormField>
    </div>
  );
}
