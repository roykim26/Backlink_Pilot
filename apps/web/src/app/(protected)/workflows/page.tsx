"use client";

import { useCallback, useEffect, useState } from "react";
import { apiRequest } from "@/lib/client-api";
import { WORKFLOW_STATUS_LABELS, WORKFLOW_TRIGGER_LABELS, formatDateTime, labelOf } from "@/lib/labels";
import type { MeResponse, WorkflowListResponse, WorkflowRunResponse, WorkflowStatusItem } from "@/lib/types";

const card = "rounded-xl border border-slate-200 bg-white p-5";

function summaryText(summary: Record<string, unknown>): string {
  const parts = Object.entries(summary)
    .filter(([key, value]) => key !== "workflow" && value !== null && value !== undefined)
    .map(([key, value]) => {
      if (typeof value === "object") return `${key}: ${JSON.stringify(value)}`;
      return `${key}: ${String(value)}`;
    });
  return parts.length ? parts.join(" · ") : "—";
}

function lastStatusClass(status: string | undefined): string {
  if (status === "success") return "bg-emerald-50 text-emerald-700";
  if (status === "failed") return "bg-red-50 text-red-700";
  if (status === "running") return "bg-amber-50 text-amber-700";
  return "bg-slate-100 text-slate-600";
}

export default function WorkflowsPage() {
  const [data, setData] = useState<WorkflowListResponse | null>(null);
  const [role, setRole] = useState<string>("viewer");
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [me, workflows] = await Promise.all([
        apiRequest<MeResponse>("/api/v1/auth/me"),
        apiRequest<WorkflowListResponse>("/api/v1/workflows"),
      ]);
      setRole(me.user.role);
      setData(workflows);
    } catch (err) {
      setError(err instanceof Error ? err.message : "加载工作流失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  async function runWorkflow(item: WorkflowStatusItem) {
    if (!window.confirm(`确认人工补跑「${item.name}」？本次执行会写入执行记录与审计日志。`)) return;
    setBusyId(item.workflow_id);
    setError(null);
    setNotice(null);
    try {
      const res = await apiRequest<WorkflowRunResponse>(`/api/v1/workflows/${item.workflow_id}/run`, {
        method: "POST",
        csrf: true,
      });
      setNotice(`「${item.name}」补跑完成：${labelOf(WORKFLOW_STATUS_LABELS, res.execution.status)}`);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "补跑失败");
      await load();
    } finally {
      setBusyId(null);
    }
  }

  const canRun = role === "admin" || role === "operator";
  const items = data?.items ?? [];
  const recent = data?.recent_executions ?? [];
  const workflowNames = new Map(items.map((item) => [item.workflow_id, item.name]));

  return (
    <main className="mx-auto max-w-6xl space-y-5 px-4 py-8">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-xl font-semibold text-slate-900">工作流调度</h2>
          <p className="mt-1 text-sm text-slate-500">
            由 Worker 内置调度器按需自动触发 WF-01 ~ WF-06（可配置关闭），展示各工作流下次运行时间、最近执行与失败原因；运营与管理员可人工补跑。
          </p>
        </div>
        <button
          type="button"
          onClick={() => void load()}
          disabled={loading}
          className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium text-slate-700 disabled:opacity-40"
        >
          {loading ? "刷新中…" : "刷新状态"}
        </button>
      </div>
      {error ? <div role="alert" className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{error}</div> : null}
      {notice ? <div role="status" className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-700">{notice}</div> : null}
      <div className="grid gap-4 md:grid-cols-2">
        {items.map((item) => {
          const last = item.last_execution;
          return (
            <section key={item.workflow_id} className={card} data-workflow={item.workflow_id}>
              <div className="flex flex-wrap items-start justify-between gap-2">
                <div>
                  <h3 className="font-semibold text-slate-900">
                    <span className="mr-2 rounded bg-slate-100 px-1.5 py-0.5 text-xs font-mono text-slate-600">{item.workflow_id}</span>
                    {item.name}
                  </h3>
                  <p className="mt-1 text-sm text-slate-500">{item.description}</p>
                </div>
                {last ? (
                  <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${lastStatusClass(last.status)}`}>
                    {labelOf(WORKFLOW_STATUS_LABELS, last.status)}
                  </span>
                ) : (
                  <span className="rounded-full bg-slate-100 px-2 py-0.5 text-xs text-slate-500">尚未执行</span>
                )}
              </div>
              <dl className="mt-3 grid grid-cols-2 gap-2 text-sm">
                <div>
                  <dt className="text-xs text-slate-400">调度规则</dt>
                  <dd className="text-slate-800">{item.schedule_label}</dd>
                </div>
                <div>
                  <dt className="text-xs text-slate-400">下次运行（{data?.timezone}）</dt>
                  <dd className="text-slate-800">{formatDateTime(item.next_run_at)}</dd>
                </div>
                <div>
                  <dt className="text-xs text-slate-400">最近成功</dt>
                  <dd className="text-slate-800">{formatDateTime(item.last_success_at)}</dd>
                </div>
                <div>
                  <dt className="text-xs text-slate-400">补跑窗口</dt>
                  <dd className="text-slate-800">{item.catch_up_window_minutes} 分钟</dd>
                </div>
              </dl>
              {last ? (
                <div className="mt-3 rounded-lg bg-slate-50 p-3 text-xs text-slate-600">
                  <p>
                    最近执行：{labelOf(WORKFLOW_TRIGGER_LABELS, last.trigger)} · {formatDateTime(last.started_at)}
                  </p>
                  {last.finished_at ? <p>完成时间：{formatDateTime(last.finished_at)}</p> : null}
                  {last.error ? <p className="mt-1 break-all text-red-700">失败原因：{last.error}</p> : null}
                  <p className="mt-1 break-all">结果摘要：{summaryText(last.result_summary)}</p>
                </div>
              ) : null}
              {canRun ? (
                <button
                  type="button"
                  disabled={busyId !== null}
                  onClick={() => void runWorkflow(item)}
                  className="mt-3 rounded-lg bg-slate-900 px-3 py-1.5 text-sm font-medium text-white disabled:opacity-50"
                >
                  {busyId === item.workflow_id ? "补跑中…" : "人工补跑"}
                </button>
              ) : (
                <p className="mt-3 text-xs text-slate-400">只读账号不可人工补跑</p>
              )}
            </section>
          );
        })}
      </div>
      <section className="overflow-hidden rounded-xl border border-slate-200 bg-white">
        <div className="border-b border-slate-100 px-4 py-3 text-sm font-semibold text-slate-900">最近执行记录（最多 20 条）</div>
        <div className="overflow-x-auto">
          <table className="min-w-full text-left text-sm">
            <thead className="bg-slate-50 text-xs text-slate-500">
              <tr>
                <th className="px-4 py-2">工作流</th>
                <th className="px-4 py-2">触发方式</th>
                <th className="px-4 py-2">计划槽位</th>
                <th className="px-4 py-2">开始时间</th>
                <th className="px-4 py-2">状态</th>
                <th className="px-4 py-2">结果 / 错误</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {recent.map((row) => (
                <tr key={row.id}>
                  <td className="px-4 py-2 whitespace-nowrap">{workflowNames.get(row.workflow_id) ?? row.workflow_id}</td>
                  <td className="px-4 py-2 whitespace-nowrap">{labelOf(WORKFLOW_TRIGGER_LABELS, row.trigger)}</td>
                  <td className="px-4 py-2 whitespace-nowrap">{formatDateTime(row.scheduled_for)}</td>
                  <td className="px-4 py-2 whitespace-nowrap">{formatDateTime(row.started_at)}</td>
                  <td className="px-4 py-2 whitespace-nowrap">
                    <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${lastStatusClass(row.status)}`}>
                      {labelOf(WORKFLOW_STATUS_LABELS, row.status)}
                    </span>
                  </td>
                  <td className="px-4 py-2 break-all text-xs text-slate-600">{row.error ?? summaryText(row.result_summary)}</td>
                </tr>
              ))}
              {!loading && recent.length === 0 ? (
                <tr>
                  <td colSpan={6} className="px-4 py-10 text-center text-sm text-slate-500">暂无执行记录</td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>
      </section>
    </main>
  );
}
