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

export const OPPORTUNITY_SUBMISSION_METHOD_LABELS: Record<string, string> = {
  api: "API 自动（V1.0 禁止）",
  form: "人工填写表单",
  email: "人工发送邮件",
  editorial: "人工编辑投稿",
  manual: "人工处理",
};

export const POLICY_ITEM_STATUS_LABELS: Record<string, string> = {
  explicit: "页面明确",
  inferred: "自动推断",
  policy_default: "系统策略",
  unknown: "待人工确认",
  missing_signal: "缺少线索",
};

export const POLICY_CONFIDENCE_LABELS: Record<string, string> = {
  high: "高",
  medium: "中",
  low: "低",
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

export const LINK_STATUS_LABELS: Record<string, string> = {
  active: "有效",
  missing: "缺失（已确认）",
  redirected: "跳转（需人工确认）",
  inaccessible: "无法访问",
  uncertain: "不确定（证据不足）",
};

export const INDEXABILITY_LABELS: Record<string, string> = {
  indexable: "可索引",
  noindex: "页面禁止索引（noindex）",
  blocked: "被 robots 阻止",
  unknown: "未知",
};

export const LINK_CHECK_FETCH_STATUS_LABELS: Record<string, string> = {
  success: "抓取成功",
  timeout: "超时",
  blocked: "被阻止/限制",
  error: "抓取错误",
};

export const NOTIFICATION_EVENT_LABELS: Record<string, string> = {
  link_missing: "外链缺失",
  link_redirected: "外链页面跳转",
  link_inaccessible: "外链页面无法访问",
  link_attributes_changed: "外链属性变化",
  link_canonical_mismatch: "canonical 与来源不一致",
  pending_review_summary: "待审核机会提醒",
  submission_followup_reminder: "申请跟进提醒",
  weekly_report: "每周运营报告",
  workflow_failed: "工作流失败",
};

export const LINK_RISK_FLAG_LABELS: Record<string, string> = {
  canonical_mismatch: "canonical 与来源 URL 不一致",
};

export const WORKFLOW_TRIGGER_LABELS: Record<string, string> = {
  scheduled: "定时调度",
  manual: "人工补跑",
};

export const WORKFLOW_STATUS_LABELS: Record<string, string> = {
  running: "执行中",
  success: "成功",
  failed: "失败",
};

export const DISCOVERY_SOURCE_LABELS: Record<string, string> = {
  search_api: "搜索 API",
  rss: "RSS",
  seed: "种子页面",
  csv: "CSV 导入",
  competitor_research: "竞品调研",
  manual: "人工录入",
};

export const KEYWORD_FREQUENCY_LABELS: Record<string, string> = {
  daily: "每日自动",
  weekly: "每周自动",
  manual: "仅手动",
};

export const DISCOVERY_PROVIDER_LABELS: Record<string, string> = {
  seed: "种子 URL",
  csv: "CSV 导入",
  rss: "RSS 订阅",
  search_api: "搜索 API（默认关闭）",
};

export const DISCOVERY_RUN_STATUS_LABELS: Record<string, string> = {
  queued: "排队中",
  running: "执行中",
  success: "成功",
  failed: "失败",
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
