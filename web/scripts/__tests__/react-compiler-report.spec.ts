// @vitest-environment node

import type { Snapshot } from '../react-compiler-report'
import * as compiler from 'oxc-transform-react'
import { compare, diff, readFunctions } from '../react-compiler-report'

const skippedFunction = (file: string, name: string) => ({ file, name, line: 1, reason: 'finally' })
const snapshot = (
  compiled: string[],
  uncompiled: Snapshot['uncompiled'] = [],
  version = '1.0.0',
): Snapshot => ({ version: 1, compiler: version, compiled, uncompiled })

describe('readFunctions', () => {
  it('names functions and separates compiled from skipped ones', () => {
    const { compiled, uncompiled } = readFunctions(
      compiler,
      'view.tsx',
      `import { memo } from 'react'
export function Declared({ value }) {
  return <p>{value}</p>
}
export const Wrapped = memo(({ save, done }) => {
  const submit = async () => {
    try {
      await save()
    } finally {
      done()
    }
  }
  return <button onClick={submit} />
})
export const OptedOut = ({ value }) => {
  'use no memo'
  return <p>{value}</p>
}
export default memo(function ({ value }) {
  return <p>{value}</p>
})
`,
    )

    expect(compiled).toEqual(['view.tsx#Declared', 'view.tsx#(anonymous)'])
    expect(uncompiled).toEqual([
      { file: 'view.tsx', name: 'Wrapped', line: 5, reason: expect.stringContaining('finally') },
      { file: 'view.tsx', name: 'OptedOut', line: 15, reason: "Opts out with 'use no memo'" },
    ])
  })

  it('rejects a file that cannot be parsed', () => {
    expect(() => readFunctions(compiler, 'view.tsx', 'const = ')).toThrow('Cannot compile view.tsx')
  })
})

describe('diff', () => {
  it('distinguishes functions that stop compiling from new ones', () => {
    const { skipped, resolved } = diff(
      snapshot(['a.tsx#Form']),
      snapshot([], [skippedFunction('a.tsx', 'Form'), skippedFunction('a.tsx', 'Added')]),
    )

    expect(skipped.map(({ name, note }) => [name, note])).toEqual([
      ['Form', 'Compiled before'],
      ['Added', 'New or renamed'],
    ])
    expect(resolved).toEqual([])
  })

  it('distinguishes functions that start compiling from removed ones', () => {
    const { skipped, resolved } = diff(
      snapshot([], [skippedFunction('a.tsx', 'Form'), skippedFunction('a.tsx', 'Removed')]),
      snapshot(['a.tsx#Form']),
    )

    expect(skipped).toEqual([])
    expect(resolved.map(({ name, note }) => [name, note])).toEqual([
      ['Form', 'Compiles now'],
      ['Removed', 'Removed or renamed'],
    ])
  })

  it('ignores a skipped function that moves to another file', () => {
    const { skipped, resolved } = diff(
      snapshot([], [skippedFunction('a.tsx', 'Form')]),
      snapshot([], [skippedFunction('b.tsx', 'Form')]),
    )

    expect(skipped).toEqual([])
    expect(resolved).toEqual([])
  })

  it('reports functions with the same name that change in opposite directions', () => {
    const { skipped, resolved } = diff(
      snapshot(['a.ts#useConfig'], [skippedFunction('b.ts', 'useConfig')]),
      snapshot(['b.ts#useConfig'], [skippedFunction('a.ts', 'useConfig')]),
    )

    expect(skipped.map(({ file, note }) => [file, note])).toEqual([['a.ts', 'Compiled before']])
    expect(resolved.map(({ file, note }) => [file, note])).toEqual([['b.ts', 'Compiles now']])
  })

  it('reports a function that stops compiling while one with the same name moves', () => {
    const { skipped, resolved } = diff(
      snapshot(['a.ts#useConfig'], [skippedFunction('b.ts', 'useConfig')]),
      snapshot([], [skippedFunction('a.ts', 'useConfig'), skippedFunction('c.ts', 'useConfig')]),
    )

    expect(skipped.map(({ file, note }) => [file, note])).toEqual([['a.ts', 'Compiled before']])
    expect(resolved).toEqual([])
  })
})

describe('compare', () => {
  it('reports no change when the same functions are skipped', () => {
    const current = snapshot(['a.tsx#Form'], [skippedFunction('a.tsx', 'List')])
    const { report, changed } = compare(current, current)

    expect(changed).toBe(false)
    expect(report).toContain('No function changed.')
    expect(report).not.toContain('This can cause bugs')
    expect(report).not.toContain('Compiler version')
  })

  it('lists changed functions and a new compiler version', () => {
    const { report, changed } = compare(
      snapshot(['a.tsx#Form']),
      snapshot([], [{ ...skippedFunction('a.tsx', 'Form'), reason: 'a | b' }], '1.1.0'),
    )

    expect(changed).toBe(true)
    expect(report).toContain('| Compiled | 1 → 0 | −1 |')
    expect(report).toContain('| Not compiled | 0 → 1 | +1 |')
    expect(report).toContain('a.tsx:1')
    expect(report).toContain('This can cause bugs')
    expect(report).toContain('a &#124; b')
    expect(report).toContain('Compiler version: 1.0.0 → 1.1.0.')
  })
})
