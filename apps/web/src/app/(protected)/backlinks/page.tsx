"use client";

import { useCallback, useEffect, useState } from "react";
import { apiRequest, ApiRequestError } from "@/lib/client-api";
import {
  INDEXABILITY_LABELS,
  LINK_RISK_FLAG_LABELS,
  LINK_CHECK_FETCH_STATUS_LABELS,
  LINK_STATUS_LABELS,
  buildQuery,
  formatDateTime,
  labelOf,
} from "@/lib/labels";
import type {
  Backlink,
  BacklinkCheckQueuedResponse,
  BacklinkListResponse,
  LinkCheck,
  LinkCheckListResponse,
  OpportunityListResponse,
} from "@/lib/types";

const PAGE_SIZE = 20;
const input = "w-full rounded-lg border border-slate-300 px-2.5 py-2 text-sm";
const LINK_STATUSES = ["active", "missing", "redirected", "inaccessible", "uncertain"];
const INDEXABILITIES = ["indexable", "noindex", "blocked", "unknown"];

export default function BacklinksPage() {
  const [data, setData] = useState<BacklinkListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [page, setPage] = useState(1);
  const [filters, setFilters] = useState({ linkStatus: "", indexability: "", q: "" });
  const [applied, setApplied] = useState({ linkStatus: "", indexability: "", q: "" });

  const [opportunities, setOpportunities] = useState<Array<{ id: string; normalized_url: string; page_title: string | null }>>([]);
  const [showCreate, setShowCreate] = useState(false);
  const [creating, setCreating] = useState(false);
  const [form, setForm] = useState({
    opportunityId: "",
    referringPageUrl: "",
    targetUrl: "https://shikakucheck.com/",
    anchorText: "",
    relValues: "",
    notes: "",
  });

  const [historyFor, setHistoryFor] = useState<string | null>(null);
  const [history, setHistory] = useState<LinkCheck[] | null>(null);
  const [historyError, setHistoryError] = useState<string | null>(null);
  const [checkingId, setCheckingId] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const query = buildQuery({
        page,
        page_size: PAGE_SIZE,
        link_status: applied.linkStatus,
        indexability: applied.indexability,
        q: applied.q,
      });
      setData(await apiRequest<BacklinkListResponse>(`/api/v1/backlinks${query}`));
    } catch (err) {
      setError(err instanceof Error ? err.message : "加载外链台账失败");
    } finally {
      setLoading(false);
    }
  }, [page, applied]);

  useEffect(() => {
    void load();
  }, [load]);

  const openCreate = useCallback(async () => {
    setShowCreate((v) => !v);
    if (opportunities.length > 0) return;
    try {
      const res = await apiRequest<OpportunityListResponse>("/api/v1/opportunities?page_size=100&review_status=approved");
      setOpportunities(res.items.map((o) => ({ id: o.id, normalized_url: o.normalized_url, page_title: o.page_title })));
    } catch (err) {
      setError(err instanceof Error ? err.message : "加载已批准机会失败");
    }
  }, [opportunities.length]);

  const submitCreate = useCallback(async () => {
    setCreating(true);
    setError(null);
    setMessage(null);
    try {
      const relValues = form.relValues.split(",").map((s) => s.trim().toLowerCase()).filter(Boolean);
      await apiRequest<Backlink>("/api/v1/backlinks", {
        method: "POST",
        csrf: true,
        body: {
          opportunity_id: form.opportunityId,
          referring_page_url: form.referringPageUrl,
          target_url: form.targetUrl,
          anchor_text: form.anchorText || null,
          rel_values: relValues,
          notes: form.notes || null,
        },
      });
      setMessage("外链记录已创建。");
      setForm({ opportunityId: "", referringPageUrl: "", targetUrl: "https://shikakucheck.com/", anchorText: "", relValues: "", notes: "" });
      setShowCreate(false);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "创建外链记录失败");
    } finally {
      setCreating(false);
    }
  }, [form, load]);

  const requestCheck = useCallback(async (id: string) => {
    setCheckingId(id);
    setError(null);
    setMessage(null);
    try {
      const res = await apiRequest<BacklinkCheckQueuedResponse>(`/api/v1/backlinks/${id}/check`, { method: "POST", csrf: true });
      setMessage(`验证任务已入队（任务状态：${res.status}）。Worker 完成验证后，检查结果会出现在历史记录中。`);
      setHistoryFor(null);
      setHistory(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : "触发验证失败");
    } finally {
      setCheckingId(null);
    }
  }, []);

  const toggleHistory = useCallback(async (id: string) => {
    if (historyFor === id) {
      setHistoryFor(null);
      setHistory(null);
      return;
    }
    setHistoryFor(id);
    setHistory(null);
    setHistoryError(null);
    try {
      const res = await apiRequest<LinkCheckListResponse>(`/api/v1/backlinks/${id}/checks?page=1&page_size=20`);
      setHistory(res.items);
    } catch (err) {
      setHistoryError(err instanceof Error ? err.message : "加载检查历史失败");
    }
  }, [historyFor]);

  const totalPages = data ? Math.max(1, Math.ceil(data.total / PAGE_SIZE)) : 1;

  return (
    <main className="mx-auto max-w-6xl space-y-5 px-4 py-8">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-xl font-semibold text-slate-900">外链台账</h2>
          <p className="mt-1 text-sm text-slate-500">登记已发布外链并查看验证历史。检查历史只增不改；临时 403/429/超时/验证码只标为「不确定」，不会直接判为缺失。</p>
        </div>
        <button type="button" onClick={() => void openCreate()} className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white">
          {showCreate ? "取消新增" : "新增外链记录"}
        </button>
      </div>

      {message ? <div role="status" className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">{message}</div> : null}
      {error ? <div role="alert" className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{error}</div> : null}

      {showCreate ? (
        <section className="rounded-xl border border-slate-200 bg-white p-5">
          <h3 className="text-base font-semibold text-slate-900">新增外链记录</h3>
          <p className="mt-1 text-xs text-slate-500">需要先有一条已批准的外链机会。只登记真实已发布的链接，不要登记未确认的链接。</p>
          <form
            className="mt-4 grid gap-3 sm:grid-cols-2"
            onSubmit={(e) => {
              e.preventDefault();
              void submitCreate();
            }}
          >
            <label className="text-sm sm:col-span-2">
              <span className="mb-1 block text-slate-600">关联的已批准机会</span>
              <select required value={form.opportunityId} onChange={(e) => setForm({ ...form, opportunityId: e.target.value })} className={input}>
                <option value="">请选择机会</option>
                {opportunities.map((o) => (
                  <option key={o.id} value={o.id}>{o.page_title || o.normalized_url}（{o.normalized_url}）</option>
                ))}
              </select>
            </label>
            <label className="text-sm">
              <span className="mb-1 block text-slate-600">来源页面 URL（外链所在页面）</span>
              <input required type="url" value={form.referringPageUrl} onChange={(e) => setForm({ ...form, referringPageUrl: e.target.value })} placeholder="https://example.com/resources" className={input} />
            </label>
            <label className="text-sm">
              <span className="mb-1 block text-slate-600">目标 URL（ShikakuCheck 页面）</span>
              <input required type="url" value={form.targetUrl} onChange={(e) => setForm({ ...form, targetUrl: e.target.value })} className={input} />
            </label>
            <label className="text-sm">
              <span className="mb-1 block text-slate-600">锚文本（可留空，验证时会重新抓取）</span>
              <input value={form.anchorText} onChange={(e) => setForm({ ...form, anchorText: e.target.value })} className={input} />
            </label>
            <label className="text-sm">
              <span className="mb-1 block text-slate-600">已知 rel 属性（逗号分隔，如 nofollow,sponsored）</span>
              <input value={form.relValues} onChange={(e) => setForm({ ...form, relValues: e.target.value })} placeholder="nofollow" className={input} />
            </label>
            <label className="text-sm sm:col-span-2">
              <span className="mb-1 block text-slate-600">备注</span>
              <textarea value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} rows={2} className={input} />
            </label>
            <div className="sm:col-span-2">
              <button type="submit" disabled={creating} className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white disabled:opacity-50">
                {creating ? "提交中…" : "创建记录"}
              </button>
            </div>
          </form>
        </section>
      ) : null}

      <form
        onSubmit={(e) => {
          e.preventDefault();
          setPage(1);
          setApplied(filters);
        }}
        className="flex flex-wrap items-end gap-3 rounded-xl border border-slate-200 bg-white p-4"
      >
        <label className="text-sm">
          <span className="mb-1 block text-slate-600">链接状态</span>
          <select value={filters.linkStatus} onChange={(e) => setFilters({ ...filters, linkStatus: e.target.value })} className={input}>
            <option value="">全部</option>
            {LINK_STATUSES.map((s) => <option key={s} value={s}>{labelOf(LINK_STATUS_LABELS, s)}</option>)}
          </select>
        </label>
        <label className="text-sm">
          <span className="mb-1 block text-slate-600">可索引性</span>
          <select value={filters.indexability} onChange={(e) => setFilters({ ...filters, indexability: e.target.value })} className={input}>
            <option value="">全部</option>
            {INDEXABILITIES.map((s) => <option key={s} value={s}>{labelOf(INDEXABILITY_LABELS, s)}</option>)}
          </select>
        </label>
        <label className="min-w-56 flex-1 text-sm">
          <span className="mb-1 block text-slate-600">关键词（来源页 / 目标 URL / 锚文本）</span>
          <input value={filters.q} onChange={(e) => setFilters({ ...filters, q: e.target.value })} className={input} />
        </label>
        <button type="submit" className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white">筛选</button>
      </form>

      <section className="overflow-hidden rounded-xl border border-slate-200 bg-white">
        <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3 text-sm text-slate-500">
          <span>共 {data?.total ?? 0} 条外链记录</span>
          <span>{loading ? "加载中…" : `第 ${page} / ${totalPages} 页`}</span>
        </div>
        <div className="overflow-x-auto">
          <table className="min-w-full text-left text-sm">
            <thead className="bg-slate-50 text-xs text-slate-500">
              <tr>
                <th className="px-4 py-2">来源页 / 目标 URL</th>
                <th className="px-4 py-2">锚文本 / rel</th>
                <th className="px-4 py-2">状态 / 索引性</th>
                <th className="px-4 py-2">最近验证</th>
                <th className="px-4 py-2">操作</th>
              </tr>
            </thead>
            <tbody>
              {(data?.items ?? []).map((b) => (
                <FragmentRow
                  key={b.id}
                  b={b}
                  checking={checkingId === b.id}
                  historyOpen={historyFor === b.id}
                  history={historyFor === b.id ? history : null}
                  historyError={historyFor === b.id ? historyError : null}
                  onCheck={() => void requestCheck(b.id)}
                  onHistory={() => void toggleHistory(b.id)}
                />
              ))}
              {!loading && (data?.items.length ?? 0) === 0 ? (
                <tr><td colSpan={5} className="px-4 py-10 text-center text-sm text-slate-500">暂无外链记录。发布外链后请先新增记录，再触发验证。</td></tr>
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

function FragmentRow(props: {
  b: Backlink;
  checking: boolean;
  historyOpen: boolean;
  history: LinkCheck[] | null;
  historyError: string | null;
  onCheck: () => void;
  onHistory: () => void;
}) {
  const { b, checking, historyOpen, history, historyError, onCheck, onHistory } = props;
  return (
    <>
      <tr className="border-t border-slate-100 align-top">
        <td className="px-4 py-3 text-xs">
          <p className="max-w-xs break-all text-slate-800">{b.referring_page_url}</p>
          <p className="mt-1 max-w-xs break-all text-slate-500">目标：{b.target_url}</p>
          {b.opportunity_title ? <p className="mt-1 text-slate-400">机会：{b.opportunity_title}</p> : null}
        </td>
        <td className="px-4 py-3 text-xs text-slate-600">
          <p>{b.anchor_text || "—"}</p>
          <p className="mt-1 text-slate-400">rel：{b.rel_values.length ? b.rel_values.join(", ") : "无"}</p>
        </td>
        <td className="px-4 py-3 text-xs">
          <span className="rounded-full bg-slate-100 px-2 py-0.5 font-medium text-slate-700">{labelOf(LINK_STATUS_LABELS, b.link_status)}</span>
          <p className="mt-1 text-slate-500">{labelOf(INDEXABILITY_LABELS, b.indexability)}</p>
          {b.last_http_status ? <p className="text-slate-400">HTTP {b.last_http_status}</p> : null}
          {b.canonical_url ? <p className="mt-1 max-w-xs break-all text-slate-400">canonical：{b.canonical_url}</p> : null}
          {b.risk_flags && b.risk_flags.length > 0 ? (
            <p className="mt-1 flex flex-wrap gap-1">
              {b.risk_flags.map((flag) => (
                <span key={flag} className="rounded-full bg-amber-100 px-2 py-0.5 font-medium text-amber-800" title={labelOf(LINK_RISK_FLAG_LABELS, flag)}>
                  {labelOf(LINK_RISK_FLAG_LABELS, flag)}
                </span>
              ))}
            </p>
          ) : null}
        </td>
        <td className="whitespace-nowrap px-4 py-3 text-xs text-slate-500">
          <p>最近：{formatDateTime(b.last_checked_at)}</p>
          <p>首次有效：{formatDateTime(b.first_verified_at)}</p>
        </td>
        <td className="px-4 py-3 text-xs">
          <div className="flex flex-col gap-1">
            <button type="button" disabled={checking} onClick={onCheck} className="rounded-lg bg-slate-900 px-3 py-1.5 font-medium text-white disabled:opacity-50">
              {checking ? "入队中…" : "立即验证"}
            </button>
            <button type="button" onClick={onHistory} className="rounded-lg border border-slate-300 px-3 py-1.5">
              {historyOpen ? "收起历史" : "查看历史"}
            </button>
          </div>
        </td>
      </tr>
      {historyOpen ? (
        <tr className="border-t border-slate-100 bg-slate-50">
          <td colSpan={5} className="px-4 py-3">
            {historyError ? <p className="text-xs text-red-700">{historyError}</p> : null}
            {!history && !historyError ? <p className="text-xs text-slate-500">加载检查历史…</p> : null}
            {history && history.length === 0 ? <p className="text-xs text-slate-500">尚无检查记录。</p> : null}
            {history && history.length > 0 ? (
              <table className="min-w-full text-left text-xs">
                <thead className="text-slate-500">
                  <tr>
                    <th className="py-1 pr-3">检查时间</th>
                    <th className="py-1 pr-3">抓取</th>
                    <th className="py-1 pr-3">HTTP / 最终 URL</th>
                    <th className="py-1 pr-3">链接 / 锚文本 / rel</th>
                    <th className="py-1 pr-3">页面</th>
                    <th className="py-1">错误</th>
                  </tr>
                </thead>
                <tbody>
                  {history.map((c) => (
                    <tr key={c.id} className="border-t border-slate-200 align-top">
                      <td className="whitespace-nowrap py-1.5 pr-3 text-slate-500">{formatDateTime(c.checked_at)}</td>
                      <td className="py-1.5 pr-3">{labelOf(LINK_CHECK_FETCH_STATUS_LABELS, c.fetch_status)}</td>
                      <td className="max-w-xs break-all py-1.5 pr-3">
                        <p>{c.http_status ?? "—"}</p>
                        <p className="text-slate-500">{c.final_url ?? "—"}</p>
                      </td>
                      <td className="max-w-xs break-all py-1.5 pr-3">
                        <p>{c.link_found ? "找到" : "未找到"}</p>
                        <p className="text-slate-500">{c.actual_href ?? "—"}</p>
                        <p className="text-slate-500">锚文本：{c.anchor_text ?? "—"}；rel：{c.rel_values.length ? c.rel_values.join(", ") : "无"}</p>
                      </td>
                      <td className="py-1.5 pr-3">
                        <p>noindex：{c.page_noindex === null ? "未知" : c.page_noindex ? "是" : "否"}</p>
                        <p>robots 允许：{c.robots_allowed === null ? "未知" : c.robots_allowed ? "是" : "否"}</p>
                      </td>
                      <td className="max-w-xs break-all py-1.5 text-red-700">{c.error_message ?? "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : null}
          </td>
        </tr>
      ) : null}
    </>
  );
}
