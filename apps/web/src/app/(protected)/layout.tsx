import { redirect } from "next/navigation";
import { fetchMe } from "@/lib/server-api";

export default async function ProtectedLayout({ children }: { children: React.ReactNode }) {
  const me = await fetchMe();
  if (!me) redirect("/login");
  return <>{children}</>;
}
