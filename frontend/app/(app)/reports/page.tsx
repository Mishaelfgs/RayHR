import type { Metadata } from "next";

import { PlannedModule } from "@/features/modules/planned-module";

export const metadata: Metadata = { title: "Reports" };

export default function Page() {
  return (
    <PlannedModule
      href="/reports"
      scope={["Standard workforce reports", "Scheduled report delivery", "Export to CSV and PDF", "Executive summaries"]}
    />
  );
}
