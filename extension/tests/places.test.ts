import { test } from "node:test";
import assert from "node:assert/strict";

import { bestPlace } from "../adapters/places";

const pick = (options: string[], value: string, want = value.split("|")[0]!.trim(), profile?: Record<string, string>) =>
  bestPlace(options, (o) => o, value, want, profile);
const PROFILE = "Jersey City, NJ, United States | Jersey City | NJ";

test("the person's state wins whatever order the geocoder lists the places in", () => {
  const places = ["Jersey City, Wisconsin, United States", "Jersey City, New Jersey, United States"];
  assert.equal(pick(places, PROFILE, "Jersey City"), "Jersey City, New Jersey, United States");
  assert.equal(pick([...places].reverse(), PROFILE, "Jersey City"), "Jersey City, New Jersey, United States");
});

test("a state or country is one place however it is spelled", () => {
  assert.equal(pick(["Jersey City, WI, USA", "Jersey City, NJ, USA"], "Jersey City, New Jersey, United States"), "Jersey City, NJ, USA");
  assert.equal(pick(["London, Ontario, Canada", "London, England, United Kingdom"], "London, UK"), "London, England, United Kingdom");
  assert.equal(pick(["Montréal, QC, Canada"], "Montreal, Quebec, Canada"), "Montréal, QC, Canada");
});

test("a result named for another place is never taken", () => {
  // "Jersey" is not Jersey City; "City of Industry" only shares a word.
  assert.equal(pick(["Jersey, Arkansas, United States", "Jersey", "City of Industry, California, United States"], PROFILE), null);
  assert.equal(pick(["Njombe, Tanzania"], PROFILE, "NJ"), null);
  // Only another state's Jersey City on offer: none is the person's.
  assert.equal(pick(["Jersey City, Wisconsin, United States"], PROFILE, "Jersey City"), null);
});

test("the state alternative takes the state", () => {
  assert.equal(pick(["Njeru, Buikwe, Uganda", "New Jersey, United States"], PROFILE, "NJ"), "New Jersey, United States");
});

test("a city alone is placed by the profile's state and country", () => {
  const places = ["Portland, Oregon, United States", "Portland, Maine, United States"];
  assert.equal(pick(places, "Portland", "Portland", { city: "Portland", state: "ME", country: "US" }), "Portland, Maine, United States");
  // Another city answered (the person's own banked choice) is not placed by the profile's.
  assert.equal(pick(["Hoboken, New Jersey, United States"], "Hoboken", "Hoboken", { city: "Portland", state: "ME", country: "US" }), "Hoboken, New Jersey, United States");
});

test("a two-letter part standing for a state and a country conflicts only when it is neither", () => {
  // IL is Illinois and Israel: elsewhere for a New Jersey city, home for Chicago.
  assert.equal(pick(["Springfield, IL, US", "Springfield, NJ, US"], "Springfield, NJ, US"), "Springfield, NJ, US");
  assert.equal(pick(["Chicago, IL, US"], "Chicago, Illinois, United States"), "Chicago, IL, US");
  assert.equal(pick(["Atlanta, Georgia, United States"], "Atlanta, GA, US"), "Atlanta, Georgia, United States");
});

test("the result naming more of the place wins, and only a true tie falls to the page's order", () => {
  assert.equal(pick(["Jersey City", "Jersey City, NJ, USA"], PROFILE), "Jersey City, NJ, USA");
  assert.equal(pick(["Jersey City, Hudson County, NJ, USA", "Jersey City, NJ, USA"], PROFILE), "Jersey City, Hudson County, NJ, USA");
  // A plain list of cities.
  assert.equal(pick(["New York", "Jersey City", "Remote"], PROFILE, "Jersey City"), "Jersey City");
});
