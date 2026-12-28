import { expect, it } from 'vite-plus/test'
import { lintRule } from './lint-fixture.ts'

const lint = (source: string[]) =>
  lintRule('no-handwritten-skeleton', source.join('\n'), 'fixture.tsx')

it('reports placeholders drawn with a pulse or the placeholder color on plain elements', () => {
  expect(
    lint([
      'const a = <div className="h-8 w-24 animate-pulse rounded-lg bg-state-base-hover" />',
      'const b = <span className="h-2 w-20 rounded-xs bg-text-quaternary opacity-20" />',
      'const c = <span className="h-2 w-20 rounded-xs bg-text-quaternary/20" />',
      "const d = <div className={cn('h-2', wide && 'motion-safe:animate-pulse')} />",
      "const e = <div className={cn('h-2 bg-text-quaternary!', 'opacity-20', className)} />",
    ]),
  ).toEqual([1, 2, 3, 4, 5])
})

it('reports a constant of the file once, however many elements draw with it', () => {
  expect(
    lint([
      "const placeholder = 'bg-text-quaternary opacity-20'",
      "const color = 'bg-text-quaternary'",
      "const pulse = wide ? 'animate-pulse' : ''",
      'function Row() {',
      '  return rows.map((row) => <span className={cn(placeholder, row.className)} />)',
      '}',
      'const a = <span className={placeholder} />',
      "const b = <span className={cn(color, 'opacity-20')} />",
      "const c = <span className={'h-2 ' + pulse} />",
      "const d = <span className={cn(placeholder, 'animate-pulse')} />",
    ]),
  ).toEqual([1, 2, 3, 10])
})

it('follows a constant through another one, an object and a callback', () => {
  expect(
    lint([
      "const color = 'bg-text-quaternary/20'",
      "const shape = cn('h-2', color)",
      'const a = <span className={shape} />',
      "const styles = { idle: 'h-2', loading: 'animate-pulse' } as const",
      'const b = <span className={styles.loading} />',
      "const pulse = 'animate-pulse'",
      'const c = <Toggle render={<button className={(state) => cn(state.busy && pulse)} />} />',
    ]),
  ).toEqual([1, 4, 6])
})

it('ignores constants that never reach the class name together', () => {
  expect(
    lint([
      "const styles = { idle: 'h-2', loading: 'animate-pulse' }",
      'const a = <span className={styles.idle} />',
      "const pulse = 'animate-pulse'",
      "const b = <span className={kind === pulse ? 'h-2' : 'h-3'} />",
      "const [motion] = useState('animate-pulse')",
      'const c = <span className={motion} />',
      "const d = <span className={active ? 'bg-text-quaternary' : 'opacity-50'} />",
      "const e = <span className={cn({ pulse: active }, pulse && 'h-2')} />",
      'function Row({ pulse }) {',
      '  return <span className={pulse} />',
      '}',
    ]),
  ).toEqual([])
})

it('reports an element once when it uses both', () => {
  expect(
    lint(["const a = <div className={cn('animate-pulse', 'bg-text-quaternary opacity-20')} />"]),
  ).toEqual([1])
})

it('allows components, solid dots, hover colors, other animations, and stopping a pulse', () => {
  expect(
    lint([
      'const a = <StatusDot className="animate-pulse motion-reduce:animate-none" />',
      'const b = <span className="text-text-quaternary" />',
      'const c = <span className="animate-spin" />',
      'const d = <span className="animate-none bg-state-base-hover" />',
      'const e = <Skeleton className="size-10" />',
      'const f = <span className="size-2 rounded-full bg-text-quaternary" />',
      'const g = <button className="opacity-50 hover:bg-text-quaternary/20" />',
      'const h = <span className="size-2 rounded-full bg-text-quaternary hover:opacity-80" />',
      "const loading = 'animate-pulse'",
      'const i = <StatusDot className={loading} />',
      "const j = <span className='size-2' title={loading} />",
    ]),
  ).toEqual([])
})
