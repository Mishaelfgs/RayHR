import Link from "next/link";
import { Briefcase, ClipboardCheck, UserCheck, UserPlus, Users, type LucideIcon } from "lucide-react";

import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import type { DashboardSummary } from "@/types/api";

function Tile({
  label, value, icon: Icon, hint, href,
}: { label: string; value: number; icon: LucideIcon; hint: React.ReactNode; href?: string }) {
  const body = (
    <Card className="hover:border-ring/30 h-full p-4 transition-colors">
      <div className="flex items-center justify-between">
        <p className="text-muted-foreground text-xs font-medium">{label}</p>
        <Icon className="text-muted-foreground/70 size-4" />
      </div>
      <p className="mt-2 text-[28px] leading-none font-semibold tracking-tight tabular-nums">{value.toLocaleString()}</p>
      <p className="text-muted-foreground mt-2 text-xs">{hint}</p>
    </Card>
  );
  return href ? <Link href={href} className="block rounded-xl outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50">{body}</Link> : body;
}

export function KpiTiles({ data }: { data?: DashboardSummary }) {
  if (!data) {
    return (
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-5">
        {Array.from({ length: 5 }).map((_, i) => <Skeleton key={i} className="h-[108px] rounded-xl" />)}
      </div>
    );
  }
  const o = data.overview;
  return (
    <div className="grid grid-cols-2 gap-4 lg:grid-cols-5">
      <Tile label="Headcount" value={o.headcount} icon={Users} href="/people"
            hint={<>{o.hires_last_90_days} hired · {o.exits_last_90_days} left (90 days)</>} />
      <Tile label="Active employees" value={o.active} icon={UserCheck} href="/people?status=active"
            hint={<>{o.on_leave} currently on leave</>} />
      <Tile label="Onboarding" value={o.onboarding} icon={UserPlus} href="/people?status=onboarding"
            hint="New starters in progress" />
      <Tile label="Unfilled positions" value={o.unfilled_positions} icon={Briefcase}
            hint="Budgeted headcount not yet filled" />
      <Tile label="Pending approvals" value={o.pending_approvals} icon={ClipboardCheck} href="#approvals"
            hint={o.high_risk_pending ? <span className="text-foreground font-medium">{o.high_risk_pending} high-risk</span> : "None high-risk"} />
    </div>
  );
}
