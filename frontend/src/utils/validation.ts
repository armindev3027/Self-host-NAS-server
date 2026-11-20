/** Input normalization and validation helpers for friendly, bug-free forms. */

const PERSIAN_ARABIC_DIGITS = /[۰-۹٠-٩]/g;

export function normalizeDigits(value: string): string {
  return value.replace(PERSIAN_ARABIC_DIGITS, (ch) => {
    const code = ch.charCodeAt(0);
    if (code >= 0x06f0 && code <= 0x06f9) return String(code - 0x06f0);
    if (code >= 0x0660 && code <= 0x0669) return String(code - 0x0660);
    return ch;
  });
}

export function cleanControlChars(value: string): string {
  return value.replace(/[\r\n\x00]/g, "");
}

export function isValid24hTime(value: string): boolean {
  return /^([01]\d|2[0-3]):[0-5]\d$/.test(normalizeDigits(value.trim()));
}

export function isValidNasPath(value: string): boolean {
  const v = cleanControlChars(value).trim();
  if (!v || v.split(/[\\/]/).includes("..")) return false;
  return /^\/(mnt|srv|media|data)\//.test(v);
}

export function isValidAppUrl(value: string): boolean {
  const v = cleanControlChars(value).trim();
  if (!v || /\s/.test(v)) return false;
  return /^(https?:\/\/.+|\/[A-Za-z0-9_.\-/]*)$/.test(v);
}

export const RESERVED_HOST_PORTS = new Set([22, 80, 443, 445, 5432, 6379, 8090]);
