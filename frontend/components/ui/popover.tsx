"use client";

import * as React from "react";
import { Popover as P } from "radix-ui";

import { cn } from "@/lib/utils";

const Popover = P.Root;
const PopoverTrigger = P.Trigger;

function PopoverContent({ className, align = "end", sideOffset = 6, ...props }: React.ComponentProps<typeof P.Content>) {
  return (
    <P.Portal>
      <P.Content
        align={align}
        sideOffset={sideOffset}
        className={cn(
          "bg-popover text-popover-foreground data-[state=open]:animate-in data-[state=open]:fade-in-0 data-[state=open]:zoom-in-95 z-50 w-80 rounded-xl border shadow-lg outline-none",
          className,
        )}
        {...props}
      />
    </P.Portal>
  );
}

export { Popover, PopoverContent, PopoverTrigger };
