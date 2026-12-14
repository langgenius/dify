'use client'

import { useEffect, useRef, useState } from 'react'
import PluginIdentityIcon from './plugin-identity-icon'

type DependencyIcon = { id: string; src: string; category?: string }
const maxIcons = 7

export default function DependencyIcons({
  icons,
  total,
}: {
  icons: DependencyIcon[]
  total: number
}) {
  const rowRef = useRef<HTMLDivElement>(null)
  const digitRef = useRef<HTMLSpanElement>(null)
  const [capacity, setCapacity] = useState(maxIcons)
  const limit = Math.min(icons.length, maxIcons)
  useEffect(() => {
    if (!rowRef.current || !digitRef.current || !total) return
    const element = rowRef.current
    const number = digitRef.current
    const badge = number.parentElement!
    const measure = () => {
      const width = element.clientWidth
      const gap = Number.parseFloat(getComputedStyle(element).columnGap)
      const tile = Number.parseFloat(getComputedStyle(document.documentElement).fontSize) * 1.5
      const digitWidth = number.getBoundingClientRect().width
      const plusWidth = badge.getBoundingClientRect().width - digitWidth
      let count = limit
      while (count > 0) {
        const hidden = total - count
        const badgeWidth = hidden ? gap + plusWidth + String(hidden).length * digitWidth : 0
        if (count * tile + (count - 1) * gap + badgeWidth <= width) break
        count--
      }
      setCapacity(count)
    }
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(element)
    observer.observe(badge)
    return () => observer.disconnect()
  }, [limit, total])
  const visible = Math.min(capacity, limit)
  const badgeClass = 'shrink-0 whitespace-nowrap system-xs-regular text-text-tertiary tabular-nums'
  return (
    <div ref={rowRef} className="relative mx-4 mt-auto flex min-h-7 items-center gap-1 py-1">
      {icons.slice(0, visible).map((icon) => (
        <PluginIdentityIcon
          key={icon.id}
          size={24}
          src={icon.src}
          category={icon.category}
          label={icon.id}
          title={icon.id}
        />
      ))}
      {total > visible && <span className={badgeClass}>+{total - visible}</span>}
      {total > 0 && (
        <span aria-hidden className={`invisible absolute ${badgeClass}`}>
          +<span ref={digitRef}>0</span>
        </span>
      )}
    </div>
  )
}
