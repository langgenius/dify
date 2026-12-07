/// <reference types="node" />

import type { OxlintConfig } from 'vite-plus/lint'

type OxlintOverride = NonNullable<OxlintConfig['overrides']>[number]

const enableTailwindCanonicalClasses = process.env.TAILWIND_CANONICAL_CLASSES === 'true'

const focusIndicatorOverrides = [
  'ring-w',
  'ring-color',
  'ring-offset-w',
  'ring-offset-color',
  'ring-inset',
  'outline-w',
  'outline-color',
  'outline-style',
  'outline-offset-0',
  'outline-offset-1',
  'outline-offset-3',
  'outline-offset-4',
  'outline-offset-5',
  'outline-offset-6',
  'outline-offset-7',
  'outline-offset-8',
  'outline-offset-9',
  'outline-offset-[*]',
  'outline-offset-(*)',
  '*:outline-offset-*',
  'focus:inset-ring-*',
  'focus*:inset-ring-*',
  '*:focus:inset-ring-*',
  '*:focus*:inset-ring-*',
]

/** Styling contract rules protecting shared `@langgenius/dify-ui` and `TextLink` primitives in Web and the Dify UI docs. */
export const stylingContractRules = {
  'shadcn/no-restyle': [
    'error',
    {
      componentImports: ['^@langgenius/dify-ui/', '^@/app/components/base/text-link$'],
      allow: ['*'],
      contracts: [
        {
          pattern: '^TextLink$',
          allow: ['layout', 'spacing', 'typography', 'system-*'],
          deny: [
            'text-decoration',
            'text-decoration-style',
            'text-decoration-thickness',
            'underline-offset',
          ],
          message:
            '"{{className}}" changes the shared text link. TextLink owns its color, underline, focus ring, and new-tab arrow; callers may place it and set its type.',
        },
        {
          pattern: '^SegmentedControl$',
          allow: [
            'layout',
            'spacing',
            'rounded',
            'border-w',
            'border-divider-subtle',
            'bg-background-section-burn',
          ],
          message:
            '"{{className}}" changes the shared segmented control. Adjust its placement or width here. Use RadioGroup with RadioItem for a custom single-choice surface.',
        },
        {
          pattern: '^SegmentedControlDivider$',
          allow: [],
          message:
            '"{{className}}" changes the segmented divider. Use Separator for a divider outside the control.',
        },
        {
          pattern: '^SegmentedControlItem$',
          allow: [
            'layout',
            'spacing',
            'typography',
            'system-*',
            'text-color',
            'rounded',
            'border-0',
            'bg-components-segmented-control-item-active-*',
            'border-components-segmented-control-item-active-*',
            'data-checked:bg-components-panel-bg',
            'not-data-checked:hover:bg-transparent',
            'focus-visible:-outline-offset-2',
            'shadow-xs',
            'shadow-sm',
            'shadow-black/5',
            'shadow-black/10',
          ],
          deny: focusIndicatorOverrides,
          message:
            '"{{className}}" changes the segmented item appearance. The primitive owns its surface, focus and selection motion. Use RadioItem for a custom single-choice design.',
        },
        {
          pattern: '^(ScrollArea|ScrollAreaViewport)$',
          allow: ['*'],
          deny: [...focusIndicatorOverrides, 'outline-offset', 'ring-*', 'inset-ring-*'],
          message:
            '"{{className}}" duplicates or overrides the ScrollArea focus indicator. Put focus, keyboard events and accessible names on ScrollAreaViewport; ScrollArea paints the indicator above its contents. Do not add another ring or outline to either part.',
        },
        {
          pattern: '^(Button|IconButton)$',
          allow: ['*'],
          deny: focusIndicatorOverrides,
          message:
            '"{{className}}" duplicates or overrides the {{component}} focus indicator. Keep its width, color and primary-button inner separator. Callers may use -outline-offset-2 (or focus-visible:-outline-offset-2) to avoid clipping; a different focus owner or a box-shadow animation requires a documented local exception.',
        },
        {
          pattern:
            '^(Input|Textarea|InputGroup|InputGroupInput|NumberFieldGroup|NumberFieldInput|ComboboxInputGroup|ComboboxInput|AutocompleteInputGroup|AutocompleteInput|MenuInputGroup|MenuInput)$',
          allow: ['*'],
          deny: focusIndicatorOverrides,
          message:
            '"{{className}}" duplicates or overrides the {{component}} focus indicator. The visible field owns focus; an input inside a styled group stays bare. Use -outline-offset-2 for clipped edges. A custom composite that moves the indicator needs a documented local exception.',
        },
        {
          pattern: '^(TabsTab|TabsPanel)$',
          allow: ['*'],
          deny: focusIndicatorOverrides,
          message:
            '"{{className}}" duplicates or overrides the {{component}} focus indicator. Keep its width and color; callers may use -outline-offset-2 (or focus-visible:-outline-offset-2) to avoid clipping. A different focus owner requires a documented local exception.',
        },
        {
          pattern:
            '^(DialogTrigger|AlertDialogTrigger|DrawerTrigger|PopoverTrigger|MenuTrigger|CollapsibleTrigger|ComboboxTrigger|SelectTrigger|BreadcrumbLink|Toggle|Checkbox|Switch|Radio)$',
          allow: ['*'],
          deny: focusIndicatorOverrides,
          message:
            '"{{className}}" duplicates or overrides the {{component}} focus indicator. Keep its width and color; callers may use -outline-offset-2 (or focus-visible:-outline-offset-2) to avoid clipping. A different focus owner requires a documented local exception.',
        },
        {
          pattern: '^TabsIndicator$',
          allow: [],
          message:
            '"{{className}}" changes the tab indicator. TabsIndicator owns the active underline, its position and its motion. A different active-tab surface requires a documented local exception.',
        },
        {
          pattern: '^TooltipContent$',
          allow: ['flex', 'items-center', 'gap-1', 'w-*', 'max-w-*'],
          // `flex` also names a shadcn class group; allow display flex without flex sizing.
          deny: ['flex-*'],
          message:
            '"{{className}}" is outside the TooltipContent styling contract. Use the default surface, spacing, and typography from packages/dify-ui/src/tooltip/index.tsx; callers may compose a label/shortcut row or constrain width.',
        },
        {
          pattern: '^InfotipContent$',
          allow: ['w-*', 'max-w-*', 'whitespace-pre-wrap'],
          message:
            '"{{className}}" is outside the InfotipContent styling contract. Use the default hint surface, spacing, typography, and wrapping from packages/dify-ui/src/infotip/index.tsx; callers may constrain width or preserve content line breaks.',
        },
        {
          pattern: '^InfotipTrigger$',
          allow: ['layout', 'text-color', 'opacity'],
          deny: [
            'size',
            'w',
            'h',
            'min-w',
            'max-w',
            'min-h',
            'max-h',
            'inline-size',
            'min-inline-size',
            'max-inline-size',
            'block-size',
            'min-block-size',
            'max-block-size',
            'basis',
            'flex',
            'grow',
            'shrink',
            'aspect',
            'scale',
            'overflow',
            'static',
            '*-stretch',
            'before:*',
            '[width:*]',
            '[height:*]',
            '[inline-size:*]',
            '[block-size:*]',
          ],
          message:
            '"{{className}}" is outside the InfotipTrigger styling contract. Use its size prop for the icon and box; callers may place it, colour the icon, or fade it in.',
        },
        {
          pattern: '^Alert$',
          allow: ['layout'],
          message:
            '"{{className}}" is outside the Alert styling contract. The alert owns its surface, spacing, icon and typography; callers may only place and size it.',
        },
        {
          pattern: '^(AlertTitle|AlertDescription)$',
          allow: ['whitespace-pre-line'],
          message:
            '"{{className}}" is outside the {{component}} styling contract. Use its default typography and colour; callers may keep line breaks in the message.',
        },
        {
          pattern: '^(AlertActions|AlertClose)$',
          allow: [],
          message:
            '"{{className}}" is outside the {{component}} styling contract. The part owns its spacing and position.',
        },
        {
          pattern: '^(Badge|FileTreeBadge)$',
          allow: ['layout', 'opacity'],
          deny: [
            'w',
            'inline-size',
            'h',
            'min-h',
            'max-h',
            'size',
            'block-size',
            'min-block-size',
            'max-block-size',
            '[width*]',
            '[height*]',
            '[min-height*]',
            '[max-height*]',
            '[inline-size*]',
            '[block-size*]',
            '[min-block-size*]',
            '[max-block-size*]',
            '[background-image*]',
            '[--tw-inset-ring-*]',
            '[--tw-ring-*]',
            'aspect',
            'scale',
            'scale-x',
            'scale-y',
            'scale-z',
            'scale-3d',
            'zoom',
            '*-stretch',
            'flex',
            'grow',
            'basis',
            'flex-direction',
            'flex-wrap',
            'align-items',
            'justify-content',
            'whitespace',
            'break',
            'wrap',
            'text-alignment',
            'overflow',
            'overflow-x',
            'overflow-y',
            'block',
            'inline',
            'inline-block',
            'flow-root',
            'grid',
            'inline-grid',
            'table',
            'inline-table',
            'list-item',
            'contents',
            'box-content',
            'content',
            'before:*',
            'after:*',
            '*:before:*',
            '*:after:*',
          ],
          message:
            '"{{className}}" is outside the {{component}} styling contract. {{component}} owns its surface, inset ring, padding, height, radius, and typography; use tone and size props, and pass classes only for placement, width limits, or visibility.',
        },
        {
          pattern: '^CoachmarkPopup$',
          allow: ['min-h-*'],
          message:
            '"{{className}}" is outside the CoachmarkPopup styling contract. The popup owns its surface, width, spacing and focus ring; callers may only reserve a minimum height.',
        },
        {
          pattern: '^CoachmarkActions$',
          allow: ['items-*'],
          message:
            '"{{className}}" is outside the CoachmarkActions styling contract. The row owns its spacing and wrapping; callers may only change the cross-axis alignment.',
        },
        {
          pattern:
            '^(CoachmarkPortal|CoachmarkSpotlight|CoachmarkPositioner|CoachmarkArrow|CoachmarkTitle|CoachmarkStepLabel|CoachmarkDescription|CoachmarkClose)$',
          allow: [],
          message:
            '"{{className}}" is outside the {{component}} styling contract. The part owns its appearance and position.',
        },
        {
          pattern: '^(Dialog|AlertDialog)Content$',
          allow: [
            'w-*',
            'h-*',
            'max-w-[calc(100vw-*rem)]',
            'max-h-[calc(100dvh-*rem)]',
            'max-h-[*dvh]',
            'max-h-[min(*,calc(100dvh-*rem))]',
            'min-h-[min(*,calc(100dvh-*rem))]',
            'overflow-hidden',
            'transition-none',
          ],
          deny: [
            'w-[*]',
            'h-[min(*)]',
            'h-[calc(*)]',
            'h-[*%]',
            'h-[*px]',
            'h-[*rem]',
            'w-screen',
            'h-screen',
          ],
          message:
            '"{{className}}" is outside the {{component}} styling contract. The surface owns position, chrome and scrolling, and keeps itself within the viewport. Size it with w-* and h-* (h-dvh fills the viewport). Change the viewport margin with max-w-[calc(100vw-Nrem)] or max-h-[calc(100dvh-Nrem)], and bound a height cap or floor by the viewport, e.g. max-h-[80dvh] or min-h-[min(20rem,calc(100dvh-2rem))]. Compose DialogPortal, DialogBackdrop and DialogPopup for a custom surface.',
        },
        {
          pattern: '^DialogPopup$',
          allow: ['*'],
          deny: ['top-1/2', 'left-1/2', '-translate-x-1/2', '-translate-y-1/2'],
          message:
            '"{{className}}" recreates the DialogContent centering. Use DialogContent for a centered dialog; DialogPopup is the bare dialog element for a surface that places and dresses itself.',
        },
        {
          pattern: '^(Dialog|AlertDialog)(Title|Description)$',
          allow: ['sr-only'],
          message:
            '"{{className}}" is outside the {{component}} styling contract. Use its default typography and colour; callers may only hide it visually.',
        },
        {
          pattern: '^(DialogHeader|AlertDialogHeader|AlertDialogFooter)$',
          allow: [],
          message:
            '"{{className}}" is outside the {{component}} styling contract. The part owns its spacing and layout.',
        },
        {
          pattern: '^DialogFooter$',
          allow: ['flex-col', 'items-stretch'],
          message:
            '"{{className}}" is outside the DialogFooter styling contract. The footer owns its spacing and alignment; callers may stack full-width actions.',
        },
        {
          pattern: '^(Dialog|AlertDialog)Body$',
          allow: ['layout', 'gap-*', 'space-x-*', 'space-y-*'],
          deny: ['flex-1', 'flex-auto', 'flex-initial', 'flex-none', 'overflow-*'],
          message:
            '"{{className}}" is outside the {{component}} styling contract. The body owns the content gutter and scrolls between the header and footer; callers may lay out its content.',
        },
      ],
    },
  ],
} satisfies NonNullable<OxlintConfig['rules']>

const tailwindCanonicalClassesOverride = {
  files: [
    'web/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
    'packages/dify-ui/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
    'packages/dify-ui-docs/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
  ],
  rules: {
    'better-tailwindcss/enforce-canonical-classes': [
      'warn',
      {
        collapse: false,
        logical: false,
      },
    ],
  },
} satisfies OxlintOverride

// Web's existing violations use the per-file suppression baseline; Dify UI is fully migrated.
const tailwindLogicalPropertiesOverride = {
  files: [
    'web/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
    'packages/dify-ui/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
    'packages/dify-ui-docs/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
  ],
  rules: {
    'better-tailwindcss/enforce-logical-properties': [
      'error',
      {
        ignore: [
          // Block-axis and sizing classes do not depend on writing direction;
          // keep their physical names (`pt`, `h-4`) instead of `pbs`, `block-4`.
          '(?:^|[:!])-?(?:pt|pb|mt|mb|scroll-pt|scroll-pb|scroll-mt|scroll-mb|top|bottom|border-t|border-b|w|h|size|min-w|min-h|max-w|max-h)(?:-|$)',
          // Direction variants and Base UI swipe directions name the physical side on purpose.
          '(?:^|:)(?:rtl|ltr):',
          'swipe-direction=(?:left|right)\\]:',
          // Half-width offsets paired with physical horizontal translations must stay
          // physical to remain centered under `dir="rtl"`.
          '(?:^|[:!])-?(?:left|right)-1/2$',
        ],
      },
    ],
  },
} satisfies OxlintOverride

/** Tailwind CSS overrides applied to Web, Dify UI, and its docs. */
export const tailwindOverrides = [
  ...(enableTailwindCanonicalClasses ? [tailwindCanonicalClassesOverride] : []),
  tailwindLogicalPropertiesOverride,
] satisfies OxlintOverride[]
