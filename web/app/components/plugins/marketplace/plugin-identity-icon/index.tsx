'use client'

import type { CSSProperties, ReactNode } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import { useIsClient } from 'foxact/use-is-client'
import { useCallback, useState } from 'react'
import { PluginCategoryEnum } from '@/app/components/plugins/types'
import { useResolvedTheme } from '@/features/theme/hooks'
import { resolveEmoji } from '@/utils/emoji'
import { shouldUseMcpIcon } from '@/utils/mcp'
import styles from './artwork.module.css'

const tileSizes = {
  14: 'size-3.5 rounded-[4px]',
  16: 'size-4 rounded-[4px]',
  20: 'size-5 rounded-[6px]',
  24: 'size-6 rounded-[6px]',
  28: 'size-7 rounded-[8px]',
  32: 'size-8 rounded-[8px]',
  36: 'size-9 rounded-[10px]',
  40: 'size-10 rounded-[10px]',
  56: 'size-14 rounded-[16px]',
  64: 'size-16 rounded-[16px]',
  80: 'size-20 rounded-[16px]',
}

const fallbackCategories = new Set<string>([...Object.values(PluginCategoryEnum), 'bundle'])
type Source = null | string | { content?: string; background?: string }

type PluginIdentityIconProps = {
  category?: string
  className?: string
  darkSrc?: Source
  emojiSize?: CSSProperties['fontSize']
  fallback?: ReactNode
  label?: string
  size: keyof typeof tileSizes
  src?: Source
  title?: string
}

function getMcpGlyphColor(background: string, hydrating: boolean) {
  const hex = background.trim().match(/^#([0-9a-f]{3}|[0-9a-f]{6})$/i)?.[1]
  let channels: ArrayLike<number>
  if (hex) {
    const rgb = hex.length === 3 ? hex.replace(/./g, '$&$&') : hex
    channels = [0, 2, 4].map((offset) => Number.parseInt(rgb.slice(offset, offset + 2), 16))
  } else {
    const contrast = `contrast-color(${background})`
    if (hydrating || CSS.supports('color', 'contrast-color(white)')) return contrast

    // Older browsers can still resolve a saved CSS color into sRGB using canvas.
    const canvas = document.createElement('canvas')
    canvas.width = 1
    canvas.height = 1
    const context = canvas.getContext('2d')
    if (!context) return undefined
    context.fillStyle = 'transparent'
    context.fillStyle = background
    context.fillRect(0, 0, 1, 1)
    channels = context.getImageData(0, 0, 1, 1).data
    // A translucent color depends on the surface behind the icon.
    if (channels[3] !== 255) return undefined
  }

  const linearChannel = (index: number) => {
    const channel = channels[index]! / 255
    return channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4
  }
  const luminance =
    0.2126 * linearChannel(0) + 0.7152 * linearChannel(1) + 0.0722 * linearChannel(2)
  return (luminance + 0.05) / 0.05 >= 1.05 / (luminance + 0.05) ? '#000' : '#fff'
}

function Artwork({
  preferredSource,
  fallbackSource,
  category,
  emojiSize,
  size,
  className,
  hydrating,
  fallback,
}: {
  preferredSource?: Source
  fallbackSource?: Source
  emojiSize?: CSSProperties['fontSize']
  category?: string
  hydrating: boolean
  fallback?: ReactNode
  className?: string
  size: keyof typeof tileSizes
}) {
  const [failedUrls, setFailedUrls] = useState<string[]>([])
  const source = [preferredSource, fallbackSource].find((candidate) =>
    typeof candidate === 'string'
      ? candidate && !failedUrls.includes(candidate)
      : candidate?.content || candidate?.background,
  )
  const markFailed = useCallback((url: string) => {
    setFailedUrls((previous) => (previous.includes(url) ? previous : [...previous, url]))
  }, [])
  const checkImage = useCallback(
    (image: HTMLImageElement | null) => {
      // A cached failure can finish before React attaches the hydration listener.
      if (hydrating && image?.complete && image.naturalWidth === 0 && typeof source === 'string')
        markFailed(source)
    },
    [hydrating, markFailed, source],
  )
  if (typeof source === 'string') {
    return (
      <img
        key={source}
        ref={checkImage}
        src={source}
        alt=""
        width={size}
        height={size}
        draggable={false}
        loading={category === 'mcp' ? 'eager' : 'lazy'}
        decoding="async"
        className={cn('pointer-events-none size-full object-contain', className)}
        onError={() => markFailed(source)}
      />
    )
  }
  if (source && typeof source === 'object') {
    const background = source.background || '#FFEAD5'
    const isMcp = category === 'mcp' && shouldUseMcpIcon(source)
    return (
      <span
        aria-hidden
        className={cn('flex size-full items-center justify-center leading-none', className)}
        style={{
          background,
          fontSize: emojiSize ?? (isMcp ? Math.min(32, size * 0.8) : size * 0.6),
        }}
      >
        {isMcp ? (
          <span
            className="i-custom-vender-other-mcp size-[1em] forced-colors:bg-[CanvasText] forced-colors:forced-color-adjust-none"
            style={{ color: getMcpGlyphColor(background, hydrating) }}
          />
        ) : (
          resolveEmoji(source.content || '🤖')
        )}
      </span>
    )
  }
  if (fallback) return fallback
  let fallbackCategory = category
  if (category === 'mcp') fallbackCategory = 'tool'
  if (category === 'endpoint') fallbackCategory = 'extension'
  if (category === 'agent_strategy') fallbackCategory = 'agent-strategy'
  return fallbackCategory && fallbackCategories.has(fallbackCategory) ? (
    <span
      className={cn('block size-full', styles.artwork, className)}
      data-category={fallbackCategory}
    />
  ) : (
    <span
      className={cn(
        'i-ri-puzzle-2-line size-2/3 text-text-tertiary forced-colors:bg-[CanvasText] forced-colors:forced-color-adjust-none',
        className,
      )}
    />
  )
}

type ArtworkProps = Omit<PluginIdentityIconProps, 'label' | 'title'>

/** Renders only the artwork inside an existing node, status, or provider frame. */
export function PluginIdentityArtwork({
  category,
  className,
  darkSrc,
  emojiSize,
  fallback,
  size,
  src,
}: ArtworkProps) {
  const theme = useResolvedTheme()
  const hydrated = useIsClient()
  const preferDark = hydrated && theme === 'dark' && !!darkSrc
  const source = preferDark ? darkSrc : src || darkSrc

  return (
    <Artwork
      key={typeof source === 'string' ? source : 'emoji'}
      preferredSource={source}
      fallbackSource={preferDark ? src : undefined}
      fallback={fallback}
      hydrating={!hydrated}
      className={className}
      category={category}
      emojiSize={emojiSize}
      size={size}
    />
  )
}

export default function PluginIdentityIcon({
  category,
  className,
  darkSrc,
  emojiSize,
  fallback,
  label,
  size,
  src,
  title,
}: PluginIdentityIconProps) {
  return (
    <span
      aria-hidden={label ? undefined : true}
      aria-label={label}
      role={label ? 'img' : undefined}
      title={title}
      className={cn(
        'relative inline-flex shrink-0 items-center justify-center overflow-hidden bg-background-default-dodge align-middle',
        'after:pointer-events-none after:absolute after:inset-0 after:rounded-[inherit] after:shadow-[inset_0_0_0_0.5px_var(--color-effects-icon-border)]',
        tileSizes[size],
        className,
      )}
    >
      <PluginIdentityArtwork
        category={category}
        darkSrc={darkSrc}
        emojiSize={emojiSize}
        fallback={fallback}
        size={size}
        src={src}
      />
    </span>
  )
}
