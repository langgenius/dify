import { spawnSync } from 'node:child_process'
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { expect, it } from 'vite-plus/test'
import { stylingContractRules } from '../../lint.config'

function lintFixture(source: string) {
  const require = createRequire(import.meta.url)
  const viteRequire = createRequire(require.resolve('vite-plus/package.json'))
  const oxlintBin = join(dirname(dirname(viteRequire.resolve('oxlint'))), 'bin', 'oxlint')
  const directory = mkdtempSync(join(tmpdir(), 'dify-primitive-contracts-'))
  try {
    writeFileSync(
      join(directory, '.oxlintrc.json'),
      JSON.stringify({
        categories: { correctness: 'off' },
        jsPlugins: [require.resolve('@shadcn/lint')],
        rules: stylingContractRules,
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

it('allows placement and visibility on Kbd and KbdGroup', () => {
  const diagnostics = lintFixture(`
    import { Kbd, KbdGroup } from '@langgenius/dify-ui/kbd'
    const examples = <>
      <Kbd>K</Kbd>
      <Kbd className="mx-0.5 hidden in-data-[platform=mac]:inline-flex">⌘</Kbd>
      <Kbd className="in-data-[platform=mac]:hidden">Ctrl</Kbd>
      <KbdGroup className="ms-auto hidden sm:inline-flex">
        <Kbd>⌘</Kbd>
        <Kbd>K</Kbd>
      </KbdGroup>
    </>
  `)
  expect(diagnostics).toEqual([])
})

it('rejects surface, spacing, geometry, typography, pointer, and pseudo-element overrides on Kbd and KbdGroup', () => {
  const kbdRejected = [
    'bg-state-base-hover',
    'hover:bg-state-base-hover',
    'bg-red-500!',
    '!bg-red-500',
    'text-text-placeholder',
    'text-text-tertiary',
    'border-divider-regular',
    'rounded-md',
    'px-1.5',
    'py-0.5',
    'h-5',
    'w-8',
    'min-w-6',
    'max-w-10',
    'size-5',
    '[width:32px]',
    'hover:[height:24px]',
    '[height:24px]!',
    '![inline-size:24px]',
    '[background-image:linear-gradient(red,blue)]',
    '[display:block]',
    'aspect-square',
    'scale-110',
    'scale-x-110',
    'zoom-125',
    'self-stretch',
    'flex-1',
    'grow',
    'block',
    'overflow-hidden',
    'pointer-events-auto',
    '[pointer-events:auto]',
    'select-text',
    '[user-select:text]',
    'opacity-30',
    '[--spacing:1rem]',
    '[--color-components-kbd-bg-gray:red]',
    'transform-[scale(2)]',
    '[transform:scale(2)]',
    'table-cell',
    'place-items-start',
    'contain-size',
    '[box-sizing:content-box]',
    'system-xs-medium',
    'text-xs',
    'font-semibold',
    'whitespace-nowrap',
    '[white-space:normal]',
    "before:content-['x']",
    "hover:before:content-['x']",
    '[&::before]:absolute',
    '[&::BEFORE]:absolute',
    '[&:after]:absolute',
  ]
  const kbdGroupRejected = [
    'gap-2',
    'px-1',
    'bg-components-panel-bg',
    'rounded-md',
    'h-6',
    'w-12',
    'hover:[width:40px]',
    'flex-col',
    'block',
    'scale-110',
    "before:content-['+']",
    "hover:after:content-['+']",
  ]
  const diagnostics = lintFixture(`
    import { Kbd as Key, KbdGroup as Keys } from '@langgenius/dify-ui/kbd'
    const examples = <>
      <Key className="${kbdRejected.join(' ')}">K</Key>
      <Keys className="${kbdGroupRejected.join(' ')}" />
    </>
  `)
  expect(diagnostics).toHaveLength(kbdRejected.length + kbdGroupRejected.length)
  for (const className of kbdRejected) {
    expect(
      diagnostics.some(
        ({ message }) =>
          message.includes(`"${className}"`) &&
          message.includes('is outside the Kbd styling contract.'),
      ),
      `Expected Kbd diagnostic for "${className}"`,
    ).toBe(true)
  }
  for (const className of kbdGroupRejected) {
    expect(
      diagnostics.some(
        ({ message }) =>
          message.includes(`"${className}"`) &&
          message.includes('is outside the KbdGroup styling contract.'),
      ),
      `Expected KbdGroup diagnostic for "${className}"`,
    ).toBe(true)
  }
})

it('allows placement, visibility, and pulsing on StatusDot', () => {
  const diagnostics = lintFixture(`
    import { StatusDot } from '@langgenius/dify-ui/status-dot'
    const examples = <>
      <StatusDot status="success" />
      <StatusDot status="warning" size="sm" className="absolute -inset-e-px -top-px shrink-0" />
      <StatusDot status="normal" className="ms-1 me-2 hidden sm:block opacity-75 animate-pulse motion-reduce:animate-none" />
    </>
  `)
  expect(diagnostics).toEqual([])
})

it('rejects surface, geometry, non-pulse motion, display, and pseudo-element overrides on StatusDot', () => {
  const rejected = [
    'bg-text-accent',
    'hover:bg-text-accent',
    'bg-red-500!',
    'border-text-accent',
    'shadow-none',
    'rounded-full',
    'size-1.5',
    'w-2',
    'h-2',
    '[width:8px]',
    'hover:[height:8px]',
    '[block-size:8px]!',
    '[background-image:linear-gradient(red,blue)]',
    'scale-125',
    'zoom-125',
    'inline-flex',
    'flex',
    'grow',
    'animate-spin',
    'animate-bounce',
    "before:content-['']",
    'hover:before:absolute',
    '[&::after]:absolute',
  ]
  const diagnostics = lintFixture(`
    import { StatusDot } from '@langgenius/dify-ui/status-dot'
    const example = <StatusDot status="success" className="${rejected.join(' ')}" />
  `)
  expect(diagnostics).toHaveLength(rejected.length)
  for (const className of rejected) {
    expect(
      diagnostics.some(
        ({ message }) =>
          message.includes(`"${className}"`) &&
          message.includes('is outside the StatusDot styling contract.'),
      ),
      `Expected StatusDot diagnostic for "${className}"`,
    ).toBe(true)
  }
})

it('allows size, radius, typography, and placement on the matching skeleton parts', () => {
  const diagnostics = lintFixture(`
    import { CheckboxSkeleton } from '@langgenius/dify-ui/checkbox'
    import { PaginationSkeleton } from '@langgenius/dify-ui/pagination'
    import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
    import { StatusDotSkeleton } from '@langgenius/dify-ui/status-dot'
    import { SwitchSkeleton } from '@langgenius/dify-ui/switch'
    const examples = <>
      <Skeleton className="size-10 rounded-[10px]" />
      <Skeleton className="h-20 w-full rounded-t-lg" />
      <Skeleton className="mt-1 h-8 w-full max-w-60 grow rounded-lg sm:w-24" />
      <SkeletonText className="w-3/4 system-sm-medium" />
      <SkeletonText className="ms-1 w-36 title-2xl-semi-bold" />
      <SkeletonText className="w-20 text-sm leading-6" />
      <CheckboxSkeleton className="mt-0.5" />
      <StatusDotSkeleton size="sm" className="ms-1 hidden sm:block" />
      <SwitchSkeleton size="sm" className="ms-auto" />
      <PaginationSkeleton className="mt-4 px-0 py-2" />
    </>
  `)
  expect(diagnostics).toEqual([])
})

it('rejects color, opacity, motion, and competing geometry on skeleton parts', () => {
  const rejected = {
    Skeleton: [
      'bg-state-base-hover',
      'opacity-50',
      'animate-pulse',
      'animate-none',
      '[background:red]',
      '[--color-text-quaternary:red]',
      'scale-50',
      "before:content-['']",
    ],
    SkeletonText: [
      'bg-text-quaternary',
      'opacity-20',
      'animate-pulse',
      'h-2',
      'size-4',
      '[height:2px]',
    ],
    SwitchSkeleton: ['w-10', 'rounded-full', 'opacity-20', 'animate-pulse'],
    PaginationSkeleton: ['bg-state-base-hover', 'opacity-20', 'animate-pulse'],
  }
  const diagnostics = lintFixture(`
    import { PaginationSkeleton } from '@langgenius/dify-ui/pagination'
    import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
    import { SwitchSkeleton } from '@langgenius/dify-ui/switch'
    const examples = <>
      <Skeleton className="${rejected.Skeleton.join(' ')}" />
      <SkeletonText className="${rejected.SkeletonText.join(' ')}" />
      <SwitchSkeleton className="${rejected.SwitchSkeleton.join(' ')}" />
      <PaginationSkeleton className="${rejected.PaginationSkeleton.join(' ')}" />
    </>
  `)
  expect(diagnostics).toHaveLength(Object.values(rejected).flat().length)
  for (const [component, classNames] of Object.entries(rejected)) {
    for (const className of classNames) {
      expect(
        diagnostics.some(
          ({ message }) =>
            message.includes(`"${className}"`) &&
            message.includes(`is outside the ${component} styling contract.`),
        ),
        `Expected ${component} diagnostic for "${className}"`,
      ).toBe(true)
    }
  }
})

it('allows documented part contracts across Avatar, AvatarImage, AvatarFallback, AvatarGroup, and AvatarGroupCount', () => {
  const diagnostics = lintFixture(`
    import {
      Avatar,
      AvatarFallback,
      AvatarGroup,
      AvatarGroupCount,
      AvatarImage,
    } from '@langgenius/dify-ui/avatar'
    const examples = <>
      <Avatar size="md" className="me-2 shrink-0 opacity-50 border-[0.5px] border-divider-regular rounded-md shadow-xs size-7 text-sm leading-5 font-semibold">
        <AvatarFallback className="bg-components-icon-bg-orange-dark-solid bg-linear-to-br from-components-avatar-bg-mask-stop-0 from-10% to-components-avatar-bg-mask-stop-100 to-90% text-text-primary-on-surface font-semibold">
          EC
        </AvatarFallback>
        <AvatarImage src="/avatar.png" alt="" className="object-contain object-top" />
      </Avatar>
      <Avatar size="xs" className="inset-ring-[0.5px] inset-ring-divider-regular focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid" />
      <AvatarGroup size="sm" className="ms-auto hidden sm:inline-flex opacity-80">
        <AvatarGroupCount className="shrink-0 opacity-90">+3</AvatarGroupCount>
      </AvatarGroup>
    </>
  `)
  expect(diagnostics).toEqual([])
})

it('rejects contract violations across Avatar parts including root backgrounds, non-square sizing, CSS vars, and pseudo-elements', () => {
  const avatarRejected = [
    'bg-components-icon-bg-blue-solid',
    'data-loading:bg-background-section-burn',
    'bg-red-500!',
    '[background:red]',
    '[background-image:linear-gradient(red,blue)]',
    'p-1',
    'gap-1',
    'w-8',
    'h-8',
    'size-auto',
    'size-fit',
    'border-0',
    'group-[&]/avatar-group:border-0',
    'min-w-8',
    'max-h-8',
    '[width:32px]',
    'hover:[height:32px]',
    '[--avatar-size:48px]',
    'hover:[--avatar-font-size:20px]',
    '[--spacing:1rem]',
    'static',
    '[position:static]',
    'overflow-visible',
    'flex',
    'grow-0',
    'block',
    'blur-[80px]',
    'text-text-accent',
    'system-sm-semibold',
    'outline-2',
    'focus-visible:outline-none',
    'focus-visible:outline-red-500',
    'dark:focus-visible:outline-2',
    'focus-visible:outline-2!',
    'focus-visible:!outline-2',
    'ring-2',
    'scale-110',
    "before:content-['x']",
    '[&::after]:absolute',
    '[&::BEFORE]:absolute',
    '[&>span]:hidden',
  ]
  const imageRejected = [
    'data-error:invisible',
    'size-8',
    'rounded-md',
    'bg-red-500',
    'opacity-50',
    'before:object-contain',
    'hover:before:object-cover',
  ]
  const fallbackRejected = [
    'border',
    'border-divider-regular',
    'rounded-full',
    'p-1',
    'text-xs',
    'leading-[1.2]',
    'system-sm-semibold',
    'size-6',
    'relative',
    'shadow-xs',
    '[background:red]',
    'before:bg-red-500',
    '[&::before]:bg-red-500',
  ]
  const groupRejected = [
    'space-x-2',
    'gap-1',
    'p-1',
    'bg-components-panel-bg',
    'size-8',
    '[--avatar-size:40px]',
    'isolation-auto',
    '[isolation:auto]',
    'flex-col',
    'hover:[width:100px]',
    "before:content-['x']",
    '[&>*]:z-50',
  ]
  const countRejected = [
    'bg-components-icon-bg-blue-solid',
    'text-text-primary',
    'rounded-md',
    'border-divider-regular',
    'size-6',
    '[--avatar-size:40px]',
    'static',
    'text-xs',
    'hover:[height:24px]',
    "after:content-['x']",
  ]
  const diagnostics = lintFixture(`
    import {
      Avatar,
      AvatarFallback,
      AvatarGroup,
      AvatarGroupCount,
      AvatarImage,
    } from '@langgenius/dify-ui/avatar'
    const examples = <>
      <Avatar className="${avatarRejected.join(' ')}">
        <AvatarFallback className="${fallbackRejected.join(' ')}">EC</AvatarFallback>
        <AvatarImage src="/avatar.png" alt="" className="${imageRejected.join(' ')}" />
      </Avatar>
      <AvatarGroup className="${groupRejected.join(' ')}">
        <AvatarGroupCount className="${countRejected.join(' ')}">+2</AvatarGroupCount>
      </AvatarGroup>
    </>
  `)
  const expected: Array<[string, string[]]> = [
    ['Avatar', avatarRejected],
    ['AvatarImage', imageRejected],
    ['AvatarFallback', fallbackRejected],
    ['AvatarGroup', groupRejected],
    ['AvatarGroupCount', countRejected],
  ]
  expect(diagnostics).toHaveLength(expected.reduce((sum, [, items]) => sum + items.length, 0))
  for (const [component, classes] of expected) {
    for (const className of classes) {
      expect(
        diagnostics.some(
          ({ message }) =>
            message.includes(`"${className}"`) &&
            message.includes(`is outside the ${component} styling contract.`),
        ),
        `Expected ${component} diagnostic for "${className}"`,
      ).toBe(true)
    }
  }
})

it('enforces contracts through cn(), spreads, and wrappers while ignoring unrelated local imports', () => {
  const diagnostics = lintFixture(`
    import { Avatar, AvatarFallback } from '@langgenius/dify-ui/avatar'
    import { cn } from '@langgenius/dify-ui/cn'
    import { Kbd } from '@langgenius/dify-ui/kbd'
    import { StatusDot } from '@langgenius/dify-ui/status-dot'
    import { Avatar as LocalAvatar, Kbd as LocalKbd, StatusDot as LocalStatusDot } from './feature'
    const badKbd = 'px-2'
    const badDotProps = { className: 'size-3' }
    function WrappedAvatar({ className }: { className?: string }) {
      return <Avatar className={className}><AvatarFallback>EC</AvatarFallback></Avatar>
    }
    const examples = <>
      <Kbd className={cn('mx-0.5', badKbd)}>K</Kbd>
      <StatusDot {...badDotProps} />
      <WrappedAvatar className="bg-red-500" />
      <LocalKbd className="h-6 px-2 text-red-500">K</LocalKbd>
      <LocalStatusDot className="size-4 bg-red-500" />
      <LocalAvatar className="bg-red-500 p-2" />
    </>
  `)
  expect(diagnostics).toHaveLength(3)
  expect(
    diagnostics.some(({ message }) => message.includes('"px-2"') && message.includes('Kbd')),
  ).toBe(true)
  expect(
    diagnostics.some(
      ({ message }) => message.includes('"size-3"') && message.includes('StatusDot'),
    ),
  ).toBe(true)
  expect(
    diagnostics.some(
      ({ message }) => message.includes('"bg-red-500"') && message.includes('Avatar'),
    ),
  ).toBe(true)
})

it('allows valid Select, Picker, Menu, and ContextMenu part contracts', () => {
  const diagnostics = lintFixture(`
    import { AutocompleteSeparator } from '@langgenius/dify-ui/autocomplete'
    import { ComboboxSeparator } from '@langgenius/dify-ui/combobox'
    import {
      ContextMenuCheckboxItemIndicator,
      ContextMenuGroupLabel,
      ContextMenuRadioItemIndicator,
      ContextMenuSeparator,
    } from '@langgenius/dify-ui/context-menu'
    import { DatePickerIcon } from '@langgenius/dify-ui/date-picker'
    import { DatePickerIcon as WebDatePickerIcon } from '@/app/components/base/date-time-picker/date-picker'
    import { DateTimePickerIcon } from '@langgenius/dify-ui/date-time-picker'
    import { MenuCheckboxItemIndicator, MenuRadioItemIndicator } from '@langgenius/dify-ui/menu'
    import {
      SelectGroupLabel,
      SelectIcon,
      SelectItemIndicator,
      SelectSeparator,
      SelectTrigger,
    } from '@langgenius/dify-ui/select'
    import { TimePickerIcon } from '@langgenius/dify-ui/time-picker'
    const examples = <>
      <SelectTrigger className="h-12 w-fit bg-transparent px-3 py-1.5 focus-visible:-outline-offset-2" />
      <SelectIcon />
      <DatePickerIcon />
      <WebDatePickerIcon />
      <TimePickerIcon />
      <DateTimePickerIcon />
      <SelectItemIndicator />
      <SelectItemIndicator className="ms-2 self-start" />
      <MenuCheckboxItemIndicator className="me-1" />
      <MenuRadioItemIndicator className="ms-auto" />
      <ContextMenuCheckboxItemIndicator className="ms-1" />
      <ContextMenuRadioItemIndicator />
      <SelectSeparator />
      <ComboboxSeparator />
      <AutocompleteSeparator />
      <ContextMenuSeparator />
      <SelectGroupLabel>Group</SelectGroupLabel>
      <ContextMenuGroupLabel>Group</ContextMenuGroupLabel>
    </>
  `)
  expect(diagnostics).toEqual([])
})

it('rejects restyling on Picker icons, item indicators, separators, group labels, and SelectTrigger selector hacks', () => {
  const iconRejected = ['text-text-tertiary', 'size-4', 'hidden']
  const indicatorRejected = [
    'text-text-secondary',
    'text-text-primary',
    'forced-colors:text-[CanvasText]',
    'size-5',
    'w-4',
    'hidden',
    'invisible',
    'block',
    "before:content-['']",
    '[&>span]:hidden',
  ]
  const separatorRejected = ['mx-0', 'my-1', 'bg-divider-regular']
  const groupLabelRejected = ['px-1', 'text-text-secondary', 'system-xs-medium']
  const triggerRejected = [
    'focus-visible:outline-none',
    'ring-2',
    '*:last:hidden',
    '*:last:invisible',
    '[&>*:last-child]:hidden',
    'hover:[&>span]:hidden',
    "before:content-['']",
  ]
  const diagnostics = lintFixture(`
    import { AutocompleteSeparator } from '@langgenius/dify-ui/autocomplete'
    import { ComboboxSeparator } from '@langgenius/dify-ui/combobox'
    import {
      ContextMenuCheckboxItemIndicator,
      ContextMenuGroupLabel,
      ContextMenuRadioItemIndicator,
      ContextMenuSeparator,
    } from '@langgenius/dify-ui/context-menu'
    import { DatePickerIcon } from '@langgenius/dify-ui/date-picker'
    import { DatePickerIcon as WebDatePickerIcon } from '@/app/components/base/date-time-picker/date-picker'
    import { DateTimePickerIcon } from '@langgenius/dify-ui/date-time-picker'
    import { MenuCheckboxItemIndicator, MenuRadioItemIndicator } from '@langgenius/dify-ui/menu'
    import {
      SelectGroupLabel,
      SelectIcon,
      SelectItemIndicator,
      SelectSeparator,
      SelectTrigger,
    } from '@langgenius/dify-ui/select'
    import { TimePickerIcon } from '@langgenius/dify-ui/time-picker'
    const examples = <>
      <SelectTrigger className="${triggerRejected.join(' ')}" />
      <SelectIcon className="${iconRejected.join(' ')}" />
      <DatePickerIcon className="size-3" />
      <WebDatePickerIcon className="text-text-tertiary" />
      <TimePickerIcon className="text-text-secondary" />
      <DateTimePickerIcon className="opacity-50" />
      <SelectItemIndicator className="${indicatorRejected.join(' ')}" />
      <MenuCheckboxItemIndicator className="text-text-secondary" />
      <MenuRadioItemIndicator className="text-util-colors-blue-light-blue-light-600" />
      <ContextMenuCheckboxItemIndicator className="hidden" />
      <ContextMenuRadioItemIndicator className="invisible" />
      <SelectSeparator className="${separatorRejected.join(' ')}" />
      <ComboboxSeparator className="my-2" />
      <AutocompleteSeparator className="bg-divider-regular" />
      <ContextMenuSeparator className="mx-1" />
      <SelectGroupLabel className="${groupLabelRejected.join(' ')}" />
      <ContextMenuGroupLabel className="px-3" />
    </>
  `)
  const expected: Array<[string, string[]]> = [
    ['SelectTrigger', triggerRejected],
    ['SelectIcon', iconRejected],
    ['DatePickerIcon', ['size-3', 'text-text-tertiary']],
    ['TimePickerIcon', ['text-text-secondary']],
    ['DateTimePickerIcon', ['opacity-50']],
    ['SelectItemIndicator', indicatorRejected],
    ['MenuCheckboxItemIndicator', ['text-text-secondary']],
    ['MenuRadioItemIndicator', ['text-util-colors-blue-light-blue-light-600']],
    ['ContextMenuCheckboxItemIndicator', ['hidden']],
    ['ContextMenuRadioItemIndicator', ['invisible']],
    ['SelectSeparator', separatorRejected],
    ['ComboboxSeparator', ['my-2']],
    ['AutocompleteSeparator', ['bg-divider-regular']],
    ['ContextMenuSeparator', ['mx-1']],
    ['SelectGroupLabel', groupLabelRejected],
    ['ContextMenuGroupLabel', ['px-3']],
  ]
  expect(diagnostics).toHaveLength(expected.reduce((sum, [, items]) => sum + items.length, 0))
  for (const [component, classes] of expected) {
    for (const className of classes) {
      expect(
        diagnostics.some(
          ({ message }) =>
            message.includes(`"${className}"`) &&
            message.includes(`is outside the ${component} styling contract.`),
        ),
        `Expected ${component} diagnostic for "${className}"`,
      ).toBe(true)
    }
  }
})

it('allows color, opacity, overflow, and motion on overlay backdrops', () => {
  const diagnostics = lintFixture(`
    import { AlertDialogBackdrop } from '@langgenius/dify-ui/alert-dialog'
    import { DialogBackdrop } from '@langgenius/dify-ui/dialog'
    import { DrawerBackdrop } from '@langgenius/dify-ui/drawer'
    import { PopoverBackdrop } from '@langgenius/dify-ui/popover'
    const examples = <>
      <DialogBackdrop className="bg-background-overlay-alt" />
      <AlertDialogBackdrop className="opacity-50" />
      <DrawerBackdrop className="overflow-hidden overscroll-contain opacity-[calc(1-0.4*var(--drawer-swipe-progress,0))] duration-300 ease-[cubic-bezier(0.32,0.72,0,1)] data-ending-style:duration-[calc(var(--drawer-swipe-strength,1)*360ms)] motion-reduce:transition-opacity" />
      <PopoverBackdrop className="bg-transparent" />
    </>
  `)
  expect(diagnostics).toEqual([])
})

it('rejects positioning on overlay backdrops', () => {
  const rejected = [
    'fixed',
    'absolute',
    'sm:relative',
    'inset-0',
    'inset-x-0',
    'inset-y-0',
    'top-14',
    'inset-s-0',
    '[position:fixed]',
    '[inset:0]',
    '[top:0]',
  ]
  const diagnostics = lintFixture(`
    import { AlertDialogBackdrop } from '@langgenius/dify-ui/alert-dialog'
    import { DialogBackdrop } from '@langgenius/dify-ui/dialog'
    import { DrawerBackdrop } from '@langgenius/dify-ui/drawer'
    import { PopoverBackdrop } from '@langgenius/dify-ui/popover'
    const examples = <>
      <DialogBackdrop className="${rejected.join(' ')}" />
      <AlertDialogBackdrop className="fixed" />
      <DrawerBackdrop className="fixed bg-background-overlay-alt" />
      <PopoverBackdrop className="absolute inset-0" />
    </>
  `)
  const expected: Array<[string, string[]]> = [
    ['DialogBackdrop', rejected],
    ['AlertDialogBackdrop', ['fixed']],
    ['DrawerBackdrop', ['fixed']],
    ['PopoverBackdrop', ['absolute', 'inset-0']],
  ]
  expect(diagnostics).toHaveLength(expected.reduce((sum, [, items]) => sum + items.length, 0))
  for (const [component, classes] of expected) {
    for (const className of classes) {
      expect(
        diagnostics.some(
          ({ message }) =>
            message.includes(`"${className}"`) &&
            message.includes(`changes the ${component} position.`),
        ),
        `Expected ${component} diagnostic for "${className}"`,
      ).toBe(true)
    }
  }
})
