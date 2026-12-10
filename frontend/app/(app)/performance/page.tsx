import type { Metadata } from "next";
import { Suspense } from "react";

import { Skeleton } from "@/components/ui/skeleton";
import { PerformancePage } from "@/features/performance/performance-page";

export const metadata: Metadata = { title: "Performance" };

export default function Page() {
  return (
    <Suspense fallback={<Skeleton className="h-96 rounded-xl" />}>
      <PerformancePage />
    </Suspense>
  );
}
