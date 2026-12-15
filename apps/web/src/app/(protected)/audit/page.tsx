"use client";

import { useCallback, useEffect, useState } from "react";
import { apiRequest, ApiRequestError } from "@/lib/client-api";
import { buildQuery, formatDateTime } from "@/lib/labels";
import type { AuditLog, AuditLogListResponse } from "@/lib/types";

const PAGE_SIZE = 30;
const input = "w-full rounded-lg border border-slate-300 px-2.5 py-2 text-sm";

export default function AuditPage() {
  const [data, setData] = useState<AuditLogListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [forbidden, setForbidden] = useState(false);
  const [page, setPage] = useState(1);
  const [action, setAction] = useState("");
  const [entityType, setEntityType] = useState("");
  const [applied, setApplied] = useState({ action: "", entityType: "" });

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const query = buildQuery({ page, page_size: PAGE_SIZE, action: applied.action, entity_type: applied.entityType });
      const res = await apiRequest<AuditLogListResponse>(`/api/v1/audit-logs${query}`);
      setData(res);
      setForbidden(false);
    } catch (err) {
      if (err instanceof ApiRequestError && (err.status === 403 || err.status === 401)) {
        setForbidden(true);
      } else {
        setError(err instanceof Error ? err.message : "加载失败");
      }
    } finally {
      setLoading(false);
    }
  }, [page, applied]);

  useEffect(() => {
    void load();
  }, [load]);

  const totalPages = data ? Math.max(1, Math.ceil(data.total / PAGE_SIZE)) : 1;

  if (forbidden) {
    return (
      <main className="mx-auto max-w-6xl space-y-4 px-4 py-8">
        <h2 className="text-xl font-semibold text-slate-900">审计日志</h2>
        <div role="alert" className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800">
          仅管理员可查看审计日志（当前账号无权限）。
        </div>
      </main>
    );
  }

  return (
    <main className="mx-auto max-w-6xl space-y-5 px-4 py-8">
      <div>
        <h2 className="text-xl font-semibold text-slate-900">审计日志</h2>
        <p className="mt-1 text-sm text-slate-500">仅管理员可查看，只读；记录登录、审核、申请状态变化与域名规则操作。</p>
      </div>
      {error ? <div role="alert" className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{error}</div> : null}
      <form onSubmit={(e) => { e.preventDefault(); setPage(1); setApplied({ action, entityType }); }} className="flex flex-wrap items-end gap-3 rounded-xl border border-slate-200 bg-white p-4">
        <label className="text-sm"><span className="mb-1 block text-slate-600">动作（精确）</span>
          <input value={action} onChange={(e) => setAction(e.target.value)} placeholder="如 opportunity.approved" className={input} /></label>
        <label className="text-sm"><span className="mb-1 block text-slate-600">实体类型</span>
          <input value={entityType} onChange={(e) => setEntityType(e.target.value)} placeholder="opportunity / submission" className={input} /></label>
        <button type="submit" className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white">筛选</button>
      </form>
      <section className="overflow-hidden rounded-xl border border-slate-200 bg-white">
        <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3 text-sm text-slate-500">
          <span>共 {data?.total ?? 0} 条记录</span>
          <span>{loading ? "加载中…" : `第 ${page} / ${totalPages} 页`}</span>
        </div>
        <div className="overflow-x-auto">
          <table className="min-w-full text-left text-sm">
            <thead className="bg-slate-50 text-xs text-slate-500"><tr><th className="px-4 py-2">时间</th><th className="px-4 py-2">操作人</th><th className="px-4 py-2">动作</th><th className="px-4 py-2">实体</th><th className="px-4 py-2">详情</th></tr></thead>
            <tbody>
              {(data?.items ?? []).map((log: AuditLog) => (
                <tr key={log.id} className="border-t border-slate-100 align-top">
                  <td className="whitespace-nowrap px-4 py-3 text-xs text-slate-500">{formatDateTime(log.created_at)}</td>
                  <td className="px-4 py-3 text-xs text-slate-600">{log.actor_label ?? "—"}</td>
                  <td className="px-4 py-3 text-xs font-medium text-slate-800">{log.action}</td>
                  <td className="px-4 py-3 text-xs text-slate-500"><p>{log.entity_type}</p><p className="break-all">{log.entity_id ?? "—"}</p></td>
                  <td className="px-4 py-3 text-xs">
                    <details>
                      <summary className="cursor-pointer text-blue-600">查看变更</summary>
                      <pre className="mt-2 max-h-56 max-w-xl overflow-auto whitespace-pre-wrap break-all rounded bg-slate-50 p-2">{JSON.stringify({ before: log.before_data, after: log.after_data, ip: log.ip_address, request_id: log.request_id }, null, 2)}</pre>
                    </details>
                  </td>
                </tr>
              ))}
              {!loading && (data?.items.length ?? 0) === 0 ? <tr><td colSpan={5} className="px-4 py-10 text-center text-sm text-slate-500">暂无审计记录</td></tr> : null}
            </tbody>
          </table>
        </div>
        <div className="flex items-center justify-end gap-2 border-t border-slate-100 px-4 py-3">
          <button type="button" disabled={page <= 1 || loading} onClick={() => setPage((p) => Math.max(1, p - 1))} className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm disabled:opacity-40">上一页</button>
          <button type="button" disabled={page >= totalPages || loading} onClick={() => setPage((p) => p + 1)} className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm disabled:opacity-40">下一页</button>
        </div>
      </section>
    </main>
  );
}
