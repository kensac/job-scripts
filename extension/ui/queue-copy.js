import { pairsByHand } from "../background/instance.js";

// What a queue read that opened nothing says, in the popup and in the panel
// after a recorded submission alike.
export function queueMiss(res) {
  if (res.unconnected) return "Pair the extension with your Job Tracker from its toolbar popup.";
  if (res.reconnect) {
    return pairsByHand(res.reconnect)
      ? "Job Tracker no longer accepts this extension's access token. Pair it again with a new token from the extension's options."
      : "Job Tracker no longer accepts this extension's access token. Reconnect it on the Set up the extension page.";
  }
  if (res.signin) return "Sign in to Job Tracker to read your apply queue.";
  if (res.stale) return "The extension was updated. Reload this page.";
  if (res.empty) return "Your queue is empty: every open posting on your board that Job Tracker can fill has an application.";
  if (res.exhausted) return "You have opened every job in your queue this session.";
  return "Could not read your apply queue. Check your connection and try again.";
}
