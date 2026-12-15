"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { apiRequest } from "@/lib/client-api";
import {
  AUTOMATION_POLICY_LABELS,
  EXCHANGE_STATUS_LABELS,
  FREE_STATUS_LABELS,
  OPPORTUNITY_TYPE_LABELS,
  REVIEW_STATUS_LABELS,
  buildQuery,
  formatDateTime,
  labelOf,
} from "@/lib/labels";
import type { Opportunity, OpportunityListResponse } from "@/lib/types";

const PAGE_SIZE = 20;

export default function OpportunitiesPage() {
  const [data, setData] = useState<OpportunityListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [page, setPage] = useState(1);
  const [reviewStatus, setReviewStatus] = useState("");
  const [freeStatus, setFreeStatus] = useState("");
  const [minScore, setMinScore] = useState("");
  const [q, setQ] = useState("");
  const [applied, setApplied] = useState({ reviewStatus: "", freeStatus: "", minScore: "", q: "" });

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const query = buildQuery({
        page,
        page_size: PAGE_SIZE,
        review_status: applied.reviewStatus,
        free_status: applied.freeStatus,
        min_score: applied.minScore,
        q: applied.q,
      });
      const res = await apiRequest<OpportunityListResponse>(`/api/v1/opportunities${query}`);
      setData(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "加载失败");
    } finally {
      setLoading(false);
    }
  }, [page, applied]);

  useEffect(() => {
    void load();
  }, [load]);

  function applyFilters(event: React.FormEvent) {
    event.preventDefault();
    setPage(1);
    setApplied({ reviewStatus, freeStatus, minScore, q });
  }

  const totalPages = data ? Math.max(1, Math.ceil(data.total / PAGE_SIZE)) : 1;

  return (
    <main className="mx-auto max-w-6xl space-y-5 px-4 py-8">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-xl font-semibold text-slate-900">外链机会审核</h2>
          <p className="mt-1 text-sm text-slate-500">
            自动化只负责发现、抓取和评分；是否批准、是否免费/无需互链，必须由人工审核确认。
          </p>
        </div>
        <Link href="/submissions" className="text-sm font-medium text-blue-600 hover:underline">
          前往外链申请 →
        </Link>
      </div>
      <form onSubmit={applyFilters} className="grid gap-3 rounded-xl border border-slate-200 bg-white p-4 sm:grid-cols-2 lg:grid-cols-5">
        <label className="text-sm">
          <span className="mb-1 block text-slate-600">审核状态</span>
          <select value={reviewStatus} onChange={(e) => setReviewStatus(e.target.value)} className="w-full rounded-lg border border-slate-300 px-2.5 py-2">
            <option value="">全部</option>
            {Object.entries(REVIEW_STATUS_LABELS).map(([value, label]) => (
              <option key={value} value={value}>{label}</option>
            ))}
          </select>
        </label>
        <label className="text-sm">
          <span className="mb-1 block text-slate-600">免费状态</span>
          <select value={freeStatus} onChange={(e) => setFreeStatus(e.target.value)} className="w-full rounded-lg border border-slate-300 px-2.5 py-2">
            <option value="">全部</option>
            {Object.entries(FREE_STATUS_LABELS).map(([value, label]) => (
              <option key={value} value={value}>{label}</option>
            ))}
          </select>
        </label>
        <label className="text-sm">
          <span className="mb-1 block text-slate-600">最低评分</span>
          <input type="number" min={0} max={100} value={minScore} onChange={(e) => setMinScore(e.target.value)} placeholder="如 70" className="w-full rounded-lg border border-slate-300 px-2.5 py-2" />
        </label>
        <label className="text-sm lg:col-span-2">
          <span className="mb-1 block text-slate-600">关键词（URL / 标题 / 描述）</span>
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="搜索机会" className="w-full rounded-lg border border-slate-300 px-2.5 py-2" />
        </label>
        <div className="flex items-end lg:col-span-5">
          <button type="submit" className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-700">查询</button>
        </div>
      </form>
      {error ? (
        <div role="alert" className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{error}</div>
      ) : null}
      <section className="overflow-hidden rounded-xl border border-slate-200 bg-white">
        <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3 text-sm text-slate-500">
          <span>共 {data?.total ?? 0} 条机会</span>
          <span>{loading ? "加载中…" : `第 ${page} / ${totalPages} 页`}</span>
        </div>
        <div className="overflow-x-auto">
          <table className="min-w-full text-left text-sm">
            <thead className="bg-slate-50 text-xs text-slate-500">
              <tr>
                <th className="px-4 py-2">域名 / 页面</th>
                <th className="px-4 py-2">评分</th>
                <th className="px-4 py-2">审核状态</th>
                <th className="px-4 py-2">免费/互链/自动化</th>
                <th className="px-4 py-2">类型/来源</th>
                <th className="px-4 py-2">发现时间</th>
                <th className="px-4 py-2">操作</th>
              </tr>
            </thead>
            <tbody>
              {(data?.items ?? []).map((opp: Opportunity) => (
                <tr key={opp.id} className="border-t border-slate-100 align-top">
                  <td className="max-w-md px-4 py-3">
                    <p className="font-medium text-slate-900">{opp.domain}</p>
                    <p className="truncate text-xs text-slate-500">{opp.page_title || opp.normalized_url}</p>
                    {opp.hard_block_reason ? (
                      <span className="mt-1 inline-block rounded bg-red-100 px-2 py-0.5 text-xs text-red-700">
                        硬拦：{opp.hard_block_reason}
                      </span>
                    ) : null}
                  </td>
                  <td className="px-4 py-3 font-semibold text-slate-900">{opp.quality_score ?? "—"}</td>
                  <td className="px-4 py-3">{labelOf(REVIEW_STATUS_LABELS, opp.review_status)}</td>
                  <td className="px-4 py-3 text-xs text-slate-600">
                    <p>免费：{labelOf(FREE_STATUS_LABELS, opp.free_status)}</p>
                    <p>互链：{labelOf(EXCHANGE_STATUS_LABELS, opp.exchange_status)}</p>
                    <p>自动化：{labelOf(AUTOMATION_POLICY_LABELS, opp.automation_policy)}</p>
                  </td>
                  <td className="px-4 py-3 text-xs text-slate-600">
                    <p>{labelOf(OPPORTUNITY_TYPE_LABELS, opp.opportunity_type)}</p>
                    <p>{opp.discovery_source}</p>
                  </td>
                  <td className="px-4 py-3 text-xs text-slate-500">{formatDateTime(opp.discovered_at)}</td>
                  <td className="px-4 py-3">
                    <Link href={`/opportunities/${opp.id}`} className="font-medium text-blue-600 hover:underline">审核详情</Link>
                  </td>
                </tr>
              ))}
              {!loading && (data?.items.length ?? 0) === 0 ? (
                <tr>
                  <td colSpan={7} className="px-4 py-10 text-center text-sm text-slate-500">暂无机会数据</td>
                </tr>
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
