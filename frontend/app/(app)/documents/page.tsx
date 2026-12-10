import type { Metadata } from "next";

import { PlannedModule } from "@/features/modules/planned-module";

export const metadata: Metadata = { title: "Documents" };

export default function Page() {
  return (
    <PlannedModule
      href="/documents"
      scope={["Secure upload and storage", "Categories, search and employee association", "Versioning and expiry tracking",
        "Approved templates", "Generation of offer, appointment, confirmation and employment letters", "Access permissions per document"]}
      guardrails={["Documents are generated only from approved templates", "Issuing employment documents requires approval",
        "Access follows role and organisation boundaries"]}
    />
  );
}
