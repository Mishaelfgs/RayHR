"use client";

import { useEffect, useState } from "react";
import { ChevronsUpDown, Search, X } from "lucide-react";

import { Avatar } from "@/components/ui/avatar";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { useEmployees } from "@/services/queries";

export interface PickedEmployee {
  id: string;
  full_name: string;
  job_title?: string;
}

/** Searchable employee chooser backed by the directory API (server-side search). */
export function EmployeePicker({
  id,
  value,
  onChange,
  excludeId,
  placeholder = "Choose an employee",
  allowClear = true,
}: {
  id: string;
  value: PickedEmployee | null;
  onChange: (v: PickedEmployee | null) => void;
  excludeId?: string;
  placeholder?: string;
  allowClear?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [q, setQ] = useState("");
  const [debounced, setDebounced] = useState("");
  useEffect(() => {
    const t = setTimeout(() => setDebounced(q), 200);
    return () => clearTimeout(t);
  }, [q]);
  const list = useEmployees({ q: debounced || undefined, page_size: 8, sort: "last_name", direction: "asc" });
  const items = (list.data?.items ?? []).filter((e) => e.id !== excludeId && e.employment_status !== "terminated");

  return (
    <div className="flex gap-1.5">
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger asChild>
          <Button id={id} type="button" variant="outline" role="combobox" aria-expanded={open}
                  className="flex-1 justify-between font-normal">
            <span className={value ? "truncate" : "text-muted-foreground truncate"}>{value?.full_name ?? placeholder}</span>
            <ChevronsUpDown className="opacity-50" />
          </Button>
        </PopoverTrigger>
        <PopoverContent align="start" className="w-[var(--radix-popover-trigger-width)] min-w-72 p-2">
          <div className="relative">
            <Search className="text-muted-foreground absolute top-1/2 left-2.5 size-4 -translate-y-1/2" />
            <Input autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search by name or title"
                   className="pl-8" aria-label="Search employees" />
          </div>
          <ul className="mt-2 max-h-64 overflow-y-auto" role="listbox">
            {list.isLoading && <li className="text-muted-foreground px-2 py-3 text-sm">Searching…</li>}
            {list.isError && <li className="text-destructive px-2 py-3 text-sm">{list.error.message}</li>}
            {list.data && items.length === 0 && <li className="text-muted-foreground px-2 py-3 text-sm">No matches</li>}
            {items.map((e) => (
              <li key={e.id} role="option" aria-selected={value?.id === e.id}>
                <button type="button" onClick={() => { onChange({ id: e.id, full_name: e.full_name, job_title: e.job_title }); setOpen(false); }}
                        className="hover:bg-accent flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm">
                  <Avatar name={e.full_name} className="size-6 text-[10px]" />
                  <span className="min-w-0">
                    <span className="block truncate">{e.full_name}</span>
                    <span className="text-muted-foreground block truncate text-xs">{e.job_title}</span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </PopoverContent>
      </Popover>
      {allowClear && value && (
        <Button type="button" variant="ghost" size="icon" aria-label="Clear" onClick={() => onChange(null)}><X /></Button>
      )}
    </div>
  );
}
