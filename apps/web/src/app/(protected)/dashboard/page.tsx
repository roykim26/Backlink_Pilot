import ChangePasswordForm from "@/components/ChangePasswordForm";
import LogoutButton from "@/components/LogoutButton";
import { fetchMe } from "@/lib/server-api";
import type { UserRole } from "@/lib/types";

const ROLE_LABELS: Record<UserRole, string> = {
  admin: "管理员",
  operator: "运营",
  viewer: "只读",
};

export default async function DashboardPage() {
  const me = await fetchMe();
  if (!me) return null;
  const { user, session } = me;
  return (
    <div className="min-h-screen">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-5xl items-center justify-between px-4 py-3">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wider text-slate-400">BacklinkPilot</p>
            <h1 className="text-lg font-semibold text-slate-900">运营后台</h1>
          </div>
          <div className="flex items-center gap-3">
            <span className="hidden text-sm text-slate-600 sm:inline">{user.display_name || user.email}</span>
            <LogoutButton />
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-5xl space-y-6 px-4 py-8">
        {user.must_change_password ? (
          <div role="alert" className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800">
            当前账号仍在使用初始密码，请尽快在下方修改密码。
          </div>
        ) : null}
        <section className="grid gap-4 sm:grid-cols-3">
          <div className="rounded-xl border border-slate-200 bg-white p-5">
            <p className="text-xs text-slate-500">当前用户</p>
            <p className="mt-1 text-base font-semibold text-slate-900">{user.display_name || user.email}</p>
            <p className="text-sm text-slate-500">{user.email}</p>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white p-5">
            <p className="text-xs text-slate-500">角色</p>
            <p className="mt-1 text-base font-semibold text-slate-900">{ROLE_LABELS[user.role]}</p>
            <p className="text-sm text-slate-500">{user.role}</p>
          </div>
          <div className="rounded-xl border border-slate-200 bg-white p-5">
            <p className="text-xs text-slate-500">本次会话</p>
            <p className="mt-1 text-base font-semibold text-slate-900">已认证</p>
            <p className="text-sm text-slate-500">到期：{new Date(session.expires_at).toLocaleString("zh-CN", { timeZone: "Asia/Shanghai" })}</p>
          </div>
        </section>
        <section className="rounded-xl border border-slate-200 bg-white p-6">
          <h2 className="text-base font-semibold text-slate-900">Sprint 1 空壳后台</h2>
          <p className="mt-1 text-sm text-slate-500">
            基础工程已就绪。机会发现、审核、提交与外链验证等业务模块将在后续 Sprint 逐步上线。
          </p>
        </section>
        <section className="rounded-xl border border-slate-200 bg-white p-6">
          <h2 className="mb-4 text-base font-semibold text-slate-900">修改密码</h2>
          <ChangePasswordForm />
        </section>
      </main>
    </div>
  );
}
