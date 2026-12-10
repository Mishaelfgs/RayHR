import type { Metadata } from "next";

import { PlannedModule } from "@/features/modules/planned-module";

export const metadata: Metadata = { title: "Leave & Attendance" };

export default function Page() {
  return (
    <PlannedModule
      href="/leave"
      scope={["Leave types and policies", "Leave balances and accruals", "Requests and approval routing", "Leave history",
        "Public holiday calendars", "Attendance records, absence tracking and reports"]}
      guardrails={["Balances are calculated by deterministic backend rules", "No AI model can calculate or change a leave balance",
        "Requests route to the authorised approver"]}
    />
  );
}
