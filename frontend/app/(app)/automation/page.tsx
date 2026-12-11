import type { Metadata } from "next";
import { Suspense } from "react";

import { Skeleton } from "@/components/ui/skeleton";
import { AutomationPage } from "@/features/automation/automation-page";

export const metadata: Metadata = { title: "Automation Studio" };

export default function Page() {
  return (
    <Suspense fallback={<Skeleton className="h-96 rounded-xl" />}>
      <AutomationPage />
    </Suspense>
  );
}
