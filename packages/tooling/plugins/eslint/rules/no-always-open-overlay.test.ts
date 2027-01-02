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
  const directory = mkdtempSync(join(tmpdir(), 'dify-always-open-overlay-'))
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
        rules: { 'dify/no-always-open-overlay': 'error' },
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

it('reports modal and floating dify-ui overlay roots with shorthand open or open={true}', () => {
  const diagnostics = lintFixture(
    [
      'import { AlertDialog } from "@langgenius/dify-ui/alert-dialog"',
      'import { Autocomplete } from "@langgenius/dify-ui/autocomplete"',
      'import { Combobox } from "@langgenius/dify-ui/combobox"',
      'import { ContextMenu, ContextMenuSubmenu } from "@langgenius/dify-ui/context-menu"',
      'import { DatePicker } from "@langgenius/dify-ui/date-picker"',
      'import { DateTimePicker } from "@langgenius/dify-ui/date-time-picker"',
      'import { Dialog } from "@langgenius/dify-ui/dialog"',
      'import { Drawer } from "@langgenius/dify-ui/drawer"',
      'import { Infotip } from "@langgenius/dify-ui/infotip"',
      'import { Menu, MenuSubmenu } from "@langgenius/dify-ui/menu"',
      'import { Popover } from "@langgenius/dify-ui/popover"',
      'import { PreviewCard } from "@langgenius/dify-ui/preview-card"',
      'import { Select } from "@langgenius/dify-ui/select"',
      'import { Sheet } from "@langgenius/dify-ui/sheet"',
      'import { TimePicker } from "@langgenius/dify-ui/time-picker"',
      'import { Tooltip } from "@langgenius/dify-ui/tooltip"',
      'const a = <Dialog open />',
      'const b = <Dialog open={true} onOpenChange={handleChange} />',
      'const c = <AlertDialog open />',
      'const d = <AlertDialog open={true} />',
      'const e = <Drawer open />',
      'const f = <Drawer open={true} />',
      'const g = <Popover open />',
      'const h = <Tooltip open={true} />',
      'const i = <Infotip open />',
      'const j = <PreviewCard open={true} />',
      'const k = <Menu open />',
      'const l = <MenuSubmenu open={true} />',
      'const m = <ContextMenu open />',
      'const n = <ContextMenuSubmenu open={true} />',
      'const o = <Select open />',
      'const p = <Combobox open={true} />',
      'const q = <Autocomplete open />',
      'const r = <DatePicker open={true} />',
      'const s = <DateTimePicker open />',
      'const t = <TimePicker open={true} />',
      'const u = <Sheet open />',
    ].join('\n'),
  )

  expect(diagnostics.map((d) => d.line)).toEqual([
    17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36, 37,
  ])
  expect(diagnostics[0]!.message).toContain('<Dialog>')
  expect(diagnostics[2]!.message).toContain('<AlertDialog>')
  expect(diagnostics[4]!.message).toContain('<Drawer>')
  expect(diagnostics[6]!.message).toContain('<Popover>')
  expect(diagnostics[10]!.message).toContain('<Menu>')
  expect(diagnostics[11]!.message).toContain('<MenuSubmenu>')
  expect(diagnostics[14]!.message).toContain('<Select>')
  expect(diagnostics[15]!.message).toContain('<Combobox>')
  expect(diagnostics[16]!.message).toContain('<Autocomplete>')
  expect(diagnostics[20]!.message).toContain('<Sheet>')
})

it('reports aliased and namespace-imported overlay roots', () => {
  const diagnostics = lintFixture(
    [
      'import { Dialog as BaseDialog } from "@langgenius/dify-ui/dialog"',
      'import { AlertDialog as ConfirmDialog } from "@langgenius/dify-ui/alert-dialog"',
      'import * as DrawerPrimitive from "@langgenius/dify-ui/drawer"',
      'import * as MenuPrimitive from "@langgenius/dify-ui/menu"',
      'const a = <BaseDialog open />',
      'const b = <ConfirmDialog open={true} />',
      'const c = <DrawerPrimitive.Drawer open />',
      'const d = <DrawerPrimitive.DrawerContent open />',
      'const e = <MenuPrimitive.MenuSubmenu open />',
    ].join('\n'),
  )

  expect(diagnostics.map((d) => d.line)).toEqual([5, 6, 7, 9])
  expect(diagnostics[0]!.message).toContain('<Dialog>')
  expect(diagnostics[1]!.message).toContain('<AlertDialog>')
  expect(diagnostics[2]!.message).toContain('<Drawer>')
  expect(diagnostics[3]!.message).toContain('<MenuSubmenu>')
})

it('allows controlled, closed, uncontrolled, inline listboxes, Coachmark, and non-dify-ui overlays', () => {
  expect(
    lintFixture(
      [
        'import { AlertDialog, AlertDialogContent } from "@langgenius/dify-ui/alert-dialog"',
        'import { Autocomplete } from "@langgenius/dify-ui/autocomplete"',
        'import { Coachmark } from "@langgenius/dify-ui/coachmark"',
        'import { Collapsible } from "@langgenius/dify-ui/collapsible"',
        'import { Combobox } from "@langgenius/dify-ui/combobox"',
        'import { Dialog, DialogContent } from "@langgenius/dify-ui/dialog"',
        'import { Drawer, DrawerContent } from "@langgenius/dify-ui/drawer"',
        'import { Popover, PopoverContent } from "@langgenius/dify-ui/popover"',
        'import { Select } from "@langgenius/dify-ui/select"',
        'import { Dialog as LocalDialog } from "./dialog"',
        'import { Drawer as LocalDrawer } from "@/app/components/base/drawer"',
        'const a = <Dialog open={isOpen} />',
        'const b = <Dialog open={Boolean(target)} />',
        'const c = <Dialog open={false} />',
        'const d = <Dialog />',
        'const e = <AlertDialog open={showConfirm} />',
        'const f = <AlertDialog open={false} />',
        'const g = <AlertDialog />',
        'const h = <Drawer open={visible} />',
        'const i = <Drawer open={false} />',
        'const j = <Drawer />',
        'const k = <Popover open={isPopoverOpen} />',
        'const l = <Select open={isSelectOpen} />',
        'const m = <Combobox inline open />',
        'const n = <Combobox inline={true} open={true} />',
        'const o = <Autocomplete inline open />',
        'const p = <Autocomplete inline={true} open={true} />',
        'const q = <Coachmark open />',
        'const r = <Coachmark open={true} />',
        'const s = <Collapsible open />',
        'const t = <dialog open />',
        'const u = <LocalDialog open />',
        'const v = <LocalDrawer open={true} />',
        'const w = <DialogContent open />',
        'const x = <AlertDialogContent open={true} />',
        'const y = <DrawerContent open />',
        'const z = <PopoverContent open />',
      ].join('\n'),
    ),
  ).toEqual([])
})

it('reports Combobox and Autocomplete when inline is false', () => {
  const diagnostics = lintFixture(
    [
      'import { Autocomplete } from "@langgenius/dify-ui/autocomplete"',
      'import { Combobox } from "@langgenius/dify-ui/combobox"',
      'const a = <Combobox inline={false} open />',
      'const b = <Autocomplete inline={false} open={true} />',
    ].join('\n'),
  )

  expect(diagnostics.map((d) => d.line)).toEqual([3, 4])
})

it('ignores type-only imports', () => {
  expect(
    lintFixture(
      [
        'import type { Dialog } from "@langgenius/dify-ui/dialog"',
        'import { type AlertDialog } from "@langgenius/dify-ui/alert-dialog"',
        'import type * as PopoverPrimitive from "@langgenius/dify-ui/popover"',
        'const a = <Dialog open />',
        'const b = <AlertDialog open={true} />',
        'const c = <PopoverPrimitive.Popover open />',
      ].join('\n'),
    ),
  ).toEqual([])
})
