import { validateTerms } from "./TermsFields";

const base = { start_date: "2027-01-01", end_date: "", rent: "1850", rent_frequency: "monthly", notice_period_days: "30" };

test("rent above the API ceiling is refused", () => {
  expect(validateTerms(base)).toEqual({});
  expect(validateTerms({ ...base, rent: "1,000,000" })).toEqual({});
  expect(validateTerms({ ...base, rent: "1,000,001" })).toEqual({ rent_pence: "Enter the rent in pounds, like 1850" });
});
