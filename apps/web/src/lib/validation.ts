export const MIN_PASSWORD_LENGTH = 12;
export const MAX_PASSWORD_LENGTH = 128;

const COMMON_PASSWORDS = new Set([
  "password1234",
  "123456789012",
  "qwerty123456",
  "admin1234567",
  "backlinkpilot",
  "changeme1234",
]);

export function validatePasswordStrength(password: string): string[] {
  const errors: string[] = [];
  if (password.length < MIN_PASSWORD_LENGTH) errors.push(`密码至少 ${MIN_PASSWORD_LENGTH} 位`);
  if (password.length > MAX_PASSWORD_LENGTH) errors.push(`密码不能超过 ${MAX_PASSWORD_LENGTH} 位`);
  if (COMMON_PASSWORDS.has(password.toLowerCase())) errors.push("密码过于常见，请换一个");
  const classes = [
    /[a-z]/.test(password),
    /[A-Z]/.test(password),
    /[0-9]/.test(password),
    /[^A-Za-z0-9]/.test(password),
  ].filter(Boolean).length;
  if (classes < 4) errors.push("密码需同时包含大写字母、小写字母、数字和特殊符号");
  return errors;
}

export function isValidEmail(email: string): boolean {
  return /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim());
}
