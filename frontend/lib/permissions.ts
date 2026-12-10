import type { CurrentUser } from "@/types/api";

export function can(user: CurrentUser | undefined, permission: string): boolean {
  return !!user?.permissions.includes(permission);
}
