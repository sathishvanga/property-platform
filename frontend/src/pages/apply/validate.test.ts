import { validateApplication, type ApplyValues } from "./ApplyForm";

const base: ApplyValues = {
  moveIn: "2027-02-01",
  children: "0",
  hasPets: false,
  petsDetail: "",
  message: "",
  lead: { fullName: "Amelia Grant", employment: "employed", income: "42,000" },
  joint: [],
  occupiers: [],
};
const ctx = { today: "2026-12-12", myEmail: "amelia@example.test" };

test("a complete application has no errors", () => {
  expect(validateApplication(base, ctx)).toEqual({});
});

test("employment status must be chosen, for the lead and each joint applicant", () => {
  expect(validateApplication({ ...base, lead: { ...base.lead, employment: "" } }, ctx)).toEqual({ "lead.employment_status": "Choose your employment status" });
  const joint = { key: "j1", fullName: "Noah Bennett", email: "noah@example.test", employment: "", income: "" };
  expect(validateApplication({ ...base, joint: [joint] }, ctx)).toEqual({ "joint_applicants.0.employment_status": "Choose their employment status" });
});

test("income over the API ceiling is refused", () => {
  expect(validateApplication({ ...base, lead: { ...base.lead, income: "100,000,001" } }, ctx)).toEqual({
    "lead.annual_income_pence": "Enter an amount in pounds, like 32000",
  });
  expect(validateApplication({ ...base, lead: { ...base.lead, income: "100,000,000" } }, ctx)).toEqual({});
});

test("move-in date, children, pets and income rules", () => {
  expect(validateApplication({ ...base, moveIn: "" }, ctx)).toEqual({ move_in_date: "Choose your move-in date" });
  expect(validateApplication({ ...base, moveIn: "2026-12-11" }, ctx)).toEqual({ move_in_date: "The move-in date can't be in the past" });
  expect(validateApplication({ ...base, moveIn: "2026-12-12" }, ctx)).toEqual({});
  expect(validateApplication({ ...base, children: "21" }, ctx)).toEqual({ children_count: "Enter a number from 0 to 20" });
  expect(validateApplication({ ...base, hasPets: true }, ctx)).toEqual({ pets_detail: "Tell us what pets you have" });
  expect(validateApplication({ ...base, lead: { ...base.lead, fullName: " ", income: "lots" } }, ctx)).toEqual({
    "lead.full_name": "Enter your full name",
    "lead.annual_income_pence": "Enter an amount in pounds, like 32000",
  });
});

test("joint applicants and occupiers", () => {
  const v: ApplyValues = {
    ...base,
    joint: [
      { key: "j1", fullName: "Noah Bennett", email: "AMELIA@example.test", employment: "employed", income: "" },
      { key: "j2", fullName: "", email: "noah@example", employment: "student", income: "" },
    ],
    occupiers: [
      { key: "o1", fullName: "Ben Grant", email: "" },
      { key: "o2", fullName: "Kim Lee", email: "not-an-email" },
    ],
  };
  expect(validateApplication(v, ctx)).toEqual({
    "joint_applicants.0.email": "Use a different email from your own",
    "joint_applicants.1.full_name": "Enter their full name",
    "joint_applicants.1.email": "Enter a valid email address, like name@example.com",
    "occupiers.1.email": "Enter a valid email address, or leave it blank",
  });
});

test("people may not share an email and at most 10 people apply", () => {
  const twin = { key: "a", fullName: "A", email: "same@example.test", employment: "employed", income: "" };
  expect(validateApplication({ ...base, joint: [twin, { ...twin, key: "b" }] }, ctx)).toEqual({
    "joint_applicants.1.email": "Each person needs their own email address",
  });
  const many = Array.from({ length: 10 }, (_, i) => ({ key: `o${i}`, fullName: `Adult ${i}`, email: "" }));
  expect(validateApplication({ ...base, occupiers: many }, ctx)).toEqual({ people: "An application can include at most 10 people, including you" });
});
