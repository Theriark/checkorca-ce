/* Text that reaches the screen from outside strings.ts, held to the same
   words and allowlist as strings.test.ts (operator rule, 15 Dec 2026). */
import { readFileSync, readdirSync, statSync } from 'node:fs';
import { join, relative, resolve } from 'node:path';

import ts from 'typescript';
import { describe, expect, it } from 'vitest';

import { SAMPLE_MAIL } from './features/parsers/benchSample';
import { readsLikeTestContent } from './test/neutralWords';

const SRC = resolve(__dirname);
const ROOT = resolve(SRC, '..');

/** Files whose string literals reach the UI as they are; every literal in
 *  them is checked (comments are not). */
const UI_TEXT_FILES: readonly { readonly path: string; readonly why: string }[] = [
  { path: 'features/parsers/benchSample.ts', why: 'the mail "Load a failure report" puts in the bench' },
  { path: 'api/client.ts', why: 'the titles and details of network errors, shown by the error state' },
  { path: 'components/ui/Toast.tsx', why: 'the accessible name of the toast region' },
  { path: 'features/notifications/ChannelDrawer.tsx', why: 'the webhook URL placeholder' },
  { path: 'features/unmatched/CreateJobDrawer.tsx', why: 'the suggested time and form defaults' },
  { path: 'features/jobs/jobForm.ts', why: 'default form values and built error messages' },
  { path: 'features/inboxes/inboxForm.ts', why: 'default folder, port and poll values and the "Line n:" errors' },
  { path: 'features/notifications/channelForm.ts', why: 'default form values and the "Line n:" errors' },
  { path: 'features/notifications/ruleForm.ts', why: 'default form values' },
  { path: 'features/settings/digestForm.ts', why: 'default form values' },
  { path: 'features/settings/retentionForm.ts', why: 'default form values and the trimmed server messages' },
  { path: 'features/settings/accessForm.ts', why: 'default form values and built error messages' },
  { path: 'lib/format.ts', why: 'the units of durations and ages' },
];

/** The attributes whose literal value a person sees or hears. */
const TEXT_ATTRIBUTES = new Set(['placeholder', 'label', 'title', 'aria-label', 'aria-description', 'alt', 'caption', 'description', 'loadingLabel']);

function parse(path: string): ts.SourceFile {
  return ts.createSourceFile(path, readFileSync(path, 'utf8'), ts.ScriptTarget.Latest, true, path.endsWith('.tsx') ? ts.ScriptKind.TSX : ts.ScriptKind.TS);
}

/** Every string and template text of a source (imports left out); with
 *  jsxOnly, only JSX text and the literal values of TEXT_ATTRIBUTES. */
function textsOf(file: ts.SourceFile, jsxOnly = false): string[] {
  const texts: string[] = [];
  const visit = (node: ts.Node): void => {
    if (ts.isImportDeclaration(node) || ts.isExportDeclaration(node)) {
      return;
    }
    if (ts.isJsxText(node)) {
      texts.push(node.text);
    } else if (ts.isJsxAttribute(node)) {
      const name = node.name.getText(file);
      if (!jsxOnly || TEXT_ATTRIBUTES.has(name)) {
        if (node.initializer && ts.isStringLiteral(node.initializer)) {
          texts.push(node.initializer.text);
        }
      }
      if (jsxOnly) {
        return;
      }
    } else if (!jsxOnly && (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node) || ts.isTemplateHead(node) || ts.isTemplateMiddle(node) || ts.isTemplateTail(node))) {
      texts.push(node.text);
    }
    ts.forEachChild(node, visit);
  };
  visit(file);
  return texts.filter((text) => text.trim() !== '');
}

function sourceFiles(folder: string): string[] {
  return readdirSync(folder).flatMap((name) => {
    const path = join(folder, name);
    if (statSync(path).isDirectory()) {
      return name === 'test' ? [] : sourceFiles(path);
    }
    // The component gallery is built for the e2e run only, never shipped.
    return /\.tsx$/.test(name) && !/\.test\.tsx$/.test(name) && !/^Gallery/.test(name) ? [path] : [];
  });
}

describe('UI text outside strings.ts', () => {
  it('the bench mail reads like a real vendor report', () => {
    // The line it carried until 15 Dec 2026 is caught.
    expect(readsLikeTestContent('Synthetic sample for the test bench.')).toBe(true);
    expect(readsLikeTestContent(SAMPLE_MAIL)).toBe(false);
    expect(SAMPLE_MAIL).toMatch(/^From: .+\r\nTo: .+\r\nSubject: .+/);
  });

  it('the files that carry UI text say nothing that reads like test, demo or staging content', () => {
    // The scan reaches the text: the network error title and the bench mail lines.
    expect(textsOf(parse(join(SRC, 'api/client.ts')))).toContain('No answer from the server');
    expect(textsOf(parse(join(SRC, 'features/parsers/benchSample.ts')))).toContain('Status: Failed');
    const hits = UI_TEXT_FILES.flatMap(({ path }) =>
      textsOf(parse(join(SRC, path)))
        .filter(readsLikeTestContent)
        .map((text) => `${path}: ${text}`),
    );
    expect(hits).toEqual([]);
  });

  it('no component hard-codes such text in JSX or in a text attribute', () => {
    // JSX text and the literal values of TEXT_ATTRIBUTES; data-testid and
    // class names are not text.
    expect(textsOf(parse(join(SRC, 'features/notifications/ChannelDrawer.tsx')), true)).toContain('https://');
    expect(textsOf(parse(join(SRC, 'components/ui/Toast.tsx')), true)).toContain('Notifications');
    const hits = sourceFiles(SRC).flatMap((path) =>
      textsOf(parse(path), true)
        .filter(readsLikeTestContent)
        .map((text) => `${relative(SRC, path)}: ${text.trim()}`),
    );
    expect(hits).toEqual([]);
  });

  it('the page title, description and web manifest name the product plainly', () => {
    const index = readFileSync(join(ROOT, 'index.html'), 'utf8');
    const title = /<title>([^<]*)<\/title>/.exec(index)?.[1] ?? '';
    const description = /<meta name="description" content="([^"]*)"/.exec(index)?.[1] ?? '';
    const manifest = JSON.parse(readFileSync(join(ROOT, 'public/manifest.webmanifest'), 'utf8')) as Record<string, unknown>;
    const texts = [title, description, manifest.name, manifest.short_name, manifest.description].map(String);
    expect(texts.every((text) => text.length > 0)).toBe(true);
    expect(texts.filter(readsLikeTestContent)).toEqual([]);
  });
});
