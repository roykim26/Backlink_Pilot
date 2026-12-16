import { describe, expect, it } from "vitest";
import {
  DISCOVERY_PROVIDER_LABELS,
  DISCOVERY_RUN_STATUS_LABELS,
  KEYWORD_FREQUENCY_LABELS,
  buildQuery,
  formatDateTime,
  labelOf,
  REVIEW_STATUS_LABELS,
  SUBMISSION_STATUS_LABELS,
  WORKFLOW_STATUS_LABELS,
  WORKFLOW_TRIGGER_LABELS,
  NOTIFICATION_EVENT_LABELS,
} from "../src/lib/labels";

describe("labels helpers", () => {
  it("falls back to raw value for unknown labels", () => {
    expect(labelOf(REVIEW_STATUS_LABELS, "approved")).toBe("已通过");
    expect(labelOf(REVIEW_STATUS_LABELS, "unknown")).toBe("unknown");
    expect(labelOf(REVIEW_STATUS_LABELS, null)).toBe("—");
  });

  it("maps submission statuses", () => {
    expect(labelOf(SUBMISSION_STATUS_LABELS, "ready")).toBe("待批准/待提交");
    expect(labelOf(SUBMISSION_STATUS_LABELS, "submitted")).toBe("已提交");
  });

  it("builds query strings skipping blanks", () => {
    expect(buildQuery({ page: 1, q: "  ", review_status: "pending", min_score: 70 })).toBe(
      "?page=1&review_status=pending&min_score=70",
    );
    expect(buildQuery({ page: 1 })).toBe("?page=1");
    expect(buildQuery({ q: "", page: undefined })).toBe("");
  });

  it("formats invalid dates without throwing", () => {
    expect(formatDateTime(null)).toBe("—");
    expect(formatDateTime("not-a-date")).toBe("not-a-date");
  });

  it("maps keyword and discovery labels", () => {
    expect(labelOf(KEYWORD_FREQUENCY_LABELS, "daily")).toBe("每日自动");
    expect(labelOf(DISCOVERY_PROVIDER_LABELS, "csv")).toBe("CSV 导入");
    expect(labelOf(DISCOVERY_RUN_STATUS_LABELS, "success")).toBe("成功");
  });

  it("maps workflow statuses, triggers and failure notifications", () => {
    expect(labelOf(WORKFLOW_STATUS_LABELS, "success")).toBe("成功");
    expect(labelOf(WORKFLOW_STATUS_LABELS, "failed")).toBe("失败");
    expect(labelOf(WORKFLOW_TRIGGER_LABELS, "manual")).toBe("人工补跑");
    expect(labelOf(NOTIFICATION_EVENT_LABELS, "workflow_failed")).toBe("工作流失败");
  });
});
