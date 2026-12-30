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
  'outline-offset-1*',
  'outline-offset-2*',
  'outline-offset-3*',
  'outline-offset-4*',
  'outline-offset-5*',
  'outline-offset-6*',
  'outline-offset-7*',
  'outline-offset-8*',
  'outline-offset-9*',
  'outline-offset-[*]',
  'outline-offset-(*)',
  '*:outline-offset-*',
  '*:!outline-offset-*',
  'focus:inset-ring',
  'focus:!inset-ring',
  'focus:inset-ring*',
  'focus:!inset-ring*',
  'focus*:inset-ring',
  'focus*:!inset-ring',
  'focus*:inset-ring*',
  'focus*:!inset-ring*',
  '*focus:inset-ring',
  '*focus:!inset-ring',
  '*focus:inset-ring*',
  '*focus:!inset-ring*',
  '*focus*:inset-ring',
  '*focus*:!inset-ring',
  '*focus*:inset-ring*',
  '*focus*:!inset-ring*',
  '[outline*]',
  '[--tw-ring-*]',
  '[--tw-inset-ring-*]',
]

const pseudoAndArbitrarySelectorOverrides = [
  'before:*',
  'after:*',
  '*:before:*',
  '*:after:*',
  '*:before*:*',
  '*:after*:*',
  '[&*]:*',
  '*:[&*]:*',
]

const nonSquareSizeOverrides = [
  'w',
  'min-w',
  'max-w',
  'h',
  'min-h',
  'max-h',
  'inline-size',
  'min-inline-size',
  'max-inline-size',
  'block-size',
  'min-block-size',
  'max-block-size',
  '[width*]',
  '[min-width*]',
  '[max-width*]',
  '[height*]',
  '[min-height*]',
  '[max-height*]',
  '[inline-size*]',
  '[min-inline-size*]',
  '[max-inline-size*]',
  '[block-size*]',
  '[min-block-size*]',
  '[max-block-size*]',
]

const fixedSizeOverrides = ['size', ...nonSquareSizeOverrides]

const boxModelAndDistortionOverrides = [
  '[--*]',
  '[background-image*]',
  '[border-image*]',
  '[mask*]',
  '[clip-path*]',
  '[aspect-ratio*]',
  '[transform*]',
  '[scale*]',
  '[zoom*]',
  '[display*]',
  '[overflow*]',
  '[box-sizing*]',
  '[content*]',
  '[all*]',
  '[flex*]',
  '[align-*]',
  '[justify-*]',
  '[place-*]',
  'aspect',
  'transform',
  'rotate',
  'rotate-x',
  'rotate-y',
  'rotate-z',
  'scale',
  'scale-x',
  'scale-y',
  'scale-z',
  'scale-3d',
  'skew',
  'skew-x',
  'skew-y',
  'zoom',
  '*-stretch',
  'flex',
  'grow',
  'basis',
  'flex-direction',
  'flex-wrap',
  'align-items',
  'align-content',
  'justify-content',
  'justify-items',
  'place-items',
  'place-content',
  'contain',
  'contain-size',
  'contain-layout',
  'contain-paint',
  'contain-style',
  'overflow',
  'overflow-x',
  'overflow-y',
  'box-content',
  'content',
  'forced-color-adjust',
  ...pseudoAndArbitrarySelectorOverrides,
]

const fixedPrimitiveOverrides = [...fixedSizeOverrides, ...boxModelAndDistortionOverrides]

const textFieldSpacingAndTypeOverrides = [
  'p',
  'px',
  'py',
  'ps',
  'pe',
  'pt',
  'pb',
  'pl',
  'pr',
  'rounded*',
  'font-size',
  'leading',
  'system-*',
  'body-*',
  'code-*',
  'title-*',
  '[padding*]',
  '[font-size*]',
  '[line-height*]',
  '[border-radius*]',
]

const textLayoutOverrides = [
  'whitespace',
  'break',
  'wrap',
  'text-alignment',
  '[white-space*]',
  '[text-align*]',
  '[word-break*]',
  '[overflow-wrap*]',
]

const tableDisplays = [
  'table',
  'inline-table',
  'table-caption',
  'table-cell',
  'table-column',
  'table-column-group',
  'table-footer-group',
  'table-header-group',
  'table-row-group',
  'table-row',
]

const nonInlineFlexDisplays = [
  'block',
  'inline',
  'inline-block',
  'flow-root',
  'grid',
  'inline-grid',
  'list-item',
  'contents',
  ...tableDisplays,
]

const nonBlockDisplays = [
  'inline',
  'inline-block',
  'inline-flex',
  'flow-root',
  'grid',
  'inline-grid',
  'list-item',
  'contents',
  ...tableDisplays,
]

const skeletonOverrides = [
  '[--*]',
  '[all*]',
  '[background*]',
  '[opacity*]',
  '[animation*]',
  '[mask*]',
  '[clip-path*]',
  '[transform*]',
  '[scale*]',
  '[zoom*]',
  'transform',
  'scale',
  'scale-x',
  'scale-y',
  'skew',
  'skew-x',
  'skew-y',
  'zoom',
  'forced-color-adjust',
  ...pseudoAndArbitrarySelectorOverrides,
]

const overlayBodyOverrides = [
  'flex-1',
  'flex-auto',
  'flex-initial',
  'flex-none',
  'flex-[*]',
  'grow',
  'shrink',
  'basis',
  '[flex*]',
  'overflow-*',
  '[overflow*]',
  'm',
  'mx',
  'my',
  'ms',
  'me',
  'mbs',
  'mbe',
  'mt',
  'mr',
  'mb',
  'ml',
  '[margin*]',
  'position',
  'inset',
  'inset-x',
  'inset-y',
  'inset-bs',
  'inset-be',
  'start',
  'end',
  'top',
  'right',
  'bottom',
  'left',
  'z',
  '[position*]',
  '[inset*]',
  '[top*]',
  '[right*]',
  '[bottom*]',
  '[left*]',
  '[z-index*]',
  'w',
  'h',
  'size',
  'inline-size',
  'block-size',
  '[width*]',
  '[height*]',
  '[inline-size*]',
  '[block-size*]',
  'hidden',
  'visibility',
  'sr',
  'contents',
  'order',
  '[order*]',
  '[display*]',
  '[visibility*]',
  '[all*]',
  '[--*]',
  ...pseudoAndArbitrarySelectorOverrides,
]

/** Styling contract rules protecting shared `@langgenius/dify-ui` and `TextLink` primitives in Web and the Dify UI docs. */
export const stylingContractRules = {
  'shadcn/no-restyle': [
    'error',
    {
      componentImports: [
        '^@langgenius/dify-ui/',
        '^@/app/components/base/date-time-picker/',
        '^@/app/components/base/text-link$',
      ],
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
          deny: [
            ...focusIndicatorOverrides,
            'outline-offset',
            'ring-*',
            'inset-ring-w',
            'inset-ring-color',
          ],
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
            '^(Input|InputGroup|InputGroupInput|PasswordFieldGroup|PasswordFieldInput|NumberFieldGroup|NumberFieldInput)$',
          allow: ['*'],
          deny: [
            ...focusIndicatorOverrides,
            'h',
            'min-h',
            'max-h',
            'size',
            '[height*]',
            '[min-height*]',
            '[max-height*]',
            ...textFieldSpacingAndTypeOverrides,
          ],
          message:
            '"{{className}}" is outside the {{component}} styling contract. Use the size prop on Input, InputGroup, PasswordFieldGroup or NumberFieldGroup for height, padding, radius and type scale; the visible field owns focus and an input inside a styled group stays bare. Use -outline-offset-2 for clipped edges. A bare table cell editor uses a native <input> instead.',
        },
        {
          pattern: '^Textarea$',
          allow: ['*'],
          deny: [...focusIndicatorOverrides, ...textFieldSpacingAndTypeOverrides],
          message:
            '"{{className}}" is outside the Textarea styling contract. Use the size prop for padding, radius and type scale; callers set only the height. The textarea owns focus; use -outline-offset-2 for clipped edges. A borderless editor that fills its container uses a native <textarea> instead.',
        },
        {
          pattern: '^PasswordFieldToggle$',
          allow: ['*'],
          deny: [
            ...focusIndicatorOverrides,
            'size',
            'h',
            'w',
            'inset',
            'inset-x',
            'inset-y',
            'start',
            'end',
            'top',
            'bottom',
            '[width*]',
            '[height*]',
            '[inset*]',
            '[top*]',
          ],
          message:
            '"{{className}}" is outside the PasswordFieldToggle styling contract. The toggle takes its size and position from the PasswordFieldGroup size prop.',
        },
        {
          pattern: '^InputGroupButton$',
          allow: ['*'],
          deny: [
            ...focusIndicatorOverrides,
            'size',
            'h',
            'w',
            'm',
            'mx',
            'my',
            'ms',
            'me',
            'mt',
            'mb',
            'ml',
            'mr',
            'position',
            'inset',
            'inset-x',
            'inset-y',
            'start',
            'end',
            'top',
            'bottom',
            'translate',
            'translate-x',
            'translate-y',
            '[width*]',
            '[height*]',
            '[margin*]',
          ],
          message:
            '"{{className}}" is outside the InputGroupButton styling contract. The InputGroup size prop sets the button size; size the icon in its own class.',
        },
        {
          pattern: '^InputGroupAddon$',
          allow: ['*'],
          deny: [...textFieldSpacingAndTypeOverrides, '*:size-*'],
          message:
            '"{{className}}" is outside the InputGroupAddon styling contract. The group spaces its addons and sets their type scale and icon size from its size prop.',
        },
        {
          pattern:
            '^(NumberFieldUnit|NumberFieldControls|NumberFieldIncrement|NumberFieldDecrement)$',
          allow: ['*'],
          deny: [
            ...focusIndicatorOverrides,
            ...textFieldSpacingAndTypeOverrides,
            'w',
            'min-w',
            'max-w',
            'h',
            'min-h',
            'max-h',
            'size',
            'm',
            'mx',
            'my',
            'ms',
            'me',
            'mt',
            'mb',
            '[width*]',
            '[height*]',
            '[margin*]',
          ],
          message:
            '"{{className}}" is outside the {{component}} styling contract. NumberFieldGroup sets the unit spacing, stepper width, button padding and focus indicator from its size prop.',
        },
        {
          pattern:
            '^(ComboboxInputGroup|ComboboxInput|AutocompleteInputGroup|AutocompleteInput|MenuInputGroup|MenuInput)$',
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
            '^(DialogTrigger|AlertDialogTrigger|DrawerTrigger|SheetTrigger|PopoverTrigger|MenuTrigger|CollapsibleTrigger|ComboboxTrigger|AutocompleteTrigger|BreadcrumbLink|Toggle|Checkbox|Switch|Radio)$',
          allow: ['*'],
          deny: focusIndicatorOverrides,
          message:
            '"{{className}}" duplicates or overrides the {{component}} focus indicator. Keep its width and color; callers may use -outline-offset-2 (or focus-visible:-outline-offset-2) to avoid clipping. A different focus owner requires a documented local exception.',
        },
        {
          pattern: '^SelectTrigger$',
          allow: ['*'],
          deny: [...focusIndicatorOverrides, ...pseudoAndArbitrarySelectorOverrides, '*:last:*'],
          message:
            '"{{className}}" is outside the SelectTrigger styling contract. Keep its focus indicator and avoid selector hacks targeting child elements; render SelectIcon explicitly or omit it in a custom trigger.',
        },
        {
          pattern: '^(Select|DatePicker|TimePicker|DateTimePicker)Icon$',
          allow: [],
          message:
            '"{{className}}" is outside the {{component}} styling contract. The icon owns its size, color, forced-colors handling, and trigger hover/open state; pass children on SelectIcon to swap the glyph, or omit it in a custom trigger.',
        },
        {
          pattern:
            '^(Select|MenuCheckbox|MenuRadio|ContextMenuCheckbox|ContextMenuRadio)ItemIndicator$',
          allow: ['layout'],
          deny: [...fixedPrimitiveOverrides, ...nonInlineFlexDisplays, 'hidden', 'visibility'],
          message:
            '"{{className}}" is outside the {{component}} styling contract. The indicator owns its check icon, size, and accent color; callers may only adjust its placement inside the item.',
        },
        {
          pattern: '^(Select|Combobox|Autocomplete|ContextMenu)Separator$',
          allow: [],
          message:
            '"{{className}}" is outside the {{component}} styling contract. The separator owns its thickness, color, and vertical rhythm.',
        },
        {
          pattern: '^(Select|ContextMenu)GroupLabel$',
          allow: [],
          message:
            '"{{className}}" is outside the {{component}} styling contract. The group label owns its typography, color, and horizontal inset.',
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
            ...fixedPrimitiveOverrides,
            ...nonInlineFlexDisplays,
            'shrink',
            'static',
            '[position*]',
            'pointer-events',
            '[pointer-events*]',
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
            ...boxModelAndDistortionOverrides,
            ...textLayoutOverrides,
            ...nonInlineFlexDisplays,
          ],
          message:
            '"{{className}}" is outside the {{component}} styling contract. {{component}} owns its surface, inset ring, padding, height, radius, and typography; use tone and size props, and pass classes only for placement, width limits, or visibility.',
        },
        {
          pattern: '^Kbd$',
          allow: ['layout'],
          deny: [
            ...fixedPrimitiveOverrides,
            ...nonInlineFlexDisplays,
            ...textLayoutOverrides,
            'pointer-events',
            '[pointer-events*]',
            'select',
            '[user-select*]',
          ],
          message:
            '"{{className}}" is outside the Kbd styling contract. Kbd owns its surface, padding, height, radius, opacity, and typography; use color and disabled props, and pass classes only for placement or visibility.',
        },
        {
          pattern: '^KbdGroup$',
          allow: ['layout', 'opacity'],
          deny: [...fixedPrimitiveOverrides, ...nonInlineFlexDisplays],
          message:
            '"{{className}}" is outside the KbdGroup styling contract. KbdGroup owns its inline layout and key spacing; pass classes only for placement or visibility.',
        },
        {
          pattern: '^StatusDot$',
          allow: ['layout', 'opacity', 'animate-pulse', 'animate-none'],
          deny: [...fixedPrimitiveOverrides, ...nonBlockDisplays],
          message:
            '"{{className}}" is outside the StatusDot styling contract. StatusDot owns its status color, border, glow, and size; use status and size props, and pass classes only for placement, visibility, or pulsing.',
        },
        {
          pattern: '^Skeleton$',
          allow: [
            'layout',
            'rounded',
            'rounded-s',
            'rounded-e',
            'rounded-t',
            'rounded-b',
            'rounded-ss',
            'rounded-se',
            'rounded-es',
            'rounded-ee',
          ],
          deny: skeletonOverrides,
          message:
            '"{{className}}" is outside the Skeleton styling contract. Skeleton owns its color and motion; give it the size, radius, and placement of the shape it stands in for.',
        },
        {
          pattern: '^SkeletonText$',
          allow: ['layout', 'font-size', 'leading', 'system-*', 'body-*', 'title-*', 'code-*'],
          deny: [
            ...skeletonOverrides,
            'h',
            'min-h',
            'max-h',
            'size',
            'block-size',
            'min-block-size',
            'max-block-size',
            '[height*]',
            '[min-height*]',
            '[max-height*]',
            '[block-size*]',
          ],
          message:
            '"{{className}}" is outside the SkeletonText styling contract. SkeletonText owns its color and motion, and takes its height from the typography class of the text it stands in for; pass that class and a width.',
        },
        {
          pattern: '^PaginationSkeleton$',
          allow: ['layout', 'p', 'px', 'py', 'ps', 'pe', 'pt', 'pb'],
          deny: skeletonOverrides,
          message:
            '"{{className}}" is outside the PaginationSkeleton styling contract. PaginationSkeleton owns its color, motion, and shapes; pass classes only for placement and spacing.',
        },
        {
          pattern: '^(CheckboxSkeleton|RadioSkeleton|StatusDotSkeleton|SwitchSkeleton)$',
          allow: ['layout'],
          deny: [...fixedPrimitiveOverrides, ...nonBlockDisplays],
          message:
            '"{{className}}" is outside the {{component}} styling contract. It matches the size and shape of its control; use the size prop where there is one, and pass classes only for placement or visibility.',
        },
        {
          pattern: '^Avatar$',
          allow: [
            'layout',
            'opacity',
            'size',
            'rounded',
            'border-w',
            'border-color',
            'inset-ring-w',
            'inset-ring-color',
            'shadow-xs',
            'font-size',
            'font-weight',
            'leading',
            'outline-offset-0',
            'outline-state-accent-solid',
            'focus-visible:outline-2',
            'focus-visible:outline-offset-0',
            'focus-visible:outline-solid',
            'focus-visible:outline-state-accent-solid',
          ],
          deny: [
            ...nonSquareSizeOverrides,
            'size-auto',
            'size-fit',
            'size-min',
            'size-max',
            'border-0',
            ...boxModelAndDistortionOverrides,
            ...nonInlineFlexDisplays,
            ...textLayoutOverrides,
            'static',
            '[position*]',
            'select',
            '[user-select*]',
          ],
          message:
            '"{{className}}" is outside the Avatar styling contract. Avatar owns its transparent square box and clipping; put fallback backgrounds and text colors on AvatarFallback, and avoid padding, non-square sizing, or box-model overrides on Avatar.',
        },
        {
          pattern: '^AvatarImage$',
          allow: ['object-fit', 'object-position'],
          deny: pseudoAndArbitrarySelectorOverrides,
          message:
            '"{{className}}" is outside the AvatarImage styling contract. AvatarImage fills the Avatar box and hides itself while loading or on error; callers may only adjust object-fit or object-position.',
        },
        {
          pattern: '^AvatarFallback$',
          allow: [
            'bg-color',
            'bg-image',
            'gradient-from',
            'gradient-from-pos',
            'gradient-via',
            'gradient-via-pos',
            'gradient-to',
            'gradient-to-pos',
            'text-color',
            'font-weight',
          ],
          deny: pseudoAndArbitrarySelectorOverrides,
          message:
            '"{{className}}" is outside the AvatarFallback styling contract. AvatarFallback fills and centers inside Avatar; callers may only customize its background, gradient, text color, or font weight.',
        },
        {
          pattern: '^AvatarGroup$',
          allow: ['layout', 'opacity'],
          deny: [...fixedPrimitiveOverrides, ...nonInlineFlexDisplays, 'isolation', '[isolation*]'],
          message:
            '"{{className}}" is outside the AvatarGroup styling contract. AvatarGroup owns its overlap, stacking order, and shared size; use the size prop and pass classes only for placement or visibility.',
        },
        {
          pattern: '^AvatarGroupCount$',
          allow: ['layout', 'opacity'],
          deny: [
            ...fixedPrimitiveOverrides,
            ...nonInlineFlexDisplays,
            ...textLayoutOverrides,
            'static',
            '[position*]',
            'select',
            '[user-select*]',
          ],
          message:
            '"{{className}}" is outside the AvatarGroupCount styling contract. AvatarGroupCount owns its circular surface, size, and typography; use the size prop and pass classes only for placement or visibility.',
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
            '"{{className}}" is outside the {{component}} styling contract. The surface owns position, chrome and scrolling within the viewport. Size it with w-* and h-* (h-dvh fills the viewport), adjust margin with max-w-[calc(100vw-Nrem)] or max-h-[calc(100dvh-Nrem)], and bound height caps by the viewport (e.g. max-h-[80dvh]). Use Sheet for a side panel, or compose DialogPortal, DialogBackdrop and DialogPopup for a custom surface.',
        },
        {
          pattern: '^SheetContent$',
          allow: ['w-*'],
          deny: ['w-[*]', 'w-(*)', ...pseudoAndArbitrarySelectorOverrides],
          message:
            '"{{className}}" is outside the SheetContent styling contract. The sheet owns its edge, inset, height, corner radius, chrome and motion, and keeps itself within the viewport; callers set only its width with w-*.',
        },
        {
          pattern: '^DialogPopup$',
          allow: ['*'],
          deny: ['top-1/2', 'left-1/2', '-translate-x-1/2', '-translate-y-1/2', 'inset-y'],
          message:
            '"{{className}}" recreates DialogContent centering or Sheet edge docking. Use DialogContent for a centered dialog and Sheet for a side panel; DialogPopup is the bare dialog element for a surface that places, dresses and animates itself.',
        },
        {
          pattern: 'Backdrop$',
          allow: ['*'],
          deny: [
            'position',
            'inset',
            'inset-x',
            'inset-y',
            'inset-bs',
            'inset-be',
            'start',
            'end',
            'top',
            'right',
            'bottom',
            'left',
            '[position*]',
            '[inset*]',
            '[top*]',
            '[right*]',
            '[bottom*]',
            '[left*]',
          ],
          message:
            '"{{className}}" changes the {{component}} position. The backdrop owns its viewport coverage, including iOS Safari; callers may change its color, opacity and motion.',
        },
        {
          pattern: '^(Dialog|AlertDialog|Sheet)(Title|Description)$',
          allow: ['sr-only'],
          message:
            '"{{className}}" is outside the {{component}} styling contract. Use its default typography and colour; callers may only hide it visually.',
        },
        {
          pattern: '^(DialogHeader|AlertDialogHeader|AlertDialogFooter|SheetHeader)$',
          allow: [],
          message:
            '"{{className}}" is outside the {{component}} styling contract. The part owns its spacing and layout.',
        },
        {
          pattern: '^(Dialog|Sheet)Footer$',
          allow: ['flex-col', 'items-stretch'],
          message:
            '"{{className}}" is outside the {{component}} styling contract. The footer owns its spacing and alignment; callers may stack full-width actions.',
        },
        {
          pattern: '^(Dialog|AlertDialog)Body$',
          allow: ['layout', 'gap-*', 'space-x-*', 'space-y-*'],
          deny: overlayBodyOverrides,
          message:
            '"{{className}}" is outside the {{component}} styling contract. The body owns the content gutter and scrolls between the header and footer; callers may lay out its content.',
        },
        {
          pattern: '^SheetBody$',
          allow: ['layout', 'gap-*', 'space-x-*', 'space-y-*'],
          deny: [
            ...overlayBodyOverrides,
            'min-h',
            'max-h',
            'min-block-size',
            'max-block-size',
            '[min-height*]',
            '[max-height*]',
            '[min-block-size*]',
            '[max-block-size*]',
            'overscroll',
            'overscroll-x',
            'overscroll-y',
            '[overscroll*]',
          ],
          message:
            '"{{className}}" is outside the SheetBody styling contract. The body owns the content gutter, scroll containment and scrolling between the header and footer; callers may lay out its content.',
        },
      ],
    },
  ],
} satisfies NonNullable<OxlintConfig['rules']>

const hasVariantPattern = '(?:^|:)(?:(?:not|group|peer)-)*has-\\S*'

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
        // The canonical `*:` and `**:` forms are what `tailwindHasVariantOverride` forbids.
        ignore: [`${hasVariantPattern}:\\[&[>_]`],
        logical: false,
      },
    ],
  },
} satisfies OxlintOverride

const tailwindHasVariantOverride = {
  files: [
    'web/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
    'packages/dify-ui/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
    'packages/dify-ui-docs/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
  ],
  rules: {
    'better-tailwindcss/no-restricted-classes': [
      'error',
      {
        restrict: [
          {
            pattern: `${hasVariantPattern}:\\*{1,2}:`,
            message:
              'Do not chain `*:` or `**:` after a `has-*` variant. It compiles to a universal selector that can make Chromium restyle the whole page. Name the target instead, for example `has-[>input:disabled]:[&>[data-align]]:opacity-50`.',
          },
        ],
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
  tailwindHasVariantOverride,
  tailwindLogicalPropertiesOverride,
] satisfies OxlintOverride[]
