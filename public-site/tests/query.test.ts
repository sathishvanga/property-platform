import { expect, test } from "vitest";
import { activeFilters, apiFieldErrors, DEFAULT_RADIUS, hasFilters, isSearch, linkQuery, placeOnly, readState, toQuery } from "@/lib/query";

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

test("a request is a search when it carries any of the form's own names, even empty", () => {
  for (const query of ["location=", "near=", "sort=newest", "page=2", "min_beds=", "property_type=flat", "accepting_applications=on", "utm_source=x&available_by="]) {
    expect([query, isSearch(new URLSearchParams(query))]).toEqual([query, true]);
  }
  for (const query of ["", "utm_source=newsletter", "fbclid=abc&gclid=def", "Location=Leeds", "q=leeds"]) {
    expect([query, isSearch(new URLSearchParams(query))]).toEqual([query, false]);
  }
});

test("the filters in use come in the order of the form, each with the search that is left without it", () => {
  const state = readState(
    new URLSearchParams("near=LS6&radius_miles=5&max_rent_pcm=1500&min_beds=2&property_type=flat&property_type=house&furnishing=furnished&available_by=2027-01-12&accepting_applications=on&sort=price_asc&page=4"),
  );
  const filters = activeFilters(state);
  expect(filters.map((f) => [f.key, f.value])).toEqual([
    ["radius_miles", "5"],
    ["max_rent_pcm", "1500"],
    ["min_beds", "2"],
    ["property_type", "flat"],
    ["property_type", "house"],
    ["furnishing", "furnished"],
    ["available_by", "2027-01-12"],
    ["accepting_applications", "on"],
  ]);
  // Taking one off keeps the rest and the order, and goes back to the first page.
  expect(linkQuery(filters[3]!.without)).toBe(
    "?near=LS6&radius_miles=5&max_rent_pcm=1500&min_beds=2&available_by=2027-01-12&sort=price_asc&property_type=house&furnishing=furnished&accepting_applications=on",
  );
  expect(filters.every((f) => f.without.page === "")).toBe(true);
  expect(linkQuery(filters[7]!.without)).not.toContain("accepting_applications");
});

test("the place, the order and the page are not filters, nor is the usual distance or a value that is not one", () => {
  expect(activeFilters(readState(new URLSearchParams("location=Leeds&sort=newest&page=3")))).toEqual([]);
  expect(activeFilters(readState(new URLSearchParams(`near=LS6&radius_miles=${DEFAULT_RADIUS}`)))).toEqual([]);
  // A distance means nothing without a place to measure from.
  expect(activeFilters(readState(new URLSearchParams("location=Leeds&radius_miles=10")))).toEqual([]);
  expect(activeFilters(readState(new URLSearchParams("min_beds=two&max_rent_pcm=lots&available_by=soon&radius_miles=far&near=LS6")))).toEqual([]);
});

test("the place alone keeps where and how far, and drops the distance when there is nowhere to measure from", () => {
  const near = placeOnly(readState(new URLSearchParams("near=LS6&radius_miles=5&min_beds=2&furnishing=furnished&sort=price_asc&page=2")));
  expect(linkQuery(near)).toBe("?near=LS6&radius_miles=5&sort=price_asc");
  const typed = placeOnly(readState(new URLSearchParams("location=Leeds&radius_miles=5&max_beds=3")));
  expect(linkQuery(typed)).toBe("?location=Leeds");
});

test("a rent may be typed the way people write it", () => {
  const read = (rent: string) => toQuery(readState(new URLSearchParams({ max_rent_pcm: rent })));
  for (const typed of ["1500", "1,500", "£1500", "£ 1,500"]) expect(read(typed)).toEqual({ query: { max_rent_pcm: 1500 }, errors: {} });
  expect(read("£").query).toEqual({});
  expect(read("1500.50").errors).toEqual({ max_rent_pcm: "Enter a whole number" });
});
