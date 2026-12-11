"use client";

import { useState } from "react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Bot, KeyRound, MessageSquarePlus, MessagesSquare, PowerOff, ShieldCheck } from "lucide-react";

import { EmptyState, ErrorState, PageHeader, RestrictedState } from "@/components/common/states";
import { FormError } from "@/components/forms/form-field";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { can } from "@/lib/permissions";
import { cn } from "@/lib/utils";
import { useAgentStatus, useAsk, useConversation, useConversations, useMe } from "@/services/queries";
import type { AgentStatus } from "@/types/api";
import { OversightPanel } from "./oversight";
import { LEVEL_HINT, LEVEL_LABEL } from "./parts";
import { AgentSettings } from "./settings";
import { Composer, Thread } from "./thread";

type Tab = "assistant" | "oversight" | "settings";

export function AgentsPage() {
  const { data: me, isLoading } = useMe();
  const status = useAgentStatus();
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const manage = can(me, "agents.manage");
  const use = can(me, "agents.use");

  if (isLoading || !me || status.isLoading) return <Skeleton className="h-96 rounded-xl" />;
  if (!use && !manage) return <Card><RestrictedState permission="agents.use" /></Card>;
  const tabs: { key: Tab; label: string }[] = [
    ...(use ? [{ key: "assistant" as Tab, label: "Assistant" }] : []),
    ...(manage ? [{ key: "oversight" as Tab, label: "Oversight" }, { key: "settings" as Tab, label: "Settings" }] : []),
  ];
  const tab: Tab = tabs.find((t) => t.key === params.get("tab"))?.key ?? tabs[0].key;
  const go = (t: Tab) => router.replace(`${pathname}?tab=${t}`, { scroll: false });
  const s = status.data;

  return (
    <div className="space-y-5">
      <PageHeader
        title="AI Agents"
        description="An HR assistant that answers from RayHR's own data and prepares changes for you to confirm. It can only see and do what you can."
        actions={s && s.configured && s.enabled && (
          <Badge variant="success" className="h-7 px-2.5"><Bot /> {LEVEL_LABEL[s.level]}</Badge>
        )}
      />
      {status.isError && <ErrorState message={status.error.message} onRetry={() => status.refetch()} />}
      {s && <Availability status={s} manage={manage} />}
      {tabs.length > 1 && (
        <div className="flex gap-1 overflow-x-auto border-b" role="tablist">
          {tabs.map((t) => (
            <button
              key={t.key}
              role="tab"
              aria-selected={tab === t.key}
              onClick={() => go(t.key)}
              className={cn(
                "-mb-px border-b-2 px-3 py-2 text-sm whitespace-nowrap transition-colors",
                tab === t.key ? "border-primary text-foreground font-medium" : "text-muted-foreground hover:text-foreground border-transparent",
              )}
            >
              {t.label}
            </button>
          ))}
        </div>
      )}
      {tab === "assistant" && s && <Assistant status={s} />}
      {tab === "oversight" && <OversightPanel />}
      {tab === "settings" && <AgentSettings />}
    </div>
  );
}

function Availability({ status, manage }: { status: AgentStatus; manage: boolean }) {
  if (!status.configured) {
    return (
      <Card className="border-warning/60 bg-warning/8 flex-row items-start gap-3 p-4">
        <KeyRound className="text-warning mt-0.5 size-5 shrink-0" />
        <div className="space-y-1 text-sm">
          <p className="font-medium">The assistant isn&apos;t set up on this server.</p>
          <p className="text-muted-foreground">
            It needs an AI provider key in <code className="bg-muted rounded px-1">RAYHR_AI_API_KEY</code> on the backend (OpenAI by
            default, or another OpenAI-compatible service such as Google Gemini).
            The key stays on the server. Until then nothing is answered and nothing is simulated.
            {manage && " You can still choose the settings below."}
          </p>
        </div>
      </Card>
    );
  }
  if (!status.enabled) {
    return (
      <Card className="flex-row items-start gap-3 p-4">
        <PowerOff className="text-muted-foreground mt-0.5 size-5 shrink-0" />
        <p className="text-muted-foreground text-sm">
          The assistant is switched off for your organisation.{manage && " Switch it on in Settings."}
        </p>
      </Card>
    );
  }
  return null;
}

function Assistant({ status }: { status: AgentStatus }) {
  const conversations = useConversations();
  const params = useSearchParams();
  const [active, setActive] = useState<string | null>(params.get("c"));
  const conversation = useConversation(active);
  const ask = useAsk();
  const [pending, setPending] = useState<string | null>(null);
  const ready = status.configured && status.enabled;
  const left = status.daily_run_limit - status.runs_today;

  const send = (instruction: string) => {
    setPending(instruction);
    ask.mutate(
      { instruction, conversation_id: active },
      {
        onSuccess: (run) => setActive(run.conversation_id),
        onSettled: () => setPending(null),
      },
    );
  };

  return (
    <div className="grid gap-4 lg:grid-cols-[260px_1fr]">
      <Card className="h-fit gap-0 p-2">
        <Button variant="ghost" className="justify-start" onClick={() => setActive(null)} disabled={!ready}>
          <MessageSquarePlus /> New conversation
        </Button>
        <div className="mt-1 max-h-[50vh] space-y-0.5 overflow-y-auto lg:max-h-[60vh]">
          {conversations.isLoading && <Skeleton className="m-2 h-16" />}
          {conversations.data?.map((c) => (
            <button
              key={c.id}
              onClick={() => setActive(c.id)}
              className={cn(
                "hover:bg-accent w-full rounded-md px-3 py-2 text-left text-sm",
                active === c.id && "bg-accent font-medium",
              )}
            >
              <span className="line-clamp-2">{c.title}</span>
              <span className="text-muted-foreground block text-[11px]">
                {new Date(c.updated_at).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}
              </span>
            </button>
          ))}
          {conversations.data?.length === 0 && <p className="text-muted-foreground px-3 py-2 text-xs">No conversations yet.</p>}
        </div>
      </Card>

      <Card className="min-h-[420px] gap-4 p-5">
        {active && conversation.isLoading && <Skeleton className="h-40" />}
        {active && conversation.isError && <ErrorState message={conversation.error.message} />}
        {(active ? conversation.data?.runs.length : 0) || pending ? (
          <Thread runs={active ? conversation.data?.runs ?? [] : []} pending={pending} className="flex-1" />
        ) : (
          !(active && conversation.isLoading) && (
            <EmptyState
              icon={MessagesSquare}
              title="Ask about your HR information"
              description={ready ? LEVEL_HINT[status.level] : "The assistant is unavailable right now."}
              className="flex-1"
            />
          )
        )}
        <div className="space-y-2">
          <FormError message={ask.error?.message} />
          <Composer onSend={send} busy={ask.isPending} disabled={!ready || left <= 0} examples={!active && !pending} />
          {ready && (
            <p className="text-muted-foreground flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px]">
              <span className="inline-flex items-center gap-1"><ShieldCheck className="size-3.5" /> Uses your permissions; decisions like approvals, hiring, ratings and pay stay with people.</span>
              <span>{left > 0 ? `${left} of ${status.daily_run_limit} requests left today` : "Daily limit reached"}</span>
            </p>
          )}
        </div>
      </Card>
    </div>
  );
}
