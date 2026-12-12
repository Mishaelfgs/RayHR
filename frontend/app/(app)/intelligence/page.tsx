import type { Metadata } from "next";
import { Suspense } from "react";

import { Skeleton } from "@/components/ui/skeleton";
import { IntelligencePage } from "@/features/intelligence/intelligence-page";

export const metadata: Metadata = { title: "Workforce Intelligence" };

export default function Page() {
  return (
    <Suspense fallback={<Skeleton className="h-96 rounded-xl" />}>
      <IntelligencePage />
    </Suspense>
  );
}
