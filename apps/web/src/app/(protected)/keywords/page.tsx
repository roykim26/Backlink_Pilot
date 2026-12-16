"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { apiRequest } from "@/lib/client-api";
import { KEYWORD_FREQUENCY_LABELS, buildQuery, formatDateTime, labelOf } from "@/lib/labels";
import type { Keyword, KeywordListResponse, KeywordRunFrequency } from "@/lib/types";

const card = "rounded-xl border border-slate-200 bg-white p-5";
const input = "w-full rounded-lg border border-slate-300 px-2.5 py-2 text-sm";
const label = "mb-1 block text-slate-600";

const LANGUAGES = [
  { value: "ja", label: "日语（ja）" },
  { value: "en", label: "英语（en）" },
];

interface KeywordFormState {
  keyword: string;
  language: string;
  country_code: string;
  category: string;
  run_frequency: KeywordRunFrequency;
  priority: string;
  enabled: boolean;
  notes: string;
}

const emptyForm: KeywordFormState = {
  keyword: "",
  language: "ja",
  country_code: "JP",
  category: "",
  run_frequency: "daily",
  priority: "0",
  enabled: true,
  notes: "",
};

export default function KeywordsPage() {
  const [data, setData] = useState<KeywordListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [enabledFilter, setEnabledFilter] = useState("");
  const [applied, setApplied] = useState({ q: "", enabled: "" });
  const [page, setPage] = useState(1);
  const [form, setForm] = useState<KeywordFormState>(emptyForm);
  const [editingId, setEditingId] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const query = buildQuery({ page, page_size: 20, q: applied.q, enabled: applied.enabled });
      const res = await apiRequest<KeywordListResponse>(`/api/v1/keywords${query}`);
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

  function resetForm() {
    setForm(emptyForm);
    setEditingId(null);
  }

  function startEdit(item: Keyword) {
    setEditingId(item.id);
    setForm({
      keyword: item.keyword,
      language: item.language,
      country_code: item.country_code,
      category: item.category ?? "",
      run_frequency: item.run_frequency,
      priority: String(item.priority),
      enabled: item.enabled,
      notes: item.notes ?? "",
    });
    setNotice(null);
    setError(null);
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  async function submitForm(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setNotice(null);
    const body = {
      keyword: form.keyword.trim(),
      language: form.language.trim().toLowerCase(),
      country_code: form.country_code.trim().toUpperCase(),
      category: form.category.trim() || null,
      run_frequency: form.run_frequency,
      priority: Number(form.priority || 0),
      enabled: form.enabled,
      notes: form.notes.trim() || null,
    };
    try {
      if (editingId) {
        await apiRequest(`/api/v1/keywords/${editingId}`, { method: "PATCH", body, csrf: true });
        setNotice("关键词已更新");
      } else {
        await apiRequest("/api/v1/keywords", { method: "POST", body, csrf: true });
        setNotice("关键词已创建");
      }
      resetForm();
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败");
    } finally {
      setBusy(false);
    }
  }

  async function toggleEnabled(item: Keyword) {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await apiRequest(`/api/v1/keywords/${item.id}`, {
        method: "PATCH",
        body: { enabled: !item.enabled },
        csrf: true,
      });
      setNotice(item.enabled ? "关键词已停用" : "关键词已启用");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "操作失败");
    } finally {
      setBusy(false);
    }
  }

  async function removeKeyword(item: Keyword) {
    if (!window.confirm(`确认删除关键词「${item.keyword}」？已有发现记录与机会不会被删除。`)) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await apiRequest(`/api/v1/keywords/${item.id}`, { method: "DELETE", csrf: true });
      if (editingId === item.id) resetForm();
      setNotice("关键词已删除");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "删除失败");
    } finally {
      setBusy(false);
    }
  }

  const items = data?.items ?? [];
  const totalPages = data ? Math.max(1, Math.ceil(data.total / 20)) : 1;

  return (
    <main className="mx-auto max-w-6xl space-y-5 px-4 py-8">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-xl font-semibold text-slate-900">关键词管理</h2>
          <p className="mt-1 text-sm text-slate-500">
            关键词用于发现阶段的相关性过滤与每日/每周自动发现（WF-01）。同关键词、同语言、同国家只能存在一条。
          </p>
        </div>
        <Link href="/discovery" className="text-sm font-medium text-blue-600 hover:underline">
          前往发现任务 →
        </Link>
      </div>
      {error ? <div role="alert" className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{error}</div> : null}
      {notice ? <div role="status" className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-700">{notice}</div> : null}

      <section className={card}>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="font-semibold text-slate-900">{editingId ? "编辑关键词" : "新增关键词"}</h3>
          {editingId ? (
            <button type="button" onClick={resetForm} className="text-sm text-slate-500 hover:underline">
              取消编辑
            </button>
          ) : null}
        </div>
        <form onSubmit={submitForm} className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <label className="text-sm lg:col-span-2">
            <span className={label}>关键词</span>
            <input
              value={form.keyword}
              onChange={(e) => setForm({ ...form, keyword: e.target.value })}
              placeholder="例如：資格 リンク集 / certification directory"
              className={input}
              maxLength={200}
              required
            />
          </label>
          <label className="text-sm">
            <span className={label}>语言</span>
            <select value={form.language} onChange={(e) => setForm({ ...form, language: e.target.value })} className={input}>
              {LANGUAGES.map((item) => (
                <option key={item.value} value={item.value}>{item.label}</option>
              ))}
            </select>
          </label>
          <label className="text-sm">
            <span className={label}>国家/地区代码（2 位）</span>
            <input
              value={form.country_code}
              onChange={(e) => setForm({ ...form, country_code: e.target.value.toUpperCase() })}
              placeholder="JP / US"
              className={input}
              maxLength={2}
              required
            />
          </label>
          <label className="text-sm">
            <span className={label}>分类（可选）</span>
            <input
              value={form.category}
              onChange={(e) => setForm({ ...form, category: e.target.value })}
              placeholder="如 exam_resources"
              className={input}
              maxLength={80}
            />
          </label>
          <label className="text-sm">
            <span className={label}>运行频率</span>
            <select
              value={form.run_frequency}
              onChange={(e) => setForm({ ...form, run_frequency: e.target.value as KeywordRunFrequency })}
              className={input}
            >
              {Object.entries(KEYWORD_FREQUENCY_LABELS).map(([value, text]) => (
                <option key={value} value={value}>{text}</option>
              ))}
            </select>
          </label>
          <label className="text-sm">
            <span className={label}>优先级（0-1000，越大越先）</span>
            <input
              type="number"
              min={0}
              max={1000}
              value={form.priority}
              onChange={(e) => setForm({ ...form, priority: e.target.value })}
              className={input}
            />
          </label>
          <label className="flex items-end gap-2 pb-2 text-sm text-slate-700">
            <input
              type="checkbox"
              checked={form.enabled}
              onChange={(e) => setForm({ ...form, enabled: e.target.checked })}
              className="h-4 w-4"
            />
            启用（停用后不会自动发现，也不能手动发起发现）
          </label>
          <label className="text-sm lg:col-span-3">
            <span className={label}>备注（可选）</span>
            <input
              value={form.notes}
              onChange={(e) => setForm({ ...form, notes: e.target.value })}
              placeholder="记录用途、来源或调整原因"
              className={input}
              maxLength={500}
            />
          </label>
          <div className="flex items-end gap-2 lg:col-span-1">
            <button type="submit" disabled={busy} className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white disabled:opacity-50">
              {editingId ? "保存修改" : "新增关键词"}
            </button>
          </div>
        </form>
      </section>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          setPage(1);
          setApplied({ q, enabled: enabledFilter });
        }}
        className="flex flex-wrap items-end gap-3 rounded-xl border border-slate-200 bg-white p-4"
      >
        <label className="min-w-56 flex-1 text-sm">
          <span className={label}>搜索关键词 / 备注</span>
          <input value={q} onChange={(e) => setQ(e.target.value)} className={input} />
        </label>
        <label className="text-sm">
          <span className={label}>状态</span>
          <select value={enabledFilter} onChange={(e) => setEnabledFilter(e.target.value)} className={input}>
            <option value="">全部</option>
            <option value="true">已启用</option>
            <option value="false">已停用</option>
          </select>
        </label>
        <button type="submit" className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white">查询</button>
      </form>

      <section className={card}>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="font-semibold text-slate-900">关键词列表（共 {data?.total ?? 0} 条）</h3>
          <button type="button" onClick={() => void load()} disabled={loading} className="text-sm text-slate-600 hover:underline disabled:opacity-50">
            刷新
          </button>
        </div>
        <div className="mt-3 overflow-x-auto">
          <table className="min-w-full text-left text-sm">
            <thead className="bg-slate-50 text-xs text-slate-500">
              <tr>
                <th className="px-3 py-2">关键词</th>
                <th className="px-3 py-2">语言/国家</th>
                <th className="px-3 py-2">分类</th>
                <th className="px-3 py-2">频率</th>
                <th className="px-3 py-2">优先级</th>
                <th className="px-3 py-2">状态</th>
                <th className="px-3 py-2">备注</th>
                <th className="px-3 py-2">操作</th>
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <tr key={item.id} className="border-t border-slate-100 align-top">
                  <td className="px-3 py-2">
                    <p className="font-medium text-slate-900">{item.keyword}</p>
                    <p className="text-xs text-slate-400">更新：{formatDateTime(item.updated_at)}</p>
                  </td>
                  <td className="px-3 py-2">{item.language.toUpperCase()} / {item.country_code}</td>
                  <td className="px-3 py-2">{item.category ?? "—"}</td>
                  <td className="px-3 py-2">{labelOf(KEYWORD_FREQUENCY_LABELS, item.run_frequency)}</td>
                  <td className="px-3 py-2">{item.priority}</td>
                  <td className="px-3 py-2">
                    <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${item.enabled ? "bg-emerald-50 text-emerald-700" : "bg-slate-100 text-slate-500"}`}>
                      {item.enabled ? "已启用" : "已停用"}
                    </span>
                  </td>
                  <td className="max-w-48 px-3 py-2 text-xs text-slate-500">{item.notes ?? "—"}</td>
                  <td className="px-3 py-2">
                    <div className="flex flex-wrap gap-2 text-xs">
                      <button type="button" disabled={busy} onClick={() => startEdit(item)} className="text-blue-600 hover:underline disabled:opacity-50">编辑</button>
                      <button type="button" disabled={busy} onClick={() => void toggleEnabled(item)} className="text-slate-600 hover:underline disabled:opacity-50">
                        {item.enabled ? "停用" : "启用"}
                      </button>
                      <span className="text-slate-300">|</span>
                      <button type="button" disabled={busy} onClick={() => void removeKeyword(item)} className="text-red-600 hover:underline disabled:opacity-50">删除</button>
                    </div>
                  </td>
                </tr>
              ))}
              {!loading && !items.length ? (
                <tr>
                  <td colSpan={8} className="px-3 py-6 text-center text-sm text-slate-500">暂无关键词</td>
                </tr>
              ) : null}
              {loading && !items.length ? (
                <tr>
                  <td colSpan={8} className="px-3 py-6 text-center text-sm text-slate-500">加载中…</td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>
        <div className="mt-4 flex items-center justify-between text-sm text-slate-500">
          <span>第 {page} / {totalPages} 页</span>
          <div className="flex gap-2">
            <button type="button" disabled={page <= 1 || loading} onClick={() => setPage((p) => p - 1)} className="rounded-lg border border-slate-300 px-3 py-1 disabled:opacity-50">上一页</button>
            <button type="button" disabled={page >= totalPages || loading} onClick={() => setPage((p) => p + 1)} className="rounded-lg border border-slate-300 px-3 py-1 disabled:opacity-50">下一页</button>
          </div>
        </div>
      </section>
    </main>
  );
}
