'use client'

import type { KnowledgeBaseOption } from './knowledge-base-options'
import { Button } from '@langgenius/dify-ui/button'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { CheckboxGroup } from '@langgenius/dify-ui/checkbox-group'
import { Fieldset, FieldsetLegend } from '@langgenius/dify-ui/fieldset'
import { useTranslation } from 'react-i18next'
import { KnowledgeSpaceIcon } from '../components/knowledge-space-icon'

/**
 * Which knowledge bases a connection may read. Bases whose managers turned personal agents off
 * are listed but cannot be chosen.
 */
export function KnowledgeBasePicker({
  blocked,
  disabled,
  hasMore,
  loadingMore,
  onChange,
  onLoadMore,
  options,
  value,
}: {
  blocked: ReadonlySet<string>
  disabled?: boolean
  hasMore?: boolean
  loadingMore?: boolean
  onChange: (value: string[]) => void
  onLoadMore?: () => void
  options: readonly KnowledgeBaseOption[]
  value: readonly string[]
}) {
  const { t } = useTranslation(['knowledgeSpace'])
  const selectableIds = options
    .filter((option) => !blocked.has(option.id))
    .map((option) => option.id)
  const selectableIdSet = new Set(selectableIds)
  const loadedIdSet = new Set(options.map((option) => option.id))
  const groupValue = value.filter((id) => selectableIdSet.has(id))
  const unloadedValue = value.filter((id) => !loadedIdSet.has(id))

  if (options.length === 0) {
    return (
      <p className="rounded-lg bg-background-section px-3 py-2 body-xs-regular text-text-tertiary">
        {t(($) => $['agents.noKnowledgeBases'])}
      </p>
    )
  }
  return (
    <Fieldset
      className="flex w-full flex-col overflow-hidden rounded-lg border border-divider-subtle"
      render={
        <CheckboxGroup
          value={groupValue}
          onValueChange={(next) => onChange([...unloadedValue, ...next])}
          allValues={selectableIds}
          disabled={disabled}
        />
      }
    >
      <FieldsetLegend className="sr-only">{t(($) => $['agents.knowledgeBases'])}</FieldsetLegend>
      <div className="flex h-8 shrink-0 items-center justify-between gap-2 border-b border-divider-subtle px-3">
        <label className="flex min-w-0 items-center gap-2 system-xs-medium text-text-primary">
          <Checkbox
            parent={selectableIds.length > 0}
            checked={selectableIds.length === 0 ? false : undefined}
            disabled={selectableIds.length === 0}
          />
          {t(($) => $['agents.selectAll'])}
        </label>
        <span className="shrink-0 system-xs-regular text-text-tertiary" aria-live="polite">
          {t(($) => $['agents.selectedCount'], {
            selected: groupValue.length,
            total: selectableIds.length,
          })}
        </span>
      </div>
      <div className="max-h-45 overflow-y-auto">
        {options.map((option) => {
          const isBlocked = blocked.has(option.id)
          return (
            <label
              key={option.id}
              className="flex min-h-9 items-center gap-2 px-3 py-1.5 has-disabled:cursor-not-allowed"
            >
              <Checkbox className="shrink-0" value={option.id} disabled={isBlocked} />
              <span aria-hidden className={isBlocked ? 'shrink-0 opacity-50' : 'shrink-0'}>
                <KnowledgeSpaceIcon
                  background={option.iconBackground}
                  icon={option.icon}
                  size="tiny"
                />
              </span>
              <span className="min-w-0">
                <span
                  className={
                    isBlocked
                      ? 'block truncate system-sm-regular text-text-quaternary'
                      : 'block truncate system-sm-regular text-text-primary'
                  }
                >
                  {option.name}
                </span>
                {isBlocked && (
                  <span className="block system-xs-regular text-text-tertiary">
                    {t(($) => $['agents.knowledgeBaseBlocked'])}
                  </span>
                )}
              </span>
            </label>
          )
        })}
        {hasMore && (
          <div className="flex justify-center p-2">
            <Button
              size="small"
              variant="ghost"
              disabled={disabled}
              loading={loadingMore}
              onClick={onLoadMore}
            >
              {t(($) => $.loadMore)}
            </Button>
          </div>
        )}
      </div>
    </Fieldset>
  )
}
