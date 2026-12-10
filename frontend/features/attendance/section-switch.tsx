import Link from "next/link";

import { cn } from "@/lib/utils";

/** Switches between the Leave and Attendance halves of "Leave & Attendance". */
export function SectionSwitch({ current }: { current: "leave" | "attendance" }) {
  const items = [{ key: "leave", label: "Leave", href: "/leave" }, { key: "attendance", label: "Attendance", href: "/leave/attendance" }];
  return (
    <nav aria-label="Leave and attendance" className="bg-muted inline-flex w-fit rounded-lg p-1 text-sm">
      {items.map((i) => (
        <Link key={i.key} href={i.href} aria-current={current === i.key ? "page" : undefined}
              className={cn("rounded-md px-3 py-1", current === i.key ? "bg-card font-medium shadow-xs" : "text-muted-foreground hover:text-foreground")}>
          {i.label}
        </Link>
      ))}
    </nav>
  );
}
