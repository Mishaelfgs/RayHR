"use client";

import { useEffect, useState } from "react";
import { AlertTriangle, FlaskConical, Menu } from "lucide-react";

import { RayLogo } from "@/components/brand";
import { Breadcrumbs } from "@/components/layout/breadcrumbs";
import { NotificationsMenu } from "@/components/layout/notifications-menu";
import { SearchDialog, SearchTrigger } from "@/components/layout/search-dialog";
import { Sidebar, SidebarNav } from "@/components/layout/sidebar";
import { UserMenu } from "@/components/layout/user-menu";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Sheet, SheetContent, SheetTitle } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { ApiError } from "@/lib/api";
import { useMe } from "@/services/queries";

export function AppShell({ children }: { children: React.ReactNode }) {
  const { data: user, error, refetch } = useMe();
  // Only rendered in the browser after the session loads, so localStorage is available.
  const [collapsed, setCollapsed] = useState(
    () => typeof window !== "undefined" && localStorage.getItem("rayhr-sidebar") === "collapsed",
  );
  const [mobileOpen, setMobileOpen] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setSearchOpen((o) => !o);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const toggle = () => {
    setCollapsed((c) => {
      localStorage.setItem("rayhr-sidebar", c ? "expanded" : "collapsed");
      return !c;
    });
  };

  const apiDown = !!error && !(error instanceof ApiError && error.status === 401);

  return (
    <div className="flex min-h-svh">
      <Sidebar collapsed={collapsed} onToggle={toggle} />

      <Sheet open={mobileOpen} onOpenChange={setMobileOpen}>
        <SheetContent className="bg-sidebar text-sidebar-foreground flex flex-col">
          <SheetTitle className="sr-only">Navigation</SheetTitle>
          <div className="border-sidebar-border flex h-14 items-center border-b px-4 text-white">
            <RayLogo />
          </div>
          <SidebarNav onNavigate={() => setMobileOpen(false)} />
        </SheetContent>
      </Sheet>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="bg-background/85 sticky top-0 z-30 flex h-14 items-center gap-3 border-b px-4 backdrop-blur sm:px-6">
          <Button variant="ghost" size="icon-sm" className="lg:hidden" onClick={() => setMobileOpen(true)} aria-label="Open navigation">
            <Menu />
          </Button>
          <Breadcrumbs />
          <div className="ml-auto flex flex-1 items-center justify-end gap-2 md:flex-none">
            <div className="hidden w-80 sm:block">
              <SearchTrigger onOpen={() => setSearchOpen(true)} />
            </div>
            {user?.organisation.is_dev_fixture && (
              <Tooltip>
                <TooltipTrigger asChild>
                  <Badge variant="warning" className="hidden md:inline-flex">
                    <FlaskConical /> Development data
                  </Badge>
                </TooltipTrigger>
                <TooltipContent>
                  This organisation was created by the development fixture loader. Its people and requests are not real.
                </TooltipContent>
              </Tooltip>
            )}
            <NotificationsMenu />
            {user ? <UserMenu user={user} /> : <Skeleton className="size-8 rounded-full" />}
          </div>
        </header>
        <main className="mx-auto w-full max-w-[1480px] flex-1 px-4 py-6 sm:px-6 lg:px-8">
          {apiDown && (
            <div role="alert" className="bg-warning/10 mb-6 flex items-center gap-3 rounded-lg border border-[oklch(0.7_0.15_70/0.3)] px-4 py-3 text-sm">
              <AlertTriangle className="size-4 shrink-0" />
              <span className="flex-1">RayHR can&apos;t reach its API ({error?.message}). Check that the backend is running.</span>
              <Button size="sm" variant="outline" onClick={() => refetch()}>Try again</Button>
            </div>
          )}
          {children}
        </main>
      </div>
      <SearchDialog open={searchOpen} onOpenChange={setSearchOpen} />
    </div>
  );
}

export function ShellSkeleton() {
  return (
    <div className="flex min-h-svh">
      <div className="bg-sidebar hidden w-64 lg:block" />
      <div className="flex-1 space-y-4 p-6">
        <Skeleton className="h-8 w-64" />
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          {Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-28" />)}
        </div>
        <Skeleton className="h-72" />
      </div>
    </div>
  );
}
