import { focusRingClassName } from './focus'

export const sharedButtonBaseClassName = [
  focusRingClassName,
  'inline-flex touch-manipulation items-center justify-center select-none data-disabled:cursor-not-allowed',
]

export const sharedButtonVariants = {
  primary: [
    'bg-components-button-primary-bg text-components-button-primary-text shadow-primary-button inset-ring-[0.5px] inset-ring-components-button-primary-border',
    'hover:bg-components-button-primary-bg-hover hover:shadow-xs hover:shadow-shadow-shadow-3 hover:inset-ring-components-button-primary-border-hover',
    // The fill is the focus ring's color, so a band of the text color separates the two.
    // It sits inside the ring so the indicator does not grow and get clipped by a container.
    // oxlint-disable-next-line dify/no-focus-ring -- Primary button paints a 1px inner contrast separator inside the outer 2px outline.
    'focus-visible:inset-ring-1 focus-visible:inset-ring-components-button-primary-text',
    'data-disabled:bg-components-button-primary-bg-disabled data-disabled:text-components-button-primary-text-disabled data-disabled:shadow-none data-disabled:inset-ring-components-button-primary-border-disabled',
  ],
  secondary: [
    'bg-components-button-secondary-bg text-components-button-secondary-text shadow-xs inset-ring-[0.5px] shadow-shadow-shadow-3 inset-ring-components-button-secondary-border backdrop-blur-[5px]',
    'hover:bg-components-button-secondary-bg-hover hover:inset-ring-components-button-secondary-border-hover',
    'data-disabled:bg-components-button-secondary-bg-disabled data-disabled:text-components-button-secondary-text-disabled data-disabled:shadow-none data-disabled:inset-ring-components-button-secondary-border-disabled data-disabled:backdrop-blur-xs',
  ],
  'secondary-accent': [
    'bg-components-button-secondary-bg text-components-button-secondary-accent-text shadow-xs inset-ring-[0.5px] shadow-shadow-shadow-3 inset-ring-components-button-secondary-border backdrop-blur-[5px]',
    'hover:bg-components-button-secondary-bg-hover hover:inset-ring-components-button-secondary-border-hover',
    'data-disabled:bg-components-button-secondary-bg-disabled data-disabled:text-components-button-secondary-accent-text-disabled data-disabled:shadow-none data-disabled:inset-ring-components-button-secondary-border-disabled data-disabled:backdrop-blur-xs',
  ],
  tertiary: [
    'bg-components-button-tertiary-bg text-components-button-tertiary-text',
    'hover:bg-components-button-tertiary-bg-hover',
    'data-disabled:bg-components-button-tertiary-bg-disabled data-disabled:text-components-button-tertiary-text-disabled',
  ],
  ghost: [
    'text-components-button-ghost-text',
    'hover:bg-components-button-ghost-bg-hover',
    'data-disabled:text-components-button-ghost-text-disabled data-disabled:hover:bg-transparent',
  ],
  'ghost-accent': [
    'text-components-button-secondary-accent-text',
    'hover:bg-state-accent-hover',
    'data-disabled:text-components-button-secondary-accent-text-disabled data-disabled:hover:bg-transparent',
  ],
}

export const sharedButtonToneVariants = {
  default: '',
  destructive: '',
}

export const sharedButtonDestructiveCompoundVariants = [
  {
    variant: 'primary' as const,
    tone: 'destructive' as const,
    class: [
      'bg-components-button-destructive-primary-bg text-components-button-destructive-primary-text inset-ring-components-button-destructive-primary-border',
      'hover:bg-components-button-destructive-primary-bg-hover hover:inset-ring-components-button-destructive-primary-border-hover',
      // oxlint-disable-next-line dify/no-focus-ring -- Destructive primary button recolors the 1px inner contrast separator inside the outer 2px outline.
      'focus-visible:inset-ring-components-button-destructive-primary-text',
      'data-disabled:bg-components-button-destructive-primary-bg-disabled data-disabled:text-components-button-destructive-primary-text-disabled data-disabled:shadow-none data-disabled:inset-ring-components-button-destructive-primary-border-disabled',
    ],
  },
  {
    variant: 'secondary' as const,
    tone: 'destructive' as const,
    class: [
      'bg-components-button-destructive-secondary-bg text-components-button-destructive-secondary-text inset-ring-components-button-destructive-secondary-border',
      'hover:bg-components-button-destructive-secondary-bg-hover hover:inset-ring-components-button-destructive-secondary-border-hover',
      'not-data-disabled:focus-visible:bg-components-button-destructive-secondary-bg-hover',
      'data-disabled:text-components-button-destructive-secondary-text-disabled',
    ],
  },
  {
    variant: 'tertiary' as const,
    tone: 'destructive' as const,
    class: [
      'bg-components-button-destructive-tertiary-bg text-components-button-destructive-tertiary-text',
      'hover:bg-components-button-destructive-tertiary-bg-hover',
      'data-disabled:bg-components-button-destructive-tertiary-bg-disabled data-disabled:text-components-button-destructive-tertiary-text-disabled',
    ],
  },
  {
    variant: 'ghost' as const,
    tone: 'destructive' as const,
    class: [
      'text-components-button-destructive-ghost-text',
      'hover:bg-components-button-destructive-ghost-bg-hover',
      'not-data-disabled:focus-visible:bg-components-button-destructive-ghost-bg-hover',
      'data-disabled:text-components-button-destructive-ghost-text-disabled',
    ],
  },
]
