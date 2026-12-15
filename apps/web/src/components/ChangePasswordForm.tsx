"use client";

import { useState } from "react";
import { apiRequest, ApiRequestError } from "@/lib/client-api";
import { validatePasswordStrength } from "@/lib/validation";

export default function ChangePasswordForm() {
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [message, setMessage] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setMessage(null);
    if (newPassword !== confirmPassword) {
      setMessage({ kind: "error", text: "两次输入的新密码不一致。" });
      return;
    }
    const issues = validatePasswordStrength(newPassword);
    if (issues.length > 0) {
      setMessage({ kind: "error", text: issues.join("；") });
      return;
    }
    setSubmitting(true);
    try {
      await apiRequest("/api/v1/auth/change-password", {
        method: "POST",
        csrf: true,
        body: { current_password: currentPassword, new_password: newPassword },
      });
      setCurrentPassword("");
      setNewPassword("");
      setConfirmPassword("");
      setMessage({ kind: "ok", text: "密码已修改，其他设备上的会话已全部失效。" });
    } catch (err) {
      if (err instanceof ApiRequestError) {
        if (err.code === "INVALID_CURRENT_PASSWORD") setMessage({ kind: "error", text: "当前密码不正确。" });
        else if (err.code === "PASSWORD_REUSED") setMessage({ kind: "error", text: "新密码不能与当前密码相同。" });
        else if (err.code === "WEAK_PASSWORD") setMessage({ kind: "error", text: err.message || "新密码强度不足。" });
        else setMessage({ kind: "error", text: err.message || "修改失败，请稍后再试。" });
      } else {
        setMessage({ kind: "error", text: "无法连接服务器，请稍后再试。" });
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <form onSubmit={onSubmit} className="space-y-4">
      <div>
        <label htmlFor="current_password" className="mb-1 block text-sm font-medium text-slate-700">当前密码</label>
        <input id="current_password" type="password" autoComplete="current-password" required value={currentPassword} onChange={(e) => setCurrentPassword(e.target.value)} className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm outline-none focus:border-slate-500 focus:ring-2 focus:ring-slate-200" />
      </div>
      <div>
        <label htmlFor="new_password" className="mb-1 block text-sm font-medium text-slate-700">新密码</label>
        <input id="new_password" type="password" autoComplete="new-password" required value={newPassword} onChange={(e) => setNewPassword(e.target.value)} className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm outline-none focus:border-slate-500 focus:ring-2 focus:ring-slate-200" />
        <p className="mt-1 text-xs text-slate-500">至少 12 位，需同时包含大小写字母、数字和特殊符号。</p>
      </div>
      <div>
        <label htmlFor="confirm_password" className="mb-1 block text-sm font-medium text-slate-700">确认新密码</label>
        <input id="confirm_password" type="password" autoComplete="new-password" required value={confirmPassword} onChange={(e) => setConfirmPassword(e.target.value)} className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm outline-none focus:border-slate-500 focus:ring-2 focus:ring-slate-200" />
      </div>
      {message ? (
        <p role={message.kind === "error" ? "alert" : "status"} className={message.kind === "error" ? "rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700" : "rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-700"}>{message.text}</p>
      ) : null}
      <button type="submit" disabled={submitting} className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800 disabled:opacity-60">
        {submitting ? "提交中…" : "修改密码"}
      </button>
    </form>
  );
}
