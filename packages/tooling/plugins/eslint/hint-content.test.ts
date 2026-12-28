import { spawnSync } from 'node:child_process'
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { expect, it } from 'vite-plus/test'
import { stylingContractRules } from '../../lint.config'

function lintFixture(source: string, rules = stylingContractRules) {
  const require = createRequire(import.meta.url)
  const viteRequire = createRequire(require.resolve('vite-plus/package.json'))
  const oxlintBin = join(dirname(dirname(viteRequire.resolve('oxlint'))), 'bin', 'oxlint')
  const directory = mkdtempSync(join(tmpdir(), 'dify-hint-contract-'))
  try {
    writeFileSync(
      join(directory, '.oxlintrc.json'),
      JSON.stringify({
        categories: { correctness: 'off' },
        jsPlugins: [require.resolve('@shadcn/lint')],
        rules,
      }),
    )
    writeFileSync(join(directory, 'fixture.tsx'), source)
    const result = spawnSync(
      process.execPath,
      [oxlintBin, '--config', join(directory, '.oxlintrc.json'), '--format', 'json', 'fixture.tsx'],
      { cwd: directory, encoding: 'utf8' },
    )
    expect(result.error).toBeUndefined()
    expect([0, 1], result.stderr + result.stdout).toContain(result.status)
    return JSON.parse(result.stdout).diagnostics as Array<{ message: string }>
  } finally {
    rmSync(directory, { recursive: true, force: true })
  }
}

it('allows shortcut row composition and width constraints without restricting other components', () => {
  const diagnostics = lintFixture(`
    import { TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
    import { PopoverContent } from '@langgenius/dify-ui/popover'
    import { InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
    const examples = <>
      <TooltipContent className="flex items-center gap-1 max-w-60" />
      <TooltipContent className="w-58 max-w-65" />
      <TooltipContent className="flex items-center gap-1 max-w-none" />
      <TooltipContent />
      <TooltipTrigger className="border-0 bg-transparent" />
      <PopoverContent className="shadow-none" />
      <InfotipContent className="w-60 whitespace-pre-wrap" />
      <InfotipTrigger className="ml-1 text-text-warning" />
      <div className="shadow-none" />
    </>
  `)
  expect(diagnostics).toEqual([])
})

it('rejects surface overrides through aliases, variants, important modifiers, and arbitrary properties', () => {
  const classes = [
    'p-1.5',
    'overflow-clip',
    'text-start',
    'wrap-break-word',
    'transition-opacity',
    'data-ending-style:opacity-0',
    'origin-(--transform-origin)',
    'shadow-[0px_12px_16px_-4px_var(--color-shadow-shadow-5),0px_4px_6px_-2px_var(--color-shadow-shadow-1)]',
    'rounded-lg',
    'system-xs-medium',
    'text-text-secondary',
    'bg-components-tooltip-bg',
    'border-[0.5px]',
    'border-components-panel-border',
    'border-x-0',
    'dark:shadow-none!',
    'backdrop-blur-[5px]',
    '[box-shadow:none]',
    '[background:red]',
  ]
  const diagnostics = lintFixture(`
    import { TooltipContent as Hint } from '@langgenius/dify-ui/tooltip'
    const example = <Hint className="${classes.join(' ')}" />
  `)
  expect(diagnostics).toHaveLength(classes.length)
  for (const className of classes)
    expect(diagnostics.some(({ message }) => message.includes(`"${className}"`))).toBe(true)
})

it('rejects caller typography, padding, alignment, visibility, and positioning policies', () => {
  const classes = [
    'rounded-xl',
    'px-4',
    'py-3.5',
    'body-xs-regular',
    'text-left',
    'text-text-primary',
    'mr-1',
    'hidden!',
    'z-50',
    'flex-1',
    'items-start',
    'gap-2',
    'truncate',
    'whitespace-nowrap',
  ]
  const diagnostics = lintFixture(`
    import { TooltipContent } from '@langgenius/dify-ui/tooltip'
    const example = <TooltipContent className="${classes.join(' ')}" />
  `)
  expect(diagnostics).toHaveLength(classes.length)
  for (const className of classes)
    expect(diagnostics.some(({ message }) => message.includes(`"${className}"`))).toBe(true)
})

it('checks readable class helpers, local values, and props spreads', () => {
  const diagnostics = lintFixture(`
    import { TooltipContent } from '@langgenius/dify-ui/tooltip'
    import { cn } from '@langgenius/dify-ui/cn'
    const classes = 'shadow-none'
    const props = { className: 'border-0' }
    const example = <>
      <TooltipContent className={cn('max-w-60', classes)} />
      <TooltipContent {...props} />
    </>
  `)
  expect(diagnostics).toHaveLength(2)
  expect(diagnostics.some(({ message }) => message.includes('"shadow-none"'))).toBe(true)
  expect(diagnostics.some(({ message }) => message.includes('"border-0"'))).toBe(true)
})

it('allows Infotip widths and content line breaks while retaining its own content contract', () => {
  const diagnostics = lintFixture(`
    import { InfotipContent as Explanation } from '@langgenius/dify-ui/infotip'
    const examples = <>
      <Explanation />
      <Explanation className="w-60 max-w-75 whitespace-pre-wrap" />
      <Explanation className="max-w-65.25 sm:w-60" />
      <Explanation className={expanded ? 'w-60' : 'w-45'} />
    </>
  `)
  expect(diagnostics).toEqual([])
})

it('rejects Infotip surface restyling and repeated defaults, including Tooltip-only layouts', () => {
  const classes = [
    'p-1.5',
    'px-3',
    'py-2',
    'rounded-lg',
    'border-[0.5px]',
    'border-components-panel-border',
    'bg-components-tooltip-bg',
    'text-text-secondary',
    'system-xs-medium',
    'text-start',
    'wrap-break-word',
    'dark:shadow-none!',
    'backdrop-blur-[5px]',
    'transition-opacity',
    'data-ending-style:opacity-0',
    '[box-shadow:none]',
    '[&>p]:text-red-500',
    'flex',
    'flex-1',
    'items-center',
    'gap-1',
    'truncate',
    'whitespace-nowrap',
    'break-all',
  ]
  const diagnostics = lintFixture(`
    import { InfotipContent as Explanation } from '@langgenius/dify-ui/infotip'
    const example = <Explanation className="${classes.join(' ')}" />
  `)
  expect(diagnostics).toHaveLength(classes.length)
  for (const className of classes)
    expect(diagnostics.some(({ message }) => message.includes(`"${className}"`))).toBe(true)
})

it('checks Infotip class helpers and same-file props without restricting unrelated imports', () => {
  const diagnostics = lintFixture(`
    import { InfotipContent } from '@langgenius/dify-ui/infotip'
    import { InfotipContent as Unrelated } from './feature'
    import { cn } from '@langgenius/dify-ui/cn'
    const surface = 'shadow-none'
    const popup = { className: 'p-2' }
    const examples = <>
      <InfotipContent className={cn('w-60', surface)} />
      <InfotipContent {...popup} />
      <Unrelated className="p-2 shadow-none" />
    </>
  `)
  expect(diagnostics).toHaveLength(2)
  expect(diagnostics.some(({ message }) => message.includes('"shadow-none"'))).toBe(true)
  expect(diagnostics.some(({ message }) => message.includes('"p-2"'))).toBe(true)
})

it('keeps centered dialogs on DialogContent and side panels on Sheet while DialogPopup places custom surfaces', () => {
  const diagnostics = lintFixture(`
    import { DialogContent, DialogPopup } from '@langgenius/dify-ui/dialog'
    const examples = <>
      <DialogContent className="w-160 overflow-hidden" />
      <DialogPopup className="fixed inset-0 flex h-dvh w-screen items-center justify-center overflow-hidden p-8" />
      <DialogPopup className="fixed inset-y-2 inset-e-2 flex w-120 flex-col overflow-hidden rounded-xl" />
      <DialogPopup className="fixed top-1/2 left-1/2 w-120 -translate-x-1/2 -translate-y-1/2" />
    </>
  `)
  expect(diagnostics).toHaveLength(5)
  for (const className of [
    'inset-y-2',
    'top-1/2',
    'left-1/2',
    '-translate-x-1/2',
    '-translate-y-1/2',
  ])
    expect(diagnostics.some(({ message }) => message.includes(`"${className}"`))).toBe(true)
})

it('keeps the sheet edge, inset, radius and chrome owned by SheetContent', () => {
  const diagnostics = lintFixture(`
    import { SheetBody, SheetContent, SheetFooter, SheetHeader, SheetTitle } from '@langgenius/dify-ui/sheet'
    const examples = <>
      <SheetContent className="w-100 sm:w-160" />
      <SheetContent className="top-16 right-0 rounded-2xl w-[420px] w-(--custom-width) [&>*]:w-10 shadow-none max-w-[calc(100vw-2rem)]" />
      <SheetTitle className="sr-only" />
      <SheetTitle className="system-md-semibold" />
      <SheetHeader className="px-6" />
      <SheetFooter className="flex-col items-stretch" />
      <SheetBody className="gap-3 overflow-visible" />
    </>
  `)
  const rejected = [
    'top-16',
    'right-0',
    'rounded-2xl',
    'w-[420px]',
    'w-(--custom-width)',
    '[&>*]:w-10',
    'shadow-none',
    'max-w-[calc(100vw-2rem)]',
    'system-md-semibold',
    'px-6',
    'overflow-visible',
  ]
  expect(diagnostics).toHaveLength(rejected.length)
  for (const className of rejected)
    expect(diagnostics.some(({ message }) => message.includes(`"${className}"`))).toBe(true)
})

it('blocks margin, positioning, flex-item, sizing, visibility and overscroll overrides on overlay bodies', () => {
  const diagnostics = lintFixture(`
    import { AlertDialogBody } from '@langgenius/dify-ui/alert-dialog'
    import { DialogBody } from '@langgenius/dify-ui/dialog'
    import { SheetBody } from '@langgenius/dify-ui/sheet'
    const examples = <>
      <DialogBody className="flex flex-col gap-4 grid space-y-3 min-w-0 min-h-65 max-h-94 @container overscroll-contain" />
      <AlertDialogBody className="flex flex-col items-start gap-2" />
      <SheetBody className="flex flex-col gap-4 space-y-6" />
      <DialogBody className="-mx-6 sm:mx-4 m-2! mt-2 [margin:8px] absolute [position:fixed] top-0 z-10 [z-index:10] flex-1 flex-none grow-0 shrink-0 basis-0 flex-[2] [flex:1] w-full [width:100%] h-40 hidden [overflow:visible] before:block [&>div]:hidden" />
      <AlertDialogBody className="mbs-2 fixed w-80" />
      <SheetBody className="overscroll-contain overscroll-auto md:overscroll-auto overscroll-y-none max-h-40 min-h-40 contents order-first -mx-4 relative inset-0 size-full invisible sr-only [overscroll-behavior:auto]" />
    </>
  `)
  const rejected = [
    '-mx-6',
    'sm:mx-4',
    'm-2!',
    'mt-2',
    '[margin:8px]',
    'absolute',
    '[position:fixed]',
    'top-0',
    'z-10',
    '[z-index:10]',
    'flex-1',
    'flex-none',
    'grow-0',
    'shrink-0',
    'basis-0',
    'flex-[2]',
    '[flex:1]',
    'w-full',
    '[width:100%]',
    'h-40',
    'hidden',
    '[overflow:visible]',
    'before:block',
    '[&>div]:hidden',
    'mbs-2',
    'fixed',
    'w-80',
    'overscroll-contain',
    'overscroll-auto',
    'md:overscroll-auto',
    'overscroll-y-none',
    'max-h-40',
    'min-h-40',
    'contents',
    'order-first',
    '-mx-4',
    'relative',
    'inset-0',
    'size-full',
    'invisible',
    'sr-only',
    '[overscroll-behavior:auto]',
  ]
  expect(diagnostics).toHaveLength(rejected.length)
  for (const className of rejected)
    expect(diagnostics.some(({ message }) => message.includes(`"${className}"`))).toBe(true)
  expect(
    diagnostics.some(
      ({ message }) => message.includes('"overscroll-contain"') && message.includes('SheetBody'),
    ),
  ).toBe(true)
})

it('keeps dialog sizes within the viewport bound owned by the surface', () => {
  const diagnostics = lintFixture(`
    import { DialogContent } from '@langgenius/dify-ui/dialog'
    import { AlertDialogContent } from '@langgenius/dify-ui/alert-dialog'
    const examples = <>
      <DialogContent className="h-170 w-285 xl:h-170 sm:w-132" />
      <DialogContent className="h-dvh w-full max-h-[calc(100dvh-1rem)] max-w-[calc(100vw-1rem)]" />
      <DialogContent className="h-[85dvh] max-h-[80dvh]" />
      <DialogContent className="max-w-[calc(100vw-2rem)] max-h-[calc(100dvh-2rem)]" />
      <DialogContent className="max-h-[min(44rem,calc(100dvh-2rem))] min-h-[min(22.5rem,calc(100dvh-2rem))]" />
      <DialogContent className="max-w-120 max-h-200 min-w-140 min-h-90 max-h-[80%]" />
      <AlertDialogContent className="w-[min(960px,calc(100vw-2rem))] h-[min(680px,calc(100dvh-2rem))] h-[calc(100dvh-16px)]" />
      <DialogContent className="max-w-[calc(100vw-32px)] max-h-[min(44rem,32rem)]" />
    </>
  `)
  const rejected = [
    'max-w-120',
    'max-h-200',
    'min-w-140',
    'min-h-90',
    'max-h-[80%]',
    'w-[min(960px,calc(100vw-2rem))]',
    'h-[min(680px,calc(100dvh-2rem))]',
    'h-[calc(100dvh-16px)]',
    'max-w-[calc(100vw-32px)]',
    'max-h-[min(44rem,32rem)]',
  ]
  expect(diagnostics).toHaveLength(rejected.length)
  for (const className of rejected)
    expect(diagnostics.some(({ message }) => message.includes(`"${className}"`))).toBe(true)
})

it('keeps centered dialog layout owned by the surface', () => {
  const diagnostics = lintFixture(`
    import { DialogContent } from '@langgenius/dify-ui/dialog'
    import { AlertDialogContent } from '@langgenius/dify-ui/alert-dialog'
    const examples = <>
      <DialogContent className="flex flex-col" />
      <AlertDialogContent className="flex flex-col" />
    </>
  `)
  expect(diagnostics).toHaveLength(4)
  for (const component of ['DialogContent', 'AlertDialogContent']) {
    for (const className of ['flex', 'flex-col']) {
      expect(
        diagnostics.some(
          ({ message }) => message.includes(`"${className}"`) && message.includes(component),
        ),
      ).toBe(true)
    }
  }
})

it('allows disabling dialog transitions without allowing surface or animation restyling', () => {
  const diagnostics = lintFixture(`
    import { DialogContent as Content } from '@langgenius/dify-ui/dialog'
    import { AlertDialogContent } from '@langgenius/dify-ui/alert-dialog'
    const examples = <>
      <Content className="w-160 data-open:transition-none" />
      <AlertDialogContent className="transition-none" />
      <Content className="motion-reduce:transition-none" />
      <Content className="data-open:scale-95 bg-transparent transition-all" />
      <AlertDialogContent className="data-open:opacity-0" />
    </>
  `)
  expect(diagnostics).toHaveLength(4)
  for (const className of [
    'data-open:scale-95',
    'bg-transparent',
    'transition-all',
    'data-open:opacity-0',
  ])
    expect(diagnostics.some(({ message }) => message.includes(`"${className}"`))).toBe(true)
})

it('keeps focus styling owned by scroll areas, buttons and visible input surfaces', () => {
  const diagnostics = lintFixture(`
    import { ScrollArea, ScrollAreaViewport as Viewport } from '@langgenius/dify-ui/scroll-area'
    import { Button } from '@langgenius/dify-ui/button'
    import { IconButton } from '@langgenius/dify-ui/icon-button'
    import { Input } from '@langgenius/dify-ui/input'
    import { InputGroup, InputGroupInput } from '@langgenius/dify-ui/input-group'
    import { Textarea } from '@langgenius/dify-ui/textarea'
    import { DialogTrigger } from '@langgenius/dify-ui/dialog'
    import { PopoverTrigger } from '@langgenius/dify-ui/popover'
    import { Toggle } from '@langgenius/dify-ui/toggle'
    import { MenuTrigger } from '@langgenius/dify-ui/menu'
    const examples = <>
      <ScrollArea className="rounded-lg ring-2" />
      <Viewport className="focus-visible:ring-2 dark:focus-visible:ring-red-500! outline-hidden focus-visible:inset-ring-2" />
      <Button className="focus-visible:ring-0 focus-visible:inset-ring-0 focus-visible:ring-inset focus-visible:outline-offset-2 focus-visible:-outline-offset-3 outline-offset-(--custom-offset)" />
      <MenuTrigger render={<IconButton aria-label="Open" />} className="focus-visible:outline-2" />
      <DialogTrigger className="focus-visible:outline-2" />
      <PopoverTrigger render={<button type="button" className="outline-hidden" />} />
      <Toggle className="focus-visible:outline-state-accent-solid" />
      <Input className="focus:ring-0" />
      <InputGroup className="has-[>input:focus]:ring-2" />
      <InputGroupInput className="focus-visible:ring-2" />
      <Textarea className="focus:outline-none" />
    </>
  `)
  expect(diagnostics).toHaveLength(19)
  for (const component of [
    'ScrollArea',
    'ScrollAreaViewport',
    'Button',
    'IconButton',
    'DialogTrigger',
    'PopoverTrigger',
    'Toggle',
    'Input',
    'InputGroup',
    'InputGroupInput',
    'Textarea',
  ])
    expect(diagnostics.some(({ message }) => message.includes(component))).toBe(true)
})

it('allows focus placement, state visibility and decoration without adding an indicator', () => {
  const diagnostics = lintFixture(`
    import { ScrollArea, ScrollAreaViewport } from '@langgenius/dify-ui/scroll-area'
    import { Button } from '@langgenius/dify-ui/button'
    import { IconButton } from '@langgenius/dify-ui/icon-button'
    import { Input } from '@langgenius/dify-ui/input'
    import { InputGroup, InputGroupInput } from '@langgenius/dify-ui/input-group'
    import { DialogTrigger } from '@langgenius/dify-ui/dialog'
    import { Toggle } from '@langgenius/dify-ui/toggle'
    import { TooltipTrigger } from '@langgenius/dify-ui/tooltip'
    const examples = <>
      <ScrollArea className="min-h-0 flex-1 rounded-lg overflow-hidden" />
      <ScrollAreaViewport className="overscroll-contain" />
      <Button className="w-full focus-visible:-outline-offset-2 inset-ring-1 inset-ring-transparent focus-visible:shadow-sm" />
      <IconButton aria-label="Open" className="opacity-0 focus-visible:opacity-100 focus-visible:z-1 data-popup-open:bg-state-base-hover" />
      <DialogTrigger className="rounded-sm focus-visible:-outline-offset-2" />
      <Toggle className="rounded-lg outline-offset-2" />
      <Input className="-outline-offset-2" />
      <InputGroup className="max-w-80" ><InputGroupInput className="min-w-24" /></InputGroup>
      <TooltipTrigger className="focus-visible:outline-2" />
      <button className="focus-visible:outline-2" />
    </>
  `)
  expect(diagnostics).toEqual([])
})

it('keeps height, padding, radius and type scale on the Input family size prop', () => {
  const diagnostics = lintFixture(`
    import { Input } from '@langgenius/dify-ui/input'
    import { InputGroup, InputGroupAddon, InputGroupButton, InputGroupInput } from '@langgenius/dify-ui/input-group'
    import { PasswordFieldGroup, PasswordFieldInput, PasswordFieldToggle } from '@langgenius/dify-ui/password-field'
    const examples = <>
      <Input className="h-9 w-full min-w-24 grow" />
      <Input className="sm:size-9 body-md-regular max-h-6" />
      <PasswordFieldToggle aria-label="Show" className="end-3 size-6 mt-1" />
      <InputGroup className="min-w-0 rounded-[10px]"><InputGroupInput className="system-md-regular" /></InputGroup>
      <InputGroupAddon className="ps-2 pe-1 text-text-tertiary *:size-5" />
      <InputGroupButton aria-label="Clear" className="size-5 -me-1 absolute text-text-quaternary hover:bg-transparent" />
      <PasswordFieldGroup className="mt-1 py-2" />
      <PasswordFieldInput className="pe-4" />
    </>
  `)

  expect(diagnostics.map(({ message }) => message.match(/^"([^"]+)"/)?.[1])).toEqual([
    'h-9',
    'sm:size-9',
    'body-md-regular',
    'max-h-6',
    'end-3',
    'size-6',
    'rounded-[10px]',
    'system-md-regular',
    'ps-2',
    'pe-1',
    '*:size-5',
    'size-5',
    '-me-1',
    'absolute',
    'py-2',
    'pe-4',
  ])
})

it('keeps height, padding, radius and type scale on the NumberFieldGroup size prop', () => {
  const diagnostics = lintFixture(`
    import { NumberField, NumberFieldGroup, NumberFieldInput } from '@langgenius/dify-ui/number-field'
    const examples = <NumberField>
      <NumberFieldGroup className="w-18 shrink-0 h-6 rounded-md">
        <NumberFieldInput className="min-w-0 text-center px-2 text-xs" />
      </NumberFieldGroup>
    </NumberField>
  `)

  expect(diagnostics.map(({ message }) => message.match(/^"([^"]+)"/)?.[1])).toEqual([
    'h-6',
    'rounded-md',
    'px-2',
    'text-xs',
  ])
})

it('keeps NumberField unit, stepper column and stepper button sizing on the group size prop', () => {
  const diagnostics = lintFixture(`
    import { NumberFieldControls, NumberFieldDecrement, NumberFieldIncrement, NumberFieldUnit } from '@langgenius/dify-ui/number-field'
    const examples = <>
      <NumberFieldUnit className="text-text-secondary pe-2 text-xs" />
      <NumberFieldControls className="hidden sm:flex w-8" />
      <NumberFieldIncrement className="opacity-50 py-0" />
      <NumberFieldDecrement className="focus-visible:outline-none h-3" />
    </>
  `)

  expect(diagnostics.map(({ message }) => message.match(/^"([^"]+)"/)?.[1])).toEqual([
    'pe-2',
    'text-xs',
    'w-8',
    'py-0',
    'focus-visible:outline-none',
    'h-3',
  ])
})

it('keeps padding, radius and type scale on the Textarea size prop while callers set its height', () => {
  const diagnostics = lintFixture(`
    import { Textarea } from '@langgenius/dify-ui/textarea'
    const examples = <>
      <Textarea className="h-20 min-h-32 max-h-60 w-full resize-none" />
      <Textarea className="pb-8 rounded-none sm:text-xs leading-6 focus:outline-none" />
    </>
  `)

  expect(diagnostics.map(({ message }) => message.match(/^"([^"]+)"/)?.[1])).toEqual([
    'pb-8',
    'rounded-none',
    'sm:text-xs',
    'leading-6',
    'focus:outline-none',
  ])
})

it('rejects nested focus variants while keeping relative feature imports outside the web contract', () => {
  const diagnostics = lintFixture(`
    import { Button as Action } from '@langgenius/dify-ui/button'
    import { ScrollArea } from '@langgenius/dify-ui/scroll-area'
    import { Input } from './feature'
    const examples = <>
      <Action className="focus-visible:hover:inset-ring-0 dark:focus-within:inset-ring-red-500! focus:hover:inset-ring-2 focus:!inset-ring-0 focus-visible:!inset-ring-0 dark:focus:!inset-ring-0 dark:focus-visible:!inset-ring-0 focus-visible:!outline-offset-2 focus:inset-ring focus-visible:inset-ring focus-visible:!inset-ring has-focus:inset-ring-2 group-focus-visible:inset-ring-2 peer-focus:inset-ring-2 in-focus-visible:inset-ring-2 data-focused:inset-ring-2 outline-offset-10 focus-visible:-outline-offset-10 [outline:none] focus-visible:[outline:2px_solid_red] focus-visible:[--tw-ring-color:red]" />
      <ScrollArea className="inset-ring !inset-ring focus-visible:inset-ring" />
      <Input className="focus:ring-0" />
    </>
  `)
  expect(diagnostics).toHaveLength(24)
})

it('rejects InfotipTrigger sizing, arbitrary property, distortion, and pseudo-element bypasses across variants and important modifiers', () => {
  const rejected = [
    'size-5',
    'w-5',
    'h-5',
    '[width:32px]',
    'hover:[width:32px]',
    '[width:32px]!',
    '![width:32px]',
    'md:[height:20px]',
    'dark:[inline-size:24px]',
    '[block-size:24px]!',
    'hover:[min-width:20px]',
    '[max-height:20px]!',
    '[aspect-ratio:2/1]',
    '[scale:1.2]',
    '[zoom:1.2]',
    '[display:block]',
    '[overflow:hidden]',
    '[background-image:linear-gradient(red,blue)]',
    'scale-x-125',
    'zoom-150',
    'overflow-x-hidden',
    'block',
    'shrink-0',
    'static',
    'before:-inset-2',
    'hover:before:-inset-2',
    "after:content-['x']",
    "dark:after:content-['x']",
    '[&::before]:-inset-2',
    'hover:[&:before]:-inset-2',
    '[&::BEFORE]:-inset-2',
    '[&>span]:hidden',
    '[&::after]:absolute',
    '[--spacing:1rem]',
    '[position:static]',
    'pointer-events-none',
    '[pointer-events:none]',
  ]
  const diagnostics = lintFixture(`
    import { InfotipTrigger } from '@langgenius/dify-ui/infotip'
    const example = <InfotipTrigger aria-label="Help" className="${rejected.join(' ')}" />
  `)
  expect(diagnostics).toHaveLength(rejected.length)
  for (const className of rejected) {
    expect(
      diagnostics.some(
        ({ message }) =>
          message.includes(`"${className}"`) &&
          message.includes('is outside the InfotipTrigger styling contract.'),
      ),
      `Expected diagnostic for "${className}"`,
    ).toBe(true)
  }
})

it('allows segmented control layout and reserves the selection surface for the primitive', () => {
  const diagnostics = lintFixture(`
    import { SegmentedControl, SegmentedControlItem, SegmentedControlDivider } from '@langgenius/dify-ui/segmented-control'
    import { RadioItem } from '@langgenius/dify-ui/radio-group'
    const example = <>
      <SegmentedControl className="mt-2 w-full bg-transparent">
        <SegmentedControlItem className="grow w-7 focus-visible:-outline-offset-2 data-checked:shadow-none focus-visible:outline-none" />
        <SegmentedControlDivider className="bg-transparent" />
      </SegmentedControl>
      <RadioItem className="data-checked:shadow-none" />
    </>
  `)
  expect(diagnostics).toHaveLength(4)
  for (const className of [
    'bg-transparent',
    'data-checked:shadow-none',
    'focus-visible:outline-none',
  ])
    expect(diagnostics.some(({ message }) => message.includes(`"${className}"`))).toBe(true)
})
