"use client";

import Link from "next/link";
import { Bell, CheckCheck } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { cn, timeAgo } from "@/lib/utils";
import { useMarkNotificationsRead, useNotifications } from "@/services/queries";

const dot: Record<string, string> = {
  info: "bg-primary",
  success: "bg-success",
  warning: "bg-warning",
  error: "bg-destructive",
};

export function NotificationsMenu() {
  const { data, isLoading, isError } = useNotifications();
  const mark = useMarkNotificationsRead();
  const unread = data?.unread_count ?? 0;

  return (
    <Popover>
      <PopoverTrigger asChild>
        <Button variant="ghost" size="icon" className="relative" aria-label={`Notifications${unread ? `, ${unread} unread` : ""}`}>
          <Bell className="size-[18px]" />
          {unread > 0 && (
            <span className="bg-destructive absolute top-1.5 right-1.5 flex min-w-4 items-center justify-center rounded-full px-1 text-[10px] leading-4 font-semibold text-white">
              {unread > 9 ? "9+" : unread}
            </span>
          )}
        </Button>
      </PopoverTrigger>
      <PopoverContent className="w-96 p-0">
        <div className="flex items-center justify-between border-b px-4 py-3">
          <p className="text-sm font-semibold">Notifications</p>
          <Button variant="ghost" size="sm" disabled={!unread || mark.isPending} onClick={() => mark.mutate(undefined)}>
            <CheckCheck /> Mark all read
          </Button>
        </div>
        <div className="max-h-96 overflow-y-auto">
          {isLoading && <p className="text-muted-foreground p-4 text-sm">Loading…</p>}
          {isError && <p className="text-destructive p-4 text-sm">Could not load notifications.</p>}
          {data && data.items.length === 0 && (
            <div className="text-muted-foreground p-8 text-center text-sm">You&apos;re all caught up.</div>
          )}
          <ul>
            {data?.items.map((n) => {
              const inner = (
                <div className={cn("flex gap-3 px-4 py-3 text-sm", !n.read_at && "bg-accent/40")}>
                  <span className={cn("mt-1.5 size-2 shrink-0 rounded-full", n.read_at ? "bg-transparent" : dot[n.severity])} />
                  <div className="min-w-0 flex-1">
                    <p className="font-medium">{n.title}</p>
                    {n.body && <p className="text-muted-foreground mt-0.5 line-clamp-2 text-xs">{n.body}</p>}
                    <p className="text-muted-foreground mt-1 text-[11px]">{timeAgo(n.created_at)}</p>
                  </div>
                </div>
              );
              const onClick = () => !n.read_at && mark.mutate(n.id);
              return (
                <li key={n.id} className="border-b last:border-0">
                  {n.link ? (
                    <Link href={n.link} onClick={onClick} className="hover:bg-muted/60 block">{inner}</Link>
                  ) : (
                    <button type="button" onClick={onClick} className="hover:bg-muted/60 block w-full text-left">{inner}</button>
                  )}
                </li>
              );
            })}
          </ul>
        </div>
      </PopoverContent>
    </Popover>
  );
}
