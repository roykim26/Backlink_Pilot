"use client";

import { useCallback, useEffect, useState } from "react";
import { apiRequest } from "@/lib/client-api";
import { BLACKLIST_REASON_LABELS, buildQuery, formatDateTime, labelOf } from "@/lib/labels";
import type { BlacklistDomain, DomainListResponse, WhitelistDomain } from "@/lib/types";

const card = "rounded-xl border border-slate-200 bg-white p-5";
const input = "w-full rounded-lg border border-slate-300 px-2.5 py-2 text-sm";
const label = "mb-1 block text-slate-600";

function toIso(value: string): string | null {
  if (!value.trim()) return null;
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? null : d.toISOString();
}

export default function DomainsPage() {
  const [blacklist, setBlacklist] = useState<BlacklistDomain[]>([]);
  const [whitelist, setWhitelist] = useState<WhitelistDomain[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [appliedQ, setAppliedQ] = useState("");
  const [blockDomain, setBlockDomain] = useState("");
  const [blockReason, setBlockReason] = useState("MANUAL_BLOCK");
  const [blockNote, setBlockNote] = useState("");
  const [blockExpires, setBlockExpires] = useState("");
  const [whiteDomain, setWhiteDomain] = useState("");
  const [whiteReason, setWhiteReason] = useState("");
  const [whiteNote, setWhiteNote] = useState("");
  const [whiteExpires, setWhiteExpires] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const query = buildQuery({ page: 1, page_size: 100, q: appliedQ });
      const [b, w] = await Promise.all([
        apiRequest<DomainListResponse<BlacklistDomain>>(`/api/v1/blacklist-domains${query}`),
        apiRequest<DomainListResponse<WhitelistDomain>>(`/api/v1/whitelist-domains${query}`),
      ]);
      setBlacklist(b.items);
      setWhitelist(w.items);
    } catch (err) {
      setError(err instanceof Error ? err.message : "加载失败");
    } finally {
      setLoading(false);
    }
  }, [appliedQ]);

  useEffect(() => {
    void load();
  }, [load]);

  async function addBlacklist(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await apiRequest("/api/v1/blacklist-domains", {
        method: "POST",
        body: { domain: blockDomain.trim(), reason_code: blockReason, reason_note: blockNote.trim() || null, expires_at: toIso(blockExpires) },
        csrf: true,
      });
      setBlockDomain("");
      setBlockNote("");
      setBlockExpires("");
      setNotice("已加入黑名单");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "操作失败");
    } finally {
      setBusy(false);
    }
  }

  async function addWhitelist(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await apiRequest("/api/v1/whitelist-domains", {
        method: "POST",
        body: { domain: whiteDomain.trim(), reason_code: whiteReason.trim() || null, reason_note: whiteNote.trim() || null, expires_at: toIso(whiteExpires) },
        csrf: true,
      });
      setWhiteDomain("");
      setWhiteReason("");
      setWhiteNote("");
      setWhiteExpires("");
      setNotice("已加入白名单");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "操作失败");
    } finally {
      setBusy(false);
    }
  }

  async function removeEntry(kind: "blacklist" | "whitelist", entryId: string) {
    const path = kind === "blacklist" ? `/api/v1/blacklist-domains/${entryId}` : `/api/v1/whitelist-domains/${entryId}`;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      await apiRequest(path, { method: "DELETE", csrf: true });
      setNotice(kind === "blacklist" ? "已移出黑名单" : "已移出白名单");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "操作失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="mx-auto max-w-6xl space-y-5 px-4 py-8">
      <div>
        <h2 className="text-xl font-semibold text-slate-900">域名规则</h2>
        <p className="mt-1 text-sm text-slate-500">黑名单域名会被拒绝并阻止进入申请流程；白名单仅作为人工标记，不会绕过硬性规则与黑名单。</p>
      </div>
      {error ? <div role="alert" className="rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{error}</div> : null}
      {notice ? <div role="status" className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-700">{notice}</div> : null}
      <form onSubmit={(e) => { e.preventDefault(); setAppliedQ(q); }} className="flex flex-wrap items-end gap-3 rounded-xl border border-slate-200 bg-white p-4">
        <label className="text-sm"><span className={label}>搜索域名</span>
          <input value={q} onChange={(e) => setQ(e.target.value)} className={input} /></label>
        <button type="submit" className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white">查询</button>
      </form>
      <section className={card}>
        <h3 className="font-semibold text-red-700">黑名单（{blacklist.length}）</h3>
        <form onSubmit={addBlacklist} className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <label className="text-sm"><span className={label}>域名</span>
            <input value={blockDomain} onChange={(e) => setBlockDomain(e.target.value)} placeholder="example.com" className={input} required /></label>
          <label className="text-sm"><span className={label}>原因</span>
            <select value={blockReason} onChange={(e) => setBlockReason(e.target.value)} className={input}>
              {Object.entries(BLACKLIST_REASON_LABELS).map(([value, text]) => <option key={value} value={value}>{text}</option>)}
            </select></label>
          <label className="text-sm"><span className={label}>备注</span>
            <input value={blockNote} onChange={(e) => setBlockNote(e.target.value)} className={input} /></label>
          <label className="text-sm"><span className={label}>过期时间（可选）</span>
            <input type="datetime-local" value={blockExpires} onChange={(e) => setBlockExpires(e.target.value)} className={input} /></label>
          <div className="flex items-end"><button type="submit" disabled={busy} className="rounded-lg bg-red-600 px-4 py-2 text-sm font-medium text-white disabled:opacity-50">加入黑名单</button></div>
        </form>
        <div className="mt-4 overflow-x-auto">
          <table className="min-w-full text-left text-sm">
            <thead className="bg-slate-50 text-xs text-slate-500"><tr><th className="px-3 py-2">域名</th><th className="px-3 py-2">原因</th><th className="px-3 py-2">备注</th><th className="px-3 py-2">加入/过期</th><th className="px-3 py-2">操作</th></tr></thead>
            <tbody>
              {blacklist.map((entry) => (
                <tr key={entry.id} className="border-t border-slate-100">
                  <td className="px-3 py-2 font-medium text-slate-900">{entry.domain}</td>
                  <td className="px-3 py-2">{labelOf(BLACKLIST_REASON_LABELS, entry.reason_code)}</td>
                  <td className="px-3 py-2 text-xs text-slate-500">{entry.reason_note ?? "—"}</td>
                  <td className="px-3 py-2 text-xs text-slate-500">{formatDateTime(entry.created_at)}<br />过期：{formatDateTime(entry.expires_at)}</td>
                  <td className="px-3 py-2"><button type="button" disabled={busy} onClick={() => void removeEntry("blacklist", entry.id)} className="text-xs text-red-600 hover:underline disabled:opacity-50">移出</button></td>
                </tr>
              ))}
              {!loading && !blacklist.length ? <tr><td colSpan={5} className="px-3 py-6 text-center text-sm text-slate-500">暂无黑名单</td></tr> : null}
            </tbody>
          </table>
        </div>
      </section>
      <section className={card}>
        <h3 className="font-semibold text-emerald-700">白名单（{whitelist.length}）</h3>
        <form onSubmit={addWhitelist} className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <label className="text-sm"><span className={label}>域名</span>
            <input value={whiteDomain} onChange={(e) => setWhiteDomain(e.target.value)} placeholder="example.com" className={input} required /></label>
          <label className="text-sm"><span className={label}>原因代码（可选）</span>
            <input value={whiteReason} onChange={(e) => setWhiteReason(e.target.value)} className={input} /></label>
          <label className="text-sm"><span className={label}>备注</span>
            <input value={whiteNote} onChange={(e) => setWhiteNote(e.target.value)} className={input} /></label>
          <label className="text-sm"><span className={label}>过期时间（可选）</span>
            <input type="datetime-local" value={whiteExpires} onChange={(e) => setWhiteExpires(e.target.value)} className={input} /></label>
          <div className="flex items-end"><button type="submit" disabled={busy} className="rounded-lg border border-emerald-300 bg-white px-4 py-2 text-sm font-medium text-emerald-700 disabled:opacity-50">加入白名单</button></div>
        </form>
        <div className="mt-4 overflow-x-auto">
          <table className="min-w-full text-left text-sm">
            <thead className="bg-slate-50 text-xs text-slate-500"><tr><th className="px-3 py-2">域名</th><th className="px-3 py-2">原因</th><th className="px-3 py-2">备注</th><th className="px-3 py-2">加入/过期</th><th className="px-3 py-2">操作</th></tr></thead>
            <tbody>
              {whitelist.map((entry) => (
                <tr key={entry.id} className="border-t border-slate-100">
                  <td className="px-3 py-2 font-medium text-slate-900">{entry.domain}</td>
                  <td className="px-3 py-2">{entry.reason_code ?? "—"}</td>
                  <td className="px-3 py-2 text-xs text-slate-500">{entry.reason_note ?? "—"}</td>
                  <td className="px-3 py-2 text-xs text-slate-500">{formatDateTime(entry.created_at)}<br />过期：{formatDateTime(entry.expires_at)}</td>
                  <td className="px-3 py-2"><button type="button" disabled={busy} onClick={() => void removeEntry("whitelist", entry.id)} className="text-xs text-red-600 hover:underline disabled:opacity-50">移出</button></td>
                </tr>
              ))}
              {!loading && !whitelist.length ? <tr><td colSpan={5} className="px-3 py-6 text-center text-sm text-slate-500">暂无白名单</td></tr> : null}
            </tbody>
          </table>
        </div>
      </section>
    </main>
  );
}
