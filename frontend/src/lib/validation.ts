const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const POSTCODE = /^[A-Z]{1,2}[0-9][A-Z0-9]?[0-9][A-Z]{2}$/;

export function isEmail(value: string): boolean {
  return EMAIL.test(value.trim());
}

export function isUkPostcode(value: string): boolean {
  return POSTCODE.test(value.replace(/\s+/g, "").toUpperCase());
}

export function normalisePostcode(value: string): string {
  const compact = value.replace(/\s+/g, "").toUpperCase();
  return compact.length > 3 ? `${compact.slice(0, -3)} ${compact.slice(-3)}` : compact;
}
