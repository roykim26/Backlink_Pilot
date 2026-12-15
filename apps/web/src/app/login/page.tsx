import { redirect } from "next/navigation";
import LoginForm from "@/components/LoginForm";
import { fetchMe } from "@/lib/server-api";

export default async function LoginPage() {
  const me = await fetchMe();
  if (me) redirect("/dashboard");
  return (
    <main className="flex min-h-screen items-center justify-center px-4">
      <div className="w-full max-w-sm rounded-2xl border border-slate-200 bg-white p-8 shadow-sm">
        <div className="mb-6">
          <p className="text-xs font-semibold uppercase tracking-wider text-slate-400">BacklinkPilot</p>
          <h1 className="mt-1 text-2xl font-semibold text-slate-900">管理后台登录</h1>
          <p className="mt-2 text-sm text-slate-500">ShikakuCheck 外链运营管理系统</p>
        </div>
        <LoginForm />
      </div>
    </main>
  );
}
