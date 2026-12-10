import type { Metadata } from "next";

import { PlannedModule } from "@/features/modules/planned-module";

export const metadata: Metadata = { title: "AI Agents" };

export default function Page() {
  return (
    <PlannedModule
      href="/agents"
      scope={["RayHR Orchestrator with specialist agents (Recruitment, Lifecycle, Policy, Workforce Intelligence, Document, Performance)",
        "Controlled backend tools with permission checks", "Configurable autonomy levels: Assist, Recommend, Execute with approval, Controlled autonomy",
        "Run history, tool calls and tracing", "Guardrails against prompt injection", "Agent evaluations"]}
      guardrails={["Agents act only with the invoking user's permissions", "No direct database access — every action goes through audited tools",
        "Hiring, termination, discipline, ratings and pay remain human decisions"]}
    />
  );
}
