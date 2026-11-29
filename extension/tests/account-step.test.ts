import { test } from "node:test";
import assert from "node:assert/strict";
import { Window } from "happy-dom";

import { findAccountStep } from "../runtime/account-step.js";
import { redactSecrets } from "../runtime/report-capture.js";

function page(markup: string) {
  const window = new Window({ url: "https://acme.wd5.myworkdayjobs.com/en-US/External/login" });
  window.document.body.innerHTML = markup;
  // happy-dom lays nothing out; every control here is on screen.
  Object.defineProperty(window.Element.prototype, "getClientRects", { configurable: true, value: () => [{}] });
  return window.document as unknown as Document;
}

const WORKDAY_SIGN_UP = `<div><label for="e">Email Address</label><input id="e" data-automation-id="email">
  <label for="p">Password</label><input id="p" type="password"><label for="v">Verify New Password</label><input id="v" type="password">
  <label><input type="checkbox"> I consent to the terms</label><div role="button">Create Account</div></div>`;

test("a Workday sign-up is two passwords and an email with its Create Account button", () => {
  const step = findAccountStep(page(WORKDAY_SIGN_UP))!;
  assert.equal(step.kind, "sign-up");
  assert.equal(step.passwords.length, 2);
  assert.equal(step.email!.id, "e");
  assert.equal(step.button!.textContent, "Create Account");
});

test("an iCIMS log-in is one password, read as a sign-in", () => {
  const step = findAccountStep(page(`<form><label for="e">Email</label><input id="e" type="email"><label for="p">Password</label><input id="p" type="password"><button type="submit">Log In</button></form>`))!;
  assert.equal(step.kind, "sign-in");
  assert.equal(step.button!.textContent, "Log In");
});

test("Oracle's email step is an address the site sends a code to", () => {
  const step = findAccountStep(page(`<label for="e">Email Address</label><input id="e" type="email"><p>We'll send a verification code to this email.</p><button>Next</button>`))!;
  assert.equal(step.kind, "email");
  assert.equal(step.button!.textContent, "Next");
});

test("a code step is a lone code field", () => {
  assert.equal(findAccountStep(page(`<label for="c">Enter PIN</label><input id="c" autocomplete="one-time-code"><button>Verify</button>`))!.kind, "code");
  assert.equal(findAccountStep(page(`<label for="c">Verification Code</label><input id="c"><button>Verify</button>`))!.kind, "code");
});

test("an application form that asks for an email or a zip code is not an account step", () => {
  const form = `<form>${["First name", "Last name", "Email", "Phone", "City"].map((l, i) => `<label for="f${i}">${l}</label><input id="f${i}">`).join("")}
    <label for="z">Zip code</label><input id="z"><button type="submit">Submit application</button></form>`;
  assert.equal(findAccountStep(page(form)), null);
  assert.equal(findAccountStep(page(`<label for="z">Postal code</label><input id="z"><button>Next</button>`)), null);
  assert.equal(findAccountStep(page(`<label for="e">Email</label><input id="e" type="email"><button>Subscribe</button>`)), null);
});

test("a report never carries a password or a code typed into the markup", () => {
  const html = `<input type="password" value="Secret!1"><input autocomplete="one-time-code" value='482913'><input type="text" value="keep">`;
  const out = redactSecrets(html);
  assert.doesNotMatch(out, /Secret!1|482913/);
  assert.match(out, /value="keep"/);
});
