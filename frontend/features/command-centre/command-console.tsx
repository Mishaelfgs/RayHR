"use client";

import { useState } from "react";
import Link from "next/link";
import { ArrowRight, Bot, CircleSlash, Sparkles } from "lucide-react";

import { FormError } from "@/components/forms/form-field";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { LEVEL_HINT, LEVEL_LABEL } from "@/features/agents/parts";
import { Composer, Thread } from "@/features/agents/thread";
import { useAgentStatus, useAsk, useConversation } from "@/services/queries";

/**
 * The natural-language entry point on the Command Centre. Requests go to the RayHR
 * Assistant (/agents/ask). Without a configured model the backend says so and nothing
 * is simulated here.
 */
export function CommandConsole({ canUse }: { canUse: boolean }) {
  const { data: status } = useAgentStatus();
  const [conversationId, setConversationId] = useState<string | null>(null);
  const [pending, setPending] = useState<string | null>(null);
  const conversation = useConversation(conversationId);
  const ask = useAsk();
  const live = !!status?.configured && status.enabled;
  const runs = conversation.data?.runs.slice(-3) ?? [];

  const send = (instruction: string) => {
    setPending(instruction);
    ask.mutate(
      { instruction, conversation_id: conversationId },
      { onSuccess: (run) => setConversationId(run.conversation_id), onSettled: () => setPending(null) },
    );
  };

  const badge = !status ? null : !status.configured ? (
    <Badge variant="muted" className="cursor-help"><CircleSlash /> AI not set up</Badge>
  ) : !status.enabled ? (
    <Badge variant="muted" className="cursor-help"><CircleSlash /> AI switched off</Badge>
  ) : (
    <Badge variant="success" className="cursor-help"><Bot /> {LEVEL_LABEL[status.level]}</Badge>
  );

  return (
    <Card className="relative gap-0 overflow-hidden">
      <div aria-hidden className="bg-ray absolute inset-x-0 top-0 h-0.5 opacity-80" />
      <div className="flex flex-wrap items-center gap-2 px-5 pt-5">
        <span className="bg-primary/10 text-primary flex size-8 items-center justify-center rounded-lg">
          <Sparkles className="size-4" />
        </span>
        <div className="mr-auto">
          <h2 className="text-sm font-semibold">RayHR Assistant</h2>
          <p className="text-muted-foreground text-xs">Ask about leave, policies, your team, courses or approvals.</p>
        </div>
        {badge && (
          <Tooltip>
            <TooltipTrigger asChild>{badge}</TooltipTrigger>
            <TooltipContent className="max-w-sm">
              {!status?.configured
                ? "The server has no AI provider key (RAYHR_AI_API_KEY), so nothing is answered and nothing is simulated."
                : !status.enabled ? "An administrator has switched the assistant off." : LEVEL_HINT[status.level]}
            </TooltipContent>
          </Tooltip>
        )}
      </div>

      {(runs.length > 0 || pending) && (
        <div className="mx-5 mt-4 max-h-96 overflow-y-auto">
          <Thread runs={runs} pending={pending} />
        </div>
      )}
      {conversationId && !pending && (
        <Link href={`/agents?c=${conversationId}`} className="text-primary mx-5 mt-3 inline-flex items-center gap-1 text-xs hover:underline">
          Continue in AI Agents <ArrowRight className="size-3" />
        </Link>
      )}

      <div className="space-y-2 px-5 pt-4 pb-5">
        <FormError message={ask.error?.message} />
        <Composer
          onSend={send}
          busy={ask.isPending}
          disabled={!canUse || !live}
          examples={canUse && live && !conversationId}
          placeholder={!canUse ? "Your role can't use the RayHR Assistant." : !live ? "The assistant isn't available in this deployment." : undefined}
        />
      </div>
    </Card>
  );
}
