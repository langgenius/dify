import { expect, it } from 'vite-plus/test'
import { lintRule } from './lint-fixture.ts'

const lint = (source: string[]) =>
  lintRule('no-button-triggered-combobox', source.join('\n'), 'fixture.tsx')

it('reports a ComboboxTrigger that is not inside ComboboxInputGroup', () => {
  expect(
    lint([
      'import { ComboboxTrigger, ComboboxValue } from "@langgenius/dify-ui/combobox"',
      'import { ComboboxTrigger as Trigger } from "@langgenius/dify-ui/combobox"',
      'import * as ComboboxParts from "@langgenius/dify-ui/combobox"',
      'const a = <ComboboxTrigger><ComboboxValue /></ComboboxTrigger>',
      'const b = <div><Trigger /></div>',
      'const c = <ComboboxParts.ComboboxTrigger />',
    ]),
  ).toEqual([4, 5, 6])
})

it('allows a ComboboxTrigger inside ComboboxInputGroup', () => {
  expect(
    lint([
      'import { ComboboxInputGroup, ComboboxTrigger } from "@langgenius/dify-ui/combobox"',
      'import * as ComboboxParts from "@langgenius/dify-ui/combobox"',
      'const a = <ComboboxInputGroup><ComboboxTrigger /></ComboboxInputGroup>',
      'const b = <ComboboxInputGroup>{open && <><ComboboxTrigger /></>}</ComboboxInputGroup>',
      'const c = <ComboboxParts.ComboboxInputGroup><ComboboxParts.ComboboxTrigger /></ComboboxParts.ComboboxInputGroup>',
    ]),
  ).toEqual([])
})

it('ignores other triggers, local components and type imports', () => {
  expect(
    lint([
      'import { ComboboxInputTrigger } from "@langgenius/dify-ui/combobox"',
      'import { SelectTrigger } from "@langgenius/dify-ui/select"',
      'import { ComboboxTrigger as LocalTrigger } from "./combobox"',
      'import type { ComboboxTrigger } from "@langgenius/dify-ui/combobox"',
      'const a = <ComboboxInputTrigger />',
      'const b = <SelectTrigger />',
      'const c = <LocalTrigger />',
      'const d = <ComboboxTrigger />',
    ]),
  ).toEqual([])
})

it('stops at the enclosing function when looking for ComboboxInputGroup', () => {
  expect(
    lint([
      'import { ComboboxInputGroup, ComboboxTrigger } from "@langgenius/dify-ui/combobox"',
      'function A() { return <ComboboxTrigger /> }',
      'function B() { return <ComboboxInputGroup><ComboboxTrigger /></ComboboxInputGroup> }',
      'const C = <ComboboxInputGroup>{() => <ComboboxTrigger />}</ComboboxInputGroup>',
    ]),
  ).toEqual([2, 4])
})
