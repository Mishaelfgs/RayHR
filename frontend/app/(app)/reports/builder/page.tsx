import type { Metadata } from "next";
import { Suspense } from "react";

import { Skeleton } from "@/components/ui/skeleton";
import { ReportBuilder } from "@/features/reports/builder";

export const metadata: Metadata = { title: "Custom report" };

export default function Page() {
  return (
    <Suspense fallback={<Skeleton className="h-96 rounded-xl" />}>
      <ReportBuilder />
    </Suspense>
  );
}
