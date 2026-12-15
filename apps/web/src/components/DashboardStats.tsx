"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { apiRequest } from "@/lib/client-api";
import { DISCOVERY_SOURCE_LABELS, formatDateTime, labelOf } from "@/lib/labels";
import type { DashboardSummaryResponse } from "@/lib/types";

const CARDS = [
  { key: "new_opportunities_7d", label: "近 7 天新发现机会", href: "/opportunities" },
  { key: "pending_review_count", label: "待审核机会", href: "/opportunities" },
  { key: "approved_awaiting_prep_count", label: "已批准待准备申请", href: "/submissions" },
  { key: "submitted_awaiting_feedback_count", label: "已提交待反馈", href: "/submissions" },
  { key: "verified_active_links", label: "已验证有效外链", href: "/backlinks" },
  { key: "invalid_or_uncertain_links", label: "失效 / 不确定链接", href: "/backlinks" },
] as const;

export default function DashboardStats() {
  const [data, setData] = useState<DashboardSummaryResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setData(await apiRequest<DashboardSummaryResponse>("/api/v1/dashboard/summary"));
    } catch (err) {
      setError(err instanceof Error ? err.message : "加载运营统计失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  if (loading && !data) {
    return (
      <section className="rounded-xl border border-slate-200 bg-white p-6 text-sm text-slate-500">
        正在加载运营统计…
      </section>
    );
  }
  if (error && !data) {
    return (
      <section role="alert" className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700">
        加载运营统计失败：{error}
      </section>
    );
  }
  if (!data) return null;

  const maxTrend = Math.max(1, ...data.weekly_new_trend.map((p) => p.count));

  return (
    <div className="space-y-5">
      <section aria-label="运营统计">
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {CARDS.map((card) => (
            <Link
              key={card.key}
              href={card.href}
              className="rounded-xl border border-slate-200 bg-white p-4 transition hover:border-slate-400 hover:bg-slate-50"
            >
              <p className="text-xs text-slate-500">{card.label}</p>
              <p className="mt-1 text-2xl font-semibold text-slate-900">{data[card.key]}</p>
            </Link>
          ))}
        </div>
        <p className="mt-2 text-xs text-slate-500">
          统计生成时间：{formatDateTime(data.generated_at)}（全部来自数据库真实数据，未使用演示数据）
        </p>
      </section>

      <section className="grid gap-5 lg:grid-cols-2">
        <div className="rounded-xl border border-slate-200 bg-white p-5">
          <h3 className="text-base font-semibold text-slate-900">近 7 天新增机会趋势</h3>
          <div className="mt-4 flex h-36 items-end gap-2">
            {data.weekly_new_trend.map((point) => (
              <div key={point.date} className="flex flex-1 flex-col items-center gap-1">
                <span className="text-xs text-slate-500">{point.count}</span>
                <div
                  className="w-full rounded-t bg-slate-800"
                  style={{ height: `${Math.max(4, Math.round((point.count / maxTrend) * 100))}%` }}
                  title={`${point.date}：${point.count}`}
                />
                <span className="text-[10px] text-slate-500">{point.date.slice(5)}</span>
              </div>
            ))}
          </div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-5">
          <h3 className="text-base font-semibold text-slate-900">外链与申请概况</h3>
          <dl className="mt-3 grid grid-cols-2 gap-3 text-sm">
            <div><dt className="text-slate-500">外链台账总数</dt><dd className="text-lg font-semibold">{data.total_backlinks}</dd></div>
            <div><dt className="text-slate-500">有效外链</dt><dd className="text-lg font-semibold text-emerald-700">{data.verified_active_links}</dd></div>
            <div><dt className="text-slate-500">缺失 / 无法访问</dt><dd className="text-lg font-semibold text-red-700">{data.missing_links}</dd></div>
            <div><dt className="text-slate-500">不确定 / 跳转</dt><dd className="text-lg font-semibold text-amber-700">{data.uncertain_links}</dd></div>
            <div><dt className="text-slate-500">申请总数</dt><dd className="text-lg font-semibold">{data.applications_total}</dd></div>
            <div><dt className="text-slate-500">已提交 / 已获链接</dt><dd className="text-lg font-semibold">{data.applications_submitted} / {data.applications_accepted}</dd></div>
            <div><dt className="text-slate-500">申请成功率</dt><dd className="text-lg font-semibold">{Math.round(data.application_success_rate * 10000) / 100}%</dd></div>
            <div><dt className="text-slate-500">近 7 天失败任务</dt><dd className="text-lg font-semibold">{data.failed_jobs_7d}</dd></div>
          </dl>
          <Link href="/notifications" className="mt-3 inline-block text-sm text-blue-600 hover:underline">
            通知提醒（{data.unread_notifications} 条站内记录）→
          </Link>
        </div>
      </section>

      <section className="rounded-xl border border-slate-200 bg-white p-5">
        <h3 className="text-base font-semibold text-slate-900">各渠道审核通过率</h3>
        <div className="mt-3 overflow-x-auto">
          <table className="min-w-full text-left text-sm">
            <thead className="bg-slate-50 text-xs text-slate-500">
              <tr>
                <th className="px-3 py-2">发现渠道</th>
                <th className="px-3 py-2">机会总数</th>
                <th className="px-3 py-2">已通过</th>
                <th className="px-3 py-2">已拒绝</th>
                <th className="px-3 py-2">待审核</th>
                <th className="px-3 py-2">通过率</th>
              </tr>
            </thead>
            <tbody>
              {data.channel_conversion.map((row) => (
                <tr key={row.discovery_source} className="border-t border-slate-100">
                  <td className="px-3 py-2">{labelOf(DISCOVERY_SOURCE_LABELS, row.discovery_source)}</td>
                  <td className="px-3 py-2">{row.total}</td>
                  <td className="px-3 py-2">{row.approved}</td>
                  <td className="px-3 py-2">{row.rejected}</td>
                  <td className="px-3 py-2">{row.pending}</td>
                  <td className="px-3 py-2">{Math.round(row.approval_rate * 10000) / 100}%</td>
                </tr>
              ))}
              {data.channel_conversion.length === 0 ? (
                <tr><td colSpan={6} className="px-3 py-6 text-center text-slate-500">暂无机会数据</td></tr>
              ) : null}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
