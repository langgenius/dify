import { spawnSync } from 'node:child_process'
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { expect, it } from 'vite-plus/test'

type Diagnostic = {
  code: string
  message: string
  severity: string
  labels: { span: { line: number } }[]
}

function lintFixture(source: string, rules: Record<string, unknown>) {
  const require = createRequire(import.meta.url)
  const viteRequire = createRequire(require.resolve('vite-plus/package.json'))
  const oxlintBin = join(dirname(dirname(viteRequire.resolve('oxlint'))), 'bin', 'oxlint')
  const directory = mkdtempSync(join(tmpdir(), 'dify-restricted-disable-'))
  try {
    writeFileSync(
      join(directory, 'plugin.mjs'),
      `export { default } from ${JSON.stringify(require.resolve('../index.ts'))};`,
    )
    writeFileSync(
      join(directory, '.oxlintrc.json'),
      JSON.stringify({
        categories: { correctness: 'off' },
        jsPlugins: ['./plugin.mjs'],
        options: { respectEslintDisableDirectives: false },
        rules,
      }),
    )
    writeFileSync(join(directory, 'fixture.jsx'), source)
    const result = spawnSync(
      process.execPath,
      [oxlintBin, '--config', join(directory, '.oxlintrc.json'), '--format', 'json', 'fixture.jsx'],
      {
        cwd: directory,
        encoding: 'utf8',
      },
    )
    expect(result.error).toBeUndefined()
    expect([0, 1], result.stderr + result.stdout).toContain(result.status)
    return JSON.parse(result.stdout).diagnostics as Diagnostic[]
  } finally {
    rmSync(directory, { recursive: true, force: true })
  }
}

it('permits allowlisted rules across oxlint, eslint, JSX, and bounded block directives', () => {
  const diagnostics = lintFixture(
    [
      '// oxlint-disable-next-line no-console -- CLI output.',
      'console.log(1);',
      '// eslint-disable-next-line no-restricted-imports -- Legacy boundary.',
      "import foo from 'foo';",
      '/* oxlint-disable no-console, no-restricted-imports -- Scoped block. */',
      'console.log(foo);',
      '/* oxlint-enable no-console, no-restricted-imports */',
      'const content = <div>',
      '  {/* oxlint-disable-next-line jsx-a11y/no-autofocus -- Intentional focus transfer. */}',
      '  <input autoFocus />',
      '</div>;',
    ].join('\n'),
    {
      'dify/no-restricted-disable': [
        'error',
        {
          allow: ['no-console', 'no-restricted-imports', 'jsx-a11y/no-autofocus'],
        },
      ],
    },
  )
  expect(diagnostics).toEqual([])
})

it('rejects non-allowlisted rules while permitting allowlisted peers in the same directive', () => {
  const diagnostics = lintFixture(
    [
      '// oxlint-disable-next-line react/exhaustive-deps -- Bypass.',
      'const a = 1;',
      '// oxlint-disable-next-line no-console, typescript/no-explicit-any -- Mixed.',
      'const b = 2;',
      '/* eslint-disable no-debugger -- Legacy block. */',
      'const c = 3;',
      '/* eslint-enable no-debugger */',
    ].join('\n'),
    {
      'dify/no-restricted-disable': [
        'error',
        {
          allow: ['no-console'],
        },
      ],
    },
  )

  expect(
    diagnostics.map(({ code, message, labels }) => ({ code, message, line: labels[0]!.span.line })),
  ).toEqual([
    {
      code: 'dify(no-restricted-disable)',
      message:
        "Inline disabling 'react/exhaustive-deps' is not allowed. Fix the underlying issue, configure intentional file-level overrides in packages/tooling/lint.config.ts, or baseline legacy debt via oxlint-suppressions.json.",
      line: 1,
    },
    {
      code: 'dify(no-restricted-disable)',
      message:
        "Inline disabling 'typescript/no-explicit-any' is not allowed. Fix the underlying issue, configure intentional file-level overrides in packages/tooling/lint.config.ts, or baseline legacy debt via oxlint-suppressions.json.",
      line: 3,
    },
    {
      code: 'dify(no-restricted-disable)',
      message:
        "Inline disabling 'no-debugger' is not allowed. Fix the underlying issue, configure intentional file-level overrides in packages/tooling/lint.config.ts, or baseline legacy debt via oxlint-suppressions.json.",
      line: 5,
    },
  ])
})

it('uses configured rule-specific hint messages when rejecting restricted rules', () => {
  const hint = 'Use unknown, generics, or a narrow domain type instead of suppressing any inline.'
  const diagnostics = lintFixture(
    '// oxlint-disable-next-line typescript/no-explicit-any -- Escape hatch.\nconst x = 1;',
    {
      'dify/no-restricted-disable': [
        'error',
        {
          allow: [],
          hints: {
            'typescript/no-explicit-any': hint,
          },
        },
      ],
    },
  )

  expect(diagnostics).toHaveLength(1)
  expect(diagnostics[0]!.code).toBe('dify(no-restricted-disable)')
  expect(diagnostics[0]!.message).toBe(
    `Inline disabling 'typescript/no-explicit-any' is not allowed. ${hint}`,
  )
})

it('always forbids meta-governance rules even if mistakenly included in allow', () => {
  const diagnostics = lintFixture(
    [
      '// oxlint-disable-next-line dify/no-restricted-disable -- Bypass.',
      'const a = 1;',
      '// oxlint-disable-next-line dify/no-file-wide-disable -- Bypass.',
      'const b = 2;',
      '// oxlint-disable-next-line dify/require-disable-directive-description -- Bypass.',
      'const c = 3;',
      '// oxlint-disable-next-line unicorn/no-abusive-eslint-disable -- Bypass.',
      'const d = 4;',
    ].join('\n'),
    {
      'dify/no-restricted-disable': [
        'error',
        {
          allow: [
            'dify/no-restricted-disable',
            'dify/no-file-wide-disable',
            'dify/require-disable-directive-description',
            'unicorn/no-abusive-eslint-disable',
          ],
          hints: {
            'dify/no-restricted-disable': 'Should be ignored for meta rules.',
          },
        },
      ],
    },
  )

  expect(
    diagnostics.map(({ code, message, labels }) => ({ code, message, line: labels[0]!.span.line })),
  ).toEqual([
    {
      code: 'dify(no-restricted-disable)',
      message:
        "Inline disabling meta-governance rule 'dify/no-restricted-disable' is permanently forbidden.",
      line: 1,
    },
    {
      code: 'dify(no-restricted-disable)',
      message:
        "Inline disabling meta-governance rule 'dify/no-file-wide-disable' is permanently forbidden.",
      line: 3,
    },
    {
      code: 'dify(no-restricted-disable)',
      message:
        "Inline disabling meta-governance rule 'dify/require-disable-directive-description' is permanently forbidden.",
      line: 5,
    },
    {
      code: 'dify(no-restricted-disable)',
      message:
        "Inline disabling meta-governance rule 'unicorn/no-abusive-eslint-disable' is permanently forbidden.",
      line: 7,
    },
  ])
})

it('ignores enable directives and empty disable directives cleanly', () => {
  const diagnostics = lintFixture(
    [
      '// oxlint-disable-next-line',
      'const a = 1;',
      '/* oxlint-enable no-console, react/exhaustive-deps */',
      '/* eslint-enable dify/no-restricted-disable */',
    ].join('\n'),
    {
      'dify/no-restricted-disable': ['error', { allow: [] }],
    },
  )

  expect(diagnostics).toEqual([])
})

it('still rejects attempts to self-disable dify/no-restricted-disable via block or disable-line directives', () => {
  const diagnostics = lintFixture(
    [
      '/* oxlint-disable dify/no-restricted-disable -- Attempted block bypass. */',
      '// oxlint-disable-next-line no-console -- Masked inside block.',
      'console.log(1);',
      '/* oxlint-enable dify/no-restricted-disable */',
      'const x = 1; // oxlint-disable-line dify/no-restricted-disable -- Attempted line bypass.',
    ].join('\n'),
    {
      'dify/no-restricted-disable': ['error', { allow: [] }],
    },
  )

  expect(diagnostics.map(({ code, message }) => ({ code, message }))).toEqual([
    {
      code: 'dify(no-restricted-disable)',
      message:
        "Inline disabling meta-governance rule 'dify/no-restricted-disable' is permanently forbidden.",
    },
    {
      code: 'dify(no-restricted-disable)',
      message:
        "Inline disabling 'no-console' is not allowed. Fix the underlying issue, configure intentional file-level overrides in packages/tooling/lint.config.ts, or baseline legacy debt via oxlint-suppressions.json.",
    },
    {
      code: 'dify(no-restricted-disable)',
      message:
        "Inline disabling meta-governance rule 'dify/no-restricted-disable' is permanently forbidden.",
    },
  ])
})

it('still reports diagnostics when an unclosed file-wide self-disable covers the entire file', () => {
  const diagnostics = lintFixture(
    [
      '/* oxlint-disable dify/no-restricted-disable, dify/no-file-wide-disable -- Attempted file-wide bypass. */',
      '// oxlint-disable-next-line react/exhaustive-deps -- Hidden inside unclosed self-disable.',
      'const x = 1; // oxlint-disable-line dify/no-restricted-disable -- Also mask last line.',
    ].join('\n'),
    {
      'dify/no-restricted-disable': ['error', { allow: [] }],
      'dify/no-file-wide-disable': 'error',
    },
  )

  expect(diagnostics.map(({ code, message }) => ({ code, message }))).toEqual([
    {
      code: 'dify(no-restricted-disable)',
      message:
        "Inline disabling meta-governance rule 'dify/no-restricted-disable' is permanently forbidden.",
    },
    {
      code: 'dify(no-restricted-disable)',
      message:
        "Inline disabling meta-governance rule 'dify/no-file-wide-disable' is permanently forbidden.",
    },
    {
      code: 'dify(no-restricted-disable)',
      message:
        "Inline disabling 'react/exhaustive-deps' is not allowed. Fix the underlying issue, configure intentional file-level overrides in packages/tooling/lint.config.ts, or baseline legacy debt via oxlint-suppressions.json.",
    },
    {
      code: 'dify(no-restricted-disable)',
      message:
        "Inline disabling meta-governance rule 'dify/no-restricted-disable' is permanently forbidden.",
    },
  ])
})
