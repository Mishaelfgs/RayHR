"use client";

import { useRef, useState } from "react";
import { ArrowUp, Bot, CircleSlash, Info, Loader2, Sparkles, User } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { api, ApiError } from "@/lib/api";
import { cn } from "@/lib/utils";
import { useCapabilities } from "@/services/queries";

const EXAMPLES = [
  "Prepare an onboarding process for our new Finance Manager.",
  "Show me all outstanding leave requests.",
  "Generate a workforce report for the executive team.",
  "Help me recruit five software engineers.",
  "Which departments have the highest employee turnover?",
];

interface Entry {
  id: number;
  role: "user" | "system";
  text: string;
  tone?: "unavailable" | "error";
}

/**
 * The natural-language entry point. Instructions are sent to the backend
 * (/agents/commands). While the AI layer is not live, the backend answers that
 * plainly and nothing is simulated here.
 */
export function CommandConsole({ canUse }: { canUse: boolean }) {
  const { data: caps } = useCapabilities();
  const [value, setValue] = useState("");
  const [entries, setEntries] = useState<Entry[]>([]);
  const [pending, setPending] = useState(false);
  const nextId = useRef(1);
  const live = caps?.ai.mode === "live";

  async function submit(text: string) {
    const instruction = text.trim();
    if (!instruction || pending) return;
    setEntries((e) => [...e, { id: nextId.current++, role: "user", text: instruction }]);
    setValue("");
    setPending(true);
    try {
      await api.post("/agents/commands", { instruction });
    } catch (err) {
      const unavailable = err instanceof ApiError && err.code === "ai_unavailable";
      setEntries((e) => [
        ...e,
        {
          id: nextId.current++,
          role: "system",
          tone: unavailable ? "unavailable" : "error",
          text: err instanceof Error ? err.message : "Something went wrong.",
        },
      ]);
    } finally {
      setPending(false);
    }
  }

  return (
    <Card className="relative overflow-hidden">
      <div aria-hidden className="bg-ray absolute inset-x-0 top-0 h-0.5 opacity-80" />
      <div className="flex flex-wrap items-center gap-2 px-5 pt-5">
        <span className="bg-primary/10 text-primary flex size-8 items-center justify-center rounded-lg">
          <Sparkles className="size-4" />
        </span>
        <div className="mr-auto">
          <h2 className="text-sm font-semibold">RayHR Command</h2>
          <p className="text-muted-foreground text-xs">Describe an HR task in plain language.</p>
        </div>
        {caps && (
          <Tooltip>
            <TooltipTrigger asChild>
              <Badge variant={live ? "success" : "muted"} className="cursor-help">
                {live ? <Bot /> : <CircleSlash />}
                {live ? "AI live" : "AI not enabled · Phase 5"}
              </Badge>
            </TooltipTrigger>
            <TooltipContent className="max-w-sm">{caps.ai.detail}</TooltipContent>
          </Tooltip>
        )}
      </div>

      {entries.length > 0 && (
        <ol className="mx-5 mt-4 max-h-64 space-y-3 overflow-y-auto" aria-live="polite">
          {entries.map((e) => (
            <li key={e.id} className="flex gap-3 text-sm">
              <span
                className={cn(
                  "mt-0.5 flex size-6 shrink-0 items-center justify-center rounded-full",
                  e.role === "user" ? "bg-secondary" : "bg-muted",
                )}
              >
                {e.role === "user" ? <User className="size-3.5" /> : <Info className="size-3.5" />}
              </span>
              <div className="min-w-0">
                <p className="text-muted-foreground text-[11px] font-medium">
                  {e.role === "user" ? "You" : "RayHR system"}
                </p>
                <p className={cn("leading-relaxed", e.tone === "error" && "text-destructive")}>{e.text}</p>
                {e.tone === "unavailable" && (
                  <p className="text-muted-foreground mt-1 text-xs">
                    No agent ran and no action was taken. Plans, tool execution, approvals and outcomes will appear here
                    once the orchestration layer is enabled.
                  </p>
                )}
              </div>
            </li>
          ))}
        </ol>
      )}

      <form
        className="px-5 pt-4 pb-5"
        onSubmit={(e) => {
          e.preventDefault();
          submit(value);
        }}
      >
        <div className="border-input bg-background focus-within:border-ring focus-within:ring-ring/30 flex items-end gap-2 rounded-xl border p-2 shadow-xs transition-[box-shadow] focus-within:ring-[3px]">
          <textarea
            value={value}
            onChange={(e) => setValue(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                submit(value);
              }
            }}
            rows={2}
            maxLength={4000}
            disabled={!canUse}
            placeholder={canUse ? "What would you like RayHR to handle today?" : "Your role cannot issue instructions to RayHR agents."}
            aria-label="Instruction for RayHR"
            className="placeholder:text-muted-foreground max-h-40 min-h-11 flex-1 resize-none bg-transparent px-2 py-1.5 text-[15px] outline-none disabled:cursor-not-allowed"
          />
          <Button type="submit" size="icon" disabled={!canUse || !value.trim() || pending} aria-label="Send instruction">
            {pending ? <Loader2 className="animate-spin" /> : <ArrowUp />}
          </Button>
        </div>
        {canUse && (
          <div className="mt-3 flex flex-wrap gap-2">
            {EXAMPLES.map((ex) => (
              <button
                key={ex}
                type="button"
                onClick={() => setValue(ex)}
                className="text-muted-foreground hover:text-foreground hover:border-ring/40 bg-card rounded-full border px-3 py-1 text-xs transition-colors"
              >
                {ex}
              </button>
            ))}
          </div>
        )}
      </form>
    </Card>
  );
}
