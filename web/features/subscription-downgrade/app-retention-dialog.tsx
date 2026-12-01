'use client'

import type { RecentAppResponse, Tag } from '@dify/contracts/api/console/apps/types.gen'
import type { AppIconProps } from '@/app/components/base/app-icon'
import { Button } from '@langgenius/dify-ui/button'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { cn } from '@langgenius/dify-ui/cn'
import {
  DialogContent,
  DialogDescription,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { getAppModeLabel } from '@/app/components/app-sidebar/app-info/app-mode-labels'
import AppIcon from '@/app/components/base/app-icon'
import { SearchInput } from '@/app/components/base/search-input'

type RetentionCandidate = Readonly<{
  id: string
  name: string
  mode: RecentAppResponse['mode']
  icon: AppIconProps['icon']
  creatorName?: RecentAppResponse['author_name']
  tags?: readonly Pick<Tag, 'id' | 'name'>[]
}>

type AppRetentionDialogProps = Readonly<{
  onConfirm: (ids: string[]) => void
  candidates: readonly RetentionCandidate[]
  defaultSelectedIds: readonly string[]
  limit: number
  tagsLoading?: boolean
  tagsUnavailable?: boolean
  labels: {
    title: string
    description: string
    warning: string
    deadline: string
    close: string
    confirm: string
    count: (count: number) => string
    selection: (count: number, limit: number) => string
  }
}>

type SelectOption<Value> = { value: Value; label: string }

function RetentionSelect<Value extends string>({
  label,
  value,
  options,
  onValueChange,
  disabled,
  showLabelPrefix,
}: {
  label: string
  value: Value
  options: readonly SelectOption<Value>[]
  onValueChange: (value: Value) => void
  disabled?: boolean
  showLabelPrefix?: boolean
}) {
  return (
    <Select<Value>
      items={options}
      value={value}
      disabled={disabled}
      onValueChange={(value) => {
        if (value !== null) onValueChange(value)
      }}
    >
      <SelectTrigger
        aria-label={label}
        className={cn('w-auto max-w-full min-w-0', showLabelPrefix && 'min-w-42')}
      >
        {showLabelPrefix && (
          <span aria-hidden className="text-text-tertiary">
            {label}{' '}
          </span>
        )}
        <SelectValue className={value === '' ? 'text-text-tertiary' : 'text-text-secondary'}>
          {value === '' ? label : undefined}
        </SelectValue>
      </SelectTrigger>
      <SelectContent>
        {options.map((option) => (
          <SelectItem<Value> key={option.value} value={option.value}>
            <SelectItemText>{option.label}</SelectItemText>
            <SelectItemIndicator />
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}

type SortOrder = 'lastUsed' | 'nameAscending' | 'nameDescending'

function AppRetentionForm({
  candidates,
  defaultSelectedIds,
  labels,
  limit,
  onConfirm,
  tagsLoading,
  tagsUnavailable,
}: AppRetentionDialogProps) {
  const { t } = useTranslation(['app', 'common'])
  const locale = useLocale()
  const [selectedIds, setSelectedIds] = useState(() => new Set(defaultSelectedIds))
  const [mode, setMode] = useState<RetentionCandidate['mode'] | ''>('')
  const [tagId, setTagId] = useState('')
  const [creator, setCreator] = useState('')
  const [sortOrder, setSortOrder] = useState<SortOrder>('lastUsed')
  const [search, setSearch] = useState('')
  const isAtLimit = selectedIds.size >= limit
  const allOption = { value: '', label: t(($) => $['types.all'], { ns: 'app' }) } as const
  const typeOptions = [...new Set(candidates.map((app) => app.mode))].map((value) => ({
    value,
    label: getAppModeLabel(value, t),
  }))
  const tagsById = new Map<string, string>()
  const creators = new Set<string>()
  for (const app of candidates) {
    app.tags?.forEach((tag) => tagsById.set(tag.id, tag.name))
    if (app.creatorName) creators.add(app.creatorName)
  }
  const tagOptions = Array.from(tagsById, ([value, label]) => ({ value, label }))
  const creatorOptions = Array.from(creators, (name) => ({ value: name, label: name }))
  const sortOptions: SelectOption<SortOrder>[] = [
    { value: 'lastUsed', label: t(($) => $['endUser.lastUsed'], { ns: 'app' }) },
    { value: 'nameAscending', label: t(($) => $['endUser.nameAscending'], { ns: 'app' }) },
    { value: 'nameDescending', label: t(($) => $['endUser.nameDescending'], { ns: 'app' }) },
  ]
  const searchTerm = search.trim().toLocaleLowerCase(locale)
  const visibleCandidates = candidates.filter(
    (app) =>
      (!mode || app.mode === mode) &&
      (!tagId || app.tags?.some((tag) => tag.id === tagId)) &&
      (!creator || app.creatorName === creator) &&
      app.name.toLocaleLowerCase(locale).includes(searchTerm),
  )
  if (sortOrder !== 'lastUsed') {
    const direction = sortOrder === 'nameAscending' ? 1 : -1
    visibleCandidates.sort((left, right) => direction * left.name.localeCompare(right.name, locale))
  }
  const searchLabel = t(($) => $['endUser.searchApps'], { ns: 'app' })

  return (
    <form
      className="contents"
      onSubmit={(event) => {
        event.preventDefault()
        if (selectedIds.size > 0 && selectedIds.size <= limit) onConfirm([...selectedIds])
      }}
    >
      <header className="flex shrink-0 flex-col gap-0.5 px-6 pe-14 pt-6 pb-3">
        <DialogTitle>{labels.title}</DialogTitle>
        <DialogDescription>{labels.description}</DialogDescription>
        <DialogHeaderCloseButton aria-label={labels.close} />
      </header>
      <div className="min-h-0 flex-1 overflow-y-auto px-6 pb-5">
        <div className="relative isolate mb-4 flex items-start gap-2 overflow-hidden rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg-blur p-3 shadow-xs">
          <div
            aria-hidden
            className="pointer-events-none absolute inset-0 -z-1 bg-linear-130 from-components-badge-status-light-normal-halo from-13% to-background-gradient-mask-transparent opacity-40 rtl:bg-linear-230"
          />
          <span aria-hidden className="i-ri-information-fill size-4 shrink-0 text-text-accent" />
          <div>
            <p className="system-xs-medium text-text-primary">{labels.warning}</p>
            <p className="system-xs-regular text-text-secondary">{labels.deadline}</p>
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          <RetentionSelect
            label={t(($) => $['studio.filters.types'], { ns: 'app' })}
            value={mode}
            options={[allOption, ...typeOptions]}
            onValueChange={setMode}
          />
          <RetentionSelect
            label={t(($) => $['tag.tags'], { ns: 'common' })}
            value={tagId}
            options={[allOption, ...tagOptions]}
            onValueChange={setTagId}
            disabled={tagsLoading}
          />
          <RetentionSelect
            label={t(($) => $['studio.filters.creators'], { ns: 'app' })}
            value={creator}
            options={[allOption, ...creatorOptions]}
            onValueChange={setCreator}
          />
          <RetentionSelect
            label={t(($) => $['endUser.sortBy'], { ns: 'app' })}
            value={sortOrder}
            options={sortOptions}
            onValueChange={setSortOrder}
            showLabelPrefix
          />
          <SearchInput
            value={search}
            onValueChange={setSearch}
            placeholder={searchLabel}
            aria-label={searchLabel}
            className="min-w-32 flex-1"
            onKeyDown={(event) => {
              if (event.key === 'Enter' && !event.nativeEvent.isComposing) event.preventDefault()
            }}
          />
        </div>
        {tagsUnavailable && (
          <p role="status" className="mt-2 system-xs-regular text-text-tertiary">
            {t(($) => $['dynamicSelect.error'], { ns: 'common' })}
          </p>
        )}
        <p className="mt-4 mb-1 px-3 system-sm-medium text-text-secondary">
          {labels.count(visibleCandidates.length)}
        </p>
        {visibleCandidates.length === 0 && (
          <p className="px-3 py-4 system-sm-regular text-text-tertiary">
            {t(($) => $['endUser.noResults'], { ns: 'app' })}
          </p>
        )}
        <ul>
          {visibleCandidates.map((candidate) => {
            const checked = selectedIds.has(candidate.id)
            const disabled = !checked && isAtLimit
            return (
              <li key={candidate.id}>
                <label
                  className={cn(
                    'flex min-h-13.5 items-center gap-3 rounded-lg px-3 py-2',
                    disabled ? 'opacity-40' : 'cursor-pointer hover:bg-state-base-hover',
                  )}
                >
                  <Checkbox
                    checked={checked}
                    disabled={disabled}
                    onCheckedChange={(nextChecked) => {
                      setSelectedIds((current) => {
                        if (nextChecked && current.size >= limit) return current
                        const next = new Set(current)
                        if (nextChecked) next.add(candidate.id)
                        else next.delete(candidate.id)
                        return next
                      })
                    }}
                  />
                  <AppIcon icon={candidate.icon} size="small" />
                  <span className="flex min-w-0 flex-col">
                    <span className="system-sm-medium wrap-break-word text-text-primary">
                      {candidate.name}
                    </span>
                    <span className="system-xs-regular text-text-secondary">
                      {getAppModeLabel(candidate.mode, t)}
                    </span>
                  </span>
                </label>
              </li>
            )
          })}
        </ul>
      </div>
      <footer className="flex shrink-0 items-center justify-between gap-2 border-t border-divider-subtle px-6 py-4">
        <p role="status" className="ps-3 system-sm-medium text-text-primary">
          {labels.selection(selectedIds.size, limit)}
        </p>
        <Button
          type="submit"
          variant="primary"
          disabled={selectedIds.size === 0 || selectedIds.size > limit}
        >
          {labels.confirm}
        </Button>
      </footer>
    </form>
  )
}

export function AppRetentionDialogContent(props: AppRetentionDialogProps) {
  return (
    <DialogContent className="w-188 overflow-hidden">
      <AppRetentionForm {...props} />
    </DialogContent>
  )
}
