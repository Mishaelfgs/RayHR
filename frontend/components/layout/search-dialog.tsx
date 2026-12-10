"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { Building2, CornerDownLeft, Loader2, Search, User } from "lucide-react";

import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog";
import { ALL_NAV_ITEMS } from "@/lib/navigation";
import { cn } from "@/lib/utils";
import { useSearch } from "@/services/queries";

function useDebounced<T>(value: T, ms = 200) {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

export function SearchTrigger({ onOpen }: { onOpen: () => void }) {
  return (
    <button
      type="button"
      onClick={onOpen}
      className="border-input bg-card text-muted-foreground hover:border-ring/40 flex h-9 w-full max-w-sm items-center gap-2 rounded-md border px-3 text-sm shadow-xs transition-colors"
    >
      <Search className="size-4" />
      <span className="flex-1 truncate text-left">Search people, departments, modules…</span>
      <kbd className="bg-muted hidden rounded px-1.5 py-0.5 font-mono text-[10px] sm:inline">⌘K</kbd>
    </button>
  );
}

export function SearchDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const router = useRouter();
  const [q, setQ] = useState("");
  const [active, setActive] = useState(0);
  const debounced = useDebounced(q);
  const { data, isFetching, isError } = useSearch(debounced);

  const modules = ALL_NAV_ITEMS.filter((i) => q && i.title.toLowerCase().includes(q.toLowerCase())).map((i) => ({
    key: `nav-${i.href}`, title: i.title, subtitle: "Module", href: i.href, icon: i.icon,
  }));
  const hits = (debounced.trim().length >= 2 ? data ?? [] : []).map((h) => ({
    key: `${h.type}-${h.id}`, title: h.title, subtitle: h.subtitle, href: h.href,
    icon: h.type === "employee" ? User : Building2,
  }));
  const results = [...modules, ...hits];

  const go = (href: string) => {
    onOpenChange(false);
    setQ("");
    router.push(href);
  };

  return (
    <Dialog open={open} onOpenChange={(o) => { onOpenChange(o); if (!o) setQ(""); }}>
      <DialogContent showClose={false} className="top-[18%] translate-y-0 gap-0 overflow-hidden p-0 sm:max-w-xl">
        <DialogTitle className="sr-only">Search RayHR</DialogTitle>
        <div className="flex items-center gap-2 border-b px-4">
          <Search className="text-muted-foreground size-4" />
          <input
            autoFocus
            value={q}
            onChange={(e) => { setQ(e.target.value); setActive(0); }}
            onKeyDown={(e) => {
              if (e.key === "ArrowDown") { e.preventDefault(); setActive((a) => Math.min(a + 1, results.length - 1)); }
              if (e.key === "ArrowUp") { e.preventDefault(); setActive((a) => Math.max(a - 1, 0)); }
              if (e.key === "Enter" && results[active]) go(results[active].href);
            }}
            placeholder="Search people, departments, modules…"
            className="h-12 flex-1 bg-transparent text-sm outline-none"
            aria-label="Search"
          />
          {isFetching && <Loader2 className="text-muted-foreground size-4 animate-spin" />}
        </div>
        <div className="max-h-80 overflow-y-auto p-2">
          {q.trim().length < 2 && !modules.length && (
            <p className="text-muted-foreground px-3 py-6 text-center text-sm">Type at least two characters to search.</p>
          )}
          {isError && <p className="text-destructive px-3 py-4 text-sm">Search failed. Please try again.</p>}
          {q.trim().length >= 2 && !isFetching && results.length === 0 && !isError && (
            <p className="text-muted-foreground px-3 py-6 text-center text-sm">No results for “{q}”.</p>
          )}
          <ul role="listbox">
            {results.map((r, i) => (
              <li key={r.key} role="option" aria-selected={i === active}>
                <button
                  type="button"
                  onMouseEnter={() => setActive(i)}
                  onClick={() => go(r.href)}
                  className={cn("flex w-full items-center gap-3 rounded-md px-3 py-2 text-left text-sm", i === active && "bg-accent")}
                >
                  <r.icon className="text-muted-foreground size-4" />
                  <span className="flex-1 truncate">
                    <span className="font-medium">{r.title}</span>
                    {r.subtitle && <span className="text-muted-foreground ml-2 text-xs">{r.subtitle}</span>}
                  </span>
                  {i === active && <CornerDownLeft className="text-muted-foreground size-3.5" />}
                </button>
              </li>
            ))}
          </ul>
        </div>
      </DialogContent>
    </Dialog>
  );
}
