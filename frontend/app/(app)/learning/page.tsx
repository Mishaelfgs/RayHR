import type { Metadata } from "next";
import { Suspense } from "react";

import { Skeleton } from "@/components/ui/skeleton";
import { LearningPage } from "@/features/learning/learning-page";

export const metadata: Metadata = { title: "Learning" };

export default function Page() {
  return (
    <Suspense fallback={<Skeleton className="h-96 rounded-xl" />}>
      <LearningPage />
    </Suspense>
  );
}
