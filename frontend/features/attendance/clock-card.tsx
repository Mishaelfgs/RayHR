"use client";

import { useEffect, useState } from "react";
import { LogIn, LogOut, TimerReset } from "lucide-react";

import { FormError, FormField } from "@/components/forms/form-field";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { useClock } from "@/services/queries";
import type { AttendanceStatus } from "@/types/api";
import { clockTime, formatMinutes } from "./time";

function useNow(intervalMs = 30_000) {
  const [now, setNow] = useState<number | null>(null);
  useEffect(() => {
    const tick = () => setNow(Date.now());
    const first = setTimeout(tick, 0);
    const t = setInterval(tick, intervalMs);
    return () => { clearTimeout(first); clearInterval(t); };
  }, [intervalMs]);
  return now;
}

/** Clock in / clock out for the signed-in person. */
export function ClockCard({ status, onRequestCorrection }: { status: AttendanceStatus | undefined; onRequestCorrection: () => void }) {
  const clock = useClock();
  const now = useNow();
  const [breakMins, setBreakMins] = useState("0");
  const [note, setNote] = useState("");
  if (!status) return <Skeleton className="h-36 rounded-xl" />;

  const open = status.open_record;
  const tz = status.timezone;
  const elapsed = open && now ? Math.max(0, Math.floor((now - new Date(open.clock_in).getTime()) / 60000)) : 0;
  const stale = open && elapsed > status.max_shift_hours * 60;

  return (
    <Card className="p-5">
      <div className="flex flex-col gap-5 md:flex-row md:items-center">
        <div className="min-w-0 flex-1">
          <p className="text-muted-foreground text-xs">Right now</p>
          {open ? (
            <>
              <p className="mt-1 text-xl font-semibold">Clocked in since {clockTime(open.clock_in, tz)}</p>
              <p className="text-muted-foreground text-sm" aria-live="polite">{now ? `${formatMinutes(elapsed)} so far` : " "}</p>
            </>
          ) : (
            <p className="mt-1 text-xl font-semibold">Not clocked in</p>
          )}
          <p className="text-muted-foreground mt-2 text-xs">
            Today {formatMinutes(status.today_minutes)} · this week {formatMinutes(status.week_minutes)} completed · times in {tz}
          </p>
        </div>
        {stale ? (
          <div className="max-w-sm space-y-2 text-sm">
            <p>You&apos;ve been clocked in for more than {status.max_shift_hours} hours, so this shift can&apos;t be closed by clocking out.
              Ask for a correction with your actual finish time.</p>
            <Button onClick={onRequestCorrection}><TimerReset /> Request a correction</Button>
          </div>
        ) : open ? (
          <form className="flex flex-wrap items-end gap-3" onSubmit={(e) => {
            e.preventDefault();
            clock.mutate({ action: "clock-out", break_minutes: Number(breakMins) || 0, note: note.trim() || null },
              { onSuccess: () => { setBreakMins("0"); setNote(""); } });
          }}>
            <FormField label="Break (minutes)" htmlFor="co-break">
              <Input id="co-break" type="number" min={0} max={720} className="w-28" value={breakMins} onChange={(e) => setBreakMins(e.target.value)} />
            </FormField>
            <FormField label="Note" htmlFor="co-note">
              <Input id="co-note" maxLength={500} className="w-52" value={note} onChange={(e) => setNote(e.target.value)} placeholder="Optional" />
            </FormField>
            <Button type="submit" disabled={clock.isPending}><LogOut /> {clock.isPending ? "Saving…" : "Clock out"}</Button>
          </form>
        ) : (
          <Button size="lg" disabled={clock.isPending} onClick={() => clock.mutate({ action: "clock-in" })}>
            <LogIn /> {clock.isPending ? "Saving…" : "Clock in"}
          </Button>
        )}
      </div>
      <FormError message={clock.error?.message} />
    </Card>
  );
}
