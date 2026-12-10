"use client";

import * as React from "react";
import { Dialog as D } from "radix-ui";

import { cn } from "@/lib/utils";

const Sheet = D.Root;
const SheetTitle = D.Title;

function SheetContent({
  className,
  children,
  side = "left",
  ...props
}: React.ComponentProps<typeof D.Content> & { side?: "left" | "right" }) {
  return (
    <D.Portal>
      <D.Overlay className="data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0 fixed inset-0 z-50 bg-black/40" />
      <D.Content
        className={cn(
          "data-[state=open]:animate-in data-[state=closed]:animate-out fixed inset-y-0 z-50 h-full w-72 shadow-xl duration-200",
          side === "left"
            ? "data-[state=closed]:slide-out-to-left data-[state=open]:slide-in-from-left left-0"
            : "data-[state=closed]:slide-out-to-right data-[state=open]:slide-in-from-right right-0",
          className,
        )}
        {...props}
      >
        {children}
      </D.Content>
    </D.Portal>
  );
}

export { Sheet, SheetContent, SheetTitle };
