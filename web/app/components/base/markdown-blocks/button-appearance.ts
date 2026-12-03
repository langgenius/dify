import type { ButtonProps } from '@langgenius/dify-ui/button'
import type { DistributivePick } from '@/types/distributive'

type MarkdownButtonAppearance = DistributivePick<ButtonProps, 'size' | 'tone' | 'variant'>

const MARKDOWN_BUTTON_APPEARANCES = {
  primary: { variant: 'primary' },
  warning: { tone: 'destructive', variant: 'primary' },
  secondary: { variant: 'secondary' },
  'secondary-accent': { variant: 'secondary-accent' },
  ghost: { variant: 'ghost' },
  'ghost-accent': { variant: 'ghost-accent' },
  tertiary: { variant: 'tertiary' },
} satisfies Record<string, MarkdownButtonAppearance>

const VALID_BUTTON_SIZES: ReadonlySet<string> = new Set([
  'small',
  'medium',
  'large',
] satisfies Array<NonNullable<ButtonProps['size']>>)

function isMarkdownButtonVariant(value: string): value is keyof typeof MARKDOWN_BUTTON_APPEARANCES {
  return Object.hasOwn(MARKDOWN_BUTTON_APPEARANCES, value)
}

function isButtonSize(value: string): value is NonNullable<ButtonProps['size']> {
  return VALID_BUTTON_SIZES.has(value)
}

function normalizeAttribute(value: unknown) {
  return typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean'
    ? String(value)
    : ''
}

function getMarkdownButtonAppearance(
  dataVariant: unknown,
  dataSize: unknown,
): MarkdownButtonAppearance {
  const variant = normalizeAttribute(dataVariant)
  const size = normalizeAttribute(dataSize)
  const resolvedSize = isButtonSize(size) ? size : undefined

  if (isMarkdownButtonVariant(variant)) {
    return {
      ...MARKDOWN_BUTTON_APPEARANCES[variant],
      size: resolvedSize,
    }
  }

  return { size: resolvedSize }
}

export { getMarkdownButtonAppearance }
