import { isEmail, isUkPostcode, normalisePostcode } from "./validation";

test("isEmail accepts plain addresses only", () => {
  expect(isEmail("sam@example.test")).toBe(true);
  expect(isEmail(" sam@example.test ")).toBe(true);
  expect(isEmail("sam@example")).toBe(false);
  expect(isEmail("sam example@x.test")).toBe(false);
  expect(isEmail("")).toBe(false);
});

test("UK postcodes", () => {
  for (const ok of ["E14 5AB", "e145ab", "SW1A 1AA", "W8 4PT", "M1 1AE", "B33 8TH", "CR2 6XH", "DN55 1PT"]) {
    expect(isUkPostcode(ok)).toBe(true);
  }
  for (const bad of ["", "E14", "12345", "E14 5A", "ZZZZ 1AA"]) {
    expect(isUkPostcode(bad)).toBe(false);
  }
  expect(normalisePostcode("  e14   5ab ")).toBe("E14 5AB");
  expect(normalisePostcode("sw1a1aa")).toBe("SW1A 1AA");
});
