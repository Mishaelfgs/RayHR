"use client";

import { useMemo, useState } from "react";
import { Copy, Lock, Pencil, Plus, Trash2 } from "lucide-react";

import { ErrorState } from "@/components/common/states";
import { Checkbox, FormError, FormField } from "@/components/forms/form-field";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { useDeleteRole, usePermissionCatalogue, useRoles, useSaveRole } from "@/services/queries";
import type { PermissionInfo, RoleAdmin } from "@/types/api";

const AREA_LABEL: Record<string, string> = {
  organisation: "Organisation", users: "Users", employees: "Employees", departments: "Departments",
  approvals: "Approvals", leave: "Leave", recruitment: "Recruitment", performance: "Performance",
  attendance: "Attendance", learning: "Learning", documents: "Documents", audit: "Audit",
  analytics: "Analytics", agents: "AI agents", workflows: "Automation",
};

type Draft = { id?: string; name: string; description: string; permissions: string[] };

export function RolesAdmin({ manage, held }: { manage: boolean; held: string[] }) {
  const roles = useRoles();
  const catalogue = usePermissionCatalogue();
  const remove = useDeleteRole();
  const [draft, setDraft] = useState<Draft | null>(null);
  const [deleting, setDeleting] = useState<RoleAdmin | null>(null);

  if (roles.isLoading) return <div className="grid gap-4 md:grid-cols-2">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-40 rounded-xl" />)}</div>;
  if (roles.isError) return <ErrorState message={roles.error.message} onRetry={() => roles.refetch()} />;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <p className="text-muted-foreground max-w-2xl text-sm">
          A role is a named set of permissions. Built-in roles stay as shipped; duplicate one to make your own version.
          The backend checks permissions on every request, so changes apply straight away.
        </p>
        {manage && <Button onClick={() => setDraft({ name: "", description: "", permissions: [] })}><Plus /> New role</Button>}
      </div>
      {remove.error && <FormError message={remove.error.message} />}
      <div className="grid gap-4 md:grid-cols-2">
        {roles.data!.map((r) => (
          <Card key={r.id}>
            <CardHeader>
              <div className="min-w-0">
                <CardTitle className="flex flex-wrap items-center gap-2">
                  {r.name}
                  {r.is_system ? <Badge variant="muted"><Lock /> Built-in</Badge> : <Badge variant="secondary">Custom</Badge>}
                </CardTitle>
                <CardDescription>{r.description ?? "No description"}</CardDescription>
              </div>
              {manage && (
                <div className="flex shrink-0 gap-1">
                  <Button size="icon-sm" variant="ghost" aria-label={`Duplicate ${r.name}`} title="Duplicate"
                          onClick={() => setDraft({ name: `${r.name} (copy)`, description: r.description ?? "", permissions: r.permissions.filter((p) => held.includes(p)) })}>
                    <Copy />
                  </Button>
                  {r.editable && (
                    <>
                      <Button size="icon-sm" variant="ghost" aria-label={`Edit ${r.name}`} title="Edit"
                              onClick={() => setDraft({ id: r.id, name: r.name, description: r.description ?? "", permissions: r.permissions })}>
                        <Pencil />
                      </Button>
                      <Button size="icon-sm" variant="ghost" aria-label={`Delete ${r.name}`} title="Delete" onClick={() => setDeleting(r)}>
                        <Trash2 />
                      </Button>
                    </>
                  )}
                </div>
              )}
            </CardHeader>
            <CardContent className="space-y-2 text-sm">
              <p>
                <span className="font-medium">{r.permissions.length}</span> permissions ·{" "}
                <span className="font-medium">{r.active_users}</span> active {r.active_users === 1 ? "user" : "users"}
              </p>
              <div className="flex flex-wrap gap-1">
                {summarise(r.permissions).map((a) => <Badge key={a} variant="outline">{a}</Badge>)}
              </div>
              {manage && !r.editable && !r.is_system && r.reason_locked && (
                <p className="text-muted-foreground text-xs">{r.reason_locked}</p>
              )}
            </CardContent>
          </Card>
        ))}
      </div>
      <Dialog open={!!draft} onOpenChange={(v) => !v && setDraft(null)}>
        <DialogContent className="sm:max-w-2xl">
          {draft && <RoleForm draft={draft} catalogue={catalogue.data ?? []} held={held} onClose={() => setDraft(null)} />}
        </DialogContent>
      </Dialog>
      <Dialog open={!!deleting} onOpenChange={(v) => !v && setDeleting(null)}>
        <DialogContent className="sm:max-w-md">
          {deleting && (
            <div className="space-y-4">
              <DialogHeader>
                <DialogTitle>Delete {deleting.name}?</DialogTitle>
                <DialogDescription>
                  {deleting.active_users
                    ? `${deleting.active_users} active ${deleting.active_users === 1 ? "user has" : "users have"} this role. Move them to another role first.`
                    : "Nobody active has this role. Deactivated accounts that still hold it must be moved first."}
                </DialogDescription>
              </DialogHeader>
              <FormError message={remove.error?.message} />
              <DialogFooter>
                <Button variant="outline" onClick={() => setDeleting(null)}>Cancel</Button>
                <Button variant="destructive" disabled={remove.isPending}
                        onClick={() => remove.mutate(deleting.id, { onSuccess: () => setDeleting(null) })}>
                  Delete role
                </Button>
              </DialogFooter>
            </div>
          )}
        </DialogContent>
      </Dialog>
    </div>
  );
}

function summarise(codes: string[]): string[] {
  return [...new Set(codes.map((c) => AREA_LABEL[c.split(".")[0]] ?? c.split(".")[0]))];
}

function RoleForm({ draft, catalogue, held, onClose }: { draft: Draft; catalogue: PermissionInfo[]; held: string[]; onClose: () => void }) {
  const save = useSaveRole();
  const [name, setName] = useState(draft.name);
  const [description, setDescription] = useState(draft.description);
  const [perms, setPerms] = useState<string[]>(draft.permissions);
  const groups = useMemo(() => catalogue.reduce<Record<string, PermissionInfo[]>>((acc, p) => {
    (acc[p.code.split(".")[0]] ??= []).push(p);
    return acc;
  }, {}), [catalogue]);

  function submit(e: React.FormEvent) {
    e.preventDefault();
    save.mutate({ id: draft.id, name: name.trim(), description: description.trim() || null, permission_codes: perms },
                { onSuccess: onClose });
  }

  return (
    <form onSubmit={submit} className="space-y-4">
      <DialogHeader>
        <DialogTitle>{draft.id ? `Edit ${draft.name}` : "New role"}</DialogTitle>
        <DialogDescription>You can only include permissions you hold yourself. Greyed-out ones are beyond your own access.</DialogDescription>
      </DialogHeader>
      <div className="grid gap-4 sm:grid-cols-2">
        <FormField label="Name" htmlFor="r-name" required>
          <Input id="r-name" maxLength={120} value={name} onChange={(e) => setName(e.target.value)} />
        </FormField>
        <FormField label="Description" htmlFor="r-desc">
          <Textarea id="r-desc" rows={1} maxLength={1000} value={description} onChange={(e) => setDescription(e.target.value)} />
        </FormField>
      </div>
      <div className="max-h-[50vh] space-y-4 overflow-y-auto rounded-md border p-3">
        {Object.entries(groups).map(([area, items]) => (
          <fieldset key={area} className="space-y-2">
            <legend className="text-muted-foreground mb-1 text-xs font-medium tracking-wide uppercase">{AREA_LABEL[area] ?? area}</legend>
            <div className="grid gap-2 sm:grid-cols-2">
              {items.map((p) => (
                <Checkbox key={p.code} id={`perm-${p.code}`} label={p.code} description={p.description}
                          disabled={!held.includes(p.code)} checked={perms.includes(p.code)}
                          onChange={(on) => setPerms(on ? [...perms, p.code] : perms.filter((x) => x !== p.code))} />
              ))}
            </div>
          </fieldset>
        ))}
      </div>
      <FormError message={save.error?.message} />
      <DialogFooter>
        <span className="text-muted-foreground mr-auto self-center text-xs">{perms.length} selected</span>
        <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
        <Button type="submit" disabled={save.isPending || !name.trim() || !perms.length}>{draft.id ? "Save role" : "Create role"}</Button>
      </DialogFooter>
    </form>
  );
}
