import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { commitOf, versionName } from "../build-version";

const SHA = "0123456789abcdef0123456789abcdef01234567";

function repo(): string {
  const root = mkdtempSync(path.join(tmpdir(), "jt-build-"));
  mkdirSync(path.join(root, ".git/refs/heads"), { recursive: true });
  mkdirSync(path.join(root, "extension"));
  return root;
}

test("reads a branch head without the git binary", () => {
  const root = repo();
  writeFileSync(path.join(root, ".git/HEAD"), "ref: refs/heads/main\n");
  writeFileSync(path.join(root, ".git/refs/heads/main"), `${SHA}\n`);
  assert.equal(commitOf(path.join(root, "extension")), "01234567");
});

test("reads a packed ref and a detached head", () => {
  const root = repo();
  writeFileSync(path.join(root, ".git/HEAD"), "ref: refs/heads/topic\n");
  writeFileSync(path.join(root, ".git/packed-refs"), `# pack-refs\n${SHA} refs/heads/topic\n`);
  assert.equal(commitOf(root), "01234567");
  writeFileSync(path.join(root, ".git/HEAD"), `${SHA}\n`);
  assert.equal(commitOf(root), "01234567");
});

test("follows a worktree's .git file to its shared refs", () => {
  const main = repo();
  const wtGit = path.join(main, ".git/worktrees/wt");
  mkdirSync(wtGit, { recursive: true });
  writeFileSync(path.join(wtGit, "HEAD"), "ref: refs/heads/feature\n");
  writeFileSync(path.join(wtGit, "commondir"), "../..\n");
  writeFileSync(path.join(main, ".git/refs/heads/feature"), `${SHA}\n`);
  const wt = mkdtempSync(path.join(tmpdir(), "jt-wt-"));
  writeFileSync(path.join(wt, ".git"), `gitdir: ${wtGit}\n`);
  assert.equal(commitOf(wt), "01234567");
});

test("JT_BUILD_ID wins, and a tree without git says so", () => {
  const bare = mkdtempSync(path.join(tmpdir(), "jt-bare-"));
  const saved = process.env.JT_BUILD_ID;
  try {
    delete process.env.JT_BUILD_ID;
    assert.equal(versionName("0.5.0", bare, new Date("2026-11-29T12:00:00Z")), "0.5.0 · unknown commit · built 2026-11-29");
    process.env.JT_BUILD_ID = "abc1234";
    assert.equal(versionName("0.5.0", bare, new Date("2026-11-29T12:00:00Z")), "0.5.0 · abc1234 · built 2026-11-29");
  } finally {
    if (saved === undefined) delete process.env.JT_BUILD_ID;
    else process.env.JT_BUILD_ID = saved;
  }
});
