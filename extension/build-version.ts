import { existsSync, readFileSync, statSync } from "node:fs";
import { dirname, join, resolve } from "node:path";

// Which commit a build came from, so a report or chrome://extensions shows
// whether the loaded extension is the current one. Two builds of different
// commits share a manifest version, so the version alone cannot tell them
// apart (2026-11-29: a Mac on an older 0.4.0 build looked current).
//
// JT_BUILD_ID wins, for builders that copy the tree without .git. Otherwise
// .git is read directly rather than through the git binary, which the
// Node build image does not have.

function gitDir(from: string): string | null {
  for (let dir = resolve(from); ; dir = dirname(dir)) {
    const dotGit = join(dir, ".git");
    if (existsSync(dotGit)) {
      if (statSync(dotGit).isDirectory()) return dotGit;
      // A worktree's .git is a file naming its real git directory.
      const pointer = readFileSync(dotGit, "utf8").match(/^gitdir:\s*(.+)$/m);
      return pointer?.[1] ? resolve(dir, pointer[1].trim()) : null;
    }
    if (dirname(dir) === dir) return null;
  }
}

function resolveRef(git: string, ref: string): string | null {
  // A worktree keeps HEAD itself but shares refs with the main repository.
  const common = existsSync(join(git, "commondir"))
    ? resolve(git, readFileSync(join(git, "commondir"), "utf8").trim())
    : git;
  for (const base of [git, common]) {
    const loose = join(base, ref);
    if (existsSync(loose)) return readFileSync(loose, "utf8").trim();
    const packed = join(base, "packed-refs");
    if (existsSync(packed)) {
      const line = readFileSync(packed, "utf8").split("\n").find((l) => l.endsWith(` ${ref}`));
      if (line) return line.split(" ")[0] ?? null;
    }
  }
  return null;
}

export function commitOf(from: string): string | null {
  const fromEnv = process.env.JT_BUILD_ID?.trim();
  if (fromEnv) return fromEnv;
  const git = gitDir(from);
  if (!git) return null;
  const head = readFileSync(join(git, "HEAD"), "utf8").trim();
  const sha = head.startsWith("ref: ") ? resolveRef(git, head.slice(5)) : head;
  return sha && /^[0-9a-f]{7,40}$/.test(sha) ? sha.slice(0, 8) : sha;
}

// What chrome://extensions, the panel and every report show: the package
// version, the commit, and the day it was built.
export function versionName(version: string, from: string, now = new Date()): string {
  const commit = commitOf(from) ?? "unknown commit";
  return `${version} · ${commit} · built ${now.toISOString().slice(0, 10)}`;
}
