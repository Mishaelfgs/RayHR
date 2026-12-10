import type { Metadata } from "next";
import { Suspense } from "react";

import { Skeleton } from "@/components/ui/skeleton";
import { VacancyDetailRoute } from "@/features/recruitment/vacancy-detail";

export const metadata: Metadata = { title: "Vacancy" };

export default function VacancyPage() {
  return (
    <Suspense fallback={<Skeleton className="h-64 rounded-xl" />}>
      <VacancyDetailRoute />
    </Suspense>
  );
}
