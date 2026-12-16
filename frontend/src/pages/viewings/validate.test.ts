import { lastPreferredDate, validateRequest, type RequestValues } from "./validate";

const TODAY = "2027-01-10";
const ok: RequestValues = {
  fullName: "Amelia Grant",
  times: [{ key: "a", date: "2027-01-12", part: "morning" }],
  phone: "",
  message: "",
};

test("a complete request has no errors", () => {
  expect(validateRequest(ok, TODAY)).toEqual({});
  expect(validateRequest({ ...ok, phone: "+44 7700 900123" }, TODAY)).toEqual({});
});

test("the last preferred date is 60 days ahead", () => {
  expect(lastPreferredDate(TODAY)).toBe("2027-03-11");
  expect(validateRequest({ ...ok, times: [{ key: "a", date: "2027-03-11", part: "evening" }] }, TODAY)).toEqual({});
});

test("each rule has its own message", () => {
  const errors = validateRequest(
    {
      fullName: " ",
      times: [
        { key: "a", date: "", part: "morning" },
        { key: "b", date: "2027-01-09", part: "morning" },
        { key: "c", date: "2027-01-12", part: "evening" },
        { key: "d", date: "2027-01-12", part: "evening" },
      ],
      phone: "07700-900123",
      message: "x".repeat(1001),
    },
    TODAY,
  );
  expect(errors).toEqual({
    full_name: "Enter your full name",
    "preferred_times.0.date": "Choose a date",
    "preferred_times.1.date": "Choose a date from today to 60 days ahead",
    "preferred_times.3.part": "Each preferred time must be different",
    phone: "Enter a phone number using digits, spaces and an optional + at the start",
    message: "Keep your message to 1,000 characters",
  });
});
