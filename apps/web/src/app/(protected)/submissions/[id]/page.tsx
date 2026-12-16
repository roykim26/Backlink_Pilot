"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useCallback, useEffect, useState } from "react";
import { apiRequest } from "@/lib/client-api";
import {
  RESPONSE_STATUS_LABELS,
  SUBMISSION_METHOD_LABELS,
  SUBMISSION_STATUS_LABELS,
  formatDateTime,
  labelOf,
} from "@/lib/labels";
import type { SubmissionDetail } from "@/lib/types";

const card = "rounded-xl border border-slate-200 bg-white p-5";
const input = "w-full rounded-lg border border-slate-300 px-2.5 py-2 text-sm";
const label = "mb-1 block text-slate-600";

function toDateTimeInput(value: string | null): string {
  if (!value) return "";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return "";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function fromDateTimeInput(value: string): string | null {
  if (!value.trim()) return null;
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return null;
  return d.toISOString();
}

export default function SubmissionDetailPage() {
  const params = useParams<{ id: string }>();
  const id = params.id;
  const [detail, setDetail] = useState<SubmissionDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [subject, setSubject] = useState("");
  const [messageBody, setMessageBody] = useState("");
  const [method, setMethod] = useState("form_manual");
  const [targetUrl, setTargetUrl] = useState("");
  const [contactName, setContactName] = useState("");
  const [contactEmail, setContactEmail] = useState("");
  const [followUpAt, setFollowUpAt] = useState("");
  const [changeNote, setChangeNote] = useState("");
  const [contentReviewed, setContentReviewed] = useState(false);
  const [targetVerified, setTargetVerified] = useState(false);
  const [freeVerifiedConfirmed, setFreeVerifiedConfirmed] = useState(false);
  const [noExchangeVerifiedConfirmed, setNoExchangeVerifiedConfirmed] = useState(false);
  const [manualMethodConfirmed, setManualMethodConfirmed] = useState(false);
  const [readyNote, setReadyNote] = useState("");
  const [confirmRules, setConfirmRules] = useState(false);
  const [operatorConfirmed, setOperatorConfirmed] = useState(false);
  const [evidenceText, setEvidenceText] = useState("");
  const [executionNote, setExecutionNote] = useState("");
  const [submittedAt, setSubmittedAt] = useState("");
  const [responseStatus, setResponseStatus] = useState("replied");
  const [responseNote, setResponseNote] = useState("");
  const [responseFollowUp, setResponseFollowUp] = useState("");

  const applyDetail = useCallback((res: SubmissionDetail) => {
    setDetail(res);
    setSubject(res.subject ?? "");
    setMessageBody(res.message_body ?? "");
    setMethod(res.submission_method);
    setTargetUrl(res.target_submission_url ?? "");
    setContactName(res.contact_name ?? "");
    setContactEmail(res.contact_email ?? "");
    setFollowUpAt(toDateTimeInput(res.follow_up_at));
  }, []);

  const load = useCallback(async () => {
    if (!id) return;
    setLoading(true);
    setError(null);
    try {
      const res = await apiRequest<SubmissionDetail>(`/api/v1/submissions/${id}`);
      applyDetail(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "加载失败");
    } finally {
      setLoading(false);
    }
  }, [id, applyDetail]);

  useEffect(() => {
    void load();
  }, [load]);

  async function post(path: string, body: unknown, successText: string) {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const res = await apiRequest<SubmissionDetail>(`/api/v1/submissions/${id}${path}`, { method: "POST", body, csrf: true });
      applyDetail(res);
      setNotice(successText);
      return true;
    } catch (err) {
      setError(err instanceof Error ? err.message : "操作失败");
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function saveDraft(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const body: Record<string, unknown> = {
        subject: subject.trim(),
        message_body: messageBody.trim(),
        submission_method: method,
        target_submission_url: targetUrl.trim() || null,
        contact_name: contactName.trim() || null,
        contact_email: contactEmail.trim() || null,
        follow_up_at: fromDateTimeInput(followUpAt),
      };
      if (changeNote.trim()) body.change_note = changeNote.trim();
      const res = await apiRequest<SubmissionDetail>(`/api/v1/submissions/${id}`, { method: "PATCH", body, csrf: true });
      applyDetail(res);
      setChangeNote("");
      setNotice("草稿已保存，已生成新修订版本");
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败");
    } finally {
      setBusy(false);
    }
  }

  if (loading && !detail) {
    return <main className="mx-auto max-w-6xl px-4 py-8 text-sm text-slate-500">加载中…</main>;
  }
  if (!detail) {
    return (
      <main className="mx-auto max-w-6xl space-y-4 px-4 py-8">
        {error ? <div role="alert" className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{error}</div> : null}
        <Link href="/submissions" className="text-sm text-blue-600 hover:underline">← 返回申请列表</Link>
      </main>
    );
  }

  const editable = detail.submission_status === "draft" || detail.submission_status === "ready";
  const isApproved = Boolean(detail.approved_at && detail.approved_by);
  const canRecordResponse = ["submitted", "pending", "accepted", "rejected"].includes(detail.submission_status);
  const formFields = Array.isArray(detail.form_fields) ? detail.form_fields : [];

  return (
    <main className="mx-auto max-w-6xl space-y-5 px-4 py-8">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <Link href="/submissions" className="text-sm text-blue-600 hover:underline">← 返回申请列表</Link>
        <button type="button" disabled={busy} onClick={() => void load()} className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm">刷新</button>
      </div>
      {error ? <div role="alert" className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{error}</div> : null}
      {notice ? <div role="status" className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-700">{notice}</div> : null}
      <section className={card}>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <p className="text-xs text-slate-500">{detail.domain} · {labelOf(SUBMISSION_STATUS_LABELS, detail.submission_status)}</p>
            <h2 className="mt-1 text-xl font-semibold text-slate-900">{detail.subject || "（未填写主题）"}</h2>
            <Link href={`/opportunities/${detail.opportunity_id}`} className="mt-1 block break-all text-sm text-blue-600 hover:underline">
              {detail.opportunity.page_title || detail.opportunity_url}
            </Link>
          </div>
          <div className="text-right text-xs text-slate-500">
            <p>模板版本：{detail.template_version ?? "—"}</p>
            <p>模型版本：{detail.model_version ?? "—"}</p>
            <p>语言：{detail.language}</p>
          </div>
        </div>
        <dl className="mt-4 grid gap-2 text-sm sm:grid-cols-2 lg:grid-cols-4">
          <div><dt className="text-xs text-slate-500">提交方式</dt><dd>{labelOf(SUBMISSION_METHOD_LABELS, detail.submission_method)}</dd></div>
          <div><dt className="text-xs text-slate-500">批准时间</dt><dd>{formatDateTime(detail.approved_at)}</dd></div>
          <div><dt className="text-xs text-slate-500">提交时间</dt><dd>{formatDateTime(detail.submitted_at)}</dd></div>
          <div><dt className="text-xs text-slate-500">第三方反馈</dt><dd>{labelOf(RESPONSE_STATUS_LABELS, detail.response_status)}</dd></div>
        </dl>
        {detail.approved_at && detail.submission_status === "ready" ? (
          <div className="mt-3 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-800">
            该申请已由人工批准。请人工到目标网站完成提交，再在下方「记录人工提交」填写证据。
          </div>
        ) : null}
      </section>

      {editable ? (
        <form onSubmit={saveDraft} className={card}>
          <h3 className="font-semibold text-slate-900">编辑申请草稿（仅人工）</h3>
          {detail.submission_status === "ready" ? (
            <p className="mt-1 text-xs text-amber-700">注意：保存修改会把申请退回草稿，并清除已批准状态，需要重新确认与批准。</p>
          ) : null}
          <div className="mt-3 space-y-3">
            <label className="block text-sm"><span className={label}>主题</span>
              <input value={subject} onChange={(e) => setSubject(e.target.value)} className={input} /></label>
            <label className="block text-sm"><span className={label}>正文（可基于模板改写）</span>
              <textarea value={messageBody} onChange={(e) => setMessageBody(e.target.value)} rows={10} className={input} /></label>
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              <label className="text-sm"><span className={label}>提交方式</span>
                <select value={method} onChange={(e) => setMethod(e.target.value)} className={input}>
                  <option value="form_manual">人工填写表单</option>
                  <option value="email_manual">人工发送邮件</option>
                  <option value="editorial_manual">人工编辑投稿</option>
                </select></label>
              <label className="text-sm"><span className={label}>目标提交入口 URL</span>
                <input value={targetUrl} onChange={(e) => setTargetUrl(e.target.value)} placeholder="https://..." className={input} /></label>
              <label className="text-sm"><span className={label}>跟进时间</span>
                <input type="datetime-local" value={followUpAt} onChange={(e) => setFollowUpAt(e.target.value)} className={input} /></label>
              <label className="text-sm"><span className={label}>联系人姓名（可选）</span>
                <input value={contactName} onChange={(e) => setContactName(e.target.value)} className={input} /></label>
              <label className="text-sm"><span className={label}>联系人邮箱（可选）</span>
                <input value={contactEmail} onChange={(e) => setContactEmail(e.target.value)} className={input} /></label>
              <label className="text-sm"><span className={label}>修改说明（写入修订记录）</span>
                <input value={changeNote} onChange={(e) => setChangeNote(e.target.value)} placeholder="如：改写开头自我介绍" className={input} /></label>
            </div>
          </div>
          <button type="submit" disabled={busy} className="mt-3 rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white disabled:opacity-50">保存草稿</button>
          {formFields.length ? (
            <div className="mt-4">
              <p className="text-sm font-medium text-slate-700">表单字段准备（目标网站表单需要填写的内容）</p>
              <ul className="mt-2 space-y-1 text-xs text-slate-600">
                {formFields.map((f, idx) => (
                  <li key={`${String(f.key ?? idx)}-${idx}`} className="rounded border border-slate-100 p-2">
                    <span className="font-medium">{String(f.label ?? f.key ?? "字段")}</span>：{f.value ? String(f.value) : "（需人工填写）"}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </form>
      ) : null}

      {detail.submission_status === "draft" ? (
        <section className={card}>
          <h3 className="font-semibold text-slate-900">提交待批准（门禁检查）</h3>
          <p className="mt-1 text-xs text-slate-500">必须同时满足：机会已人工批准、非硬拦/非黑名单、免费、无需互链、允许当前人工提交方式，且每项政策都已在机会页完成「人工政策核验」（含核验人、时间、证据 URL 与说明）；目标入口/主题/正文齐全。机器推断与通用勾选不能替代人工政策核验。</p>
          <div className="mt-3 rounded-lg border border-slate-100 bg-slate-50 p-3 text-xs text-slate-600">
            <p className="font-medium text-slate-700">机会政策人工核验状态</p>
            <ul className="mt-1 space-y-1">
              {([
                ["free_status", "已核实免费"],
                ["exchange_status", "已核实无需互链"],
                ["automation_policy", "已核实非禁止自动化"],
                ["submission_method", "已核实当前人工提交方式"],
              ] as const).map(([key, text]) => {
                const record = detail.opportunity.policy_verification?.[key];
                return (
                  <li key={key}>
                    {text}：
                    {record ? (
                      <span className="text-emerald-700">已核验（{record.value}，{formatDateTime(record.verified_at)}，<a href={record.evidence_url} target="_blank" rel="noreferrer noopener" className="text-blue-600 hover:underline">查看证据</a>）</span>
                    ) : (
                      <span className="text-amber-700">未核验</span>
                    )}
                  </li>
                );
              })}
            </ul>
            <Link href={`/opportunities/${detail.opportunity_id}`} className="mt-2 inline-block text-blue-600 hover:underline">前往机会页补充人工政策核验 →</Link>
          </div>
          <div className="mt-3 space-y-2 text-sm">
            <label className="flex items-center gap-2"><input type="checkbox" checked={contentReviewed} onChange={(e) => setContentReviewed(e.target.checked)} />我已人工核对申请内容真实、准确，未虚构 ShikakuCheck 功能或评价</label>
            <label className="flex items-center gap-2"><input type="checkbox" checked={targetVerified} onChange={(e) => setTargetVerified(e.target.checked)} />我已人工核验目标网站入口与提交方式</label>
            <label className="flex items-center gap-2"><input type="checkbox" checked={freeVerifiedConfirmed} onChange={(e) => setFreeVerifiedConfirmed(e.target.checked)} />我已独立确认该机会「免费」状态有人工核验记录与证据 URL</label>
            <label className="flex items-center gap-2"><input type="checkbox" checked={noExchangeVerifiedConfirmed} onChange={(e) => setNoExchangeVerifiedConfirmed(e.target.checked)} />我已独立确认该机会「无需互链」有人工核验记录与证据 URL</label>
            <label className="flex items-center gap-2"><input type="checkbox" checked={manualMethodConfirmed} onChange={(e) => setManualMethodConfirmed(e.target.checked)} />我已独立确认目标网站允许当前人工提交方式（非 API 自动提交、非禁止自动化）</label>
          </div>
          <label className="mt-3 block text-sm"><span className={label}>说明（可选）</span>
            <input value={readyNote} onChange={(e) => setReadyNote(e.target.value)} className={input} /></label>
          <button type="button" disabled={busy} onClick={() => void post("/ready", { content_reviewed: contentReviewed, target_entry_verified: targetVerified, free_verified_confirmed: freeVerifiedConfirmed, no_exchange_verified_confirmed: noExchangeVerifiedConfirmed, manual_method_confirmed: manualMethodConfirmed, note: readyNote || null }, "已提交待批准")} className="mt-3 rounded-lg bg-blue-600 px-4 py-2 text-sm font-medium text-white disabled:opacity-50">提交待批准</button>
        </section>
      ) : null}

      {detail.submission_status === "ready" && !isApproved ? (
        <section className={card}>
          <h3 className="font-semibold text-slate-900">人工批准</h3>
          <p className="mt-1 text-xs text-slate-500">批准只表示允许人工去目标网站提交，系统仍不会自动提交。</p>
          <label className="mt-3 flex items-center gap-2 text-sm"><input type="checkbox" checked={confirmRules} onChange={(e) => setConfirmRules(e.target.checked)} />我已再次确认目标网站不接受付费站点、不要求链接交换，且本次为免费外链</label>
          <button type="button" disabled={busy} onClick={() => void post("/approve", { confirm_rules: confirmRules, note: readyNote || null }, "申请已人工批准")} className="mt-3 rounded-lg bg-emerald-600 px-4 py-2 text-sm font-medium text-white disabled:opacity-50">批准申请</button>
        </section>
      ) : null}

      {detail.submission_status === "ready" && isApproved ? (
        <section className={card}>
          <h3 className="font-semibold text-slate-900">记录人工提交</h3>
          <p className="mt-1 text-xs text-slate-500">请先在目标网站人工完成提交（发送邮件/填写表单），然后在此登记证据。系统不会代你发送或提交。</p>
          <label className="mt-3 flex items-center gap-2 text-sm"><input type="checkbox" checked={operatorConfirmed} onChange={(e) => setOperatorConfirmed(e.target.checked)} />我确认已由人工在目标网站完成提交</label>
          <div className="mt-3 grid gap-3 sm:grid-cols-2">
            <label className="text-sm"><span className={label}>提交时间（可选，默认当前时间）</span>
              <input type="datetime-local" value={submittedAt} onChange={(e) => setSubmittedAt(e.target.value)} className={input} /></label>
            <label className="text-sm"><span className={label}>执行说明（证据 URL 或本字段至少填一项）</span>
              <input value={executionNote} onChange={(e) => setExecutionNote(e.target.value)} placeholder="如：已通过联系表单提交，收到编号 #123" className={input} /></label>
          </div>
          <label className="mt-3 block text-sm"><span className={label}>提交证据 URL（每行一个）</span>
            <textarea value={evidenceText} onChange={(e) => setEvidenceText(e.target.value)} rows={3} placeholder="https://..." className={input} /></label>
          <button type="button" disabled={busy} onClick={() => void post("/mark-submitted", { operator_confirmed: operatorConfirmed, submitted_at: fromDateTimeInput(submittedAt), evidence_urls: evidenceText.split(/\r?\n/).map((s) => s.trim()).filter(Boolean), execution_note: executionNote.trim() || null }, "已记录人工提交")} className="mt-3 rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white disabled:opacity-50">标记已提交</button>
        </section>
      ) : null}

      {canRecordResponse ? (
        <section className={card}>
          <h3 className="font-semibold text-slate-900">记录第三方反馈</h3>
          <div className="mt-3 grid gap-3 sm:grid-cols-2">
            <label className="text-sm"><span className={label}>反馈结果</span>
              <select value={responseStatus} onChange={(e) => setResponseStatus(e.target.value)} className={input}>
                <option value="replied">已回复（进入待反馈）</option>
                <option value="needs_info">需补充信息（进入待反馈）</option>
                <option value="accepted">已接受</option>
                <option value="rejected">已拒绝</option>
              </select></label>
            <label className="text-sm"><span className={label}>下次跟进时间（可选）</span>
              <input type="datetime-local" value={responseFollowUp} onChange={(e) => setResponseFollowUp(e.target.value)} className={input} /></label>
          </div>
          <label className="mt-3 block text-sm"><span className={label}>反馈说明（必填）</span>
            <textarea value={responseNote} onChange={(e) => setResponseNote(e.target.value)} rows={3} className={input} placeholder="记录对方回复内容、要求或拒绝原因" /></label>
          <button type="button" disabled={busy} onClick={() => { if (!responseNote.trim()) { setError("反馈说明不能为空"); return; } void post("/record-response", { response_status: responseStatus, response_note: responseNote.trim(), follow_up_at: fromDateTimeInput(responseFollowUp) }, "已记录第三方反馈"); }} className="mt-3 rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white disabled:opacity-50">保存反馈</button>
        </section>
      ) : null}

      {detail.submitted_at || detail.evidence_urls.length || detail.execution_note ? (
        <section className={card}>
          <h3 className="font-semibold text-slate-900">提交证据</h3>
          <p className="mt-2 text-sm text-slate-600">提交时间：{formatDateTime(detail.submitted_at)}</p>
          {detail.execution_note ? <p className="mt-1 text-sm text-slate-600">执行说明：{detail.execution_note}</p> : null}
          {detail.evidence_urls.length ? (
            <ul className="mt-2 list-disc space-y-1 pl-5 text-sm">
              {detail.evidence_urls.map((url, idx) => (
                <li key={idx}><a href={String(url)} target="_blank" rel="noreferrer noopener" className="break-all text-blue-600 hover:underline">{String(url)}</a></li>
              ))}
            </ul>
          ) : null}
        </section>
      ) : null}

      {detail.response_note || detail.follow_up_at ? (
        <section className={card}>
          <h3 className="font-semibold text-slate-900">反馈与跟进</h3>
          <p className="mt-2 text-sm text-slate-600">反馈状态：{labelOf(RESPONSE_STATUS_LABELS, detail.response_status)}</p>
          {detail.response_note ? <p className="mt-1 whitespace-pre-wrap text-sm text-slate-600">反馈说明：{detail.response_note}</p> : null}
          <p className="mt-1 text-sm text-slate-600">下次跟进：{formatDateTime(detail.follow_up_at)}</p>
        </section>
      ) : null}

      {formFields.length && !editable ? (
        <section className={card}>
          <h3 className="font-semibold text-slate-900">表单字段准备</h3>
          <ul className="mt-2 space-y-1 text-xs text-slate-600">
            {formFields.map((f, idx) => (
              <li key={`${String(f.key ?? idx)}-${idx}`} className="rounded border border-slate-100 p-2">
                <span className="font-medium">{String(f.label ?? f.key ?? "字段")}</span>：{f.value ? String(f.value) : "（需人工填写）"}
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      <section className={card}>
        <h3 className="font-semibold text-slate-900">修订历史</h3>
        <ul className="mt-3 space-y-2 text-xs text-slate-600">
          {detail.revisions.map((rev) => (
            <li key={rev.id} className="rounded border border-slate-100 p-2">
              <p className="font-medium text-slate-700">v{rev.version} · {formatDateTime(rev.created_at)}</p>
              <p>主题：{rev.subject || "—"}</p>
              <p>说明：{rev.change_note || "—"}</p>
            </li>
          ))}
          {!detail.revisions.length ? <li>暂无修订记录</li> : null}
        </ul>
      </section>
    </main>
  );
}
