import { expect, it } from 'vite-plus/test'
import {
  DIFF_SCOPES,
  extractCommentSegments,
  findSuppressionsInSource,
  formatMarkdownSummary,
  formatNoticeAnnotation,
  parseDiffForSuppressions,
} from './audit-inline-suppressions.ts'

it('extracts comment segments while ignoring string literals', () => {
  expect(extractCommentSegments("const text = '// oxlint-disable-next-line no-console'")).toEqual(
    [],
  )
  expect(extractCommentSegments('const text = "/* @ts-expect-error ignored */"')).toEqual([])
  expect(
    extractCommentSegments("void save({ mode: 'fast' }) // oxlint-disable-line no-alert -- reason"),
  ).toEqual([' oxlint-disable-line no-alert -- reason'])
  expect(extractCommentSegments('  {/* @ts-expect-error invalid prop */}')).toEqual([
    ' @ts-expect-error invalid prop ',
  ])
  expect(extractCommentSegments('# eslint-disable-next-line rule', 'scripts/ci.yml')).toEqual([
    ' eslint-disable-next-line rule',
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
    '@@ -25 +28 @@',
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

it('covers SDK, CLI, and all TS Common trees in DIFF_SCOPES', () => {
  expect(DIFF_SCOPES).toContain('sdks/nodejs-client')
  expect(DIFF_SCOPES).toContain('cli')
  expect(DIFF_SCOPES).toContain('web')
  expect(DIFF_SCOPES).toContain('packages')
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

  // Also catches a directive line inserted inside an already-open block comment when reading the full file.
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
