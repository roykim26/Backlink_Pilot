import { cookies } from "next/headers";
import type { MeResponse } from "./types";

export function apiInternalUrl(): string {
  return process.env.API_INTERNAL_URL || "http://api:8101";
}

export async function fetchMe(): Promise<MeResponse | null> {
  const cookieStore = await cookies();
  const cookieHeader = cookieStore
    .getAll()
    .map((c) => `${c.name}=${c.value}`)
    .join("; ");
  if (!cookieHeader) return null;
  try {
    const res = await fetch(`${apiInternalUrl()}/api/v1/auth/me`, {
      headers: { cookie: cookieHeader },
      cache: "no-store",
    });
    if (!res.ok) return null;
    return (await res.json()) as MeResponse;
  } catch {
    return null;
  }
}
