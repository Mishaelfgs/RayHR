"use client";

import { useEffect, useRef, useState } from "react";
import { ArrowUp, BookOpen, Bot, CircleAlert, Download, Loader2, ScanText, ShieldAlert, User } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { downloadUrl } from "@/lib/api";
import { cn, formatDate } from "@/lib/utils";
import { RECOGNISED_NOTE, passagePlace } from "@/features/documents/library";
import type { AgentCitation, AgentRun } from "@/types/api";
import { AGENT_LABEL, ActionCard, AnswerText, StepTrail } from "./parts";

export const EXAMPLES = [
  "How much annual leave do I have left?",
  "Who in my team is off next week?",
  "Book me annual leave next Friday",
  "Which courses can I enrol in?",
  "What approvals are waiting for me?",
  "What does our policy say about carrying over leave?",
];

function Bubble({ who, children }: { who: "you" | "assistant"; children: React.ReactNode }) {
  return (
    <li className="flex gap-3">
      <span
        className={cn(
          "mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-full",
          who === "you" ? "bg-secondary" : "bg-primary/10 text-primary",
        )}
      >
        {who === "you" ? <User className="size-3.5" /> : <Bot className="size-3.5" />}
      </span>
      <div className="min-w-0 flex-1 space-y-2">{children}</div>
    </li>
  );
}

export function RunView({ run }: { run: AgentRun }) {
  const specialists = run.agents.filter((a) => a !== "assistant");
  return (
    <>
      <Bubble who="you">
        <p className="text-muted-foreground text-[11px] font-medium">You</p>
        <p className="text-sm whitespace-pre-wrap">{run.instruction}</p>
      </Bubble>
      <Bubble who="assistant">
        <div className="flex flex-wrap items-center gap-1.5">
          <p className="text-muted-foreground text-[11px] font-medium">RayHR Assistant</p>
          {specialists.map((a) => <Badge key={a} variant="muted" className="text-[10px]">{AGENT_LABEL[a] ?? a}</Badge>)}
        </div>
        {run.status === "completed" && run.answer && <AnswerText text={run.answer} />}
        {run.status === "completed" && <Sources citations={run.citations?.filter((c) => c.cited) ?? []} />}
        {run.status === "blocked" && (
          <p className="flex items-start gap-1.5 text-sm">
            <ShieldAlert className="text-warning mt-0.5 size-4 shrink-0" />{run.answer}
          </p>
        )}
        {run.status === "failed" && (
          <p className="text-destructive flex items-start gap-1.5 text-sm"><CircleAlert className="mt-0.5 size-4 shrink-0" />{run.error}</p>
        )}
        {run.actions.map((a) => <ActionCard key={a.id} action={a} />)}
        <StepTrail steps={run.steps} />
      </Bubble>
    </>
  );
}

/** The policy passages an answer cites, so the person can check them. */
function Sources({ citations }: { citations: AgentCitation[] }) {
  if (!citations.length) return null;
  return (
    <div className="space-y-1.5">
      <p className="text-muted-foreground flex items-center gap-1.5 text-[11px] font-medium"><BookOpen className="size-3.5" /> Sources</p>
      <ol className="space-y-1.5">
        {citations.map((c) => (
          <li key={c.ref}>
            <details className="bg-muted/40 group rounded-md border px-3 py-2 text-xs">
              <summary className="flex cursor-pointer list-none items-center gap-2">
                <Badge variant="outline" className="font-mono text-[10px]">{c.ref}</Badge>
                <span className="min-w-0 flex-1 truncate">{passagePlace(c)}</span>
              </summary>
              <p className="mt-2 leading-relaxed whitespace-pre-line">{c.text}</p>
              {c.ocr && (
                <p className="text-muted-foreground mt-2 flex items-center gap-1"><ScanText className="size-3 shrink-0" /> {RECOGNISED_NOTE}</p>
              )}
              <div className="text-muted-foreground mt-2 flex flex-wrap items-center justify-between gap-2">
                <span>{c.effective_from ? `In effect from ${formatDate(c.effective_from)}` : "From the policy library"}</span>
                <a className="hover:text-foreground inline-flex items-center gap-1 underline-offset-2 hover:underline"
                   href={downloadUrl(`/documents/${c.document_id}/download`)} download>
                  <Download className="size-3" /> Document
                </a>
              </div>
            </details>
          </li>
        ))}
      </ol>
    </div>
  );
}

export function PendingView({ instruction }: { instruction: string }) {
  return (
    <>
      <Bubble who="you">
        <p className="text-muted-foreground text-[11px] font-medium">You</p>
        <p className="text-sm whitespace-pre-wrap">{instruction}</p>
      </Bubble>
      <Bubble who="assistant">
        <p className="text-muted-foreground flex items-center gap-2 text-sm">
          <Loader2 className="size-4 animate-spin" /> Looking that up in RayHR…
        </p>
      </Bubble>
    </>
  );
}

export function Thread({ runs, pending, className }: { runs: AgentRun[]; pending?: string | null; className?: string }) {
  const end = useRef<HTMLLIElement>(null);
  const count = runs.length + (pending ? 1 : 0);
  useEffect(() => {
    end.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [count]);
  return (
    <ol className={cn("space-y-5", className)} aria-live="polite">
      {runs.map((r) => <RunView key={r.id} run={r} />)}
      {pending && <PendingView instruction={pending} />}
      <li ref={end} aria-hidden />
    </ol>
  );
}

export function Composer({
  onSend, disabled, busy, placeholder, examples,
}: {
  onSend: (text: string) => void;
  disabled?: boolean;
  busy?: boolean;
  placeholder?: string;
  examples?: boolean;
}) {
  const [value, setValue] = useState("");
  const send = () => {
    const text = value.trim();
    if (!text || disabled || busy) return;
    onSend(text);
    setValue("");
  };
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        send();
      }}
    >
      <div className="border-input bg-background focus-within:border-ring focus-within:ring-ring/30 flex items-end gap-2 rounded-xl border p-2 shadow-xs transition-[box-shadow] focus-within:ring-[3px]">
        <textarea
          value={value}
          onChange={(e) => setValue(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              send();
            }
          }}
          rows={2}
          maxLength={4000}
          disabled={disabled}
          placeholder={placeholder ?? "Ask about leave, policies, your team, courses or approvals…"}
          aria-label="Message for the RayHR Assistant"
          className="placeholder:text-muted-foreground max-h-40 min-h-11 flex-1 resize-none bg-transparent px-2 py-1.5 text-[15px] outline-none disabled:cursor-not-allowed"
        />
        <Button type="submit" size="icon" disabled={disabled || busy || !value.trim()} aria-label="Send">
          {busy ? <Loader2 className="animate-spin" /> : <ArrowUp />}
        </Button>
      </div>
      {examples && !disabled && (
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
  );
}
