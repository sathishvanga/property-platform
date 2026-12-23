import { ApiError, bodyErrors, errorText, fieldErrors, isNotFound } from "./errors";

const validation = new ApiError({
  type: "validation-error",
  title: "Invalid request",
  status: 422,
  errors: [
    { loc: ["body", "lead", "full_name"], msg: "String should have at least 1 character" },
    { loc: ["body", "joint_applicants", 0, "email"], msg: "value is not a valid email address" },
    { loc: ["body", "joint_applicants", 0, "email"], msg: "second message is ignored" },
    { loc: ["query", "limit"], msg: "Input should be less than or equal to 100" },
  ],
});

test("fieldErrors maps loc paths without the body prefix", () => {
  expect(fieldErrors(validation)).toEqual({
    "lead.full_name": "String should have at least 1 character",
    "joint_applicants.0.email": "value is not a valid email address",
    "query.limit": "Input should be less than or equal to 100",
  });
  expect(fieldErrors(new Error("x"))).toEqual({});
  expect(fieldErrors(null)).toEqual({});
});

test("isNotFound only for 404 problems", () => {
  expect(isNotFound(new ApiError({ type: "not-found", title: "Not found", status: 404 }))).toBe(true);
  expect(isNotFound(new ApiError({ type: "forbidden", title: "Forbidden", status: 403 }))).toBe(false);
  expect(isNotFound(new Error("x"))).toBe(false);
});

test("errorText prefers the problem detail and falls back otherwise", () => {
  const conflict = new ApiError({ type: "conflict", title: "Conflict", status: 409, detail: "the last landlord cannot be removed" });
  expect(errorText(conflict, "fallback")).toBe("the last landlord cannot be removed");
  expect(errorText(new Error("boom"), "Could not save")).toBe("Could not save");
});

test("the validator's own prefix is dropped from a message, and nothing else is changed", () => {
  const refused = new ApiError({
    type: "validation-error",
    title: "Invalid request",
    status: 422,
    errors: [
      { loc: ["body", "office_postcode"], msg: "Value error, Enter a full UK postcode" },
      { loc: ["body"], msg: "Value error, Send at least one field to change" },
      { loc: ["query", "q"], msg: "Type at least 2 characters to search" },
      { loc: ["body", "note"], msg: "Say why: Value error, was typed by the person" },
    ],
  });
  expect(fieldErrors(refused)).toEqual({
    office_postcode: "Enter a full UK postcode",
    "query.q": "Type at least 2 characters to search",
    note: "Say why: Value error, was typed by the person",
  });
  expect(bodyErrors(refused)).toEqual(["Send at least one field to change"]);
});
