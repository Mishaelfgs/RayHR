"use client";

import { useState } from "react";
import { Check, Copy, Link2, MoreHorizontal, Search, UserPlus, Users } from "lucide-react";

import { EmptyState, ErrorState } from "@/components/common/states";
import { EmployeePicker, type PickedEmployee } from "@/components/forms/employee-picker";
import { Checkbox, FormError, FormField } from "@/components/forms/form-field";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { formatDate, timeAgo } from "@/lib/utils";
import {
  useCancelPasswordLink,
  useEmailStatus,
  useInviteUser,
  useRoles,
  useSendPasswordLink,
  useUpdateUser,
  useUserAction,
  useUsers,
} from "@/services/queries";
import type { AccountStatus, LinkResult, RoleAdmin, UserAdmin } from "@/types/api";

const STATUS: Record<AccountStatus, { label: string; variant: "success" | "secondary" | "muted" }> = {
  active: { label: "Active", variant: "success" },
  invited: { label: "Invited", variant: "secondary" },
  deactivated: { label: "Deactivated", variant: "muted" },
};

type DialogState =
  | { kind: "invite" }
  | { kind: "edit"; user: UserAdmin }
  | { kind: "deactivate"; user: UserAdmin }
  | { kind: "link"; result: LinkResult };

export function UsersAdmin({ manage }: { manage: boolean }) {
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("all");
  const [roleId, setRoleId] = useState("all");
  const [page, setPage] = useState(1);
  const [dialog, setDialog] = useState<DialogState | null>(null);
  const users = useUsers({ q: q.trim() || undefined, status: status === "all" ? undefined : status,
                           role_id: roleId === "all" ? undefined : roleId, page });
  const roles = useRoles();
  const action = useUserAction();
  const sendLink = useSendPasswordLink();
  const cancelLink = useCancelPasswordLink();
  const error = action.error ?? sendLink.error ?? cancelLink.error;
  const data = users.data;
  const filtered = q || status !== "all" || roleId !== "all";

  return (
    <Card>
      <CardHeader className="flex-row flex-wrap items-start justify-between gap-3">
        <div className="min-w-64 flex-1">
          <CardTitle>Users</CardTitle>
          <CardDescription>
            Who can sign in to RayHR and with which roles. People choose their own password from a single-use link.
          </CardDescription>
        </div>
        <div className="flex flex-wrap gap-2">
          <div className="relative">
            <Search className="text-muted-foreground pointer-events-none absolute top-2.5 left-2.5 size-4" />
            <Input className="w-52 pl-8" aria-label="Search name or email" placeholder="Name or email" maxLength={100}
                   value={q} onChange={(e) => { setPage(1); setQ(e.target.value); }} />
          </div>
          <Select value={status} onValueChange={(v) => { setPage(1); setStatus(v); }}>
            <SelectTrigger className="w-36" aria-label="Account status"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="all">Any status</SelectItem>
              {(Object.keys(STATUS) as AccountStatus[]).map((s) => <SelectItem key={s} value={s}>{STATUS[s].label}</SelectItem>)}
            </SelectContent>
          </Select>
          <Select value={roleId} onValueChange={(v) => { setPage(1); setRoleId(v); }}>
            <SelectTrigger className="w-48" aria-label="Role"><SelectValue /></SelectTrigger>
            <SelectContent>
              <SelectItem value="all">Any role</SelectItem>
              {roles.data?.map((r) => <SelectItem key={r.id} value={r.id}>{r.name}</SelectItem>)}
            </SelectContent>
          </Select>
          {manage && <Button onClick={() => setDialog({ kind: "invite" })}><UserPlus /> Invite user</Button>}
        </div>
      </CardHeader>
      {error && <div className="px-6"><FormError message={error.message} /></div>}
      {users.isLoading ? <div className="space-y-2 px-6 pb-6">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-12" />)}</div>
        : users.isError ? <ErrorState message={users.error.message} onRetry={() => users.refetch()} />
        : !data!.items.length ? (
          <EmptyState icon={Users} title="No users" description={filtered ? "Nothing matches these filters." : "Invite the first person to get started."} />
        ) : (
          <>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead className="pl-6">Person</TableHead>
                  <TableHead>Roles</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead>Employee record</TableHead>
                  <TableHead>Last sign-in</TableHead>
                  {manage && <TableHead className="pr-6"><span className="sr-only">Actions</span></TableHead>}
                </TableRow>
              </TableHeader>
              <TableBody>
                {data!.items.map((u) => (
                  <TableRow key={u.id}>
                    <TableCell className="pl-6">
                      <p className="font-medium">{u.full_name}{u.is_you && <span className="text-muted-foreground font-normal"> (you)</span>}</p>
                      <p className="text-muted-foreground text-xs">{u.email}</p>
                    </TableCell>
                    <TableCell className="max-w-64 whitespace-normal">
                      <div className="flex flex-wrap gap-1">{u.roles.map((r) => <Badge key={r.id} variant="outline">{r.name}</Badge>)}</div>
                    </TableCell>
                    <TableCell>
                      <Badge variant={STATUS[u.status].variant}>{STATUS[u.status].label}</Badge>
                      {u.pending_link && (
                        <p className="text-muted-foreground mt-1 text-xs">
                          {u.pending_link.purpose === "invite" ? "Invitation" : "Reset link"} open until {formatDate(u.pending_link.expires_at, true)}
                        </p>
                      )}
                    </TableCell>
                    <TableCell className="text-sm">
                      {u.employee ? <>{u.employee.full_name}<span className="text-muted-foreground block text-xs">{u.employee.employee_number}</span></>
                        : <span className="text-muted-foreground">Not linked</span>}
                    </TableCell>
                    <TableCell className="text-muted-foreground text-xs whitespace-nowrap">{u.last_login_at ? timeAgo(u.last_login_at) : "Never"}</TableCell>
                    {manage && (
                      <TableCell className="pr-6 text-right">
                        <DropdownMenu>
                          <DropdownMenuTrigger asChild>
                            <Button size="icon-sm" variant="ghost" aria-label={`Actions for ${u.full_name}`}><MoreHorizontal /></Button>
                          </DropdownMenuTrigger>
                          <DropdownMenuContent align="end">
                            <DropdownMenuItem onSelect={() => setDialog({ kind: "edit", user: u })}>Edit name, roles and employee link</DropdownMenuItem>
                            {!u.is_you && u.status !== "deactivated" && (
                              <DropdownMenuItem disabled={sendLink.isPending}
                                                onSelect={() => sendLink.mutate(u.id, { onSuccess: (r) => setDialog({ kind: "link", result: r }) })}>
                                {u.status === "invited" ? "Send a new invitation link" : "Send a password reset link"}
                              </DropdownMenuItem>
                            )}
                            {u.pending_link && (
                              <DropdownMenuItem onSelect={() => cancelLink.mutate(u.id)}>Cancel the open link</DropdownMenuItem>
                            )}
                            {!u.is_you && <DropdownMenuSeparator />}
                            {!u.is_you && (u.status === "deactivated" ? (
                              <DropdownMenuItem onSelect={() => action.mutate({ id: u.id, action: "reactivate" })}>Reactivate</DropdownMenuItem>
                            ) : (
                              <DropdownMenuItem className="text-destructive" onSelect={() => setDialog({ kind: "deactivate", user: u })}>Deactivate…</DropdownMenuItem>
                            ))}
                          </DropdownMenuContent>
                        </DropdownMenu>
                      </TableCell>
                    )}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
            {data!.total > data!.page_size && (
              <div className="flex items-center justify-between border-t px-6 py-3 text-xs">
                <span className="text-muted-foreground">Page {page} of {Math.ceil(data!.total / data!.page_size)} · {data!.total} users</span>
                <div className="flex gap-2">
                  <Button size="sm" variant="outline" disabled={page === 1} onClick={() => setPage(page - 1)}>Previous</Button>
                  <Button size="sm" variant="outline" disabled={page * data!.page_size >= data!.total} onClick={() => setPage(page + 1)}>Next</Button>
                </div>
              </div>
            )}
          </>
        )}
      <Dialog open={!!dialog} onOpenChange={(v) => !v && setDialog(null)}>
        <DialogContent className="sm:max-w-lg">
          {dialog?.kind === "invite" && <UserForm roles={roles.data ?? []} onClose={() => setDialog(null)}
                                                  onInvited={(r) => setDialog({ kind: "link", result: r })} />}
          {dialog?.kind === "edit" && <UserForm user={dialog.user} roles={roles.data ?? []} onClose={() => setDialog(null)} />}
          {dialog?.kind === "deactivate" && <DeactivateForm user={dialog.user} onClose={() => setDialog(null)} />}
          {dialog?.kind === "link" && <LinkView result={dialog.result} onClose={() => setDialog(null)} />}
        </DialogContent>
      </Dialog>
    </Card>
  );
}

function RolePicker({ roles, value, onChange, disabled }: { roles: RoleAdmin[]; value: string[]; onChange: (v: string[]) => void; disabled?: boolean }) {
  return (
    <div className="max-h-56 space-y-2.5 overflow-y-auto rounded-md border p-3">
      {roles.map((r) => (
        <Checkbox key={r.id} id={`role-${r.id}`} label={r.name} disabled={disabled}
                  description={`${r.description ?? ""}${r.description ? " · " : ""}${r.permissions.length} permissions`}
                  checked={value.includes(r.id)}
                  onChange={(on) => onChange(on ? [...value, r.id] : value.filter((x) => x !== r.id))} />
      ))}
    </div>
  );
}

function UserForm({ user, roles, onClose, onInvited }: { user?: UserAdmin; roles: RoleAdmin[]; onClose: () => void; onInvited?: (r: LinkResult) => void }) {
  const invite = useInviteUser();
  const update = useUpdateUser();
  const m = user ? update : invite;
  const [email, setEmail] = useState(user?.email ?? "");
  const [name, setName] = useState(user?.full_name ?? "");
  const [roleIds, setRoleIds] = useState<string[]>(user?.roles.map((r) => r.id) ?? []);
  const [employee, setEmployee] = useState<PickedEmployee | null>(
    user?.employee ? { id: user.employee.id, full_name: user.employee.full_name, job_title: user.employee.job_title ?? undefined } : null);

  function submit(e: React.FormEvent) {
    e.preventDefault();
    if (user) {
      const body: Parameters<typeof update.mutate>[0] = { id: user.id };
      if (name.trim() !== user.full_name) body.full_name = name.trim();
      const before = user.roles.map((r) => r.id).sort().join();
      if ([...roleIds].sort().join() !== before) body.role_ids = roleIds;
      if ((employee?.id ?? null) !== (user.employee?.id ?? null)) body.employee_id = employee?.id ?? null;
      update.mutate(body, { onSuccess: onClose });
    } else {
      invite.mutate({ email: email.trim(), full_name: name.trim(), role_ids: roleIds, employee_id: employee?.id ?? null },
                    { onSuccess: (r) => onInvited?.(r) });
    }
  }

  return (
    <form onSubmit={submit} className="space-y-4">
      <DialogHeader>
        <DialogTitle>{user ? `Edit ${user.full_name}` : "Invite a user"}</DialogTitle>
        <DialogDescription>
          {user ? "Role changes apply on the person's next action in RayHR."
            : "RayHR emails a single-use link (valid 7 days) so they can choose their own password. You'll also see the link, in case email isn't set up."}
        </DialogDescription>
      </DialogHeader>
      {!user && (
        <FormField label="Work email" htmlFor="u-email" required>
          <Input id="u-email" type="email" autoComplete="off" maxLength={320} value={email} onChange={(e) => setEmail(e.target.value)} />
        </FormField>
      )}
      <FormField label="Full name" htmlFor="u-name" required>
        <Input id="u-name" maxLength={200} value={name} onChange={(e) => setName(e.target.value)} />
      </FormField>
      <FormField label="Roles" htmlFor="role-list" required
                 hint={user?.is_you ? "You can't change your own roles. Ask another administrator." : "You can only give roles whose permissions you hold yourself."}>
        <RolePicker roles={roles} value={roleIds} onChange={setRoleIds} disabled={user?.is_you} />
      </FormField>
      <FormField label="Employee record" htmlFor="u-employee" hint="Links self-service (leave, time, reviews) to this person's record.">
        <EmployeePicker id="u-employee" value={employee} onChange={setEmployee} placeholder="Not linked" />
      </FormField>
      <FormError message={m.error?.message} />
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
        <Button type="submit" disabled={m.isPending || !name.trim() || !roleIds.length || (!user && !email.trim())}>
          {user ? "Save changes" : "Send invitation"}
        </Button>
      </DialogFooter>
    </form>
  );
}

function DeactivateForm({ user, onClose }: { user: UserAdmin; onClose: () => void }) {
  const action = useUserAction();
  return (
    <div className="space-y-4">
      <DialogHeader>
        <DialogTitle>Deactivate {user.full_name}?</DialogTitle>
        <DialogDescription>
          They&apos;re signed out everywhere straight away and can&apos;t sign in until reactivated. Any open password link is cancelled.
          Their history, approvals and audit trail stay as they are.
        </DialogDescription>
      </DialogHeader>
      <FormError message={action.error?.message} />
      <DialogFooter>
        <Button variant="outline" onClick={onClose}>Cancel</Button>
        <Button variant="destructive" disabled={action.isPending}
                onClick={() => action.mutate({ id: user.id, action: "deactivate" }, { onSuccess: onClose })}>
          Deactivate account
        </Button>
      </DialogFooter>
    </div>
  );
}

function LinkView({ result, onClose }: { result: LinkResult; onClose: () => void }) {
  const [copied, setCopied] = useState(false);
  const email = useEmailStatus();
  const invite = result.purpose !== "reset";
  const sso = result.purpose === "sso";
  const sent = result.email_status === "queued";
  return (
    <div className="min-w-0 space-y-4">
      <DialogHeader>
        <DialogTitle>{invite ? `Invitation ready for ${result.user.full_name}` : `Reset link ready for ${result.user.full_name}`}</DialogTitle>
        <DialogDescription>
          {sent
            ? email.data?.mode === "log"
              ? `Development mode: the email to ${result.user.email} is written to the worker log, not delivered.`
              : `Emailed to ${result.user.email}.`
            : `Email isn't set up, so nothing was sent. Pass this ${sso ? "address" : "link"} to ${result.user.email} yourself.`}{" "}
          {sso
            ? "Your organisation requires single sign-on, so they sign in with your identity provider and don't set a RayHR password."
            : <>The link works once and expires {formatDate(result.expires_at!)}. It isn&apos;t shown again; send a new one if it&apos;s lost.</>}
        </DialogDescription>
      </DialogHeader>
      <div className="bg-muted flex items-center gap-2 rounded-md p-2">
        <Link2 className="text-muted-foreground size-4 shrink-0" />
        <code className="min-w-0 flex-1 truncate text-xs" title={result.link}>{result.link}</code>
        <Button size="sm" variant="outline"
                onClick={() => navigator.clipboard.writeText(result.link).then(() => setCopied(true))}>
          {copied ? <><Check /> Copied</> : <><Copy /> Copy</>}
        </Button>
      </div>
      {!sso && <p className="text-muted-foreground text-xs">Treat the link like a password: anyone who opens it first can set the password for this account.</p>}
      <DialogFooter><Button onClick={onClose}>Done</Button></DialogFooter>
    </div>
  );
}
