import type { Metadata } from "next";

import { PlannedModule } from "@/features/modules/planned-module";

export const metadata: Metadata = { title: "Performance" };

export default function Page() {
  return (
    <PlannedModule
      href="/performance"
      scope={["Performance cycles and review schedules", "Goals and key performance indicators", "Self and manager assessments",
        "Configurable review forms", "Continuous feedback", "Performance reports"]}
      guardrails={["AI may draft feedback and summarise documented evidence", "Final ratings are always a human decision"]}
    />
  );
}
