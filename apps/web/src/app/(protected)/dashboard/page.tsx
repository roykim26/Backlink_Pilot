import Link from "next/link";
import ChangePasswordForm from "@/components/ChangePasswordForm";
import DashboardStats from "@/components/DashboardStats";
import { ROLE_LABELS, labelOf } from "@/lib/labels";
import { fetchMe } from "@/lib/server-api";

const QUICK_LINKS = [
  { href: "/discovery", title: "发现任务", desc: "用种子 URL、CSV 文件或 RSS 订阅发起发现，查看导入结果与跳过原因" },
  { href: "/keywords", title: "关键词管理", desc: "维护日文/英文关键词、语言国家、优先级与自动运行频率" },
  { href: "/opportunities", title: "机会审核", desc: "筛选、人工批准/拒绝、记录免费与互链核验结果、拉黑域名" },
  { href: "/submissions", title: "外链申请", desc: "基于模板生成草稿，人工确认后手工提交并登记证据" },
  { href: "/backlinks", title: "外链台账", desc: "登记已发布外链、手动触发验证、查看每次检查历史" },
  { href: "/notifications", title: "通知提醒", desc: "查看待审核提醒、跟进提醒、外链异常与每周运营报告" },
  { href: "/domains", title: "域名规则", desc: "管理黑名单域名与白名单域名" },
  { href: "/audit", title: "审计日志", desc: "查看登录、审核、申请状态变化等操作留痕（仅管理员）" },
];

export default async function DashboardPage() {
  const me = await fetchMe();
  if (!me) return null;
  const { user, session } = me;
  return (
    <main className="mx-auto max-w-6xl space-y-6 px-4 py-8">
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
          <p className="mt-1 text-base font-semibold text-slate-900">{labelOf(ROLE_LABELS, user.role)}</p>
          <p className="text-sm text-slate-500">{user.role}</p>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-5">
          <p className="text-xs text-slate-500">本次会话</p>
          <p className="mt-1 text-base font-semibold text-slate-900">已认证</p>
          <p className="text-sm text-slate-500">
            到期：{new Date(session.expires_at).toLocaleString("zh-CN", { timeZone: "Asia/Shanghai" })}
          </p>
        </div>
      </section>
      <section>
        <h2 className="mb-3 text-base font-semibold text-slate-900">运营概览</h2>
        <DashboardStats />
      </section>
      <section className="rounded-xl border border-slate-200 bg-white p-6">
        <h2 className="mb-3 text-base font-semibold text-slate-900">运营后台</h2>
        <div className="grid gap-3 sm:grid-cols-2">
          {QUICK_LINKS.map((item) => (
            <Link
              key={item.href}
              href={item.href}
              className="rounded-lg border border-slate-200 p-4 transition hover:border-slate-400 hover:bg-slate-50"
            >
              <p className="font-medium text-slate-900">{item.title}</p>
              <p className="mt-1 text-sm text-slate-500">{item.desc}</p>
            </Link>
          ))}
        </div>
        <p className="mt-4 text-xs text-slate-500">
          合规提示：系统只做发现、评估与留痕，不会自动注册账号、自动发邮件或自动提交表单；所有外部提交都必须人工执行并登记证据。
        </p>
      </section>
      <section className="rounded-xl border border-slate-200 bg-white p-6">
        <h2 className="mb-4 text-base font-semibold text-slate-900">修改密码</h2>
        <ChangePasswordForm />
      </section>
    </main>
  );
}
