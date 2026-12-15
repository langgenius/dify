import { expect, it } from 'vite-plus/test'
import { lintRule } from './lint-fixture.ts'

const lint = (source: string[]) =>
  lintRule('no-focus-outline-transition', source.join('\n'), 'fixture.tsx')

it('reports focus-variant outline colors paired with transition utilities that animate outline-color', () => {
  expect(
    lint([
      'const a = <button className="transition-colors focus-visible:outline-2 focus-visible:outline-state-accent-solid focus-visible:outline-solid" />',
      'const b = <button className="transition focus-visible:outline-2 focus-visible:outline-state-accent-solid" />',
      'const c = <button className="transition-all focus-visible:outline-2 focus-visible:outline-solid" />',
      'const d = <button className="transition-[background-color,outline-color] focus-visible:outline-state-accent-solid" />',
      'const e = <div className="transition-colors has-[input:focus]:outline-2 has-[input:focus]:outline-state-accent-solid" />',
      'const f = <button className={cn("transition-colors", active && "focus-visible:outline-state-accent-solid")} />',
      'const g = <button className="transition-colors motion-reduce:transition-none focus-visible:outline-state-accent-solid" />',
      'const itemClassName = "transition-colors focus-visible:outline-state-accent-solid/30"',
      'const styled = cva("transition-colors", { variants: { tone: { accent: "focus-visible:outline-state-accent-solid" } } })',
      'const h = <button className="transition-colors dark:focus-visible:outline-state-accent-solid" />',
    ]),
  ).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9, 10])
})

it('allows resting outline colors, narrowed transitions, non-matching targets, and mutually exclusive branches', () => {
  expect(
    lint([
      'const a = <button className="outline-offset-0 outline-state-accent-solid transition-colors focus-visible:outline-2 focus-visible:outline-solid" />',
      'const b = <button className="outline-offset-2 outline-state-accent-solid transition focus-visible:outline-2 focus-visible:outline-solid" />',
      'const c = <button className="transition-[background-color,color] focus-visible:outline-2 focus-visible:outline-state-accent-solid focus-visible:outline-solid" />',
      'const d = <button className="transition-opacity focus-visible:outline-2 focus-visible:outline-state-accent-solid" />',
      'const e = <button className="transition-shadow focus-visible:outline-2 focus-visible:outline-state-accent-solid" />',
      'const f = <button className="transition-colors transition-none focus-visible:outline-state-accent-solid" />',
      'const g = <button className="transition-colors forced-colors:focus-visible:outline-[Highlight]" />',
      'const h = <div className="transition-colors [&_button:focus-visible]:outline-state-accent-solid" />',
      'const i = <div className="transition-colors after:focus-visible:outline-state-accent-solid" />',
      'const j = <button className={cond ? "transition-colors" : "focus-visible:outline-state-accent-solid"} />',
      'const styled = cva("rounded-md", { variants: { mode: { a: "transition-colors", b: "focus-visible:outline-state-accent-solid" } } })',
      'const mapClasses = { a: "transition-colors", b: "focus-visible:outline-state-accent-solid" }',
      'const label = "transition-colors focus-visible:outline-state-accent-solid"',
    ]),
  ).toEqual([])
})
