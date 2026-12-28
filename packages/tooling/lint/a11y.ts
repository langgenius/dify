import type { OxlintConfig } from 'vite-plus/lint'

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

/** Accessibility rules shared across Oxlint (`lint.config.ts`) and ESLint-compatible JSX checks (`a11y.config.ts`). */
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
      roles: ['tabpanel', 'separator'],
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
