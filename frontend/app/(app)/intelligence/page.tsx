import type { Metadata } from "next";
import Link from "next/link";

import { PlannedModule } from "@/features/modules/planned-module";

export const metadata: Metadata = { title: "Workforce Intelligence" };

export default function Page() {
  return (
    <div className="space-y-4">
      <p className="bg-accent/60 text-accent-foreground rounded-lg px-4 py-3 text-sm">
        Live headcount, hires/exits and department analytics are on the{" "}
        <Link href="/command-centre" className="font-medium underline underline-offset-2">Command Centre</Link>.
      </p>
      <PlannedModule
        href="/intelligence"
        scope={["Headcount and department analytics with filters", "Turnover and retention", "Recruitment funnel analytics",
          "Leave and absence patterns", "Performance trends and skills distribution", "Workforce planning"]}
        guardrails={["Every metric comes from a database query", "AI insights cite the data they are derived from"]}
      />
    </div>
  );
}
