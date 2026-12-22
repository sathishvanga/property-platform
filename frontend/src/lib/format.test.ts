import { formatDate, formatDateTime, formatMoney, formatRent, formatTime, londonToIso, londonTodayIso, penceToPounds, poundsToPence, todayIso } from "./format";

test("londonToIso adds the London offset of that day", () => {
  expect(londonToIso("2027-01-14", "10:30")).toBe("2027-01-14T10:30:00+00:00");
  expect(londonToIso("2027-06-14", "10:30")).toBe("2027-06-14T10:30:00+01:00");
  expect(londonToIso("2027-03-28", "09:00")).toBe("2027-03-28T09:00:00+01:00"); // the day the clocks go forward
  expect(new Date(londonToIso("2027-06-14", "10:30")).toISOString()).toBe("2027-06-14T09:30:00.000Z");
});

test("formatTime and formatDateTime show London wall-clock time", () => {
  expect(formatTime("2027-01-14T10:30:00Z")).toBe("10:30"); // GMT in winter
  expect(formatTime("2027-06-14T09:05:00Z")).toBe("10:05"); // BST in summer
  expect(formatDateTime("2027-01-14T10:30:00Z")).toBe("14 Jan 2027, 10:30");
  expect(formatDateTime("2026-09-05T23:30:00Z")).toBe("06 Sep 2026, 00:30");
  expect(formatTime("nope")).toBe("nope");
});

test("formatMoney drops pence only when whole pounds", () => {
  expect(formatMoney(185000)).toBe("£1,850");
  expect(formatMoney(185050)).toBe("£1,850.50");
  expect(formatMoney(5)).toBe("£0.05");
  expect(formatMoney(240000000)).toBe("£2,400,000");
});

test("formatRent adds the frequency", () => {
  expect(formatRent(185000, "monthly")).toBe("£1,850 / month");
  expect(formatRent(42500, "weekly")).toBe("£425 / week");
});

test("formatDate formats date-only values without timezone drift", () => {
  expect(formatDate("2026-12-01")).toBe("01 Dec 2026");
  expect(formatDate("2027-09-30")).toBe("30 Sep 2027");
});

test("formatDate shows timestamps in London time", () => {
  // 23:30 UTC on 5 Sep 2026 is 00:30 BST on 6 Sep 2026
  expect(formatDate("2026-09-05T23:30:00Z")).toBe("06 Sep 2026");
  expect(formatDate("2026-12-05T23:30:00Z")).toBe("05 Dec 2026");
  expect(formatDate("not a date")).toBe("not a date");
});

test.each([
  ["1850", 185000],
  ["1,850.50", 185050],
  ["£1,850.5", 185050],
  [" 0.05 ", 5],
  ["425", 42500],
])("poundsToPence(%s) = %s", (input, pence) => {
  expect(poundsToPence(input)).toBe(pence);
});

test.each(["", "abc", "1 85", "185 50", "1.234", "-5", "1e3", "12.", "1234567890"])("poundsToPence rejects %s", (input) => {
  expect(poundsToPence(input)).toBeNull();
});

test("penceToPounds is the inverse for form prefill", () => {
  expect(penceToPounds(185000)).toBe("1850");
  expect(penceToPounds(185050)).toBe("1850.50");
  expect(penceToPounds(5)).toBe("0.05");
});

test("todayIso uses the local calendar date", () => {
  expect(todayIso(new Date(2026, 11, 5, 23, 59))).toBe("2026-12-05");
  expect(todayIso(new Date(2027, 0, 9))).toBe("2027-01-09");
});

test("poundsToPence accepts commas only as thousands separators", () => {
  expect(poundsToPence("1,85")).toBeNull();
  expect(poundsToPence("12,34,567")).toBeNull();
  expect(poundsToPence("1,850")).toBe(185000);
  expect(poundsToPence("1,850.50")).toBe(185050);
});

test("formatDate returns impossible date-only values unchanged", () => {
  expect(formatDate("2026-13-45")).toBe("2026-13-45");
  expect(formatDate("2026-02-30")).toBe("2026-02-30");
  expect(formatDate("2026-00-10")).toBe("2026-00-10");
});

test("londonTodayIso is London's date whatever the browser's zone", () => {
  // 00:30 on 6 Dec in India (IST) is still 5 Dec in London.
  expect(londonTodayIso(new Date("2026-12-05T19:00:00Z"))).toBe("2026-12-05");
  // BST: 23:30 UTC on 30 Jun is already 1 Jul in London.
  expect(londonTodayIso(new Date("2026-06-30T23:30:00Z"))).toBe("2026-07-01");
});
