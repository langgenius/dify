import { spawnSync } from 'node:child_process'
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { expect, it } from 'vite-plus/test'
import { lintConfig } from './lint.config.ts'

type Diagnostic = {
  code?: string
  filename: string
  labels: { span: { line: number } }[]
  message?: string
}

const isVitestOrRestrictedPropertyRule = (name: string) =>
  name.startsWith('vitest/') || name === 'no-restricted-properties'

const selectedRules = (
  rules: Record<string, unknown>,
  predicate: (name: string) => boolean = isVitestOrRestrictedPropertyRule,
) => Object.fromEntries(Object.entries(rules).filter(([name]) => predicate(name)))

function fixture(options?: { includeRestrictedDisable?: boolean }) {
  const require = createRequire(import.meta.url)
  const viteRequire = createRequire(require.resolve('vite-plus/package.json'))
  const oxlintBin = join(dirname(dirname(viteRequire.resolve('oxlint'))), 'bin', 'oxlint')
  const directory = mkdtempSync(join(tmpdir(), 'dify-vitest-rules-'))
  const predicate = (name: string) =>
    isVitestOrRestrictedPropertyRule(name) ||
    (Boolean(options?.includeRestrictedDisable) && name === 'dify/no-restricted-disable')
  const jsPlugins = options?.includeRestrictedDisable
    ? lintConfig.jsPlugins.filter((plugin) => typeof plugin === 'object' && plugin.name === 'dify')
    : undefined
  writeFileSync(
    join(directory, '.oxlintrc.json'),
    JSON.stringify({
      categories: lintConfig.categories,
      plugins: ['vitest'],
      ...(jsPlugins ? { jsPlugins } : {}),
      rules: { ...selectedRules(lintConfig.rules, predicate), 'no-unused-vars': 'off' },
      overrides: lintConfig.overrides
        .map((override) => ({
          ...override,
          rules: selectedRules(override.rules, predicate),
        }))
        .filter((override) => Object.keys(override.rules).length > 0),
    }),
  )

  return {
    close: () => rmSync(directory, { recursive: true, force: true }),
    lint(source: string, file: string) {
      const target = join(directory, file)
      mkdirSync(dirname(target), { recursive: true })
      writeFileSync(target, source)
      const result = spawnSync(
        process.execPath,
        [oxlintBin, '--config', '.oxlintrc.json', '--format', 'json', file],
        { cwd: directory, encoding: 'utf8' },
      )
      expect(result.error).toBeUndefined()
      expect([0, 1], result.stderr + result.stdout).toContain(result.status)
      return {
        status: result.status,
        diagnostics: JSON.parse(result.stdout).diagnostics as Diagnostic[],
      }
    },
  }
}

it('forbids toHaveClass in Dify UI and docs test files while preserving default restricted properties', () => {
  const test = fixture()
  try {
    const classSource = [
      "it('checks classes', async () => {",
      "  expect(el).toHaveClass('foo')",
      "  expect(el).not.toHaveClass('bar')",
      "  await expect.element(loc).toHaveClass('baz')",
      "  await expect.element(loc).not.toHaveClass('qux')",
      '})',
    ].join('\n')

    for (const file of [
      'packages/dify-ui/src/button/__tests__/index.spec.tsx',
      'packages/dify-ui/src/button/button.spec.tsx',
      'packages/dify-ui/src/button/__tests__/helper.ts',
      'packages/dify-ui/test-utils/helper.tsx',
      'packages/dify-ui-docs/src/ui/__tests__/index.spec.tsx',
      'packages/dify-ui-docs/src/ui/button.test.tsx',
    ]) {
      expect(
        test.lint(classSource, file).diagnostics.map((d) => [d.code, d.labels[0]!.span.line]),
      ).toEqual([
        ['eslint(no-restricted-properties)', 2],
        ['eslint(no-restricted-properties)', 3],
        ['eslint(no-restricted-properties)', 4],
        ['eslint(no-restricted-properties)', 5],
      ])
    }

    expect(
      test
        .lint('void el.__proto__', 'packages/dify-ui/src/button/__tests__/proto.spec.ts')
        .diagnostics.map((d) => [d.code, d.labels[0]!.span.line]),
    ).toEqual([['eslint(no-restricted-properties)', 1]])

    expect(test.lint(classSource, 'web/app/components/button.spec.tsx').diagnostics).toEqual([])
    expect(
      test.lint("export const c = el.toHaveClass('foo')", 'packages/dify-ui/src/button/index.tsx')
        .diagnostics,
    ).toEqual([])
  } finally {
    test.close()
  }
})

it('enforces native Vitest correctness rules while allowing helper assertions, two-arg expect, and documented skips', () => {
  const test = fixture()
  try {
    const broken = test.lint(
      [
        "describe('broken describe')",
        "describe('suite', () => {",
        '  beforeEach(() => {})',
        '  beforeEach(() => {})',
        '  expect(1).toBe(1)',
        "  it('no assertions', () => {",
        '    const x = 1',
        '  })',
        "  it('conditional expect', () => {",
        '    if (flag) expect(1).toBe(1)',
        '  })',
        "  it('missing matcher', () => {",
        '    expect(1)',
        '  })',
        "  it('unawaited rejects', () => {",
        '    expect(Promise.reject(new Error())).rejects.toThrow()',
        '  })',
        "  it('unawaited poll', async () => {",
        '    expect.poll(() => 1).toBe(1)',
        '  })',
        "  it('promise chain expect', () => {",
        '    Promise.resolve(1).then((n) => { expect(n).toBe(1) })',
        '  })',
        '})',
      ].join('\n'),
      'web/app/broken.spec.ts',
    )
    const entries = broken.diagnostics
      .map((d) => [d.labels[0]!.span.line, d.code ?? ''] as const)
      .sort(([lineA, codeA], [lineB, codeB]) => lineA - lineB || codeA.localeCompare(codeB))
    expect(entries).toEqual([
      [1, 'vitest(valid-describe-callback)'],
      [4, 'vitest(no-duplicate-hooks)'],
      [5, 'vitest(no-standalone-expect)'],
      [6, 'vitest(expect-expect)'],
      [9, 'vitest(expect-expect)'],
      [10, 'vitest(no-conditional-expect)'],
      [13, 'vitest(valid-expect)'],
      [16, 'vitest(valid-expect)'],
      [19, 'vitest(require-awaited-expect-poll)'],
      [22, 'vitest(valid-expect-in-promise)'],
    ])

    const valid = test.lint(
      [
        "it('uses two-arg expect', () => {",
        "  expect([0, 1], 'status').toContain(1)",
        '})',
        "it('uses expectTypeOf', () => {",
        '  expectTypeOf<string>().toEqualTypeOf<string>()',
        '})',
        "it('uses expectVisualThemes', async () => {",
        '  await expectVisualThemes(() => null)',
        '})',
        "it('uses assert helper', () => {",
        '  assert(true)',
        '})',
        "it.skip('documented flake', () => {",
        '  expect(1).toBe(1)',
        '})',
        "describeVisual('visual', {",
        '  a: {',
        '    render: () => null,',
        '    play: async () => {',
        '      await expect.poll(() => 1).toBe(1)',
        '    },',
        '  },',
        '})',
      ].join('\n'),
      'packages/dify-ui/src/valid/__tests__/index.spec.tsx',
    )
    expect(valid.diagnostics).toEqual([])

    // Enforce vitest rules in sdks/nodejs-client as well.
    expect(
      test
        .lint("it('no assertions', () => {})", 'sdks/nodejs-client/src/client.test.ts')
        .diagnostics.map((d) => d.code),
    ).toEqual(['vitest(expect-expect)'])
  } finally {
    test.close()
  }
})

it('allows node:test imports in openapi-content-mapper mjs suites while enforcing vitest/no-import-node-test elsewhere', () => {
  const test = fixture()
  try {
    const source = "import { test } from 'node:test'\ntest('ok', () => {})\n"
    expect(test.lint(source, 'web/app/node-test.spec.ts').diagnostics.map((d) => d.code)).toEqual([
      'vitest(no-import-node-test)',
    ])
    expect(
      test
        .lint(source, 'packages/openapi-content-mapper/src/node-test.test.mjs')
        .diagnostics.map((d) => d.code),
    ).toEqual(['vitest(no-import-node-test)'])
    for (const file of [
      'packages/openapi-content-mapper/test/example.test.mjs',
      'packages/openapi-content-mapper/integration/example.test.mjs',
    ]) {
      expect(test.lint(source, file).diagnostics).toEqual([])
    }
  } finally {
    test.close()
  }
})

it('disallows inline disabling of vitest/valid-expect and vitest/no-conditional-expect with remediation hints while allowing remaining test-only exceptions', () => {
  const test = fixture({ includeRestrictedDisable: true })
  try {
    const result = test.lint(
      [
        "it('checks disallowed vitest disables', async () => {",
        '  // oxlint-disable-next-line vitest/valid-expect -- Deferred reject.',
        '  const rejected = expect(Promise.reject(new Error())).rejects.toThrow()',
        '  await rejected',
        '  // oxlint-disable-next-line vitest/no-conditional-expect -- Branch check.',
        '  if (flag) expect(1).toBe(1)',
        '  // oxlint-disable-next-line typescript/prefer-promise-reject-errors, unicorn/error-message -- Test exceptions.',
        "  await expect(Promise.reject('non-error')).rejects.toBe('non-error')",
        '})',
      ].join('\n'),
      'web/app/disallowed-vitest-disable.spec.ts',
    )
    expect(
      result.diagnostics.map((d) => ({
        code: d.code,
        line: d.labels[0]!.span.line,
        message: d.message,
      })),
    ).toEqual([
      {
        code: 'dify(no-restricted-disable)',
        line: 2,
        message:
          "Inline disabling 'vitest/valid-expect' is not allowed. Attach a synchronous rejection handler (for example, void promise.catch(() => {})) before advancing timers or triggering cleanup, then directly await expect(promise).rejects.",
      },
      {
        code: 'dify(no-restricted-disable)',
        line: 5,
        message:
          "Inline disabling 'vitest/no-conditional-expect' is not allowed. Split conditional assertions into dedicated test cases, assert preconditions unconditionally before narrowing, or use expect(...).rejects / toThrow instead of try/catch expect blocks.",
      },
    ])
  } finally {
    test.close()
  }
})
