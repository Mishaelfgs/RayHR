import type { Metadata } from "next";

import { OrganisationPage } from "@/features/people/organisation";

export const metadata: Metadata = { title: "Organisation" };

export default function Page() {
  return <OrganisationPage />;
}
