import type { Tag } from '../hooks'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { ComboboxTrigger } from '@langgenius/dify-ui/combobox'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { memo, useRef } from 'react'
import { useTranslation } from '#i18n'

type LabeledTriggerProps = {
  tags: string[]
  tagsMap: Record<string, Tag>
  onTagsChange: (tags: string[]) => void
}

function LabeledTrigger({ tags, tagsMap, onTagsChange }: LabeledTriggerProps) {
  const { t } = useTranslation(['pluginTags', 'common'])
  const selectedTagsLength = tags.length
  const triggerRef = useRef<HTMLButtonElement>(null)
  const allTags = t(($) => $.allTags, { ns: 'pluginTags' })
  const selectedTagLabels = tags.flatMap((tag) => tagsMap[tag]?.label ?? [])
  const summary = selectedTagLabels.slice(0, 2).join(', ')
  const overflow = selectedTagsLength > 2 ? `+${selectedTagsLength - 2}` : ''

  return (
    <div className="relative inline-flex h-8 shrink-0 items-center">
      <ComboboxTrigger
        ref={triggerRef}
        aria-label={
          selectedTagsLength
            ? [summary, overflow, t(($) => $['tag.tags'], { ns: 'common' })]
                .filter(Boolean)
                .join(' ')
            : allTags
        }
        render={
          <Button
            variant="ghost"
            size="medium"
            className={cn(
              'h-8 justify-start px-2 py-1 text-text-tertiary focus-visible:-outline-offset-2',
              !!selectedTagsLength &&
                'border-[0.5px] border-components-button-secondary-border bg-components-button-secondary-bg pe-8 shadow-xs shadow-shadow-shadow-3',
              !selectedTagsLength && 'data-popup-open:bg-state-base-hover',
            )}
          />
        }
      >
        <span className="py-0.5">
          <span
            aria-hidden
            className={cn(
              'i-ri-filter-3-line block size-4',
              !!selectedTagsLength && 'text-text-secondary',
            )}
          />
        </span>
        <span className="flex items-center gap-x-1 py-1 system-sm-medium">
          {!selectedTagsLength && <span>{allTags}</span>}
          {!!selectedTagsLength && <span className="text-text-secondary">{summary}</span>}
          {overflow && <span className="system-xs-medium text-text-tertiary">{overflow}</span>}
        </span>
        {!selectedTagsLength && (
          <span className="py-0.5">
            <span aria-hidden className="i-ri-arrow-down-s-line block size-4 text-text-tertiary" />
          </span>
        )}
      </ComboboxTrigger>
      {!!selectedTagsLength && (
        <IconButton
          variant="ghost"
          size="md"
          aria-label={t(($) => $.clearSelectedTags, {
            ns: 'pluginTags',
            tags: selectedTagLabels.join(', ') || allTags,
          })}
          className="absolute inset-e-1 focus-visible:-outline-offset-2"
          onClick={() => {
            onTagsChange([])
            triggerRef.current?.focus()
          }}
        >
          <span aria-hidden className="i-ri-close-circle-fill size-4 text-text-quaternary" />
        </IconButton>
      )}
    </div>
  )
}

export default memo(LabeledTrigger)
