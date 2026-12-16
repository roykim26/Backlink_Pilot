"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { apiRequest } from "@/lib/client-api";
import { buildDiscoveryPayload, validateDiscoveryForm, type DiscoveryFormInput } from "@/lib/discovery-form";
import {
  DISCOVERY_PROVIDER_LABELS,
  DISCOVERY_RUN_STATUS_LABELS,
  buildQuery,
  formatDateTime,
  labelOf,
} from "@/lib/labels";
import type {
  DiscoveryProviderKind,
  DiscoveryRun,
  DiscoveryRunListResponse,
  Keyword,
  KeywordListResponse,
} from "@/lib/types";

type FormProvider = Exclude<DiscoveryProviderKind, "search_api">;

const card = "rounded-xl border border-slate-200 bg-white p-5";
const input = "w-full rounded-lg border border-slate-300 px-2.5 py-2 text-sm";
const label = "mb-1 block text-slate-600";
const PAGE_SIZE = 10;

const PROVIDERS: Array<{ id: FormProvider; title: string; hint: string }> = [
  {
    id: "seed",
    title: "种子 URL",
    hint: "适合已有目标目录/资源页链接清单：会逐页抓取，并提取站内相关页面作为候选机会。",
  },
  {
    id: "csv",
    title: "CSV 导入",
    hint: "每行一条候选 URL，可选列：url, title, description, category, language, opportunity_type, notes。请使用 UTF-8 编码（Excel 可另存为「CSV UTF-8」）。",
  },
  {
    id: "rss",
    title: "RSS 订阅",
    hint: "读取新闻/博客/更新 Feed，并按关键词过滤标题、摘要和链接；不会抓取搜索结果页。",
  },
];

const STATUS_TONES: Record<string, string> = {
  queued: "bg-slate-100 text-slate-600",
  running: "bg-blue-50 text-blue-700",
  success: "bg-emerald-50 text-emerald-700",
  failed: "bg-red-50 text-red-700",
};

export default function DiscoveryPage() {
  const [provider, setProvider] = useState<FormProvider>("seed");
  const [keywords, setKeywords] = useState<Keyword[]>([]);
  const [keywordId, setKeywordId] = useState("");
  const [query, setQuery] = useState("");
  const [language, setLanguage] = useState("ja");
  const [countryCode, setCountryCode] = useState("JP");
  const [maxItems, setMaxItems] = useState("");
  const [seedUrls, setSeedUrls] = useState("");
  const [csvContent, setCsvContent] = useState("");
  const [csvFileName, setCsvFileName] = useState("");
  const [feedUrls, setFeedUrls] = useState("");
  const [createBusy, setCreateBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [runsData, setRunsData] = useState<DiscoveryRunListResponse | null>(null);
  const [runsLoading, setRunsLoading] = useState(true);
  const [runStatus, setRunStatus] = useState("");
  const [runProvider, setRunProvider] = useState("");
  const [runPage, setRunPage] = useState(1);
  const prefillDone = useRef(false);

  const loadKeywords = useCallback(async () => {
    try {
      const res = await apiRequest<KeywordListResponse>("/api/v1/keywords?page=1&page_size=100&enabled=true");
      setKeywords(res.items);
    } catch {
      // 关键词加载失败不阻塞手动发现；提交时后端仍会校验
    }
  }, []);

  useEffect(() => {
    void loadKeywords();
    const params = new URLSearchParams(window.location.search);
    const kid = params.get("keyword_id");
    if (kid && /^[0-9a-fA-F-]{36}$/.test(kid)) setKeywordId(kid);
  }, [loadKeywords]);

  useEffect(() => {
    if (!keywordId || !keywords.length) return;
    if (prefillDone.current) return;
    const found = keywords.find((item) => item.id === keywordId);
    if (found) {
      setQuery(found.keyword);
      setLanguage(found.language);
      setCountryCode(found.country_code);
    }
    prefillDone.current = true;
  }, [keywordId, keywords]);

  const loadRuns = useCallback(async (silent = false) => {
    if (!silent) setRunsLoading(true);
    try {
      const qs = buildQuery({ page: runPage, page_size: PAGE_SIZE, status: runStatus, provider: runProvider });
      const res = await apiRequest<DiscoveryRunListResponse>(`/api/v1/discovery-runs${qs}`);
      setRunsData(res);
    } catch (err) {
      if (!silent) setError(err instanceof Error ? err.message : "加载发现任务失败");
    } finally {
      if (!silent) setRunsLoading(false);
    }
  }, [runPage, runStatus, runProvider]);

  useEffect(() => {
    void loadRuns();
  }, [loadRuns]);

  const hasActive = Boolean(
    runsData?.items.some((item) => item.status === "queued" || item.status === "running"),
  );

  useEffect(() => {
    if (!hasActive) return;
    const timer = window.setInterval(() => void loadRuns(true), 4000);
    return () => window.clearInterval(timer);
  }, [hasActive, loadRuns]);

  function applyKeyword(value: string) {
    setKeywordId(value);
    const found = keywords.find((item) => item.id === value);
    if (found) {
      setQuery(found.keyword);
      setLanguage(found.language);
      setCountryCode(found.country_code);
    }
  }

  async function handleCsvFile(event: React.ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) return;
    setError(null);
    if (file.size > 2_000_000) {
      setError("CSV 文件不能超过 2 MB（与后端单次导入上限一致）。");
      event.target.value = "";
      return;
    }
    try {
      const text = await file.text();
      setCsvContent(text);
      setCsvFileName(file.name);
    } catch {
      setError("读取 CSV 文件失败，请确认文件为文本格式后重试。");
    }
  }

  async function submitCreate(event: React.FormEvent) {
    event.preventDefault();
    setError(null);
    setNotice(null);
    const form: DiscoveryFormInput = {
      provider,
      query,
      keywordId,
      language,
      countryCode,
      maxItems,
      seedUrls,
      csvContent,
      feedUrls,
    };
    const invalid = validateDiscoveryForm(form);
    if (invalid) {
      setError(invalid);
      return;
    }
    setCreateBusy(true);
    try {
      const run = await apiRequest<DiscoveryRun>("/api/v1/discovery-runs", {
        method: "POST",
        body: buildDiscoveryPayload(form),
        csrf: true,
      });
      setNotice(`发现任务已创建（${labelOf(DISCOVERY_PROVIDER_LABELS, run.provider)}），Worker 将自动执行，结果会显示在下方列表。`);
      setSeedUrls("");
      setCsvContent("");
      setCsvFileName("");
      setFeedUrls("");
      if (runPage !== 1 || runStatus || runProvider) {
        prefillDone.current = true;
        setRunStatus("");
        setRunProvider("");
        setRunPage(1);
      } else {
        await loadRuns(true);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "创建发现任务失败");
    } finally {
      setCreateBusy(false);
    }
  }

  const activeProvider = PROVIDERS.find((item) => item.id === provider) ?? PROVIDERS[0];
  const items = runsData?.items ?? [];
  const totalPages = runsData ? Math.max(1, Math.ceil(runsData.total / PAGE_SIZE)) : 1;
  const languageOptions = ["ja", "en", ...(language && !["ja", "en"].includes(language) ? [language] : [])];

  return (
    <main className="mx-auto max-w-6xl space-y-5 px-4 py-8">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-xl font-semibold text-slate-900">发现任务</h2>
          <p className="mt-1 text-sm text-slate-500">
            从种子 URL、CSV 或 RSS 发现潜在外链机会。系统自动规范化 URL、去重、记录来源证据，并由 Worker 后台抓取与评估。
          </p>
        </div>
        <Link href="/keywords" className="text-sm font-medium text-blue-600 hover:underline">
          管理关键词 →
        </Link>
      </div>
      {error ? <div role="alert" className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{error}</div> : null}
      {notice ? <div role="status" className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-700">{notice}</div> : null}

      <section className={card}>
        <h3 className="font-semibold text-slate-900">新建发现任务</h3>
        <div className="mt-3 flex flex-wrap gap-2" role="tablist" aria-label="发现来源">
          {PROVIDERS.map((item) => (
            <button
              key={item.id}
              type="button"
              role="tab"
              aria-selected={provider === item.id}
              onClick={() => {
                setProvider(item.id);
                setError(null);
              }}
              className={`rounded-lg border px-4 py-2 text-sm font-medium ${provider === item.id ? "border-slate-900 bg-slate-900 text-white" : "border-slate-300 bg-white text-slate-700 hover:bg-slate-50"}`}
            >
              {item.title}
            </button>
          ))}
        </div>
        <p className="mt-2 rounded-lg bg-slate-50 px-3 py-2 text-xs text-slate-600">{activeProvider.hint}</p>
        <p className="mt-2 text-xs text-slate-400">
          搜索 API 默认关闭且不产生费用；如需启用请先阅读 docs/DISCOVERY_PROVIDER_GUIDE.md 并配置预算与密钥。
        </p>

        <form onSubmit={submitCreate} className="mt-4 space-y-4">
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <label className="text-sm sm:col-span-2">
              <span className={label}>关联关键词（可选，会带入语言/国家与默认查询词）</span>
              <select value={keywordId} onChange={(e) => applyKeyword(e.target.value)} className={input}>
                <option value="">不关联关键词（手动填写）</option>
                {keywords.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.keyword}（{item.language.toUpperCase()} / {item.country_code}）
                  </option>
                ))}
              </select>
            </label>
            <label className="text-sm sm:col-span-2">
              <span className={label}>查询词 / 过滤关键词 {provider === "rss" ? "（RSS 必填，或在上方选择关键词）" : "（可选）"}</span>
              <input
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="例如：資格 リンク集 / certification directory"
                className={input}
                maxLength={200}
              />
            </label>
            <label className="text-sm">
              <span className={label}>语言</span>
              <select value={language} onChange={(e) => setLanguage(e.target.value)} className={input}>
                {languageOptions.map((value) => (
                  <option key={value} value={value}>
                    {value === "ja" ? "日语（ja）" : value === "en" ? "英语（en）" : value}
                  </option>
                ))}
              </select>
            </label>
            <label className="text-sm">
              <span className={label}>国家/地区代码（2 位）</span>
              <input
                value={countryCode}
                onChange={(e) => setCountryCode(e.target.value.toUpperCase())}
                className={input}
                maxLength={2}
                placeholder="JP / US"
              />
            </label>
            <label className="text-sm">
              <span className={label}>单次最大条目数（1-2000，可留空用默认值）</span>
              <input
                type="number"
                min={1}
                max={2000}
                value={maxItems}
                onChange={(e) => setMaxItems(e.target.value)}
                placeholder="留空使用系统默认值"
                className={input}
              />
            </label>
          </div>

          {provider === "seed" ? (
            <label className="block text-sm">
              <span className={label}>种子 URL（每行一个，仅 http/https 公网地址）</span>
              <textarea
                value={seedUrls}
                onChange={(e) => setSeedUrls(e.target.value)}
                rows={5}
                placeholder={"https://example.com/resources\nhttps://example.org/directory"}
                className={input}
              />
            </label>
          ) : null}

          {provider === "csv" ? (
            <div className="space-y-3">
              <div className="text-sm">
                <span className={label}>选择 CSV 文件（最大 2 MB）</span>
                <input type="file" accept=".csv,text/csv" onChange={(e) => void handleCsvFile(e)} className="block w-full text-sm text-slate-600" />
                {csvFileName ? <p className="mt-1 text-xs text-slate-500">已读取：{csvFileName}（{csvContent.length.toLocaleString()} 字符）</p> : null}
              </div>
              <label className="block text-sm">
                <span className={label}>或直接粘贴 CSV 内容</span>
                <textarea
                  value={csvContent}
                  onChange={(e) => {
                    setCsvContent(e.target.value);
                    setCsvFileName("");
                  }}
                  rows={6}
                  placeholder={"url,title,description,category,language,opportunity_type\nhttps://example.com/resources,Example 資料集,说明文字,resources,ja,resource_page"}
                  className={`${input} font-mono text-xs`}
                />
              </label>
            </div>
          ) : null}

          {provider === "rss" ? (
            <label className="block text-sm">
              <span className={label}>RSS Feed 地址（每行一个，仅 http/https 公网地址）</span>
              <textarea
                value={feedUrls}
                onChange={(e) => setFeedUrls(e.target.value)}
                rows={5}
                placeholder={"https://example.com/feed.xml\nhttps://example.org/rss"}
                className={input}
              />
              <span className="mt-1 block text-xs text-slate-400">
                RSS 任务必须填写查询词或关联关键词；只匹配 Feed 条目中的标题/摘要/链接，不会额外抓取搜索结果。
              </span>
            </label>
          ) : null}

          <div className="flex flex-wrap items-center gap-3">
            <button type="submit" disabled={createBusy} className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white disabled:opacity-50">
              {createBusy ? "正在创建…" : "创建发现任务"}
            </button>
            <span className="text-xs text-slate-500">创建后 Worker 通常会在数秒内领取执行，下方列表会自动刷新状态。</span>
          </div>
        </form>
      </section>

      <section className={card}>
        <div className="flex flex-wrap items-end justify-between gap-3">
          <h3 className="font-semibold text-slate-900">发现任务记录</h3>
          <div className="flex flex-wrap items-end gap-2">
            <label className="text-xs text-slate-500">
              <span className="mb-1 block">来源</span>
              <select
                value={runProvider}
                onChange={(e) => {
                  setRunProvider(e.target.value);
                  setRunPage(1);
                }}
                className="rounded-lg border border-slate-300 px-2 py-1.5 text-sm"
              >
                <option value="">全部来源</option>
                <option value="seed">种子 URL</option>
                <option value="csv">CSV 导入</option>
                <option value="rss">RSS 订阅</option>
                <option value="search_api">搜索 API</option>
              </select>
            </label>
            <label className="text-xs text-slate-500">
              <span className="mb-1 block">状态</span>
              <select
                value={runStatus}
                onChange={(e) => {
                  setRunStatus(e.target.value);
                  setRunPage(1);
                }}
                className="rounded-lg border border-slate-300 px-2 py-1.5 text-sm"
              >
                <option value="">全部状态</option>
                {Object.entries(DISCOVERY_RUN_STATUS_LABELS).map(([value, text]) => (
                  <option key={value} value={value}>{text}</option>
                ))}
              </select>
            </label>
            <button type="button" onClick={() => void loadRuns()} disabled={runsLoading} className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm text-slate-600 disabled:opacity-50">
              刷新
            </button>
          </div>
        </div>

        <div className="mt-4 space-y-3">
          {runsLoading && !items.length ? <p className="py-6 text-center text-sm text-slate-500">加载中…</p> : null}
          {!runsLoading && !items.length ? (
            <p className="py-6 text-center text-sm text-slate-500">还没有发现任务。选择上方来源创建第一个任务。</p>
          ) : null}
          {items.map((run) => (
            <RunCard key={run.id} run={run} />
          ))}
        </div>

        <div className="mt-4 flex flex-wrap items-center justify-between gap-2 text-sm text-slate-500">
          <span>共 {runsData?.total ?? 0} 条 · 第 {runPage} / {totalPages} 页</span>
          <div className="flex gap-2">
            <button type="button" disabled={runPage <= 1 || runsLoading} onClick={() => setRunPage((p) => p - 1)} className="rounded-lg border border-slate-300 px-3 py-1 disabled:opacity-50">上一页</button>
            <button type="button" disabled={runPage >= totalPages || runsLoading} onClick={() => setRunPage((p) => p + 1)} className="rounded-lg border border-slate-300 px-3 py-1 disabled:opacity-50">下一页</button>
          </div>
        </div>
      </section>
    </main>
  );
}

function RunCard({ run }: { run: DiscoveryRun }) {
  const statusLabel = labelOf(DISCOVERY_RUN_STATUS_LABELS, run.status);
  return (
    <article className="rounded-xl border border-slate-200 p-4">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0 space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${STATUS_TONES[run.status] ?? "bg-slate-100 text-slate-600"}`}>
              {statusLabel}
            </span>
            <span className="text-sm font-medium text-slate-900">{labelOf(DISCOVERY_PROVIDER_LABELS, run.provider)}</span>
            {run.query ? <span className="text-sm text-slate-600">查询词：{run.query}</span> : null}
          </div>
          <p className="text-xs text-slate-400">
            任务 {run.id.slice(0, 8)} · 语言 {run.language ?? "—"} / 国家 {run.country_code ?? "—"} · 开始 {formatDateTime(run.started_at)} · 结束 {formatDateTime(run.finished_at)}
          </p>
        </div>
        <Link href="/opportunities" className="shrink-0 text-xs font-medium text-blue-600 hover:underline">
          前往机会审核 →
        </Link>
      </div>

      <div className="mt-3 grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
        <div className="rounded-lg bg-slate-50 px-3 py-2">
          <p className="text-slate-500">发现条目</p>
          <p className="mt-0.5 text-base font-semibold text-slate-900">{run.found_count}</p>
        </div>
        <div className="rounded-lg bg-emerald-50 px-3 py-2">
          <p className="text-emerald-700">新增机会</p>
          <p className="mt-0.5 text-base font-semibold text-emerald-800">{run.new_count}</p>
        </div>
        <div className="rounded-lg bg-slate-50 px-3 py-2">
          <p className="text-slate-500">重复</p>
          <p className="mt-0.5 text-base font-semibold text-slate-900">{run.duplicate_count}</p>
        </div>
        <div className="rounded-lg bg-amber-50 px-3 py-2">
          <p className="text-amber-700">无效 / 截断</p>
          <p className="mt-0.5 text-base font-semibold text-amber-800">{run.invalid_count} / {run.truncated_count}</p>
        </div>
      </div>

      {run.error_message ? (
        <p className="mt-3 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-xs text-red-700">错误：{run.error_message}</p>
      ) : null}

      {run.warnings && run.warnings.length ? (
        <div className="mt-3 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
          <p className="font-medium">提示（{run.warnings.length}）</p>
          <ul className="mt-1 list-disc space-y-0.5 pl-4">
            {run.warnings.map((warning, index) => (
              <li key={index}>{warning}</li>
            ))}
          </ul>
        </div>
      ) : null}

      {run.feeds && run.feeds.length ? (
        <div className="mt-3 space-y-1.5">
          <p className="text-xs font-medium text-slate-600">RSS Feed 明细</p>
          {run.feeds.map((feed, index) => (
            <div key={index} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-100 px-3 py-2 text-xs">
              <span className="min-w-0 break-all text-slate-600">{feed.feed_url ?? "（未知 Feed）"}</span>
              <span className={feed.success ? "text-emerald-700" : "text-red-600"}>
                {feed.success
                  ? `成功：${feed.entries ?? 0} 条，匹配 ${feed.matched ?? 0} 条`
                  : `失败：${feed.error_code ?? "ERROR"}${feed.error_message ? `（${feed.error_message}）` : ""}`}
              </span>
            </div>
          ))}
        </div>
      ) : null}
    </article>
  );
}
