import type { Metadata } from "next";
import { Suspense } from "react";

import { Skeleton } from "@/components/ui/skeleton";
import { AgentsPage } from "@/features/agents/agents-page";

export const metadata: Metadata = { title: "AI Agents" };

export default function Page() {
  return (
    <Suspense fallback={<Skeleton className="h-96 rounded-xl" />}>
      <AgentsPage />
    </Suspense>
  );
}
