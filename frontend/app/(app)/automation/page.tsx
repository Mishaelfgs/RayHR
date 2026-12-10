import type { Metadata } from "next";

import { PlannedModule } from "@/features/modules/planned-module";

export const metadata: Metadata = { title: "Automation Studio" };

export default function Page() {
  return (
    <PlannedModule
      href="/automation"
      scope={["Workflow catalogue and builder", "Event, schedule and manual triggers", "Actions, conditions and approval steps",
        "Execution history and monitoring", "Retries, error handling and resumable runs", "Activation and deactivation controls"]}
      guardrails={["Every run is idempotent and auditable", "Sensitive steps pause at a human approval gate",
        "Durable execution for long-running workflows (Temporal)"]}
    />
  );
}
