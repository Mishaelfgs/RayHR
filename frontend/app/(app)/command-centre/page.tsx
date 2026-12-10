import type { Metadata } from "next";

import { CommandCentre } from "@/features/command-centre/command-centre";

export const metadata: Metadata = { title: "Command Centre" };

export default function CommandCentrePage() {
  return <CommandCentre />;
}
