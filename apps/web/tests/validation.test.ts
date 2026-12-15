import { describe, expect, it } from "vitest";
import { isValidEmail, validatePasswordStrength } from "../src/lib/validation";

describe("validatePasswordStrength", () => {
  it("accepts a strong password", () => {
    expect(validatePasswordStrength("StrongPass!2026")).toEqual([]);
  });
  it("rejects short passwords", () => {
    expect(validatePasswordStrength("Ab1!short")).toContain("密码至少 12 位");
  });
  it("rejects passwords missing character classes", () => {
    expect(validatePasswordStrength("alllowercase123")).toContain("密码需同时包含大写字母、小写字母、数字和特殊符号");
  });
  it("rejects common passwords", () => {
    expect(validatePasswordStrength("Password1234")).toContain("密码过于常见，请换一个");
  });
});

describe("isValidEmail", () => {
  it("accepts normal emails", () => {
    expect(isValidEmail("admin@example.com")).toBe(true);
  });
  it("rejects invalid emails", () => {
    expect(isValidEmail("not-an-email")).toBe(false);
    expect(isValidEmail("a@b")).toBe(false);
  });
});
