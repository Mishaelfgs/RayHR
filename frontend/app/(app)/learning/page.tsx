import type { Metadata } from "next";

import { PlannedModule } from "@/features/modules/planned-module";

export const metadata: Metadata = { title: "Learning" };

export default function Page() {
  return (
    <PlannedModule
      href="/learning"
      scope={["Training programmes and courses", "Learning paths", "Enrolments and completion tracking", "Skills tracking",
        "Certifications with expiry", "Learning reports and external platform integration"]}
    />
  );
}
