import { expect, it } from 'vite-plus/test'
import {
  DIFF_SCOPES,
  findSuppressionsInSource,
  formatMarkdownSummary,
  formatNoticeAnnotation,
  parseDiffForSuppressions,
} from './audit-inline-suppressions.ts'

it('ignores string literals while detecting real comments in TS/TSX and shell/YAML files', () => {
  const tsSource = [
    "const text = '// oxlint-disable-next-line no-console'",
    'const block = "/* @ts-expect-error ignored */"',
    "void save({ mode: 'fast' }) // oxlint-disable-line no-alert -- reason",
    'const el = <div>{/* @ts-expect-error invalid prop */}</div>',
  ].join('\n')

  expect(findSuppressionsInSource(tsSource, 'web/app/example.tsx', new Set([1, 2, 3, 4]))).toEqual([
    {
      file: 'web/app/example.tsx',
      line: 3,
      kind: 'oxlint-disable',
      text: "void save({ mode: 'fast' }) // oxlint-disable-line no-alert -- reason",
    },
    {
      file: 'web/app/example.tsx',
      line: 4,
      kind: '@ts-expect-error',
      text: 'const el = <div>{/* @ts-expect-error invalid prop */}</div>',
    },
  ])

  expect(
    findSuppressionsInSource('# eslint-disable-next-line rule', 'scripts/ci.yml', new Set([1])),
  ).toEqual([
    {
      file: 'scripts/ci.yml',
      line: 1,
      kind: 'eslint-disable',
      text: '# eslint-disable-next-line rule',
    },
  ])
})

it('recognizes regex literals with unmatched backticks and JSX apostrophes before suppression comments', () => {
  const source = [
    'const researchCodePattern = /`([^`]+)`/g',
    'const unmatchedBacktickRegex = /`/',
    '// oxlint-disable-next-line no-console -- after regex with backtick',
    'console.log(researchCodePattern, unmatchedBacktickRegex)',
    'export const View = () => (',
    "  <p>Don't treat JSX apostrophes as string openers</p>",
    ')',
    '/*',
    '  oxlint-disable-next-line no-alert -- after JSX apostrophe',
    '*/',
    'window.confirm("ok")',
  ].join('\n')

  expect(
    findSuppressionsInSource(
      source,
      'web/features/new-rag/retrieval/results.tsx',
      new Set([1, 2, 3, 6, 8, 9, 10]),
    ),
  ).toEqual([
    {
      file: 'web/features/new-rag/retrieval/results.tsx',
      line: 3,
      kind: 'oxlint-disable',
      text: '// oxlint-disable-next-line no-console -- after regex with backtick',
    },
    {
      file: 'web/features/new-rag/retrieval/results.tsx',
      line: 9,
      kind: 'oxlint-disable',
      text: 'oxlint-disable-next-line no-alert -- after JSX apostrophe',
    },
  ])
})

it('parses added suppression comments across unified=0 diffs with accurate line numbers', () => {
  const diff = [
    'diff --git a/web/app/example.tsx b/web/app/example.tsx',
    'index 1111111..2222222 100644',
    '--- a/web/app/example.tsx',
    '+++ b/web/app/example.tsx',
    '@@ -10,0 +11,3 @@',
    '+// oxlint-disable-next-line no-console -- CLI output',
    '+console.log(1)',
    '+// An ordinary comment mentioning oxlint-disable is ignored',
    '@@ -25 +28,3 @@',
    '-// @ts-expect-error old',
    '+++count',
    '+/* eslint-disable no-debugger -- temp */',
    '+{/* @ts-expect-error invalid value in test */}',
    'diff --git a/web/app/removed.ts b/web/app/removed.ts',
    'deleted file mode 100644',
    '--- a/web/app/removed.ts',
    '+++ /dev/null',
    '@@ -1 +0,0 @@',
    '-// @ts-ignore',
    'diff --git a/packages/demo/a.ts b/packages/demo/a.ts',
    'index 3333333..4444444 100644',
    '--- a/packages/demo/a.ts',
    '+++ b/packages/demo/a.ts',
    '@@ -4,0 +5,2 @@',
    '+// @ts-ignore legacy shim',
    '+// @ts-nocheck legacy file',
  ].join('\n')

  expect(parseDiffForSuppressions(diff)).toEqual([
    {
      file: 'web/app/example.tsx',
      line: 11,
      kind: 'oxlint-disable',
      text: '// oxlint-disable-next-line no-console -- CLI output',
    },
    {
      file: 'web/app/example.tsx',
      line: 29,
      kind: 'eslint-disable',
      text: '/* eslint-disable no-debugger -- temp */',
    },
    {
      file: 'web/app/example.tsx',
      line: 30,
      kind: '@ts-expect-error',
      text: '{/* @ts-expect-error invalid value in test */}',
    },
    {
      file: 'packages/demo/a.ts',
      line: 5,
      kind: '@ts-ignore',
      text: '// @ts-ignore legacy shim',
    },
    {
      file: 'packages/demo/a.ts',
      line: 6,
      kind: '@ts-nocheck',
      text: '// @ts-nocheck legacy file',
    },
  ])
})

it('formats GitHub notice annotations and markdown step summaries', () => {
  const finding = {
    file: 'web/app/example.tsx',
    line: 12,
    kind: 'oxlint-disable' as const,
    text: '// oxlint-disable-next-line no-console -- CLI | debug',
  }

  expect(formatNoticeAnnotation(finding)).toBe(
    '::notice file=web/app/example.tsx,line=12::New inline suppression: // oxlint-disable-next-line no-console -- CLI | debug',
  )
  expect(formatMarkdownSummary([])).toBe('No new inline suppressions added.\n')
  expect(formatMarkdownSummary([finding])).toContain(
    '| `web/app/example.tsx` | 12 | `oxlint-disable` | `// oxlint-disable-next-line no-console -- CLI \\| debug` |',
  )
})

it('covers SDK, CLI, root tooling files, and all TS Common trees in DIFF_SCOPES', () => {
  expect(DIFF_SCOPES).toContain('sdks/nodejs-client')
  expect(DIFF_SCOPES).toContain('cli')
  expect(DIFF_SCOPES).toContain('web')
  expect(DIFF_SCOPES).toContain('packages')
  expect(DIFF_SCOPES).toContain(':(top,glob)*.ts')
  expect(DIFF_SCOPES).toContain(':(top,glob)*.mjs')
})

it('preserves multiline block-comment context in both diff-only and full-source modes', () => {
  const diff = [
    'diff --git a/sdks/nodejs-client/src/client.ts b/sdks/nodejs-client/src/client.ts',
    'index 1111111..2222222 100644',
    '--- a/sdks/nodejs-client/src/client.ts',
    '+++ b/sdks/nodejs-client/src/client.ts',
    '@@ -5,0 +6,4 @@',
    '+/*',
    '+  oxlint-disable-next-line no-console -- debug logging',
    '+*/',
    '+console.log(1)',
    '@@ -14,0 +19,3 @@',
    '+/*',
    '+  eslint-disable no-alert -- legacy confirmation',
    '+*/',
  ].join('\n')

  expect(parseDiffForSuppressions(diff)).toEqual([
    {
      file: 'sdks/nodejs-client/src/client.ts',
      line: 7,
      kind: 'oxlint-disable',
      text: 'oxlint-disable-next-line no-console -- debug logging',
    },
    {
      file: 'sdks/nodejs-client/src/client.ts',
      line: 20,
      kind: 'eslint-disable',
      text: 'eslint-disable no-alert -- legacy confirmation',
    },
  ])

  const fullSource = [
    'const template = `',
    '/* oxlint-disable-next-line no-console -- inside template literal */',
    '`',
    '/**',
    ' * Documents oxlint-disable behavior without suppressing anything.',
    ' */',
    '/*',
    '  oxlint-disable-next-line no-console -- inserted inside existing opener',
    '*/',
    'console.log(template)',
  ].join('\n')

  expect(findSuppressionsInSource(fullSource, 'cli/src/index.ts', new Set([2, 5, 8]))).toEqual([
    {
      file: 'cli/src/index.ts',
      line: 8,
      kind: 'oxlint-disable',
      text: 'oxlint-disable-next-line no-console -- inserted inside existing opener',
    },
  ])
})

it('detects single-line and multiline Markdown HTML suppression comments while skipping fenced code', () => {
  const markdown = [
    '# Guide',
    '<!-- eslint-disable-next-line markdown/no-html -- custom badge -->',
    '<span>Badge</span>',
    '```md',
    '<!-- eslint-disable-next-line markdown/no-html -- example inside fence -->',
    '```',
    'Inline `<!-- eslint-disable-next-line markdown/no-html -- inline code -->` sample.',
    '<!--',
    '  eslint-disable markdown/no-missing-label-refs -- multiline directive',
    '-->',
  ].join('\n')

  expect(
    findSuppressionsInSource(markdown, 'packages/tooling/README.md', new Set([2, 5, 7, 8, 9, 10])),
  ).toEqual([
    {
      file: 'packages/tooling/README.md',
      line: 2,
      kind: 'eslint-disable',
      text: '<!-- eslint-disable-next-line markdown/no-html -- custom badge -->',
    },
    {
      file: 'packages/tooling/README.md',
      line: 9,
      kind: 'eslint-disable',
      text: 'eslint-disable markdown/no-missing-label-refs -- multiline directive',
    },
  ])
})

it('does not mistake added hunk lines starting with "++ " for unified diff file headers', () => {
  const diff = [
    'diff --git a/web/app/template.ts b/web/app/template.ts',
    'index 1111111..2222222 100644',
    '--- a/web/app/template.ts',
    '+++ b/web/app/template.ts',
    '@@ -10,0 +11,4 @@',
    '+const note = `',
    '+++ header-like line inside template literal',
    '+`',
    '+// oxlint-disable-next-line no-console -- same hunk after header-like line',
    '@@ -30,0 +35,1 @@',
    '+// oxlint-disable-next-line no-alert -- later hunk in same file',
  ].join('\n')

  expect(parseDiffForSuppressions(diff)).toEqual([
    {
      file: 'web/app/template.ts',
      line: 14,
      kind: 'oxlint-disable',
      text: '// oxlint-disable-next-line no-console -- same hunk after header-like line',
    },
    {
      file: 'web/app/template.ts',
      line: 35,
      kind: 'oxlint-disable',
      text: '// oxlint-disable-next-line no-alert -- later hunk in same file',
    },
  ])
})

it('reports rules added on continuation lines of existing multiline directives without flagging description-only edits', () => {
  const source = [
    '/*',
    '  oxlint-disable-next-line',
    '    no-console,',
    '    react/exhaustive-deps',
    '  -- updated explanation only',
    '*/',
    'console.log(1)',
  ].join('\n')

  expect(findSuppressionsInSource(source, 'vite.config.ts', new Set([4, 5]))).toEqual([
    {
      file: 'vite.config.ts',
      line: 4,
      kind: 'oxlint-disable',
      text: 'react/exhaustive-deps',
    },
  ])

  expect(findSuppressionsInSource(source, 'vite.config.ts', new Set([5]))).toEqual([])
})
