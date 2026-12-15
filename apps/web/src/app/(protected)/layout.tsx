import { redirect } from "next/navigation";
import ProtectedNav from "@/components/ProtectedNav";
import { fetchMe } from "@/lib/server-api";

export default async function ProtectedLayout({ children }: { children: React.ReactNode }) {
  const me = await fetchMe();
  if (!me) redirect("/login");
  return (
    <div className="min-h-screen bg-slate-50">
      <ProtectedNav user={me.user} />
      {children}
    </div>
  );
}
