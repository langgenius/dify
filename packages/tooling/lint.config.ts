/// <reference types="node" />

import type { OxlintConfig } from 'vite-plus/lint'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import tanstackQuery from '@tanstack/eslint-plugin-query'
import regexp from 'eslint-plugin-regexp'
import storybook from 'eslint-plugin-storybook'
import { codeLintIgnores } from './ignores.ts'
import { repositoryRoot } from './paths.ts'

const rootDir = repositoryRoot
const difyUiPackageJson = path.resolve(rootDir, 'packages/dify-ui/package.json')
const enableTailwindCanonicalClasses = process.env.TAILWIND_CANONICAL_CLASSES === 'true'

type RuleEntry = NonNullable<OxlintConfig['rules']>[string]
type RestrictedGlobal = { name: string; message: string }
type RestrictedProperty = { object?: string; property: string; message: string }
type RestrictedImportPath = { name: string; importNames?: string[]; message: string }
type RestrictedImportPattern = { group: string[]; allowTypeImports?: boolean; message: string }
type RestrictedImportOptions = {
  paths?: RestrictedImportPath[]
  patterns?: RestrictedImportPattern[]
}

const handwrittenApiMessage =
  'Use generated consoleClient/consoleQuery APIs. New special transports need a scoped lint exception with a concrete reason.'
const rawHttpGlobals: RestrictedGlobal[] = ['fetch', 'XMLHttpRequest'].map((name) => ({
  name,
  message: handwrittenApiMessage,
}))
const rawHttpProperties: RestrictedProperty[] = ['window', 'globalThis', 'global', 'self'].flatMap(
  (object) =>
    ['fetch', 'XMLHttpRequest'].map((property) => ({
      object,
      property,
      message: handwrittenApiMessage,
    })),
)
const rawHttpImports: RestrictedImportPattern = {
  group: [
    'axios',
    'ky',
    'ofetch',
    'node-fetch',
    'cross-fetch',
    'isomorphic-fetch',
    'undici',
    'superagent',
    'http',
    'https',
    'node:http',
    'node:https',
  ].flatMap((name) => [name, `${name}/*`]),
  allowTypeImports: true,
  message: handwrittenApiMessage,
}
const handwrittenApiScope = {
  files: ['web/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}'],
  excludeFiles: [
    'web/**/__tests__/**',
    'web/**/__mocks__/**',
    'web/test/**',
    'web/scripts/**',
    'web/**/*.spec.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
    'web/**/*.test.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
    'web/vitest.setup.ts',
    'web/vitest.browser.setup.ts',
  ],
}

const webBaseRestrictedImports: RestrictedImportOptions = {
  paths: [
    {
      name: 'next',
      message: 'Import Next APIs from the corresponding @/next module instead of next.',
    },
    {
      name: 'ahooks',
      importNames: ['useLocalStorageState'],
      message: 'Do not use ahooks useLocalStorageState. Use foxact storage hooks instead.',
    },
  ],
  patterns: [
    {
      group: ['next/image'],
      message: 'Do not import next/image. Use native img tags instead.',
    },
    {
      group: ['next/font', 'next/font/*'],
      message: 'Do not import next/font. Use the project font styles instead.',
    },
    {
      // next/dynamic must be imported directly for compiler-generated preload metadata.
      group: [
        'next/*',
        '!next/dynamic',
        '!next/font',
        '!next/font/*',
        '!next/image',
        '!next/image/*',
      ],
      message: 'Import Next APIs from the corresponding @/next/* module instead of next/*.',
    },
    {
      group: ['@base-ui/react', '@base-ui/react/*'],
      message:
        'Do not import Base UI directly in web. Use @langgenius/dify-ui/* primitives instead.',
    },
    {
      group: ['@floating-ui/*'],
      message:
        'Do not import Floating UI directly in web. Use @langgenius/dify-ui/* primitives instead.',
    },
    {
      group: ['@/service/base', '@/service/base/*', '**/service/base', '**/service/base/*'],
      message:
        'Do not import legacy service/base fetch helpers. Use generated service clients or feature-specific service modules instead.',
    },
    {
      group: ['@/service/fetch', '@/service/fetch/*', '**/service/fetch', '**/service/fetch/*'],
      message:
        'Do not import low-level service/fetch helpers directly. Use generated service clients or feature-specific service modules instead.',
    },
  ],
}

const nextThemesRestrictedImport: RestrictedImportOptions = {
  paths: [
    {
      name: 'next-themes',
      message: 'Use the @/features/theme module instead of next-themes.',
    },
  ],
}

const serviceRelativeRestrictedImports: RestrictedImportOptions = {
  patterns: [
    {
      group: ['./base', './base/*', '../base', '../base/*', '../../base', '../../base/*'],
      message:
        'Do not import legacy service/base fetch helpers. Use generated service clients or feature-specific service modules instead.',
    },
    {
      group: ['./fetch', './fetch/*', '../fetch', '../fetch/*', '../../fetch', '../../fetch/*'],
      message:
        'Do not import low-level service/fetch helpers directly. Use generated service clients or feature-specific service modules instead.',
    },
  ],
}

const distRestrictedImportPattern: RestrictedImportPattern = {
  // Match `dist`, `dist/*`, `./**/dist`, `./**/dist/*`, `../**/dist`, `../**/dist/*`
  // without blocking third-party package subpaths such as `reactflow/dist/style.css`.
  group: ['dist', 'dist/**', './**/dist', './**/dist/**', '../**/dist', '../**/dist/**'],
  message: 'Do not import local `dist` build artifacts directly.',
}

const nodeModulesRestrictedImportPattern: RestrictedImportPattern = {
  group: ['**/node_modules', '**/node_modules/**'],
  message: 'Do not import modules from `node_modules` by path.',
}

const defaultRestrictedImportPatterns: RestrictedImportPattern[] = [
  distRestrictedImportPattern,
  nodeModulesRestrictedImportPattern,
]

const distRestrictedRequirePatterns = [
  'dist',
  'dist/**',
  './dist',
  './dist/**',
  '../dist',
  '../dist/**',
  './**/dist',
  './**/dist/**',
  '../**/dist',
  '../**/dist/**',
]

const nodeModulesRestrictedRequirePatterns = [
  'node_modules',
  'node_modules/**',
  '**/node_modules',
  '**/node_modules/**',
]

const defaultRestrictedRequires = [
  {
    name: distRestrictedRequirePatterns,
    message: distRestrictedImportPattern.message,
  },
  {
    name: nodeModulesRestrictedRequirePatterns,
    message: nodeModulesRestrictedImportPattern.message,
  },
]

const cliRelativeRestrictedImports: RestrictedImportOptions = {
  patterns: [
    {
      group: ['../**', './*/**', '..'],
      message:
        'Use the @/ (or @test/) alias for parent-directory or nested relative imports; keep ./ only for same-folder siblings.',
    },
  ],
}

const restrictImports = (...configs: readonly RestrictedImportOptions[]) =>
  [
    'error',
    {
      paths: configs.flatMap((config) => config.paths ?? []),
      patterns: [
        ...defaultRestrictedImportPatterns,
        ...configs.flatMap((config) => config.patterns ?? []),
      ],
    },
  ] satisfies RuleEntry

const marketplaceBoundaryFiles = [
  'web/env.ts',
  'web/proxy.ts',
  'web/service/**',
  'web/features/marketplace/**',
  'web/app/components/plugins/marketplace/**',
  'web/app/components/plugins/plugin-page/nav-operations.tsx',
  'web/app/components/workflow/block-selector/marketplace-plugin/**',
]

const defaultRestrictedGlobals: RestrictedGlobal[] = [
  { message: 'Use `globalThis` instead.', name: 'global' },
  { message: 'Use `globalThis` instead.', name: 'self' },
]

const storageRestrictedGlobals: RestrictedGlobal[] = [
  {
    name: 'localStorage',
    message:
      'Do not use localStorage directly. Use a foxact storage boundary instead; prefer feature-owned createLocalStorageState for shared storage.',
  },
]

const restrictGlobals = (...lists: readonly RestrictedGlobal[][]) =>
  ['error', ...defaultRestrictedGlobals, ...lists.flat()] satisfies RuleEntry

const defaultRestrictedProperties: RestrictedProperty[] = [
  {
    message: 'Use `Object.getPrototypeOf` or `Object.setPrototypeOf` instead.',
    property: '__proto__',
  },
  { message: 'Use `Object.defineProperty` instead.', property: '__defineGetter__' },
  { message: 'Use `Object.defineProperty` instead.', property: '__defineSetter__' },
  { message: 'Use `Object.getOwnPropertyDescriptor` instead.', property: '__lookupGetter__' },
  { message: 'Use `Object.getOwnPropertyDescriptor` instead.', property: '__lookupSetter__' },
]

// `crypto.randomUUID` exists only in secure contexts, so it is undefined on
// self-hosted consoles opened over plain HTTP. Matching the property alone also
// catches `globalThis.crypto.randomUUID` and optional-call forms.
const insecureContextRestrictedProperties: RestrictedProperty[] = [
  {
    property: 'randomUUID',
    message:
      'crypto.randomUUID is unavailable over plain HTTP (non-secure contexts). Use `v4` from `uuid` instead.',
  },
]

const storageRestrictedProperties: RestrictedProperty[] = [
  {
    object: 'window',
    property: 'localStorage',
    message:
      'Do not use window.localStorage directly. Use a foxact storage boundary instead; prefer feature-owned createLocalStorageState for shared storage.',
  },
  {
    object: 'globalThis',
    property: 'localStorage',
    message:
      'Do not use globalThis.localStorage directly. Use a foxact storage boundary instead; prefer feature-owned createLocalStorageState for shared storage.',
  },
]

const difyUiTestRestrictedProperties: RestrictedProperty[] = [
  {
    property: 'toHaveClass',
    message:
      'Assert observable behavior, roles, attributes, or computed state instead of CSS class names (see packages/dify-ui/docs/testing.md).',
  },
]

const restrictProperties = (...lists: readonly RestrictedProperty[][]) =>
  ['error', ...defaultRestrictedProperties, ...lists.flat()] satisfies RuleEntry

const focusIndicatorOverrides = [
  'ring-w',
  'ring-color',
  'ring-offset-w',
  'ring-offset-color',
  'outline-w',
  'outline-color',
  'outline-style',
  'outline-offset',
  'focus:inset-ring-*',
  'focus*:inset-ring-*',
  '*:focus:inset-ring-*',
  '*:focus*:inset-ring-*',
]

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
            'focus-visible:ring-inset',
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
          deny: [...focusIndicatorOverrides, 'ring-*', 'inset-ring-*'],
          message:
            '"{{className}}" duplicates or overrides the ScrollArea focus indicator. Put focus, keyboard events and accessible names on ScrollAreaViewport; ScrollArea paints the indicator above its contents. Do not add another ring or outline to either part.',
        },
        {
          pattern: '^(Button|IconButton)$',
          allow: ['*'],
          deny: focusIndicatorOverrides,
          message:
            '"{{className}}" duplicates or overrides the {{component}} focus indicator. Keep its width, color and primary-button inner separator. Callers may use ring-inset to avoid clipping; a different focus owner or a box-shadow animation requires a documented local exception.',
        },
        {
          pattern:
            '^(Input|Textarea|InputGroup|InputGroupInput|NumberFieldGroup|NumberFieldInput|ComboboxInputGroup|ComboboxInput|AutocompleteInputGroup|AutocompleteInput|MenuInputGroup|MenuInput)$',
          allow: ['*'],
          deny: focusIndicatorOverrides,
          message:
            '"{{className}}" duplicates or overrides the {{component}} focus indicator. The visible field owns focus; an input inside a styled group stays bare. Use ring-inset for clipped edges. A custom composite that moves the indicator needs a documented local exception.',
        },
        {
          pattern: '^(TabsTab|TabsPanel)$',
          allow: ['*'],
          deny: focusIndicatorOverrides,
          message:
            '"{{className}}" duplicates or overrides the {{component}} focus indicator. Keep its width and color; callers may use ring-inset to avoid clipping. A different focus owner requires a documented local exception.',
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

export const storyStylingContractRules = {
  'shadcn/no-restyle': [
    'error',
    {
      ...stylingContractRules['shadcn/no-restyle'][1],
      componentImports: ['^@langgenius/dify-ui/', '^\\.{1,2}(?:/|$)'],
    },
  ],
} satisfies NonNullable<OxlintConfig['rules']>

const tailwindCanonicalClassesOverride = {
  files: [
    'web/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
    'packages/dify-ui/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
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
} satisfies NonNullable<OxlintConfig['overrides']>[number]

// Web's existing violations use the per-file suppression baseline; Dify UI is fully migrated.
const tailwindLogicalPropertiesOverride = {
  files: [
    'web/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
    'packages/dify-ui/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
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
} satisfies NonNullable<OxlintConfig['overrides']>[number]

// Oxlint's default handler lists omit pointer and touch activation.
const jsxInteractionHandlers = [
  'onClick',
  'onDoubleClick',
  'onContextMenu',
  'onMouseDown',
  'onMouseUp',
  'onPointerDown',
  'onPointerUp',
  'onTouchStart',
  'onTouchEnd',
  'onKeyPress',
  'onKeyDown',
  'onKeyUp',
]

export const jsxA11yRules = {
  'jsx-a11y/anchor-ambiguous-text': 'off',
  // The native rule cannot resolve names supplied by Base UI render composition.
  'jsx-a11y/control-has-associated-label': 'off',
  // Custom ARIA components intentionally use `role` attributes with custom styling.
  'jsx-a11y/prefer-tag-over-role': 'off',
  'jsx-a11y/interactive-supports-focus': [
    'error',
    {
      tabbable: ['button', 'checkbox', 'link', 'searchbox', 'spinbutton', 'switch', 'textbox'],
    },
  ],
  'jsx-a11y/label-has-associated-control': [
    'error',
    { controlComponents: ['Checkbox', 'Textarea'] },
  ],
  'jsx-a11y/no-interactive-element-to-noninteractive-role': [
    'error',
    {
      tr: ['none', 'presentation'],
      canvas: ['img'],
    },
  ],
  'jsx-a11y/no-noninteractive-element-interactions': [
    'error',
    {
      handlers: [...jsxInteractionHandlers, 'onError', 'onLoad'],
      alert: ['onKeyUp', 'onKeyDown', 'onKeyPress'],
      body: ['onError', 'onLoad'],
      dialog: ['onKeyUp', 'onKeyDown', 'onKeyPress'],
      iframe: ['onError', 'onLoad'],
      img: ['onError', 'onLoad'],
    },
  ],
  'jsx-a11y/no-noninteractive-element-to-interactive-role': [
    'error',
    {
      // ARIA in HTML allows list widgets here, but not treegrid.
      ul: ['listbox', 'menu', 'menubar', 'radiogroup', 'tablist', 'tree'],
      ol: ['listbox', 'menu', 'menubar', 'radiogroup', 'tablist', 'tree'],
      li: ['menuitem', 'menuitemradio', 'menuitemcheckbox', 'option', 'row', 'tab', 'treeitem'],
      table: ['grid'],
      td: ['gridcell'],
      fieldset: ['radiogroup', 'presentation'],
    },
  ],
  'jsx-a11y/no-noninteractive-tabindex': [
    'error',
    {
      roles: ['tabpanel'],
      allowExpressionValues: true,
    },
  ],
  // Tailwind Preflight strips list markers (`list-style: none`), which causes Safari VoiceOver
  // to suppress list semantics unless `role="list"` is explicitly restored on `<ul>`/`<ol>`.
  'jsx-a11y/no-redundant-roles': ['error', { ul: ['list'], ol: ['list'] }],
  'jsx-a11y/no-static-element-interactions': [
    'error',
    {
      allowExpressionValues: true,
      handlers: jsxInteractionHandlers,
    },
  ],
} satisfies NonNullable<OxlintConfig['rules']>

const promotePresetWarnings = (rules: Record<string, unknown>) =>
  Object.fromEntries(
    Object.entries(rules).flatMap(([name, entry]) => {
      if (entry === undefined) return []
      if (entry === 'warn') return [[name, 'error']]
      if (Array.isArray(entry) && entry[0] === 'warn') return [[name, ['error', ...entry.slice(1)]]]
      return [[name, entry]]
    }),
  ) as NonNullable<OxlintConfig['rules']>

const regexpRules = promotePresetWarnings(
  Object.fromEntries(
    Object.entries(regexp.configs['flat/recommended'].rules).filter(([name]) =>
      name.startsWith('regexp/'),
    ),
  ),
) satisfies NonNullable<OxlintConfig['rules']>

const storybookStoryRules = promotePresetWarnings(
  Object.fromEntries(
    storybook.configs['flat/recommended']
      .filter((config) => config.name !== 'storybook:recommended:main-rules')
      .flatMap((config) => Object.entries(config.rules ?? {}))
      .filter(([name]) => name.startsWith('storybook/')),
  ),
) satisfies NonNullable<OxlintConfig['rules']>

const tanstackQueryRules = {
  ...tanstackQuery.configs['flat/recommended'][0]!.rules,
  '@tanstack/query/no-rest-destructuring': 'error',
  '@tanstack/query/prefer-query-options': 'error',
} satisfies NonNullable<OxlintConfig['rules']>

const allowedInlineDisableRules = [
  'better-tailwindcss/enforce-logical-properties',
  'dify/no-always-open-overlay',
  'dify/no-query-data-type-parameters',
  'dify/no-raw-reactflow-graph-write',
  'dify/require-i18n-namespace',
  'dify/require-title-for-truncated-text',
  'eslint-react/set-state-in-effect',
  'eslint/no-alert',
  'jsx-a11y/click-events-have-key-events',
  'jsx-a11y/no-autofocus',
  'jsx-a11y/no-noninteractive-element-interactions',
  'jsx-a11y/no-static-element-interactions',
  'no-barrel-files/no-barrel-files',
  'no-console',
  'no-restricted-globals',
  'no-restricted-imports',
  'no-restricted-properties',
  'no-template-curly-in-string',
  'node/no-top-level-await',
  'react/no-array-index-key',
  'react/no-clone-element',
  'shadcn/no-restyle',
  'typescript/consistent-type-definitions',
  'typescript/no-deprecated',
  'typescript/only-throw-error',
]

const testAllowedInlineDisableRules = [
  ...allowedInlineDisableRules,
  'typescript/prefer-promise-reject-errors',
  'unicorn/error-message',
]

const restrictedDisableHints: Record<string, string> = {
  'react/exhaustive-deps':
    'Fix the dependency array, derive values during render, or extract a non-reactive callback with useEffectEvent.',
  'react/rules-of-hooks':
    'Call React hooks unconditionally at the top level of components or custom hooks.',
  'eslint-react/no-context-provider':
    'Use <Context value={...}> for React 19 contexts or <ContextSelectorProvider> from @/context/selector-provider for use-context-selector contexts.',
  'eslint-react/use-state':
    'Destructure useState as [value, setValue] or name non-tuple controller hooks without the use*State suffix.',
  'jsx-a11y/no-redundant-roles':
    'This rule is already disabled at config level for web/ in packages/tooling/lint.config.ts.',
  'typescript/no-explicit-any':
    'Use unknown, generics, or a narrow domain type instead of suppressing any inline.',
  'typescript/no-floating-promises':
    'Await the promise, return it, or mark an intentional fire-and-forget call with void.',
  'typescript/no-misused-promises':
    'Wrap async event handlers or return void explicitly instead of suppressing inline.',
  'typescript/ban-ts-comment':
    'Production code forbids @ts-expect-error/@ts-ignore; fix the underlying type or add a runtime type guard.',
  'vitest/no-conditional-expect':
    'Split conditional assertions into dedicated test cases, assert preconditions unconditionally before narrowing, or use expect(...).rejects / toThrow instead of try/catch expect blocks.',
  'vitest/valid-expect':
    'Attach a synchronous rejection handler (for example, void promise.catch(() => {})) before advancing timers or triggering cleanup, then directly await expect(promise).rejects.',
}

const productionBanTsCommentRule = [
  'error',
  {
    'ts-expect-error': true,
    'ts-ignore': true,
    'ts-nocheck': true,
    'ts-check': false,
  },
] satisfies RuleEntry

const testBanTsCommentRule = [
  'error',
  {
    'ts-expect-error': 'allow-with-description',
    'ts-ignore': true,
    'ts-nocheck': true,
    'ts-check': false,
    minimumDescriptionLength: 10,
  },
] satisfies RuleEntry

const testAndTypeContractFiles = [
  '**/*.{spec,test,test-d}.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
  '**/__tests__/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
  'web/test/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
  'packages/**/test/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
  'cli/test/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
  'sdks/nodejs-client/tests/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
]

export const lintConfig = {
  categories: {
    correctness: 'error',
  },
  env: {
    builtin: true,
    es2026: true,
    browser: true,
    node: true,
  },
  ignorePatterns: codeLintIgnores,
  plugins: ['import', 'jsdoc', 'jsx-a11y', 'node', 'react', 'typescript', 'unicorn', 'vitest'],
  // Keep JavaScript plugins ordered by rule namespace. The `-js` aliases distinguish
  // plugins that supplement an active native Oxlint plugin with the same namespace.
  jsPlugins: [
    '@shadcn/lint',
    '@tanstack/eslint-plugin-query',
    'eslint-plugin-better-tailwindcss',
    {
      name: 'dify',
      specifier: './plugins/eslint/index.ts',
    },
    {
      name: 'eslint-react',
      specifier: '@eslint-react/eslint-plugin',
    },
    'eslint-plugin-no-barrel-files',
    {
      name: 'node-js',
      specifier: 'eslint-plugin-n',
    },
    'eslint-plugin-perfectionist',
    'eslint-plugin-regexp',
    'eslint-plugin-storybook',
  ].map((plugin) =>
    typeof plugin === 'string'
      ? fileURLToPath(import.meta.resolve(plugin))
      : { ...plugin, specifier: fileURLToPath(import.meta.resolve(plugin.specifier)) },
  ),
  options: {
    reportUnusedDisableDirectives: 'error',
    respectEslintDisableDirectives: false,
    typeAware: true,
    typeCheck: true,
  },
  settings: {
    'better-tailwindcss': {
      cwd: path.resolve(rootDir, 'web'),
      entryPoint: 'app/styles/globals.css',
      rootFontSize: 16,
    },
    'react-x': {
      additionalStateHooks: '/^use\\w*State(?:s)?|useAtom$/u',
    },
  },
  rules: {
    'accessor-pairs': [
      'error',
      {
        enforceForClassMembers: true,
        setWithoutGet: true,
      },
    ],
    'array-callback-return': 'error',
    'block-scoped-var': 'error',
    'default-case-last': 'error',
    eqeqeq: ['error', 'smart'],
    'new-cap': [
      'error',
      {
        capIsNew: false,
        newIsCap: true,
        properties: true,
      },
    ],
    'no-alert': 'error',
    'no-array-constructor': 'error',
    'no-cond-assign': ['error', 'always'],
    'no-console': [
      'error',
      {
        allow: ['warn', 'error'],
      },
    ],
    'no-control-regex': 'off',
    'no-empty': [
      'error',
      {
        allowEmptyCatch: true,
      },
    ],
    'no-extend-native': 'error',
    'no-extra-bind': 'error',
    'no-fallthrough': 'error',
    'no-labels': [
      'error',
      {
        allowLoop: false,
        allowSwitch: false,
      },
    ],
    'no-lone-blocks': 'error',
    'no-multi-str': 'error',
    'no-new': 'error',
    'no-new-func': 'error',
    'no-new-wrappers': 'error',
    'no-proto': 'error',
    'no-prototype-builtins': 'error',
    'no-redeclare': [
      'error',
      {
        builtinGlobals: false,
      },
    ],
    'no-regex-spaces': 'error',
    'no-restricted-globals': restrictGlobals(),
    'no-restricted-imports': restrictImports(),
    'no-restricted-properties': restrictProperties(),
    'no-self-assign': [
      'error',
      {
        props: true,
      },
    ],
    'no-self-compare': 'error',
    'no-sequences': 'error',
    'no-template-curly-in-string': 'error',
    'no-throw-literal': 'error',
    'no-unexpected-multiline': 'error',
    'no-unmodified-loop-condition': 'error',
    'no-unneeded-ternary': [
      'error',
      {
        defaultAssignment: false,
      },
    ],
    'no-unused-expressions': [
      'error',
      {
        allowShortCircuit: true,
        allowTaggedTemplates: true,
        allowTernary: true,
      },
    ],
    'no-unused-vars': [
      'error',
      {
        args: 'after-used',
        argsIgnorePattern: '^_',
        caughtErrors: 'none',
        fix: {
          imports: 'safe-fix',
          variables: 'off',
        },
        ignoreRestSiblings: true,
        vars: 'all',
        varsIgnorePattern: '^_',
      },
    ],
    'no-use-before-define': [
      'error',
      {
        classes: false,
        functions: false,
        variables: true,
      },
    ],
    'no-useless-call': 'error',
    'no-useless-computed-key': 'error',
    'no-useless-constructor': 'error',
    'no-useless-return': 'error',
    'no-var': 'error',
    'object-shorthand': [
      'error',
      'always',
      {
        avoidQuotes: true,
        ignoreConstructors: false,
      },
    ],
    'prefer-arrow-callback': [
      'error',
      {
        allowNamedFunctions: false,
        allowUnboundThis: true,
      },
    ],
    'prefer-const': [
      'error',
      {
        destructuring: 'all',
        ignoreReadBeforeAssign: true,
      },
    ],
    'prefer-exponentiation-operator': 'error',
    'prefer-promise-reject-errors': 'error',
    'prefer-regex-literals': [
      'error',
      {
        disallowRedundantWrapping: true,
      },
    ],
    'prefer-rest-params': 'error',
    'prefer-spread': 'error',
    'prefer-template': 'error',
    'symbol-description': 'error',
    'unicode-bom': ['error', 'never'],
    'use-isnan': [
      'error',
      {
        enforceForIndexOf: true,
        enforceForSwitchCase: true,
      },
    ],
    'valid-typeof': [
      'error',
      {
        requireStringLiterals: true,
      },
    ],
    'vars-on-top': 'error',
    yoda: ['error', 'never'],
    'unicorn/consistent-empty-array-spread': 'error',
    'unicorn/error-message': 'error',
    'unicorn/escape-case': 'error',
    'unicorn/new-for-builtins': 'error',
    'unicorn/no-abusive-eslint-disable': 'error',
    'unicorn/no-instanceof-builtins': 'error',
    'unicorn/no-new-buffer': 'error',
    'unicorn/prefer-dom-node-text-content': 'error',
    'unicorn/prefer-includes': 'error',
    'unicorn/prefer-node-protocol': 'error',
    'unicorn/prefer-number-properties': 'error',
    'unicorn/prefer-type-error': 'error',
    'unicorn/throw-new-error': 'error',
    'dify/no-file-wide-disable': 'error',
    'dify/no-restricted-disable': [
      'error',
      {
        allow: allowedInlineDisableRules,
        hints: restrictedDisableHints,
      },
    ],
    'dify/require-disable-directive-description': 'error',
    'dify/require-i18n-namespace': 'error',
    'dify/require-t-function-namespace': 'error',
    'perfectionist/sort-exports': [
      'error',
      {
        order: 'asc',
        type: 'natural',
      },
    ],
    'perfectionist/sort-named-exports': [
      'error',
      {
        order: 'asc',
        type: 'natural',
      },
    ],
    'perfectionist/sort-named-imports': [
      'error',
      {
        order: 'asc',
        type: 'natural',
      },
    ],
    'import/consistent-type-specifier-style': ['error', 'prefer-top-level'],
    // TypeScript validates default and namespace exports with full module resolution.
    'import/default': 'off',
    'import/first': 'error',
    'import/namespace': 'off',
    'import/no-duplicates': 'error',
    'import/no-mutable-exports': 'error',
    'import/no-named-default': 'error',
    'node/handle-callback-err': ['error', '^(err|error)$'],
    'node/no-exports-assign': 'error',
    'node/no-new-require': 'error',
    'node/no-path-concat': 'error',
    'node/no-top-level-await': 'error',
    'node-js/no-deprecated-api': 'error',
    'node-js/no-restricted-require': ['error', defaultRestrictedRequires],
    'node-js/prefer-global/buffer': ['error', 'never'],
    'node-js/process-exit-as-throw': 'error',
    'jsdoc/check-access': 'error',
    'jsdoc/check-property-names': 'error',
    // Files use tool tags such as `@vitest-environment` and `@fileoverview`.
    'jsdoc/check-tag-names': 'off',
    'jsdoc/empty-tags': 'error',
    'jsdoc/implements-on-classes': 'error',
    'jsdoc/no-defaults': 'error',
    'jsdoc/require-param-name': 'error',
    'jsdoc/require-property': 'error',
    'jsdoc/require-property-description': 'error',
    'jsdoc/require-property-name': 'error',
    'jsdoc/require-returns-description': 'error',
    // TypeScript return types already document yielded generator values.
    'jsdoc/require-yields': 'off',
    // React Compiler rules are not adopted yet.
    'react/globals': 'off',
    'react/immutability': 'off',
    'react/incompatible-library': 'off',
    'react/preserve-manual-memoization': 'off',
    'react/refs': 'off',
    'react/void-use-memo': 'off',
    // Covered by active `eslint-react/*` rules until the dedicated native React migration.
    'react/error-boundaries': 'off',
    'react/jsx-key': 'off',
    'react/no-children-prop': 'off',
    'react/no-danger-with-children': 'off',
    'react/no-did-mount-set-state': 'off',
    'react/no-did-update-set-state': 'off',
    'react/no-find-dom-node': 'off',
    'react/no-render-return-value': 'off',
    'react/no-unsafe': 'off',
    'react/no-will-update-set-state': 'off',
    'react/purity': 'off',
    'react/set-state-in-effect': 'off',
    'react/set-state-in-render': 'off',
    'react/static-components': 'off',
    'react/use-memo': 'off',
    'react/void-dom-elements-no-children': 'off',
    // Legacy runtime payloads rely on defensive default assignments on non-optional TS fields.
    'typescript/no-useless-default-assignment': 'off',
    // Enforced only in strict packages (`packages/dify-ui` and `sdks/nodejs-client`).
    'typescript/unbound-method': 'off',
    // Vitest assertion-placement rules belong only to test files; non-test test helpers use `off` here.
    'vitest/expect-expect': 'off',
    'vitest/no-conditional-tests': 'off',
    'vitest/no-disabled-tests': 'off',
    'vitest/no-standalone-expect': 'off',
    'vitest/require-mock-type-parameters': 'off',
    'vitest/require-to-throw-message': 'off',
    'vitest/valid-title': 'off',
    ...jsxA11yRules,
    ...regexpRules,
    'no-undef': 'error',
  },
  overrides: [
    ...(enableTailwindCanonicalClasses ? [tailwindCanonicalClassesOverride] : []),
    tailwindLogicalPropertiesOverride,
    {
      // Plain JavaScript files lack TS annotations; disable type-checked TS rules like disableTypeChecked.
      files: ['**/*.{js,cjs,mjs,jsx}'],
      rules: {
        'typescript/await-thenable': 'off',
        'typescript/no-array-delete': 'off',
        'typescript/no-base-to-string': 'off',
        'typescript/no-duplicate-type-constituents': 'off',
        'typescript/no-floating-promises': 'off',
        'typescript/no-for-in-array': 'off',
        'typescript/no-implied-eval': 'off',
        'typescript/no-meaningless-void-operator': 'off',
        'typescript/no-misused-spread': 'off',
        'typescript/no-redundant-type-constituents': 'off',
        'typescript/no-unsafe-unary-minus': 'off',
        'typescript/require-array-sort-compare': 'off',
        'typescript/restrict-template-expressions': 'off',
      },
    },
    {
      files: ['**/*.{ts,cts,mts,tsx}'],
      rules: {
        'constructor-super': 'off',
        'getter-return': 'off',
        'no-class-assign': 'off',
        'no-const-assign': 'off',
        'no-dupe-keys': 'off',
        'no-func-assign': 'off',
        'no-implied-eval': 'off',
        'no-import-assign': 'off',
        'no-new-native-nonconstructor': 'off',
        'no-obj-calls': 'off',
        'no-redeclare': 'off',
        'no-setter-return': 'off',
        'no-this-before-super': 'off',
        'no-throw-literal': 'off',
        'no-undef': 'off',
        'no-unreachable': 'off',
        'no-unsafe-negation': 'off',
        'no-useless-constructor': 'off',
        'no-with': 'off',
        'prefer-promise-reject-errors': 'off',
        'typescript/ban-ts-comment': productionBanTsCommentRule,
        'typescript/consistent-type-definitions': ['error', 'type'],
        'typescript/consistent-type-imports': [
          'error',
          {
            disallowTypeAnnotations: false,
            fixStyle: 'separate-type-imports',
            prefer: 'type-imports',
          },
        ],
        'typescript/dot-notation': [
          'error',
          {
            allowKeywords: true,
            allowPattern: '',
          },
        ],
        'typescript/method-signature-style': ['error', 'property'],
        'typescript/no-deprecated': 'error',
        'typescript/no-empty-object-type': [
          'error',
          {
            allowInterfaces: 'always',
          },
        ],
        'typescript/no-explicit-any': 'error',
        'typescript/no-import-type-side-effects': 'error',
        'typescript/no-misused-promises': 'error',
        'typescript/no-require-imports': 'error',
        'typescript/only-throw-error': 'error',
        'typescript/prefer-literal-enum-member': 'error',
        'typescript/prefer-promise-reject-errors': 'error',
        'typescript/restrict-plus-operands': 'error',
        'typescript/switch-exhaustiveness-check': 'error',
        'typescript/triple-slash-reference': 'off',
      },
    },
    {
      files: [
        '**/__tests__/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
        '**/*.spec.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
        '**/*.test.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
        '**/*.bench.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
        '**/*.benchmark.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
      ],
      rules: {
        'vitest/consistent-test-it': [
          'error',
          {
            fn: 'it',
            withinDescribe: 'it',
          },
        ],
        'vitest/expect-expect': [
          'error',
          {
            assertFunctionNames: ['expect*', 'assert*'],
            additionalTestBlockFunctions: ['describeVisual'],
          },
        ],
        'vitest/no-duplicate-hooks': 'error',
        'vitest/no-identical-title': 'error',
        'vitest/no-import-node-test': 'error',
        'vitest/no-standalone-expect': [
          'error',
          {
            additionalTestBlockFunctions: ['describeVisual'],
          },
        ],
        'vitest/prefer-hooks-in-order': 'error',
        'vitest/valid-expect': [
          'error',
          {
            maxArgs: 2,
          },
        ],
        'no-unused-expressions': 'off',
        'node/no-top-level-await': 'off',
      },
    },
    {
      files: [
        '**/scripts/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
        '**/*.config.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
        '**/*.config.*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
      ],
      rules: {
        'no-console': 'off',
        'node/no-top-level-await': 'off',
      },
    },
    {
      files: [
        '**/cli/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
        '**/cli.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
      ],
      rules: {
        'no-console': 'off',
        'node/no-top-level-await': 'off',
      },
      excludeFiles: ['cli/**'],
    },
    {
      // Dedicated CLI migration package whose command output is written to stdout/stderr.
      files: [
        'packages/migrate-no-unchecked-indexed-access/src/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
      ],
      rules: {
        'no-console': 'off',
      },
    },
    {
      // Integration and test `.mjs` files intentionally exercise built `dist/` artifacts
      // under Node's built-in `node:test` runner rather than Vitest or source files.
      files: ['packages/openapi-content-mapper/{test,integration}/**/*.mjs'],
      rules: {
        'no-restricted-imports': [
          'error',
          {
            patterns: [nodeModulesRestrictedImportPattern],
          },
        ],
        'node-js/no-restricted-require': [
          'error',
          [
            {
              name: nodeModulesRestrictedRequirePatterns,
              message: nodeModulesRestrictedImportPattern.message,
            },
          ],
        ],
        'vitest/no-import-node-test': 'off',
      },
    },
    {
      files: ['**/bin/**/*', '**/bin.{js,cjs,mjs,jsx,ts,cts,mts,tsx}'],
      rules: {
        'no-restricted-imports': 'off',
        'node-js/no-restricted-require': 'off',
        'node/no-top-level-await': 'off',
      },
    },
    {
      files: ['cli/src/**/*.ts'],
      rules: {
        'no-restricted-imports': restrictImports(cliRelativeRestrictedImports),
      },
    },
    {
      files: [
        'web/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
        'packages/dify-ui/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
      ],
      rules: {
        'react/jsx-no-comment-textnodes': 'error',
        'react/no-array-index-key': 'warn',
        'react/no-clone-element': 'warn',
        'react/rules-of-hooks': 'error',
        'eslint-react/no-children-count': 'error',
        'eslint-react/no-children-for-each': 'error',
        'eslint-react/no-children-map': 'error',
        'eslint-react/no-children-only': 'error',
        'eslint-react/no-children-to-array': 'error',
        'eslint-react/no-component-will-mount': 'error',
        'eslint-react/no-component-will-receive-props': 'error',
        'eslint-react/no-component-will-update': 'error',
        'eslint-react/no-context-provider': 'warn',
        'eslint-react/no-create-ref': 'error',
        'eslint-react/no-forward-ref': 'error',
        'eslint-react/no-missing-key': 'error',
        'eslint-react/no-nested-component-definitions': 'error',
        'eslint-react/no-nested-lazy-component-declarations': 'error',
        'eslint-react/no-set-state-in-component-did-mount': 'error',
        'eslint-react/no-set-state-in-component-did-update': 'error',
        'eslint-react/no-set-state-in-component-will-update': 'error',
        'eslint-react/no-unnecessary-use-prefix': 'error',
        'eslint-react/no-unsafe-component-will-mount': 'error',
        'eslint-react/no-unsafe-component-will-receive-props': 'error',
        'eslint-react/no-unsafe-component-will-update': 'error',
        'eslint-react/no-unused-class-component-members': 'error',
        'eslint-react/no-use-context': 'warn',
        'eslint-react/use-state': 'warn',
        'eslint-react/jsx-no-children-prop': 'warn',
        'eslint-react/jsx-no-children-prop-with-children': 'error',
        'eslint-react/jsx-no-key-after-spread': 'error',
        'eslint-react/jsx-no-leaked-dollar': 'error',
        'eslint-react/jsx-no-leaked-semicolon': 'error',
        'eslint-react/jsx-no-namespace': 'error',
        'eslint-react/rsc-function-definition': 'error',
        'eslint-react/dom-no-dangerously-set-innerhtml': 'warn',
        'eslint-react/dom-no-dangerously-set-innerhtml-with-children': 'error',
        'eslint-react/dom-no-find-dom-node': 'error',
        'eslint-react/dom-no-flush-sync': 'error',
        'eslint-react/dom-no-hydrate': 'error',
        'eslint-react/dom-no-render': 'error',
        'eslint-react/dom-no-render-return-value': 'error',
        'eslint-react/dom-no-script-url': 'error',
        'eslint-react/dom-no-unsafe-iframe-sandbox': 'error',
        'eslint-react/dom-no-use-form-state': 'error',
        'eslint-react/dom-no-void-elements-with-children': 'error',
        'eslint-react/web-api-no-leaked-event-listener': 'error',
        'eslint-react/web-api-no-leaked-fetch': 'error',
        'eslint-react/web-api-no-leaked-intersection-observer': 'error',
        'eslint-react/web-api-no-leaked-interval': 'error',
        'eslint-react/web-api-no-leaked-resize-observer': 'error',
        'eslint-react/web-api-no-leaked-timeout': 'error',
        'eslint-react/naming-convention-context-name': 'error',
        'eslint-react/naming-convention-id-name': 'error',
        'eslint-react/naming-convention-ref-name': 'warn',
        'eslint-react/error-boundaries': 'error',
        'eslint-react/no-access-state-in-setstate': 'error',
        'eslint-react/purity': 'error',
        'eslint-react/set-state-in-effect': 'error',
        'eslint-react/set-state-in-render': 'error',
        'eslint-react/static-components': 'error',
        'eslint-react/unsupported-syntax': 'error',
        'eslint-react/use-memo': 'error',
      },
    },
    {
      files: ['web/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}'],
      rules: {
        'no-barrel-files/no-barrel-files': 'error',
        ...tanstackQueryRules,
        'dify/no-query-data-type-parameters': 'error',
        'react/only-export-components': [
          'error',
          {
            allowConstantExport: true,
            allowExportNames: ['generateMetadata', 'viewport'],
          },
        ],
      },
    },
    {
      files: ['web/**/*.{jsx,tsx}'],
      rules: stylingContractRules,
    },
    {
      files: ['web/**/*.tsx'],
      rules: {
        'dify/prefer-tailwind-icons': [
          'warn',
          {
            prefix: 'i-',
            propMappings: {
              size: 'size',
              width: 'w',
              height: 'h',
            },
            libraries: [
              {
                source: '^@remixicon/react$',
                name: '^(?<set>Ri)(?<name>.+)$',
              },
              {
                source: '^@(?<set>heroicons)/react/24/outline$',
                name: '^(?<name>.*)Icon$',
              },
              {
                source: '^@(?<set>heroicons)/react/24/(?<variant>solid)$',
                name: '^(?<name>.*)Icon$',
              },
              {
                source: '^@(?<set>heroicons)/react/(?<variant>\\d+/(?:solid|outline))$',
                name: '^(?<name>.*)Icon$',
              },
            ],
          },
        ],
      },
    },
    {
      files: ['web/**/*.{jsx,tsx}'],
      excludeFiles: ['web/**/__tests__/**', 'web/**/*.spec.{jsx,tsx}', 'web/**/*.test.{jsx,tsx}'],
      rules: {
        'dify/no-always-open-overlay': 'error',
        'dify/no-redundant-cursor-pointer': 'error',
        'dify/require-title-for-truncated-text': 'warn',
      },
    },
    {
      files: [
        'web/**/__tests__/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
        'web/**/*.spec.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
        'web/**/*.test.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
        'web/vitest.setup.ts',
        'web/test/i18n-mock.ts',
      ],
      rules: {
        'eslint-react/no-unnecessary-use-prefix': 'off',
      },
    },
    {
      files: ['web/**/*.{ts,cts,mts,tsx}'],
      rules: {
        'no-restricted-imports': restrictImports(
          webBaseRestrictedImports,
          nextThemesRestrictedImport,
        ),
        // Large Web unions (such as BlockEnum and Locale) use `default` intentionally as a fallback;
        // switches without `default` remain strictly checked for exhaustiveness.
        'typescript/switch-exhaustiveness-check': [
          'error',
          { considerDefaultExhaustiveForUnions: true },
        ],
      },
    },
    {
      files: ['web/service/**/*.{ts,cts,mts,tsx}'],
      rules: {
        'no-restricted-imports': restrictImports(
          webBaseRestrictedImports,
          nextThemesRestrictedImport,
          serviceRelativeRestrictedImports,
        ),
      },
    },
    {
      files: ['web/**/*.{ts,cts,mts,tsx}'],
      excludeFiles: [
        'web/**/__tests__/**',
        'web/**/*.spec.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
        'web/**/*.test.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
        'web/**/*.bench.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
        'web/**/*.benchmark.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
        'web/vitest.setup.ts',
        'web/instrumentation-client.ts',
      ],
      rules: {
        'no-restricted-globals': restrictGlobals(storageRestrictedGlobals),
        'no-restricted-properties': restrictProperties(storageRestrictedProperties),
      },
    },
    {
      files: ['packages/dify-ui/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}'],
      rules: {
        'func-names': ['error', 'as-needed'],
        'id-denylist': ['error', 'e'],
        'unicorn/import-style': [
          'error',
          {
            extendDefaultStyles: false,
            styles: {
              react: { namespace: true },
              'react-dom': { namespace: true },
              'react-dom/client': { namespace: true },
              'react-dom/server': { namespace: true },
            },
          },
        ],
        'react/function-component-definition': [
          'error',
          {
            namedComponents: ['function-declaration', 'function-expression'],
            unnamedComponents: ['arrow-function', 'function-expression'],
          },
        ],
        'react/jsx-fragments': ['error', 'element'],
        'react/jsx-no-useless-fragment': ['error', { allowExpressions: true }],
        'react/exhaustive-deps': [
          'error',
          {
            additionalHooks: 'useIsoLayoutEffect',
          },
        ],
        'eslint-react/no-context-provider': 'off',
        'eslint-react/no-use-context': 'off',
      },
    },
    {
      files: ['packages/dify-ui/**/*.{ts,cts,mts,tsx}', 'sdks/nodejs-client/**/*.{ts,cts,mts,tsx}'],
      rules: {
        'typescript/no-unsafe-argument': 'error',
        'typescript/no-unsafe-assignment': 'error',
        'typescript/no-unsafe-call': 'error',
        'typescript/no-unsafe-enum-comparison': 'error',
        'typescript/no-unsafe-member-access': 'error',
        'typescript/no-unsafe-return': 'error',
        'typescript/require-await': 'error',
        'typescript/unbound-method': 'error',
      },
    },
    {
      files: ['packages/dify-ui/**/*.stories.{jsx,tsx}'],
      rules: storyStylingContractRules,
    },
    {
      files: ['packages/dify-ui/**/*.{stories,story}.{js,cjs,mjs,jsx,ts,tsx}'],
      rules: {
        ...storybookStoryRules,
        'import/no-anonymous-default-export': 'off',
        'react/rules-of-hooks': 'off',
      },
    },
    {
      files: ['packages/dify-ui/**/.storybook/main.{js,cjs,mjs,ts}'],
      rules: {
        'storybook/no-uninstalled-addons': ['error', { packageJsonLocation: difyUiPackageJson }],
      },
    },
    {
      files: [
        'packages/dify-ui/**/__tests__/**/*.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
        'packages/dify-ui/**/*.spec.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
        'packages/dify-ui/**/*.test.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
      ],
      rules: {
        'no-restricted-properties': restrictProperties(difyUiTestRestrictedProperties),
      },
    },
    // Apply after the existing Web overrides and preserve their unrelated restrictions.
    {
      ...handwrittenApiScope,
      rules: {
        'no-restricted-globals': restrictGlobals(rawHttpGlobals),
        'no-restricted-properties': restrictProperties(
          rawHttpProperties,
          insecureContextRestrictedProperties,
        ),
        'no-restricted-imports': restrictImports(
          webBaseRestrictedImports,
          nextThemesRestrictedImport,
          { patterns: [rawHttpImports] },
        ),
        'dify/no-module-scope-clock': 'error',
        'dify/no-mutation-policy-bypass': 'error',
        'dify/prefer-fieldset': 'error',
        'dify/prefer-text-link': 'error',
      },
    },
    {
      ...handwrittenApiScope,
      files: ['web/**/*.{ts,cts,mts,tsx}'],
      excludeFiles: [
        ...handwrittenApiScope.excludeFiles,
        'web/**/*.bench.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
        'web/**/*.benchmark.{js,cjs,mjs,jsx,ts,cts,mts,tsx}',
        'web/instrumentation-client.ts',
      ],
      rules: {
        'no-restricted-globals': restrictGlobals(storageRestrictedGlobals, rawHttpGlobals),
        'no-restricted-properties': restrictProperties(
          storageRestrictedProperties,
          rawHttpProperties,
          insecureContextRestrictedProperties,
        ),
      },
    },
    {
      ...handwrittenApiScope,
      files: ['web/service/**/*.{ts,cts,mts,tsx}'],
      rules: {
        'no-restricted-imports': restrictImports(
          webBaseRestrictedImports,
          nextThemesRestrictedImport,
          serviceRelativeRestrictedImports,
          { patterns: [rawHttpImports] },
        ),
      },
    },
    {
      files: ['web/features/theme/**/*.{ts,tsx}'],
      rules: {
        'no-restricted-imports': restrictImports(webBaseRestrictedImports),
      },
    },
    {
      ...handwrittenApiScope,
      files: ['web/features/theme/**/*.{ts,tsx}'],
      rules: {
        'no-restricted-imports': restrictImports(webBaseRestrictedImports, {
          patterns: [rawHttpImports],
        }),
      },
    },
    {
      ...handwrittenApiScope,
      excludeFiles: [...handwrittenApiScope.excludeFiles, ...marketplaceBoundaryFiles],
      rules: {
        'dify/marketplace-boundary': 'error',
      },
    },
    {
      ...handwrittenApiScope,
      excludeFiles: [
        ...handwrittenApiScope.excludeFiles,
        'web/service/query-invalidation.ts',
        'web/service/console/mutation-invalidation.ts',
      ],
      rules: {
        'dify/prefer-invalidate-query-keys': 'error',
      },
    },
    {
      ...handwrittenApiScope,
      files: ['web/app/components/{workflow,workflow-app}/**/*.{ts,tsx}'],
      excludeFiles: [
        ...handwrittenApiScope.excludeFiles,
        'web/app/components/workflow/collaboration/**',
        'web/app/components/workflow/hooks/use-collaborative-workflow.ts',
        'web/app/components/workflow/workflow-preview/**',
      ],
      rules: {
        'dify/no-raw-reactflow-graph-write': 'error',
      },
    },
    {
      // Keep test-only inline suppressions and @ts-expect-error type-contract assertions scoped to tests.
      files: testAndTypeContractFiles,
      rules: {
        'dify/no-restricted-disable': [
          'error',
          {
            allow: testAllowedInlineDisableRules,
            hints: restrictedDisableHints,
          },
        ],
        'typescript/ban-ts-comment': testBanTsCommentRule,
      },
    },
  ],
} satisfies OxlintConfig
