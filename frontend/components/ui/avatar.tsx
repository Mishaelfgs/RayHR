import { cn, initials } from "@/lib/utils";

const tones = [
  "bg-[oklch(0.93_0.04_263)] text-[oklch(0.4_0.14_263)]",
  "bg-[oklch(0.93_0.04_200)] text-[oklch(0.42_0.08_200)]",
  "bg-[oklch(0.94_0.05_75)] text-[oklch(0.45_0.1_65)]",
  "bg-[oklch(0.93_0.04_320)] text-[oklch(0.45_0.12_320)]",
  "bg-[oklch(0.93_0.04_155)] text-[oklch(0.42_0.1_155)]",
];

function hash(s: string) {
  let h = 0;
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) | 0;
  return Math.abs(h);
}

export function Avatar({ name, className }: { name: string; className?: string }) {
  return (
    <span
      aria-hidden
      className={cn(
        "inline-flex size-8 shrink-0 items-center justify-center rounded-full text-xs font-semibold",
        tones[hash(name) % tones.length],
        className,
      )}
    >
      {initials(name)}
    </span>
  );
}
