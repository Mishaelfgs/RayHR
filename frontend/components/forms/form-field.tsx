import * as React from "react";
import { AlertTriangle } from "lucide-react";

import { Label } from "@/components/ui/label";
import { cn } from "@/lib/utils";

/** Label + control + optional hint, with a stable id for accessibility. */
export function FormField({
  label,
  htmlFor,
  hint,
  required,
  className,
  children,
}: {
  label: string;
  htmlFor: string;
  hint?: React.ReactNode;
  required?: boolean;
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <div className={cn("grid gap-1.5", className)}>
      <Label htmlFor={htmlFor}>
        {label}
        {required && <span className="text-destructive" aria-hidden>*</span>}
      </Label>
      {children}
      {hint && <p className="text-muted-foreground text-xs">{hint}</p>}
    </div>
  );
}

export function FormError({ message }: { message?: string | null }) {
  if (!message) return null;
  return (
    <div role="alert" className="border-destructive/30 bg-destructive/8 text-destructive flex gap-2 rounded-md border px-3 py-2 text-sm">
      <AlertTriangle className="mt-0.5 size-4 shrink-0" />
      <span>{message}</span>
    </div>
  );
}

export function Checkbox({
  id,
  checked,
  onChange,
  label,
  description,
  disabled,
}: {
  id: string;
  checked: boolean;
  onChange: (v: boolean) => void;
  label: string;
  description?: string;
  disabled?: boolean;
}) {
  return (
    <label htmlFor={id} className={cn("flex items-start gap-2.5 text-sm", disabled && "opacity-60")}>
      <input id={id} type="checkbox" checked={checked} disabled={disabled}
             onChange={(e) => onChange(e.target.checked)}
             className="accent-primary mt-0.5 size-4 shrink-0 rounded" />
      <span>
        <span className="font-medium">{label}</span>
        {description && <span className="text-muted-foreground block text-xs">{description}</span>}
      </span>
    </label>
  );
}

/** Radix Select cannot hold an empty value; this sentinel stands for "none". */
export const NONE = "__none__";
export const fromSelect = (v: string) => (v === NONE ? null : v);
export const toSelect = (v: string | null | undefined) => v ?? NONE;
