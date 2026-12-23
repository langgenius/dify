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
    ]),
  ).toEqual([1, 2, 3])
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
