import type { Metadata } from "next";
import { Suspense } from "react";

import { PeopleDirectory } from "@/features/people/directory";

export const metadata: Metadata = { title: "People" };

export default function PeoplePage() {
  return (
    <Suspense>
      <PeopleDirectory />
    </Suspense>
  );
}
