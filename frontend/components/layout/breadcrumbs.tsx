"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { ChevronRight } from "lucide-react";

import { findNavItem } from "@/lib/navigation";

/** Labels for static sub-pages; anything else under a module is a record ("Details"). */
const SUB_PAGES: Record<string, string> = { "/people/organisation": "Organisation", "/leave/attendance": "Attendance" };

export function Breadcrumbs({ trail }: { trail?: string }) {
  const pathname = usePathname();
  const item = findNavItem(pathname);
  const crumbs: { label: string; href?: string }[] = [{ label: "RayHR", href: "/command-centre" }];
  if (item) crumbs.push({ label: item.title, href: pathname === item.href ? undefined : item.href });
  if (item && pathname !== item.href) crumbs.push({ label: trail ?? SUB_PAGES[pathname] ?? "Details" });

  return (
    <nav aria-label="Breadcrumb" className="hidden min-w-0 items-center gap-1.5 text-sm md:flex">
      {crumbs.map((c, i) => (
        <span key={i} className="flex min-w-0 items-center gap-1.5">
          {i > 0 && <ChevronRight className="text-muted-foreground/60 size-3.5 shrink-0" />}
          {c.href ? (
            <Link href={c.href} className="text-muted-foreground hover:text-foreground truncate transition-colors">
              {c.label}
            </Link>
          ) : (
            <span className="truncate font-medium" aria-current="page">
              {c.label}
            </span>
          )}
        </span>
      ))}
    </nav>
  );
}
