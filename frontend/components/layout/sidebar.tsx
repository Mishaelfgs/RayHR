"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { ChevronsLeft, ChevronsRight } from "lucide-react";

import { RayLogo } from "@/components/brand";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { NAV } from "@/lib/navigation";
import { cn } from "@/lib/utils";
import { useCapabilities } from "@/services/queries";

export function SidebarNav({ collapsed = false, onNavigate }: { collapsed?: boolean; onNavigate?: () => void }) {
  const pathname = usePathname();
  const { data: caps } = useCapabilities();
  const status = (key?: string) => caps?.modules.find((m) => m.key === key)?.status;

  return (
    <nav aria-label="Main" className="flex-1 space-y-5 overflow-y-auto px-3 py-4">
      {NAV.map((group) => (
        <div key={group.label}>
          {!collapsed && (
            <p className="text-sidebar-muted mb-1.5 px-2.5 text-[11px] font-medium tracking-wider uppercase">
              {group.label}
            </p>
          )}
          <ul className="space-y-0.5">
            {group.items.map((item) => {
              const active = pathname === item.href || pathname.startsWith(`${item.href}/`);
              const planned = status(item.capability) === "planned";
              const link = (
                <Link
                  href={item.href}
                  onClick={onNavigate}
                  aria-current={active ? "page" : undefined}
                  className={cn(
                    "group relative flex h-9 items-center gap-3 rounded-md px-2.5 text-sm transition-colors",
                    active
                      ? "bg-sidebar-accent text-sidebar-accent-foreground font-medium"
                      : "text-sidebar-foreground hover:bg-sidebar-accent/60 hover:text-sidebar-accent-foreground",
                    collapsed && "justify-center px-0",
                  )}
                >
                  {active && <span className="bg-ray absolute top-2 bottom-2 left-0 w-0.5 rounded-full" />}
                  <item.icon className={cn("size-[18px] shrink-0", active ? "text-sidebar-primary" : "opacity-80")} />
                  {!collapsed && <span className="truncate">{item.title}</span>}
                  {!collapsed && planned && (
                    <span className="text-sidebar-muted border-sidebar-border ml-auto rounded border px-1.5 py-px text-[10px]">
                      Soon
                    </span>
                  )}
                </Link>
              );
              return (
                <li key={item.href}>
                  {collapsed ? (
                    <Tooltip>
                      <TooltipTrigger asChild>{link}</TooltipTrigger>
                      <TooltipContent side="right">
                        {item.title}
                        {planned ? " · coming soon" : ""}
                      </TooltipContent>
                    </Tooltip>
                  ) : (
                    link
                  )}
                </li>
              );
            })}
          </ul>
        </div>
      ))}
    </nav>
  );
}

export function Sidebar({ collapsed, onToggle }: { collapsed: boolean; onToggle: () => void }) {
  return (
    <aside
      className={cn(
        "bg-sidebar text-sidebar-foreground border-sidebar-border sticky top-0 hidden h-svh shrink-0 flex-col border-r transition-[width] duration-200 lg:flex",
        collapsed ? "w-[68px]" : "w-64",
      )}
    >
      <div className={cn("flex h-14 items-center border-b border-sidebar-border px-4 text-white", collapsed && "justify-center px-0")}>
        <Link href="/command-centre" aria-label="RayHR home">
          <RayLogo collapsed={collapsed} />
        </Link>
      </div>
      <SidebarNav collapsed={collapsed} />
      <div className="border-sidebar-border border-t p-3">
        <button
          type="button"
          onClick={onToggle}
          className="text-sidebar-muted hover:text-sidebar-accent-foreground hover:bg-sidebar-accent/60 flex h-8 w-full items-center justify-center gap-2 rounded-md text-xs transition-colors"
          aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}
        >
          {collapsed ? <ChevronsRight className="size-4" /> : (<><ChevronsLeft className="size-4" /> Collapse</>)}
        </button>
      </div>
    </aside>
  );
}
