import type { Metadata } from "next";
import { Suspense } from "react";

import { RayLogo } from "@/components/brand";
import { LoginForm } from "@/features/auth/login-form";

export const metadata: Metadata = { title: "Sign in" };

export default function LoginPage() {
  return (
    <div className="grid min-h-svh lg:grid-cols-[1.05fr_1fr]">
      <section className="bg-sidebar relative hidden overflow-hidden p-12 text-white lg:flex lg:flex-col">
        <RayLogo />
        <div className="relative z-10 mt-auto max-w-md">
          <p className="text-ray text-sm font-medium">People operations, intelligently run</p>
          <h1 className="mt-3 text-4xl leading-tight font-semibold tracking-tight">
            Your Intelligent People Operations Partner.
          </h1>
          <p className="text-sidebar-foreground mt-4 text-[15px] leading-relaxed">
            RayHR brings workforce management, reliable automation and supervised AI agents into a single
            platform — with people in control of every sensitive decision.
          </p>
          <ul className="text-sidebar-foreground mt-8 space-y-2.5 text-sm">
            {[
              "Organisation-isolated data with row-level security",
              "Human approval gates for sensitive actions",
              "An immutable audit trail of every important change",
            ].map((t) => (
              <li key={t} className="flex items-center gap-2.5">
                <span className="bg-ray size-1.5 rounded-full" /> {t}
              </li>
            ))}
          </ul>
        </div>
        <p className="text-sidebar-muted relative z-10 mt-12 text-xs">RayHR · People Operations Platform</p>
        {/* A single, quiet "ray" across the panel */}
        <div
          aria-hidden
          className="pointer-events-none absolute -top-40 -right-24 h-[140%] w-40 rotate-[28deg] bg-gradient-to-b from-[oklch(0.78_0.14_75/0.22)] via-[oklch(0.72_0.13_262/0.08)] to-transparent blur-2xl"
        />
      </section>
      <section className="flex items-center justify-center p-6 sm:p-12">
        <div className="w-full max-w-sm">
          <div className="mb-8 lg:hidden">
            <RayLogo />
          </div>
          <h2 className="text-2xl font-semibold tracking-tight">Sign in</h2>
          <p className="text-muted-foreground mt-1.5 text-sm">Use your organisation account to continue.</p>
          <Suspense>
            <LoginForm showDevHint={process.env.NODE_ENV === "development"} />
          </Suspense>
        </div>
      </section>
    </div>
  );
}
