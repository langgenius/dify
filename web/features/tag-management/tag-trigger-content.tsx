import { cn } from '@langgenius/dify-ui/cn'
import { useLayoutEffect, useRef, useState } from 'react'

type TagTriggerContentProps = {
  tags: string[]
  emptyLabel: string
  collapseOverflow?: boolean
}

const overflowCountClassName =
  'max-w-full shrink-0 truncate rounded-[5px] border border-divider-deep bg-components-badge-bg-dimm px-1.25 py-0.75 system-2xs-medium-uppercase text-text-tertiary tabular-nums'

export const TagTriggerContent = ({
  tags,
  emptyLabel,
  collapseOverflow,
}: TagTriggerContentProps) => {
  const rowRef = useRef<HTMLSpanElement>(null)
  const countSizerRef = useRef<HTMLSpanElement>(null)
  const [visibleCount, setVisibleCount] = useState(tags.length)
  const overflowCount = collapseOverflow ? tags.length - visibleCount : 0
  const countDigits = String(tags.length).length

  useLayoutEffect(() => {
    if (!collapseOverflow) return
    const row = rowRef.current
    const countSizer = countSizerRef.current
    if (!row || !countSizer) return

    const chips = Array.from(row.children).slice(0, tags.length)
    const counters = Array.from(countSizer.children)
    const updateVisibleCount = () => {
      const availableWidth = row.getBoundingClientRect().width
      const gap = Number.parseFloat(getComputedStyle(row).columnGap) || 0
      const counterWidths = counters.map((counter) => counter.getBoundingClientRect().width)
      let usedWidth = 0
      let fittingCount = 0
      for (const [index, chip] of chips.entries()) {
        usedWidth += chip.getBoundingClientRect().width + (index ? gap : 0)
        if (usedWidth > availableWidth) break

        const remaining = chips.length - index - 1
        const counterWidth = remaining ? counterWidths[String(remaining).length - 1]! + gap : 0
        if (usedWidth + counterWidth <= availableWidth) fittingCount = index + 1
      }
      setVisibleCount(fittingCount)
    }

    updateVisibleCount()
    const observer = new ResizeObserver(updateVisibleCount)
    observer.observe(row)
    for (const element of [...chips, ...counters]) observer.observe(element)
    return () => observer.disconnect()
  }, [collapseOverflow, tags])

  return (
    <span
      ref={rowRef}
      aria-hidden="true"
      className="relative flex w-full min-w-0 items-center gap-1 overflow-hidden"
    >
      {!tags.length ? (
        <span className="flex max-w-full min-w-0 items-center gap-x-0.5 rounded-[5px] border border-dashed border-divider-deep bg-components-badge-bg-dimm px-1.25 py-0.75">
          <span className="i-ri-price-tag-3-line size-3 shrink-0 text-text-quaternary" />
          <span className="truncate system-2xs-medium-uppercase text-text-tertiary">
            {emptyLabel}
          </span>
        </span>
      ) : (
        <>
          {tags.map((content, index) => (
            <span
              key={content}
              className={cn(
                'flex max-w-30 min-w-0 shrink-0 items-center gap-x-0.5 rounded-[5px] border border-divider-deep bg-components-badge-bg-dimm px-1.25 py-0.75',
                collapseOverflow && 'w-max',
                // Keep collapsed chips measurable so they can return when the row grows.
                collapseOverflow && index >= visibleCount && 'invisible absolute inset-s-0',
              )}
            >
              <span className="i-ri-price-tag-3-line size-3 shrink-0 text-text-quaternary" />
              <span className="truncate system-2xs-medium-uppercase text-text-tertiary">
                {content}
              </span>
            </span>
          ))}
          {overflowCount > 0 && <span className={overflowCountClassName}>+{overflowCount}</span>}
          {collapseOverflow && (
            <span ref={countSizerRef} className="invisible absolute inset-s-0 flex w-max">
              {Array.from({ length: countDigits }, (_, index) => {
                const digits = '0'.repeat(index + 1)
                return (
                  <span key={digits} className={overflowCountClassName}>
                    +{digits}
                  </span>
                )
              })}
            </span>
          )}
        </>
      )}
    </span>
  )
}
