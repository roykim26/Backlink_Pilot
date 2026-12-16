"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import LogoutButton from "@/components/LogoutButton";
import { ROLE_LABELS, labelOf } from "@/lib/labels";
import type { User } from "@/lib/types";

const NAV_ITEMS = [
  { href: "/dashboard", label: "概览" },
  { href: "/discovery", label: "发现任务" },
  { href: "/keywords", label: "关键词" },
  { href: "/opportunities", label: "机会审核" },
  { href: "/submissions", label: "外链申请" },
  { href: "/backlinks", label: "外链台账" },
  { href: "/notifications", label: "通知提醒" },
  { href: "/workflows", label: "工作流" },
  { href: "/domains", label: "域名规则" },
  { href: "/audit", label: "审计日志" },
];

export default function ProtectedNav({ user }: { user: User }) {
  const pathname = usePathname();
  return (
    <header className="border-b border-slate-200 bg-white">
      <div className="mx-auto max-w-6xl px-4 py-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <p className="text-xs font-semibold uppercase tracking-wider text-slate-400">BacklinkPilot</p>
            <h1 className="text-lg font-semibold text-slate-900">外链运营后台</h1>
          </div>
          <div className="flex items-center gap-3">
            <span className="hidden text-sm text-slate-600 sm:inline">
              {user.display_name || user.email}（{labelOf(ROLE_LABELS, user.role)}）
            </span>
            <LogoutButton />
          </div>
        </div>
        <nav aria-label="主导航" className="mt-3 flex flex-wrap gap-1">
          {NAV_ITEMS.map((item) => {
            const active = pathname === item.href || pathname.startsWith(`${item.href}/`);
            return (
              <Link
                key={item.href}
                href={item.href}
                className={`rounded-lg px-3 py-1.5 text-sm font-medium ${
                  active ? "bg-slate-900 text-white" : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"
                }`}
              >
                {item.label}
              </Link>
            );
          })}
        </nav>
      </div>
    </header>
  );
}
