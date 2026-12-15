export const REVIEW_STATUS_LABELS: Record<string, string> = {
  pending: "待审核",
  approved: "已通过",
  rejected: "已拒绝",
  needs_review: "需进一步调研",
};

export const PAGE_STATUS_LABELS: Record<string, string> = {
  new: "未抓取",
  fetched: "已抓取",
  inaccessible: "无法访问",
  blocked: "访问受限",
};

export const FREE_STATUS_LABELS: Record<string, string> = {
  free: "免费",
  paid: "付费",
  unknown: "未确认",
};

export const EXCHANGE_STATUS_LABELS: Record<string, string> = {
  no_exchange: "无需互链",
  exchange_required: "要求互链",
  unknown: "未确认",
};

export const AUTOMATION_POLICY_LABELS: Record<string, string> = {
  allowed: "允许自动化辅助",
  prohibited: "禁止自动化",
  manual_only: "仅人工",
  unknown: "未确认",
};

export const OPPORTUNITY_TYPE_LABELS: Record<string, string> = {
  directory: "目录站",
  resource_page: "资源页",
  editorial: "编辑投稿",
  community: "社区",
  product_listing: "产品列表",
  other: "其他",
};

export const SUBMISSION_STATUS_LABELS: Record<string, string> = {
  draft: "草稿",
  ready: "待批准/待提交",
  submitted: "已提交",
  pending: "待反馈",
  accepted: "已接受",
  rejected: "已拒绝",
  withdrawn: "已撤回",
  closed: "已关闭",
};

export const SUBMISSION_METHOD_LABELS: Record<string, string> = {
  api: "API 自动（V1.0 禁止）",
  form_manual: "人工填写表单",
  email_manual: "人工发送邮件",
  editorial_manual: "人工编辑投稿",
};

export const RESPONSE_STATUS_LABELS: Record<string, string> = {
  none: "未反馈",
  replied: "已回复",
  accepted: "已接受",
  rejected: "已拒绝",
  needs_info: "需补充信息",
};

export const BLACKLIST_REASON_LABELS: Record<string, string> = {
  PAID_LINK_REQUIRED: "要求付费链接",
  LINK_EXCHANGE_REQUIRED: "要求链接交换",
  SPAM_CONTENT: "垃圾内容",
  MALWARE_OR_SCAM: "恶意软件/诈骗",
  LINK_SELLING: "出售链接",
  AUTOMATION_PROHIBITED: "禁止自动化",
  IRRELEVANT_LOW_VALUE: "不相关/低价值",
  MANUAL_BLOCK: "人工拉黑",
};

export const ROLE_LABELS: Record<string, string> = {
  admin: "管理员",
  operator: "运营",
  viewer: "只读",
};

export function labelOf(map: Record<string, string>, value: string | null | undefined): string {
  if (!value) return "—";
  return map[value] ?? value;
}

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleString("zh-CN", { timeZone: "Asia/Shanghai", hour12: false });
}

export function buildQuery(params: Record<string, string | number | null | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === null || value === undefined) continue;
    const text = String(value).trim();
    if (!text) continue;
    search.set(key, text);
  }
  const qs = search.toString();
  return qs ? `?${qs}` : "";
}
