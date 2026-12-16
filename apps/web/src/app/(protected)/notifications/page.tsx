"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { apiRequest } from "@/lib/client-api";
import { NOTIFICATION_EVENT_LABELS, buildQuery, formatDateTime, labelOf } from "@/lib/labels";
import type { NotificationListResponse } from "@/lib/types";

const PAGE_SIZE = 20;
const input = "w-full rounded-lg border border-slate-300 px-2.5 py-2 text-sm";
const EVENT_TYPES = [
  "pending_review_summary",
  "submission_followup_reminder",
  "weekly_report",
  "link_missing",
  "link_redirected",
  "link_inaccessible",
  "link_attributes_changed",
  "link_canonical_mismatch",
  "workflow_failed",
];

export default function NotificationsPage() {
  const [data, setData] = useState<NotificationListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [page, setPage] = useState(1);
  const [eventType, setEventType] = useState("");
  const [applied, setApplied] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const query = buildQuery({ page, page_size: PAGE_SIZE, event_type: applied });
      setData(await apiRequest<NotificationListResponse>(`/api/v1/notifications${query}`));
    } catch (err) {
      setError(err instanceof Error ? err.message : "加载通知失败");
    } finally {
      setLoading(false);
    }
  }, [page, applied]);

  useEffect(() => {
    void load();
  }, [load]);

  const totalPages = data ? Math.max(1, Math.ceil(data.total / PAGE_SIZE)) : 1;

  return (
    <main className="mx-auto max-w-6xl space-y-5 px-4 py-8">
      <div>
        <h2 className="text-xl font-semibold text-slate-900">通知提醒</h2>
        <p className="mt-1 text-sm text-slate-500">
          V1.0 的站内通知记录：待审核提醒、申请跟进提醒、外链异常与每周运营报告。系统不会自动发送催促邮件，也不会自动批准机会。
        </p>
      </div>
      {error ? <div role="alert" className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{error}</div> : null}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          setPage(1);
          setApplied(eventType);
        }}
        className="flex flex-wrap items-end gap-3 rounded-xl border border-slate-200 bg-white p-4"
      >
        <label className="text-sm">
          <span className="mb-1 block text-slate-600">通知类型</span>
          <select value={eventType} onChange={(e) => setEventType(e.target.value)} className={input}>
            <option value="">全部</option>
            {EVENT_TYPES.map((t) => <option key={t} value={t}>{labelOf(NOTIFICATION_EVENT_LABELS, t)}</option>)}
          </select>
        </label>
        <button type="submit" className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white">筛选</button>
      </form>
      <section className="overflow-hidden rounded-xl border border-slate-200 bg-white">
        <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3 text-sm text-slate-500">
          <span>共 {data?.total ?? 0} 条通知</span>
          <span>{loading ? "加载中…" : `第 ${page} / ${totalPages} 页`}</span>
        </div>
        <ul className="divide-y divide-slate-100">
          {(data?.items ?? []).map((n) => {
            const payload = n.payload_summary ?? {};
            const link = typeof payload.link === "string" ? payload.link : null;
            const text = typeof payload.message === "string" ? payload.message : null;
            const items = Array.isArray(payload.items) ? (payload.items as Array<Record<string, unknown>>) : null;
            return (
              <li key={n.id} className="px-4 py-4 text-sm">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <span className="rounded-full bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-700">
                      {labelOf(NOTIFICATION_EVENT_LABELS, n.event_type)}
                    </span>
                    <span className="ml-2 text-xs text-slate-400">{n.event_type}</span>
                  </div>
                  <span className="text-xs text-slate-500">{formatDateTime(n.created_at)}</span>
                </div>
                {text ? <p className="mt-2 text-slate-800">{text}</p> : null}
                {items && items.length > 0 ? (
                  <ul className="mt-2 list-disc space-y-1 pl-5 text-xs text-slate-600">
                    {items.map((item, idx) => (
                      <li key={idx} className="break-all">
                        {String(item.title || item.url || item.opportunity_id || "")}
                        {item.quality_score !== undefined && item.quality_score !== null ? `（评分 ${String(item.quality_score)}）` : ""}
                      </li>
                    ))}
                  </ul>
                ) : null}
                <div className="mt-2 flex flex-wrap items-center gap-3 text-xs">
                  {link ? <Link href={link} className="text-blue-600 hover:underline">前往处理 →</Link> : null}
                  <details>
                    <summary className="cursor-pointer text-slate-500">查看详情</summary>
                    <pre className="mt-2 max-h-56 max-w-xl overflow-auto whitespace-pre-wrap break-all rounded bg-slate-50 p-2">{JSON.stringify(payload, null, 2)}</pre>
                  </details>
                </div>
              </li>
            );
          })}
          {!loading && (data?.items.length ?? 0) === 0 ? <li className="px-4 py-10 text-center text-sm text-slate-500">暂无通知</li> : null}
        </ul>
        <div className="flex items-center justify-end gap-2 border-t border-slate-100 px-4 py-3">
          <button type="button" disabled={page <= 1 || loading} onClick={() => setPage((p) => Math.max(1, p - 1))} className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm disabled:opacity-40">上一页</button>
          <button type="button" disabled={page >= totalPages || loading} onClick={() => setPage((p) => p + 1)} className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm disabled:opacity-40">下一页</button>
        </div>
      </section>
    </main>
  );
}
