import { cn } from "@/lib/utils";

/** RayHR mark: a rounded tile with a single light ray. */
export function RayMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" className={cn("size-8", className)} aria-hidden>
      <rect width="32" height="32" rx="8" fill="oklch(0.5 0.17 263)" />
      <path d="M9 23 L23 9" stroke="oklch(0.86 0.13 80)" strokeWidth="3.2" strokeLinecap="round" />
      <circle cx="23" cy="9" r="3.2" fill="oklch(0.92 0.1 85)" />
      <path d="M9 23 L15.5 23" stroke="white" strokeOpacity="0.55" strokeWidth="2.2" strokeLinecap="round" />
    </svg>
  );
}

export function RayLogo({ collapsed = false, className }: { collapsed?: boolean; className?: string }) {
  return (
    <div className={cn("flex items-center gap-2.5", className)}>
      <RayMark />
      {!collapsed && (
        <span className="text-[17px] font-semibold tracking-tight">
          Ray<span className="text-sidebar-primary">HR</span>
        </span>
      )}
    </div>
  );
}
