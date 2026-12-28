import { cva } from 'class-variance-authority'

export const integrationSidebarRowVariants = cva(
  'flex h-8 w-full items-center gap-2 rounded-lg py-1 ps-2 pe-1 text-start system-sm-medium outline-hidden -outline-offset-2 outline-state-accent-solid transition-colors focus-visible:outline-2 focus-visible:outline-solid',
  {
    variants: {
      active: {
        true: 'bg-state-base-active text-components-menu-item-text-active',
        false:
          'text-components-menu-item-text hover:bg-state-base-hover hover:text-components-menu-item-text-hover',
      },
    },
    defaultVariants: { active: false },
  },
)
