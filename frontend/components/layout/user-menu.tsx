"use client";

import Link from "next/link";
import { useState } from "react";
import { Download, LogOut, Moon, Settings, ShieldOff, Sun } from "lucide-react";

import { useInstallOffer } from "@/components/install-app";
import { Avatar } from "@/components/ui/avatar";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { api } from "@/lib/api";
import type { CurrentUser } from "@/types/api";
import { useLogout } from "@/services/queries";

function useTheme() {
  const [dark, setDark] = useState(
    () => typeof document !== "undefined" && document.documentElement.classList.contains("dark"),
  );
  const toggle = () => {
    const next = !dark;
    document.documentElement.classList.toggle("dark", next);
    localStorage.setItem("rayhr-theme", next ? "dark" : "light");
    setDark(next);
  };
  return { dark, toggle };
}

export function UserMenu({ user }: { user: CurrentUser }) {
  const logout = useLogout();
  const { dark, toggle } = useTheme();
  const installer = useInstallOffer();

  return (
    <DropdownMenu>
      <DropdownMenuTrigger className="hover:bg-accent flex items-center gap-2 rounded-md p-1 pr-2 outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50">
        <Avatar name={user.full_name} />
        <span className="hidden text-left leading-tight xl:block">
          <span className="block text-sm font-medium">{user.full_name}</span>
          <span className="text-muted-foreground block text-xs">{user.roles[0]?.name}</span>
        </span>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end" className="w-64">
        <DropdownMenuLabel className="font-normal">
          <p className="text-sm font-medium">{user.full_name}</p>
          <p className="text-muted-foreground truncate text-xs">{user.email}</p>
        </DropdownMenuLabel>
        <DropdownMenuSeparator />
        <DropdownMenuItem asChild>
          <Link href="/settings"><Settings /> Account & settings</Link>
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={(e) => { e.preventDefault(); toggle(); }}>
          {dark ? <Sun /> : <Moon />} {dark ? "Light theme" : "Dark theme"}
        </DropdownMenuItem>
        {/* Only when this browser offers to install RayHR, and it isn't installed yet. */}
        {installer.available && (
          <DropdownMenuItem onSelect={() => void installer.install()}>
            <Download /> Install the app
          </DropdownMenuItem>
        )}
        <DropdownMenuSeparator />
        <DropdownMenuItem
          // Full reload on purpose: drops all cached data from the previous session.
          // eslint-disable-next-line @next/next/no-location-assign-relative-destination
          onSelect={() => api.post("/auth/logout-all").finally(() => window.location.assign("/login"))}
        >
          <ShieldOff /> Sign out of all devices
        </DropdownMenuItem>
        <DropdownMenuItem variant="destructive" onSelect={() => logout.mutate()}>
          <LogOut /> Sign out
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
