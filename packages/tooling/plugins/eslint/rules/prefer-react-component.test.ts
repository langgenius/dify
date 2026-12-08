import { spawnSync } from 'node:child_process'
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { expect, it } from 'vite-plus/test'

type Diagnostic = {
  message: string
  labels: { span: { line: number } }[]
}

function lintFixture(source: string, fileName = 'fixture.tsx') {
  const require = createRequire(import.meta.url)
  const viteRequire = createRequire(require.resolve('vite-plus/package.json'))
  const oxlintBin = join(dirname(dirname(viteRequire.resolve('oxlint'))), 'bin', 'oxlint')
  const directory = mkdtempSync(join(tmpdir(), 'dify-prefer-react-component-'))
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
        rules: { 'dify/prefer-react-component': 'error' },
      }),
    )
    writeFileSync(join(directory, fileName), source)
    const result = spawnSync(
      process.execPath,
      [oxlintBin, '--config', join(directory, '.oxlintrc.json'), '--format', 'json', fileName],
      { cwd: directory, encoding: 'utf8' },
    )
    expect(result.error).toBeUndefined()
    expect([0, 1], result.stderr + result.stdout).toContain(result.status)
    return (JSON.parse(result.stdout).diagnostics as Diagnostic[]).map((diagnostic) => ({
      line: diagnostic.labels[0]!.span.line,
      message: diagnostic.message,
    }))
  } finally {
    rmSync(directory, { recursive: true, force: true })
  }
}

it('reports JSX- or null-returning helper functions directly invoked inside React components', () => {
  const diagnostics = lintFixture(
    [
      'function Panel({ show }: { show: boolean }) {',
      '  const renderHeader = () => <header>Title</header>',
      '  function renderBody() {',
      '    if (!show) return null',
      '    return <div>Body</div>',
      '  }',
      '  const renderFooter = () => show && <footer>Footer</footer>',
      '  return (',
      '    <section>',
      '      {renderHeader()}',
      '      {renderBody()}',
      '      {renderFooter()}',
      '    </section>',
      '  )',
      '}',
    ].join('\n'),
  )

  expect(diagnostics.map((d) => d.line)).toEqual([2, 3, 7])
  expect(diagnostics[0]!.message).toContain('"renderHeader"')
  expect(diagnostics[1]!.message).toContain('"renderBody"')
  expect(diagnostics[2]!.message).toContain('"renderFooter"')
})

it('reports helpers inside custom hooks', () => {
  const diagnostics = lintFixture(
    [
      'function useBadge(label: string) {',
      '  const renderBadge = () => <span>{label}</span>',
      '  return renderBadge()',
      '}',
    ].join('\n'),
  )

  expect(diagnostics.map((d) => d.line)).toEqual([2])
  expect(diagnostics[0]!.message).toContain('"renderBadge"')
})

it('reports directly invoked helpers wrapped in useCallback', () => {
  const diagnostics = lintFixture(
    [
      "import * as React from 'react'",
      "import { useCallback } from 'react'",
      'function Panel({ title }: { title: string }) {',
      '  const renderHeader = useCallback(() => <header>{title}</header>, [title])',
      '  const renderFooter = React.useCallback(function () {',
      '    return <footer>{title}</footer>',
      '  }, [title])',
      '  return (',
      '    <section>',
      '      {renderHeader()}',
      '      {renderFooter()}',
      '    </section>',
      '  )',
      '}',
    ].join('\n'),
  )

  expect(diagnostics.map((d) => d.line)).toEqual([4, 5])
  expect(diagnostics[0]!.message).toContain('"renderHeader"')
  expect(diagnostics[1]!.message).toContain('"renderFooter"')
})

it('allows useCallback helpers that are only passed along and functions wrapped by other calls', () => {
  expect(
    lintFixture(
      [
        "import { useCallback, useMemo } from 'react'",
        'function List({ items }: { items: string[] }) {',
        '  const renderItem = useCallback((item: string) => <li key={item}>{item}</li>, [])',
        '  const header = useMemo(() => <header />, [])',
        '  const deps = useCallback(() => null, [() => <span />])',
        '  return (',
        '    <div>',
        '      {header}',
        '      <ListRenderer renderItem={renderItem} items={items} onEmpty={deps} />',
        '    </div>',
        '  )',
        '}',
        'declare function ListRenderer(props: {',
        '  items: string[]',
        '  onEmpty: () => null',
        '  renderItem: (item: string) => unknown',
        '}): null',
        'void List',
      ].join('\n'),
    ),
  ).toEqual([])
})

it('allows top-level components, callbacks passed as props, non-JSX helpers, and uninvoked functions', () => {
  expect(
    lintFixture(
      [
        'function Header({ title }: { title: string }) {',
        '  return <header>{title}</header>',
        '}',
        'function List({ items }: { items: string[] }) {',
        '  const formatItem = (item: string) => item.toUpperCase()',
        '  const renderItem = (item: string) => <li key={item}>{formatItem(item)}</li>',
        '  const unusedRender = () => <span />',
        '  return (',
        '    <div>',
        '      <Header title={formatItem("hello")} />',
        '      <ListRenderer renderItem={renderItem} items={items} />',
        '    </div>',
        '  )',
        '}',
        'declare function ListRenderer(props: { items: string[]; renderItem: (item: string) => unknown }): null',
        'void List',
      ].join('\n'),
    ),
  ).toEqual([])
})

it('ignores async helpers and helpers returning mixed non-JSX values', () => {
  expect(
    lintFixture(
      [
        'function View({ ready }: { ready: boolean }) {',
        '  const load = async () => <div />',
        '  const getLabel = () => (ready ? <span>Yes</span> : "No")',
        '  void load()',
        '  return <div>{getLabel()}</div>',
        '}',
      ].join('\n'),
    ),
  ).toEqual([])
})
