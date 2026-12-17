/** The words a screen must not show (operator rule, 15 Dec 2026): they make
 *  it look like test, demo or simulated content. Matched case-insensitively
 *  at the start of a word, so "seeded", "samples" and "developer" count too.
 *  Used by strings.test.ts and uiText.test.ts. */
const FORBIDDEN = /\b(?:test|qa\b|crew|dev|demo|acceptance|seed|sim|sample|synthetic|fake|dummy)/i;

/** Real product features whose names contain one of those words. Each phrase
 *  is removed before the check; keep this list short. */
const ALLOWED: readonly RegExp[] = [
  // Parsers: the Test bench page, where a mail is run against the packs.
  /\btest bench\b/gi,
  // Notifications: "Send a test" sends one test message to a channel; these
  // are its exact phrases in strings.ts (button, progress, outcome, lead).
  /\bsend a test\b/gi,
  /\bsending the test\b/gi,
  /\btest (?:delivered|failed)\b/gi,
  /\btest result of\b/gi,
  /\bdismiss the test result\b/gi,
  /\ba test goes out\b/gi,
];

/** True when the text, minus the allowed phrases, holds a forbidden word. */
export function readsLikeTestContent(text: string): boolean {
  return FORBIDDEN.test(ALLOWED.reduce((rest, phrase) => rest.replace(phrase, ''), text));
}
