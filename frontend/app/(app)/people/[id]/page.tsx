import type { Metadata } from "next";
import { Suspense } from "react";

import { Skeleton } from "@/components/ui/skeleton";
import { EmployeeProfileRoute } from "@/features/people/profile";

export const metadata: Metadata = { title: "Employee" };

export default function EmployeePage() {
  return (
    <Suspense fallback={<Skeleton className="h-64 rounded-xl" />}>
      <EmployeeProfileRoute />
    </Suspense>
  );
}
