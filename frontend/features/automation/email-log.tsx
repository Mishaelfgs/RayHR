"use client";

import { useState } from "react";
import { Info, Mail, RotateCcw, Search } from "lucide-react";

import { EmptyState, ErrorState } from "@/components/common/states";
import { FormError } from "@/components/forms/form-field";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useEmailMessages, useEmailStatus, useRetryEmail } from "@/services/queries";
import type { EmailStatus } from "@/types/api";
import { formatDateTime, relative } from "./labels";

export const EMAIL_STATUS: Record<EmailStatus, { label: string; variant: "success" | "warning" | "destructive" | "muted" | "secondary" }> = {
  queued: { label: "Queued", variant: "secondary" },
  sending: { label: "Sending", variant: "secondary" },
  sent: { label: "Sent", variant: "success" },
  logged: { label: "Logged only", variant: "warning" },
  failed: { label: "Failed", variant: "destructive" },
  skipped: { label: "Not sent", variant: "muted" },
};

const CATEGORY: Record<string, string> = { approval: "Approval", workflow: "Workflow", test: "Test", account: "Account link" };

export function EmailBanner() {
  const { data } = useEmailStatus();
  if (!data || data.mode === "smtp") return null;
  return (
    <Card className="border-warning/60 bg-warning/8 flex-row items-start gap-3 p-4">
      <Info className="text-warning mt-0.5 size-5 shrink-0" />
      <div className="space-y-1 text-sm">
        <p className="font-medium">{data.description}</p>
        <p className="text-muted-foreground">
          {data.mode === "log"
            ? <>The worker is using the development log backend. Set <code className="bg-muted rounded px-1">RAYHR_EMAIL_BACKEND=smtp</code> to deliver real email.</>
            : <>To send email, set <code className="bg-muted rounded px-1">RAYHR_SMTP_HOST</code> and <code className="bg-muted rounded px-1">RAYHR_EMAIL_FROM</code> for the API and the worker, then restart them.</>}
        </p>
      </div>
    </Card>
  );
}

export function EmailLog({ manage }: { manage: boolean }) {
  const [status, setStatus] = useState<string>("all");
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const messages = useEmailMessages({ status: status === "all" ? undefined : status, q: q.trim() || undefined, page });
  const retry = useRetryEmail();
  const data = messages.data;

  return (
    <div className="space-y-4">
      <EmailBanner />
      <Card>
        <CardHeader className="flex-row flex-wrap items-start justify-between gap-3">
          <div className="min-w-64 flex-1">
            <CardTitle>Email delivery</CardTitle>
            <CardDescription>Email copies of notifications, newest first. Failed emails are retried automatically up to 5 times.</CardDescription>
          </div>
          <div className="flex flex-wrap gap-2">
            <div className="relative">
              <Search className="text-muted-foreground pointer-events-none absolute top-2.5 left-2.5 size-4" />
              <Input className="w-56 pl-8" aria-label="Search recipient or subject" placeholder="Recipient or subject" maxLength={100}
                     value={q} onChange={(e) => { setPage(1); setQ(e.target.value); }} />
            </div>
            <Select value={status} onValueChange={(v) => { setPage(1); setStatus(v); }}>
              <SelectTrigger className="w-40" aria-label="Email status"><SelectValue /></SelectTrigger>
              <SelectContent>
                <SelectItem value="all">Any status</SelectItem>
                {(Object.keys(EMAIL_STATUS) as EmailStatus[]).map((s) => <SelectItem key={s} value={s}>{EMAIL_STATUS[s].label}</SelectItem>)}
              </SelectContent>
            </Select>
          </div>
        </CardHeader>
        {retry.error && <div className="px-6"><FormError message={retry.error.message} /></div>}
        {messages.isLoading ? <div className="space-y-2 px-6 pb-6">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-10" />)}</div>
          : messages.isError ? <ErrorState message={messages.error.message} onRetry={() => messages.refetch()} />
          : !data!.items.length ? (
            <EmptyState icon={Mail} title="No emails"
                        description={status !== "all" || q ? "Nothing matches these filters." : "Approval requests, decisions, workflow alerts and workflow steps set to email appear here."} />
          ) : (
            <>
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead className="pl-6">Subject</TableHead>
                    <TableHead>To</TableHead>
                    <TableHead>Status</TableHead>
                    <TableHead>Details</TableHead>
                    <TableHead className="pr-6">Queued</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {data!.items.map((m) => (
                    <TableRow key={m.id}>
                      <TableCell className="max-w-80 pl-6">
                        <p className="truncate font-medium" title={m.subject}>{m.subject}</p>
                        <p className="text-muted-foreground text-xs">{CATEGORY[m.category] ?? m.category}</p>
                      </TableCell>
                      <TableCell className="text-sm">{m.to_address}</TableCell>
                      <TableCell><Badge variant={EMAIL_STATUS[m.status].variant}>{EMAIL_STATUS[m.status].label}</Badge></TableCell>
                      <TableCell className="max-w-80 text-xs whitespace-normal">
                        <div className="flex items-start gap-2">
                          <span className="line-clamp-2 flex-1">
                            {m.status === "sent" && m.sent_at ? `Accepted by the mail server ${formatDateTime(m.sent_at)}`
                              : m.status === "logged" ? "Written to the worker log, not delivered"
                              : m.status === "queued" && m.attempts && m.next_attempt_at ? `Attempt ${m.attempts} failed: ${m.last_error ?? ""} Retrying ${relative(m.next_attempt_at)}.`
                              : m.status === "queued" || m.status === "sending" ? "Waiting for the worker"
                              : m.last_error ?? "—"}
                          </span>
                          {manage && (m.status === "failed" || m.status === "skipped") && (
                            <Button size="sm" variant="outline" disabled={retry.isPending} onClick={() => retry.mutate(m.id)}>
                              <RotateCcw /> Retry
                            </Button>
                          )}
                        </div>
                      </TableCell>
                      <TableCell className="text-muted-foreground pr-6 text-xs whitespace-nowrap">{formatDateTime(m.created_at)}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
              {data!.total > data!.page_size && (
                <div className="flex items-center justify-between border-t px-6 py-3 text-xs">
                  <span className="text-muted-foreground">Page {page} of {Math.ceil(data!.total / data!.page_size)} · {data!.total} emails</span>
                  <div className="flex gap-2">
                    <Button size="sm" variant="outline" disabled={page === 1} onClick={() => setPage(page - 1)}>Previous</Button>
                    <Button size="sm" variant="outline" disabled={page * data!.page_size >= data!.total} onClick={() => setPage(page + 1)}>Next</Button>
                  </div>
                </div>
              )}
            </>
          )}
      </Card>
    </div>
  );
}
