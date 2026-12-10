import type { Metadata } from "next";

import { PlannedModule } from "@/features/modules/planned-module";

export const metadata: Metadata = { title: "Recruitment" };

export default function Page() {
  return (
    <PlannedModule
      href="/recruitment"
      scope={["Job requisitions and hiring approvals", "Vacancy management and job descriptions", "Candidate profiles and applications",
        "Pipeline board: Applied → Screening → Shortlisted → Interview → Assessment → Offer → Hired", "Interview scheduling and structured feedback", "Recruitment analytics"]}
      guardrails={["AI may draft job descriptions and summarise job-related evidence", "Publishing a vacancy requires approval",
        "AI never rejects a candidate or makes a final hiring decision"]}
    />
  );
}
