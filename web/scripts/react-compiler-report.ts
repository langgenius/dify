import { execFileSync } from 'node:child_process'
import { appendFile, mkdir, readFile, writeFile } from 'node:fs/promises'
import { createRequire } from 'node:module'
import { dirname, join, resolve } from 'node:path'

type UncompiledFunction = { file: string; name: string; line: number; reason: string }
export type Snapshot = {
  version: 1
  compiler: string
  /** `file#name` of each compiled function. */
  compiled: string[]
  /** Functions that the compiler skips, including those that opt out with `'use no memo'`. */
  uncompiled: UncompiledFunction[]
}
type Compiler = Pick<typeof import('oxc-transform-react'), 'transformSync'>

const SOURCES = ['web/*.ts', 'web/*.tsx', 'packages/dify-ui/src/*.ts', 'packages/dify-ui/src/*.tsx']
const NOT_SHIPPED =
  /\.(?:spec|test|stories)\.|\.d\.ts$|\/__(?:tests|mocks)__\/|^web\/(?:(?:test|scripts|plugins)\/|[^/]+$)/
const MAX_ROWS = 20

/** Names a component or hook, whose span excludes `const Name =` and wrappers such as `memo()`. */
function functionName(source: string, start: number) {
  const declared = /^(?:async\s+)?function\s+([\w$]+)/.exec(source.slice(start, start + 200))
  if (declared) return declared[1]!
  const statement = source
    .slice(0, start)
    .split(/\n(?=[a-z])/)
    .at(-1)!
  return /^(?:export\s+)?(?:const|let|var)\s+([\w$]+)/.exec(statement)?.[1] ?? '(anonymous)'
}

export function readFunctions(compiler: Compiler, file: string, source: string) {
  const result = compiler.transformSync(file, source, {
    reactCompiler: { reportCompilationOutcomes: true },
  })
  const outcomes = result.compilationOutcomes ?? []
  if (!outcomes.length && result.errors.length)
    throw new Error(`Cannot compile ${file}: ${result.errors[0]!.message}`)
  const compiled: string[] = []
  const uncompiled: UncompiledFunction[] = []
  for (const { kind, reason, start } of outcomes) {
    const name = functionName(source, start)
    if (kind === 'compiled') {
      compiled.push(`${file}#${name}`)
    } else {
      uncompiled.push({
        file,
        name,
        line: source.slice(0, start).split('\n').length,
        // Drop the name of the compiler pass, such as `(BuildHIR::lowerStatement) `.
        reason:
          kind === 'optedOut'
            ? "Opts out with 'use no memo'"
            : (reason?.replace(/^(?:\([^)]*\)|\[[^\]]*\])\s*/, '') ?? 'Unknown reason'),
      })
    }
  }
  return { compiled, uncompiled }
}

async function collect(root: string): Promise<Snapshot> {
  // Each revision compiles with the version it installs.
  const require = createRequire(resolve(root, 'web/package.json'))
  const compiler = require('oxc-transform-react') as Compiler
  const { version } = require('oxc-transform-react/package.json') as { version: string }
  const files = execFileSync('git', ['ls-files', '-z', '--', ...SOURCES], {
    cwd: root,
    encoding: 'utf8',
    maxBuffer: 64 * 1024 * 1024,
  })
    .split('\0')
    .filter((file) => file && !NOT_SHIPPED.test(file))
  const snapshot: Snapshot = { version: 1, compiler: version, compiled: [], uncompiled: [] }
  for (const file of files) {
    const functions = readFunctions(compiler, file, await readFile(join(root, file), 'utf8'))
    snapshot.compiled.push(...functions.compiled)
    snapshot.uncompiled.push(...functions.uncompiled)
  }
  if (!snapshot.compiled.length) throw new Error('React Compiler did not compile any function.')
  return snapshot
}

function parseSnapshot(text: string): Snapshot {
  const snapshot = JSON.parse(text) as Partial<Snapshot> | null
  if (
    snapshot?.version !== 1 ||
    !Array.isArray(snapshot.compiled) ||
    !Array.isArray(snapshot.uncompiled)
  )
    throw new Error('Invalid React Compiler snapshot.')
  return snapshot as Snapshot
}

/** Returns the items of `items` left after each item of `others` cancels one with the same key. */
function subtract<T>(items: T[], others: T[], key: (item: T) => string) {
  const counts = new Map<string, number>()
  for (const other of others) counts.set(key(other), (counts.get(key(other)) ?? 0) + 1)
  return items.filter((item) => {
    const count = counts.get(key(item)) ?? 0
    if (count) counts.set(key(item), count - 1)
    return !count
  })
}

export function diff(base: Snapshot, merged: Snapshot) {
  const id = ({ file, name }: UncompiledFunction) => `${file}#${name}`
  const added = subtract(merged.uncompiled, base.uncompiled, id)
  const removed = subtract(base.uncompiled, merged.uncompiled, id)
  const compiledBefore = new Set(base.compiled)
  const compiledNow = new Set(merged.compiled)
  const regressed = added.filter((fn) => compiledBefore.has(id(fn)))
  const fixed = removed.filter((fn) => compiledNow.has(id(fn)))
  // A function that moved to another file without changing its name is not a change. Many hooks
  // share a name, so match only functions that have no counterpart in their own file.
  const appeared = added.filter((fn) => !compiledBefore.has(id(fn)))
  const disappeared = removed.filter((fn) => !compiledNow.has(id(fn)))
  const name = (fn: UncompiledFunction) => (fn.name === '(anonymous)' ? id(fn) : fn.name)
  const withNote = (functions: UncompiledFunction[], note: string) =>
    functions.map((fn) => ({ ...fn, note }))
  return {
    skipped: [
      ...withNote(regressed, 'Compiled before'),
      ...withNote(subtract(appeared, disappeared, name), 'New or renamed'),
    ],
    resolved: [
      ...withNote(fixed, 'Compiles now'),
      ...withNote(subtract(disappeared, appeared, name), 'Removed or renamed'),
    ],
  }
}

const code = (text: string) =>
  `<code>${text.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('|', '&#124;')}</code>`

function table(functions: ReturnType<typeof diff>['skipped']) {
  const rows = functions
    .slice(0, MAX_ROWS)
    .map(
      (fn) =>
        `| ${code(fn.name)}<br>${code(`${fn.file}:${fn.line}`)} | ${fn.note} | ${fn.reason.replaceAll('|', '&#124;').replaceAll('\n', ' ')} |`,
    )
  const hidden = functions.length - rows.length
  return [
    '| Function | Change | Reason |',
    '| --- | --- | --- |',
    ...rows,
    ...(hidden ? ['', `${hidden} more in the snapshots.`] : []),
  ]
}

export function compare(base: Snapshot, merged: Snapshot) {
  const { skipped, resolved } = diff(base, merged)
  const change = (a: number, b: number) => (a === b ? '0' : b > a ? `+${b - a}` : `−${a - b}`)
  const coverage = ({ compiled, uncompiled }: Snapshot) =>
    `${((compiled.length / (compiled.length + uncompiled.length)) * 100).toFixed(1)}%`
  const lines = [
    '## React Compiler',
    '',
    '| Components and hooks | Base → Merge | Change |',
    '| --- | ---: | ---: |',
    `| Compiled | ${base.compiled.length} → ${merged.compiled.length} | ${change(base.compiled.length, merged.compiled.length)} |`,
    `| Not compiled | ${base.uncompiled.length} → ${merged.uncompiled.length} | ${change(base.uncompiled.length, merged.uncompiled.length)} |`,
    `| Coverage | ${coverage(base)} → ${coverage(merged)} | |`,
    '',
  ]
  if (skipped.length) {
    lines.push(
      `### 🟠 ${skipped.length} no longer compiled or new without compiling`,
      '',
      ...table(skipped),
      '',
      '**This can cause bugs, not just slower renders.** For example, an effect may run in a loop, or a form may lose its input.',
      '',
      'Nothing in these functions is cached automatically, so each render creates new objects and functions. Check that no code needs one to stay the same, such as an effect dependency, an identity comparison, or a store. Keep those in `useMemo`, `useCallback`, or `useState`. Otherwise no change is needed; do not wrap `try`/`finally` only to satisfy this report.',
      '',
    )
  }
  if (resolved.length) {
    lines.push(
      '<details>',
      `<summary>🟢 ${resolved.length} no longer skipped</summary>`,
      '',
      ...table(resolved),
      '',
      '</details>',
      '',
    )
  }
  if (!skipped.length && !resolved.length) lines.push('No function changed.', '')
  if (base.compiler !== merged.compiler)
    lines.push(`Compiler version: ${base.compiler} → ${merged.compiler}.`, '')
  return { report: lines.join('\n'), changed: skipped.length > 0 || resolved.length > 0 }
}

async function main() {
  const [command, first, second, output] = process.argv.slice(2)
  if (command === 'collect' && first && second) {
    await mkdir(dirname(resolve(second)), { recursive: true })
    await writeFile(second, `${JSON.stringify(await collect(first))}\n`)
  } else if (command === 'compare' && first && second && output) {
    const { report, changed } = compare(
      parseSnapshot(await readFile(first, 'utf8')),
      parseSnapshot(await readFile(second, 'utf8')),
    )
    // The bundle analysis writes the first part of the same report.
    await appendFile(output, `\n${report}`)
    if (process.env.GITHUB_OUTPUT)
      await appendFile(process.env.GITHUB_OUTPUT, `compiler-changed=${changed}\n`)
  } else {
    throw new Error(
      'Usage: collect <repository> <json> | compare <base.json> <merge.json> <report.md>',
    )
  }
}
if (import.meta.main)
  main().catch((error: unknown) => {
    console.error(error)
    process.exitCode = 1
  })
