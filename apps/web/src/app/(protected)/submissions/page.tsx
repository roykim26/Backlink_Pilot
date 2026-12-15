"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { apiRequest } from "@/lib/client-api";
import {
  RESPONSE_STATUS_LABELS,
  SUBMISSION_METHOD_LABELS,
  SUBMISSION_STATUS_LABELS,
  buildQuery,
  formatDateTime,
  labelOf,
} from "@/lib/labels";
import type {
  Submission,
  SubmissionDetail,
  SubmissionListResponse,
  SubmissionTemplateListResponse,
} from "@/lib/types";

const PAGE_SIZE = 20;
const input = "w-full rounded-lg border border-slate-300 px-2.5 py-2 text-sm";

export default function SubmissionsPage() {
  const router = useRouter();
  const [data, setData] = useState<SubmissionListResponse | null>(null);
  const [templates, setTemplates] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [page, setPage] = useState(1);
  const [status, setStatus] = useState("");
  const [appliedStatus, setAppliedStatus] = useState("");
  const [opportunityId, setOpportunityId] = useState("");
  const [language, setLanguage] = useState("");
  const [method, setMethod] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const query = buildQuery({ page, page_size: PAGE_SIZE, status: appliedStatus });
      const res = await apiRequest<SubmissionListResponse>(`/api/v1/submissions${query}`);
      setData(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "加载失败");
    } finally {
      setLoading(false);
    }
  }, [page, appliedStatus]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    void (async () => {
      try {
        const res = await apiRequest<SubmissionTemplateListResponse>("/api/v1/submission-templates");
        setTemplates(res.items.map((t) => `${t.language.toUpperCase()} 模板 ${t.version}（${t.model_version}）`));
      } catch {
        setTemplates([]);
      }
    })();
  }, []);

  async function createDraft(event: React.FormEvent) {
    event.preventDefault();
    setError(null);
    setNotice(null);
    if (!opportunityId.trim()) {
      setError("请填写已批准机会的 ID（可从机会详情页点击「创建申请草稿」）");
      return;
    }
    setBusy(true);
    try {
      const body: Record<string, unknown> = { opportunity_id: opportunityId.trim() };
      if (language) body.language = language;
      if (method) body.submission_method = method;
      const res = await apiRequest<SubmissionDetail>("/api/v1/submissions", { method: "POST", body, csrf: true });
      router.push(`/submissions/${res.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "创建失败");
      setBusy(false);
    }
  }

  function applyFilter(event: React.FormEvent) {
    event.preventDefault();
    setPage(1);
    setAppliedStatus(status);
  }

  const totalPages = data ? Math.max(1, Math.ceil(data.total / PAGE_SIZE)) : 1;

  return (
    <main className="mx-auto max-w-6xl space-y-5 px-4 py-8">
      <div>
        <h2 className="text-xl font-semibold text-slate-900">外链申请管理</h2>
        <p className="mt-1 text-sm text-slate-500">
          系统只生成草稿与校验门禁，不会自动发送邮件或提交表单。所有外部提交必须由人工执行并登记证据。
        </p>
        {templates.length ? <p className="mt-1 text-xs text-slate-400">可用模板：{templates.join("；")}</p> : null}
      </div>
      {error ? <div role="alert" className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{error}</div> : null}
      {notice ? <div role="status" className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-700">{notice}</div> : null}
      <form onSubmit={createDraft} className="rounded-xl border border-slate-200 bg-white p-4">
        <h3 className="text-sm font-semibold text-slate-900">从已批准机会创建申请草稿</h3>
        <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <label className="text-sm lg:col-span-2"><span className="mb-1 block text-slate-600">机会 ID（UUID）</span>
            <input value={opportunityId} onChange={(e) => setOpportunityId(e.target.value)} placeholder="在机会详情页复制，或直接点「创建申请草稿」" className={input} /></label>
          <label className="text-sm"><span className="mb-1 block text-slate-600">语言</span>
            <select value={language} onChange={(e) => setLanguage(e.target.value)} className={input}>
              <option value="">按网站自动</option><option value="ja">日语</option><option value="en">英语</option>
            </select></label>
          <label className="text-sm"><span className="mb-1 block text-slate-600">提交方式</span>
            <select value={method} onChange={(e) => setMethod(e.target.value)} className={input}>
              <option value="">按机会自动</option>
              <option value="form_manual">人工填写表单</option>
              <option value="email_manual">人工发送邮件</option>
              <option value="editorial_manual">人工编辑投稿</option>
            </select></label>
        </div>
        <button type="submit" disabled={busy} className="mt-3 rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white disabled:opacity-50">{busy ? "创建中…" : "创建草稿"}</button>
      </form>
      <form onSubmit={applyFilter} className="flex flex-wrap items-end gap-3 rounded-xl border border-slate-200 bg-white p-4">
        <label className="text-sm"><span className="mb-1 block text-slate-600">申请状态</span>
          <select value={status} onChange={(e) => setStatus(e.target.value)} className={input}>
            <option value="">全部</option>
            {Object.entries(SUBMISSION_STATUS_LABELS).map(([value, text]) => <option key={value} value={value}>{text}</option>)}
          </select></label>
        <button type="submit" className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white">筛选</button>
      </form>
      <section className="overflow-hidden rounded-xl border border-slate-200 bg-white">
        <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3 text-sm text-slate-500">
          <span>共 {data?.total ?? 0} 条申请</span>
          <span>{loading ? "加载中…" : `第 ${page} / ${totalPages} 页`}</span>
        </div>
        <div className="overflow-x-auto">
          <table className="min-w-full text-left text-sm">
            <thead className="bg-slate-50 text-xs text-slate-500">
              <tr>
                <th className="px-4 py-2">域名 / 机会</th>
                <th className="px-4 py-2">状态</th>
                <th className="px-4 py-2">方式/语言</th>
                <th className="px-4 py-2">批准/提交时间</th>
                <th className="px-4 py-2">第三方反馈</th>
                <th className="px-4 py-2">操作</th>
              </tr>
            </thead>
            <tbody>
              {(data?.items ?? []).map((item: Submission) => (
                <tr key={item.id} className="border-t border-slate-100 align-top">
                  <td className="max-w-md px-4 py-3">
                    <p className="font-medium text-slate-900">{item.domain ?? "—"}</p>
                    <p className="truncate text-xs text-slate-500">{item.opportunity_title || item.opportunity_url}</p>
                    <p className="mt-1 truncate text-xs text-slate-400">{item.subject}</p>
                  </td>
                  <td className="px-4 py-3">
                    <span className="rounded bg-slate-100 px-2 py-0.5 text-xs">{labelOf(SUBMISSION_STATUS_LABELS, item.submission_status)}</span>
                    {item.submission_status === "ready" && item.approved_at ? <p className="mt-1 text-xs text-emerald-600">已人工批准</p> : null}
                  </td>
                  <td className="px-4 py-3 text-xs text-slate-600">{labelOf(SUBMISSION_METHOD_LABELS, item.submission_method)} / {item.language}</td>
                  <td className="px-4 py-3 text-xs text-slate-500">
                    <p>批准：{formatDateTime(item.approved_at)}</p>
                    <p>提交：{formatDateTime(item.submitted_at)}</p>
                  </td>
                  <td className="px-4 py-3 text-xs text-slate-600">
                    <p>{labelOf(RESPONSE_STATUS_LABELS, item.response_status)}</p>
                    <p>跟进：{formatDateTime(item.follow_up_at)}</p>
                  </td>
                  <td className="px-4 py-3"><Link href={`/submissions/${item.id}`} className="font-medium text-blue-600 hover:underline">查看/处理</Link></td>
                </tr>
              ))}
              {!loading && (data?.items.length ?? 0) === 0 ? (
                <tr><td colSpan={6} className="px-4 py-10 text-center text-sm text-slate-500">暂无申请</td></tr>
              ) : null}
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
