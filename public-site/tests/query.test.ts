import { expect, test } from "vitest";
import { apiFieldErrors, hasFilters, linkQuery, readState, toQuery } from "@/lib/query";

test("reads the form from the query string and builds the API query", () => {
  const state = readState(
    new URLSearchParams("location=+Leeds+&min_rent_pcm=800&property_type=flat&property_type=house&accepting_applications=on&radius_miles=&page=2"),
  );
  expect(state.location).toBe("Leeds");
  const { query, errors } = toQuery(state);
  expect(errors).toEqual({});
  expect(query).toEqual({ location: "Leeds", min_rent_pcm: 800, page: 2, property_type: ["flat", "house"], accepting_applications: true });
});

test("values that are not numbers are refused before calling the API", () => {
  const { errors } = toQuery(readState(new URLSearchParams("min_beds=two&radius_miles=far")));
  expect(errors).toEqual({ min_beds: "Enter a whole number", radius_miles: "Choose a radius" });
});

test("links keep the filters and API errors map to fields", () => {
  const state = readState(new URLSearchParams("location=Leeds&furnishing=furnished"));
  expect(linkQuery(state, { page: "3" })).toBe("?location=Leeds&page=3&furnishing=furnished");
  expect(hasFilters(readState(new URLSearchParams("page=2&sort=newest")))).toBe(false);
  expect(hasFilters(state)).toBe(true);
  expect(apiFieldErrors([{ loc: ["query", "near"], msg: "We couldn't find that postcode or place" }])).toEqual({
    near: "We couldn't find that postcode or place",
  });
});
