import { Suspense } from "react";

import { AppShell, ShellSkeleton } from "@/components/layout/app-shell";

// The authenticated area renders per user in the browser: data comes from the API with
// the user's session, so nothing here is prerendered with real data.
export default function AuthenticatedLayout({ children }: LayoutProps<"/">) {
  return (
    <Suspense fallback={<ShellSkeleton />}>
      <AppShell>{children}</AppShell>
    </Suspense>
  );
}
