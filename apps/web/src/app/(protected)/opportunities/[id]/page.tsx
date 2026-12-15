"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { apiRequest } from "@/lib/client-api";
import {
  AUTOMATION_POLICY_LABELS,
  BLACKLIST_REASON_LABELS,
  EXCHANGE_STATUS_LABELS,
  FREE_STATUS_LABELS,
  OPPORTUNITY_TYPE_LABELS,
  PAGE_STATUS_LABELS,
  REVIEW_STATUS_LABELS,
  formatDateTime,
  labelOf,
} from "@/lib/labels";
import type { OpportunityDetail, SubmissionDetail } from "@/lib/types";

const card = "rounded-xl border border-slate-200 bg-white p-5";
const label = "text-xs text-slate-500";
const input = "w-full rounded-lg border border-slate-300 px-2.5 py-2 text-sm";

export default function OpportunityDetailPage() {
  const params = useParams<{ id: string }>();
  const router = useRouter();
  const id = params.id;
  const [opp, setOpp] = useState<OpportunityDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [reviewNote, setReviewNote] = useState("");
  const [freeStatus, setFreeStatus] = useState("free");
  const [exchangeStatus, setExchangeStatus] = useState("no_exchange");
  const [automationPolicy, setAutomationPolicy] = useState("manual_only");
  const [submissionMethod, setSubmissionMethod] = useState("form");
  const [verifyNote, setVerifyNote] = useState("");
  const [blockReason, setBlockReason] = useState("MANUAL_BLOCK");
  const [blockNote, setBlockNote] = useState("");
  const [whiteNote, setWhiteNote] = useState("");

  const load = useCallback(async () => {
    if (!id) return;
    setLoading(true);
    setError(null);
    try {
      const res = await apiRequest<OpportunityDetail>(`/api/v1/opportunities/${id}`);
      setOpp(res);
      const knownFree = res.free_status === "free" || res.free_status === "unknown" ? res.free_status : "unknown";
      const knownExchange = res.exchange_status === "no_exchange" || res.exchange_status === "unknown" ? res.exchange_status : "unknown";
      const knownAutomation = ["allowed", "unknown", "manual_only"].includes(res.automation_policy) ? res.automation_policy : "manual_only";
      const knownMethod = ["form", "email", "editorial", "manual"].includes(res.submission_method ?? "") ? (res.submission_method as string) : "form";
      setFreeStatus(knownFree);
      setExchangeStatus(knownExchange);
      setAutomationPolicy(knownAutomation);
      setSubmissionMethod(knownMethod);
    } catch (err) {
      setError(err instanceof Error ? err.message : "加载失败");
    } finally {
      setLoading(false);
    }
  }, [id]);

  useEffect(() => {
    void load();
  }, [load]);

  async function runAction(path: string, body: unknown, successText: string) {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await apiRequest(`/api/v1/opportunities/${id}${path}`, { method: "POST", body, csrf: true });
      setNotice(successText);
      setReviewNote("");
      setVerifyNote("");
      setBlockNote("");
      setWhiteNote("");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "操作失败");
    } finally {
      setBusy(false);
    }
  }

  async function createDraft() {
    setBusy(true);
    setError(null);
    try {
      const res = await apiRequest<SubmissionDetail>("/api/v1/submissions", {
        method: "POST",
        body: { opportunity_id: id },
        csrf: true,
      });
      router.push(`/submissions/${res.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "创建申请草稿失败");
      setBusy(false);
    }
  }

  if (loading && !opp) {
    return <main className="mx-auto max-w-6xl px-4 py-8 text-sm text-slate-500">加载中…</main>;
  }
  if (!opp) {
    return (
      <main className="mx-auto max-w-6xl space-y-4 px-4 py-8">
        {error ? <div role="alert" className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{error}</div> : null}
        <Link href="/opportunities" className="text-sm text-blue-600 hover:underline">← 返回机会列表</Link>
      </main>
    );
  }

  const canApprove = opp.review_status !== "approved" && !opp.hard_block_reason && opp.page_status !== "blocked";

  return (
    <main className="mx-auto max-w-6xl space-y-5 px-4 py-8">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Link href="/opportunities" className="text-sm text-blue-600 hover:underline">← 返回机会列表</Link>
        <div className="flex gap-2">
          {opp.review_status === "approved" ? (
            <button type="button" disabled={busy} onClick={() => void createDraft()} className="rounded-lg bg-blue-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-blue-500 disabled:opacity-50">
              创建申请草稿
            </button>
          ) : null}
          <button type="button" disabled={busy} onClick={() => void load()} className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm">刷新</button>
        </div>
      </div>
      {error ? <div role="alert" className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{error}</div> : null}
      {notice ? <div role="status" className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-700">{notice}</div> : null}
      <section className={card}>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <p className={label}>{opp.domain}</p>
            <h2 className="mt-1 text-xl font-semibold text-slate-900">{opp.page_title || opp.normalized_url}</h2>
            <a href={opp.source_url} target="_blank" rel="noreferrer noopener" className="mt-1 block break-all text-sm text-blue-600 hover:underline">{opp.source_url}</a>
          </div>
          <div className="text-right">
            <p className="text-2xl font-bold text-slate-900">{opp.quality_score ?? "—"}</p>
            <p className="text-xs text-slate-500">质量评分</p>
            <span className="mt-1 inline-block rounded bg-slate-100 px-2 py-0.5 text-xs">{labelOf(REVIEW_STATUS_LABELS, opp.review_status)}</span>
          </div>
        </div>
        {opp.page_description ? <p className="mt-3 text-sm text-slate-600">{opp.page_description}</p> : null}
        <dl className="mt-4 grid gap-2 text-sm sm:grid-cols-2 lg:grid-cols-3">
          <div><dt className={label}>抓取状态</dt><dd>{labelOf(PAGE_STATUS_LABELS, opp.page_status)}</dd></div>
          <div><dt className={label}>机会类型</dt><dd>{labelOf(OPPORTUNITY_TYPE_LABELS, opp.opportunity_type)}</dd></div>
          <div><dt className={label}>发现来源</dt><dd>{opp.discovery_source}{opp.discovery_query ? `（${opp.discovery_query}）` : ""}</dd></div>
          <div><dt className={label}>免费状态</dt><dd>{labelOf(FREE_STATUS_LABELS, opp.free_status)}</dd></div>
          <div><dt className={label}>互链状态</dt><dd>{labelOf(EXCHANGE_STATUS_LABELS, opp.exchange_status)}</dd></div>
          <div><dt className={label}>自动化政策</dt><dd>{labelOf(AUTOMATION_POLICY_LABELS, opp.automation_policy)}</dd></div>
          <div><dt className={label}>申请方式</dt><dd>{opp.submission_method ?? "—"}</dd></div>
          <div><dt className={label}>发现时间</dt><dd>{formatDateTime(opp.discovered_at)}</dd></div>
          <div><dt className={label}>审核时间</dt><dd>{formatDateTime(opp.reviewed_at)}</dd></div>
        </dl>
        {opp.hard_block_reason ? (
          <div className="mt-4 rounded-lg border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-700">
            硬性拦截：{opp.hard_block_reason}。硬性拦截的机会不可批准、不可进入申请流程。
          </div>
        ) : null}
        {opp.risk_flags.length ? (
          <div className="mt-4 flex flex-wrap gap-1">
            {opp.risk_flags.map((flag) => (
              <span key={String(flag)} className="rounded bg-amber-100 px-2 py-0.5 text-xs text-amber-800">{String(flag)}</span>
            ))}
          </div>
        ) : null}
        {opp.review_note ? <p className="mt-3 text-sm text-slate-600">审核备注：{opp.review_note}</p> : null}
      </section>

      <section className={card}>
        <h3 className="font-semibold text-slate-900">人工审核</h3>
        <p className="mt-1 text-xs text-slate-500">写操作仅管理员/运营可用；每次操作都会写入审计日志。</p>
        <label className="mt-3 block text-sm">
          <span className="mb-1 block text-slate-600">审核说明（拒绝时必填）</span>
          <textarea value={reviewNote} onChange={(e) => setReviewNote(e.target.value)} rows={2} className={input} placeholder="记录判断依据" />
        </label>
        <div className="mt-3 flex flex-wrap gap-2">
          <button type="button" disabled={busy || !canApprove} onClick={() => void runAction("/approve", { note: reviewNote }, "已批准该机会")} className="rounded-lg bg-emerald-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-emerald-500 disabled:opacity-40">审核通过</button>
          <button type="button" disabled={busy} onClick={() => { if (!reviewNote.trim()) { setError("拒绝时必须填写审核说明"); return; } void runAction("/reject", { note: reviewNote }, "已拒绝该机会"); }} className="rounded-lg bg-red-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-red-500 disabled:opacity-40">拒绝</button>
          <button type="button" disabled={busy} onClick={() => void runAction("/needs-research", { note: reviewNote }, "已标记为需进一步调研")} className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm">需进一步调研</button>
        </div>
      </section>

      <section className={card}>
        <h3 className="font-semibold text-slate-900">人工核验（免费 / 互链 / 自动化政策 / 申请方式）</h3>
        <p className="mt-1 text-xs text-slate-500">只有确认「免费」「无需互链」「非禁止自动化」且填写申请方式后，申请才可能进入待批准。</p>
        <div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <label className="text-sm"><span className="mb-1 block text-slate-600">免费状态</span>
            <select value={freeStatus} onChange={(e) => setFreeStatus(e.target.value)} className={input}>
              <option value="free">免费</option><option value="unknown">未确认</option>
            </select></label>
          <label className="text-sm"><span className="mb-1 block text-slate-600">互链要求</span>
            <select value={exchangeStatus} onChange={(e) => setExchangeStatus(e.target.value)} className={input}>
              <option value="no_exchange">无需互链</option><option value="unknown">未确认</option>
            </select></label>
          <label className="text-sm"><span className="mb-1 block text-slate-600">自动化政策</span>
            <select value={automationPolicy} onChange={(e) => setAutomationPolicy(e.target.value)} className={input}>
              <option value="allowed">允许自动化辅助</option><option value="manual_only">仅人工</option><option value="unknown">未确认</option>
            </select></label>
          <label className="text-sm"><span className="mb-1 block text-slate-600">申请方式</span>
            <select value={submissionMethod} onChange={(e) => setSubmissionMethod(e.target.value)} className={input}>
              <option value="form">表单</option><option value="email">邮件</option><option value="editorial">编辑投稿</option><option value="manual">人工</option>
            </select></label>
        </div>
        <label className="mt-3 block text-sm">
          <span className="mb-1 block text-slate-600">核验说明（必填）</span>
          <textarea value={verifyNote} onChange={(e) => setVerifyNote(e.target.value)} rows={2} className={input} placeholder="例如：页面明确写明免费收录、无需互链" />
        </label>
        <button type="button" disabled={busy || opp.hard_block_reason !== null} onClick={() => { if (!verifyNote.trim()) { setError("核验说明不能为空"); return; } void runAction("/verify", { free_status: freeStatus, exchange_status: exchangeStatus, automation_policy: automationPolicy, submission_method: submissionMethod, note: verifyNote }, "已保存人工核验结果"); }} className="mt-3 rounded-lg bg-slate-900 px-3 py-1.5 text-sm font-medium text-white disabled:opacity-40">保存核验</button>
      </section>

      <section className={card}>
        <h3 className="font-semibold text-slate-900">域名规则</h3>
        <div className="mt-3 grid gap-4 md:grid-cols-2">
          <div className="rounded-lg border border-red-100 p-4">
            <p className="text-sm font-medium text-red-700">拉黑该域名（并拒绝本机会）</p>
            <label className="mt-2 block text-sm"><span className="mb-1 block text-slate-600">原因</span>
              <select value={blockReason} onChange={(e) => setBlockReason(e.target.value)} className={input}>
                {Object.entries(BLACKLIST_REASON_LABELS).map(([value, text]) => <option key={value} value={value}>{text}</option>)}
              </select></label>
            <input value={blockNote} onChange={(e) => setBlockNote(e.target.value)} placeholder="黑名单备注（可选）" className={`${input} mt-2`} />
            <button type="button" disabled={busy} onClick={() => void runAction("/block-domain", { reason_code: blockReason, reason_note: blockNote || null, note: reviewNote || null }, "已将域名加入黑名单")} className="mt-2 rounded-lg bg-red-600 px-3 py-1.5 text-sm font-medium text-white disabled:opacity-40">加入黑名单</button>
          </div>
          <div className="rounded-lg border border-emerald-100 p-4">
            <p className="text-sm font-medium text-emerald-700">加入白名单</p>
            <p className="mt-1 text-xs text-slate-500">白名单仅作人工标记，不会绕过硬性规则与黑名单。</p>
            <input value={whiteNote} onChange={(e) => setWhiteNote(e.target.value)} placeholder="白名单备注（可选）" className={`${input} mt-2`} />
            <button type="button" disabled={busy} onClick={() => void runAction("/whitelist-domain", { reason_note: whiteNote || null }, "已将域名加入白名单")} className="mt-2 rounded-lg border border-emerald-300 bg-white px-3 py-1.5 text-sm text-emerald-700 disabled:opacity-40">加入白名单</button>
          </div>
        </div>
      </section>

      <section className={card}>
        <h3 className="font-semibold text-slate-900">来源与评估记录</h3>
        <div className="mt-3 grid gap-5 lg:grid-cols-2">
          <div>
            <p className="text-sm font-medium text-slate-700">发现来源</p>
            <ul className="mt-2 space-y-2 text-xs text-slate-600">
              {opp.discoveries.map((item, idx) => (
                <li key={`${item.run_id}-${idx}`} className="rounded border border-slate-100 p-2">
                  <p>Provider：{item.provider}{item.query ? `／关键词：${item.query}` : ""}</p>
                  <p className="break-all">{item.normalized_url}</p>
                  <p>发现时间：{formatDateTime(item.started_at)}{item.is_new ? "（首次发现）" : "（重复命中）"}</p>
                </li>
              ))}
              {!opp.discoveries.length ? <li>暂无发现记录</li> : null}
            </ul>
          </div>
          <div>
            <p className="text-sm font-medium text-slate-700">AI / 规则评估</p>
            <ul className="mt-2 space-y-2 text-xs text-slate-600">
              {opp.evaluations.map((ev) => (
                <li key={ev.id} className="rounded border border-slate-100 p-2">
                  <p>状态：{ev.status}；Provider：{ev.provider}；模型：{ev.model ?? "—"}；版本：{ev.prompt_version}</p>
                  <p>置信度：{ev.confidence ?? "—"}；时间：{formatDateTime(ev.created_at)}</p>
                  {ev.suggestions && Object.keys(ev.suggestions).length ? (
                    <pre className="mt-1 max-h-48 overflow-auto whitespace-pre-wrap break-all rounded bg-slate-50 p-2">{JSON.stringify(ev.suggestions, null, 2)}</pre>
                  ) : null}
                </li>
              ))}
              {!opp.evaluations.length ? <li>暂无评估记录</li> : null}
            </ul>
          </div>
          <div className="lg:col-span-2">
            <p className="text-sm font-medium text-slate-700">页面快照</p>
            <ul className="mt-2 space-y-2 text-xs text-slate-600">
              {opp.snapshots.map((snap) => (
                <li key={snap.id} className="rounded border border-slate-100 p-2">
                  <p>抓取状态：{snap.fetch_status}；HTTP：{snap.http_status ?? "—"}；时间：{formatDateTime(snap.fetched_at)}</p>
                  <p className="break-all">{snap.final_url || snap.url}</p>
                  {snap.title ? <p>标题：{snap.title}</p> : null}
                </li>
              ))}
              {!opp.snapshots.length ? <li>暂无页面快照（机会可能还未评估，或抓取未成功）</li> : null}
            </ul>
          </div>
          <div className="lg:col-span-2">
            <p className="text-sm font-medium text-slate-700">评分明细 / 来源证据</p>
            <pre className="mt-2 max-h-64 overflow-auto whitespace-pre-wrap break-all rounded bg-slate-50 p-3 text-xs text-slate-600">{JSON.stringify({ score_breakdown: opp.score_breakdown, source_evidence: opp.source_evidence }, null, 2)}</pre>
          </div>
        </div>
      </section>
    </main>
  );
}
