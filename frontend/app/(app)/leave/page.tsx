import type { Metadata } from "next";

import { LeavePage } from "@/features/leave/leave-page";

export const metadata: Metadata = { title: "Leave & Attendance" };

export default function Page() {
  return <LeavePage />;
}
