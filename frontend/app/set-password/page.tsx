import type { Metadata } from "next";

import { RayLogo } from "@/components/brand";
import { SetPasswordForm } from "@/features/auth/set-password-form";

export const metadata: Metadata = { title: "Set your password", referrer: "no-referrer" };

export default function SetPasswordPage() {
  return (
    <div className="flex min-h-svh items-center justify-center p-6 sm:p-12">
      <div className="w-full max-w-sm">
        <div className="mb-8"><RayLogo /></div>
        <SetPasswordForm />
      </div>
    </div>
  );
}
