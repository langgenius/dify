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

const MARKDOWN_BUTTON_SIZES = {
  sm: 'sm',
  md: 'md',
  lg: 'lg',
  small: 'sm',
  medium: 'md',
  large: 'lg',
} satisfies Record<string, NonNullable<ButtonProps['size']>>

const VALID_BUTTON_TONES: ReadonlySet<string> = new Set(['default', 'destructive'] satisfies Array<
  NonNullable<ButtonProps['tone']>
>)

function isMarkdownButtonVariant(value: string): value is keyof typeof MARKDOWN_BUTTON_APPEARANCES {
  return Object.hasOwn(MARKDOWN_BUTTON_APPEARANCES, value)
}

function isMarkdownButtonSize(value: string): value is keyof typeof MARKDOWN_BUTTON_SIZES {
  return Object.hasOwn(MARKDOWN_BUTTON_SIZES, value)
}

function isButtonTone(value: string): value is NonNullable<ButtonProps['tone']> {
  return VALID_BUTTON_TONES.has(value)
}

function normalizeAttribute(value: unknown) {
  return typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean'
    ? String(value)
    : ''
}

function getMarkdownButtonAppearance(
  dataVariant: unknown,
  dataSize: unknown,
  dataTone?: unknown,
): MarkdownButtonAppearance {
  const variant = normalizeAttribute(dataVariant)
  const size = normalizeAttribute(dataSize)
  const tone = normalizeAttribute(dataTone)
  const resolvedSize = isMarkdownButtonSize(size) ? MARKDOWN_BUTTON_SIZES[size] : undefined

  if (isMarkdownButtonVariant(variant)) {
    const base = MARKDOWN_BUTTON_APPEARANCES[variant]
    if (base.variant === 'secondary-accent' || base.variant === 'ghost-accent') {
      return {
        ...base,
        ...(tone === 'default' ? { tone } : undefined),
        size: resolvedSize,
      }
    }

    return {
      ...base,
      ...(isButtonTone(tone) ? { tone } : undefined),
      size: resolvedSize,
    }
  }

  return {
    ...(isButtonTone(tone) ? { tone } : undefined),
    size: resolvedSize,
  }
}

export { getMarkdownButtonAppearance }
