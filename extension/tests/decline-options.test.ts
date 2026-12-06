import { test } from "node:test";
import assert from "node:assert/strict";
import { matchOption } from "../adapters/table.js";

// A self-identification answer the profile declines ("Decline to
// self-identify") against the wording each form gives its declining option.
// A BambooHR fill left gender and ethnicity blank on "Decline to answer",
// 2026-12-06.

const text = (o: string) => o;
const WORDINGS = [
  "Decline to self-identify",
  "Decline to Answer",
  "I don't wish to answer",
  "I don’t wish to answer",
  "I don‘t wish to answer",
  "I'd rather not",
  "Prefer not to say",
  "I do not want to answer",
  "Choose not to disclose",
  "I prefer not to self-identify",
];
const SUBSTANTIVE = ["Female", "Male", "Non-binary", "No", "Yes", "I am not a protected veteran", "Not a Veteran", "Two or More Races"];

test("every declining answer takes the declining option, whatever either says", () => {
  for (const value of WORDINGS) {
    for (const offered of WORDINGS) {
      assert.equal(matchOption([...SUBSTANTIVE, offered], value, text), offered, `${value} -> ${offered}`);
      // A search list matches on a stricter rule; a decline is still a decline.
      assert.equal(matchOption([...SUBSTANTIVE, offered], value, text, false), offered, `${value} -> ${offered} (strict)`);
    }
  }
});

test("a declining answer never takes a substantive option", () => {
  for (const value of WORDINGS) {
    assert.equal(matchOption(SUBSTANTIVE, value, text), null, value);
  }
  // Shares words with substantive options, but declines.
  assert.equal(matchOption(["Yes, I have a disability", "No, I do not have a disability"], "I do not want to answer", text), null);
});

test("a substantive answer never takes a declining option", () => {
  const options = ["No, I don't wish to answer", "Yes, I wish to answer", "Female, prefer not to say more", "I decline", "No answer given, decline"];
  for (const value of ["No", "Female", "I", "answer"]) {
    const picked = matchOption(options, value, text);
    assert.ok(picked === null || picked === "Yes, I wish to answer", `${value} -> ${picked}`);
  }
  assert.equal(matchOption(["No, I don't wish to answer", "No, I am not a veteran"], "No", text), "No, I am not a veteran");
  assert.equal(matchOption(["Female", "Male", "Prefer not to say"], "Female", text), "Female");
});

test("a no that declines the thing asked, not the question, is a substantive no", () => {
  // Only a refusal to answer is a decline; "No, I do not wish to relocate" answers.
  const relocate = ["Yes, I am willing to relocate", "No, I do not wish to relocate"];
  assert.equal(matchOption(relocate, "No", text), "No, I do not wish to relocate");
  const sms = ["Yes, I want to receive SMS", "No, I don't want to receive SMS updates"];
  assert.equal(matchOption(sms, "No", text), "No, I don't want to receive SMS updates");
  assert.equal(matchOption(["Yes", "No, I prefer not to relocate"], "No", text), "No, I prefer not to relocate");
});
