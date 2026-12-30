'use client'

import type {
  AppRetentionAdjustmentResponse,
  AppRetentionCandidateResponse,
} from '@dify/contracts/api/console/billing/types.gen'
import type { AppListUrlQuery } from '@/app/components/apps/query-params'
import { Alert, AlertDescription } from '@langgenius/dify-ui/alert'
import { Button } from '@langgenius/dify-ui/button'
import { Checkbox } from '@langgenius/dify-ui/checkbox'
import { cn } from '@langgenius/dify-ui/cn'
import {
  DialogContent,
  DialogDescription,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { useId, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { getAppModeLabel } from '@/app/components/app-sidebar/app-info/app-mode-labels'
import { AppSortSelect } from '@/app/components/apps/app-sort-filter'
import { APP_TYPES } from '@/app/components/apps/app-type'
import { AppTypeFilter } from '@/app/components/apps/app-type-filter'
import { CreatorsFilterControl } from '@/app/components/apps/creators-filter'
import AppIcon from '@/app/components/base/app-icon'
import { SearchInput } from '@/app/components/base/search-input'
import { TagFilterControl } from '@/features/tag-management/tag-filter'

type AppRetentionDialogProps = Readonly<{
  onConfirm: (candidates: AppRetentionCandidateResponse[]) => void
  candidates: readonly AppRetentionCandidateResponse[]
  defaultSelection: Pick<AppRetentionAdjustmentResponse, 'selected_app_ids' | 'selected_agent_ids'>
  limit: number
  isPending: boolean
  isUnavailable: boolean
  errorMessage?: string
  labels: {
    title: string
    description: string
    warning: string
    replaceHint: string
    deadline: string
    close: string
    confirm: string
    count: (count: number) => string
    selection: (count: number, limit: number) => string
  }
}>

type SortOrder = 'lastUsed' | 'nameAscending' | 'nameDescending'

const retentionCandidateKey = ({ kind, id }: AppRetentionCandidateResponse) => `${kind}:${id}`

function candidateMode(candidate: AppRetentionCandidateResponse) {
  return candidate.kind === 'agent' ? 'agent-chat' : candidate.mode
}

function AppRetentionForm({
  candidates,
  defaultSelection,
  labels,
  limit,
  onConfirm,
  isPending,
  isUnavailable,
  errorMessage,
}: AppRetentionDialogProps) {
  const { t } = useTranslation(['app'])
  const locale = useLocale()
  const warningId = useId()
  const [selectedIds, setSelectedIds] = useState(() => {
    const appIds = new Set(defaultSelection.selected_app_ids)
    const agentIds = new Set(defaultSelection.selected_agent_ids)
    return new Set(
      candidates
        .filter(({ kind, id }) => (kind === 'app' ? appIds : agentIds).has(id))
        .map(retentionCandidateKey),
    )
  })
  const [category, setCategory] = useState<AppListUrlQuery['category']>('all')
  const [tagIds, setTagIds] = useState<string[]>([])
  const [creatorIds, setCreatorIds] = useState<string[]>([])
  const [sortOrder, setSortOrder] = useState<SortOrder>('lastUsed')
  const [search, setSearch] = useState('')
  const { tagOptions, creatorOptions } = useMemo(() => {
    const tags = new Map<string, string>()
    const creators = new Map<string, string>()
    for (const candidate of candidates) {
      for (const tag of candidate.tags ?? []) tags.set(tag.id, tag.name)
      const { created_by: creatorId, author_name: authorName } = candidate
      if (creatorId && authorName && !creators.has(creatorId)) creators.set(creatorId, authorName)
    }
    return {
      tagOptions: Array.from(tags, ([id, name]) => ({ id, name })),
      creatorOptions: Array.from(creators, ([id, name]) => ({ id, name, avatarUrl: null })).sort(
        (left, right) => left.name.localeCompare(right.name, locale),
      ),
    }
  }, [candidates, locale])
  const isAtLimit = selectedIds.size >= limit
  const categories = APP_TYPES.filter((mode) =>
    candidates.some((app) => candidateMode(app) === mode),
  )
  const canConfirm =
    !isPending && !isUnavailable && selectedIds.size > 0 && selectedIds.size <= limit
  const sortOptions = [
    { value: 'lastUsed', label: t(($) => $['endUser.lastUsed'], { ns: 'app' }) },
    { value: 'nameAscending', label: t(($) => $['endUser.nameAscending'], { ns: 'app' }) },
    { value: 'nameDescending', label: t(($) => $['endUser.nameDescending'], { ns: 'app' }) },
  ] satisfies { value: SortOrder; label: string }[]
  const searchTerm = search.trim().toLocaleLowerCase(locale)
  const visibleCandidates = candidates.filter(
    (app) =>
      (category === 'all' || candidateMode(app) === category) &&
      tagIds.every((tagId) => app.tags?.some(({ id }) => id === tagId)) &&
      (!creatorIds.length || (app.created_by != null && creatorIds.includes(app.created_by))) &&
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
        if (canConfirm)
          onConfirm(
            candidates.filter((candidate) => selectedIds.has(retentionCandidateKey(candidate))),
          )
      }}
    >
      <header className="flex shrink-0 flex-col gap-0.5 px-6 pe-14 pt-6 pb-3">
        <DialogTitle>{labels.title}</DialogTitle>
        <DialogDescription>{labels.description}</DialogDescription>
        <DialogHeaderCloseButton aria-label={labels.close} disabled={isPending} />
      </header>
      <div className="min-h-0 flex-1 overflow-y-auto px-6 pb-5">
        <div className="relative isolate mb-4 flex items-start gap-2 overflow-hidden rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg-blur p-3 shadow-xs">
          <div
            aria-hidden
            className="pointer-events-none absolute inset-0 -z-1 bg-linear-130 from-components-badge-status-light-normal-halo from-13% to-background-gradient-mask-transparent opacity-40 rtl:bg-linear-230"
          />
          <span aria-hidden className="i-ri-information-fill size-4 shrink-0 text-text-accent" />
          <p className="system-xs-regular text-text-secondary">{labels.deadline}</p>
        </div>
        {errorMessage && (
          <Alert type="error" className="mb-4">
            <AlertDescription>{errorMessage}</AlertDescription>
          </Alert>
        )}
        <div className="flex flex-wrap items-center gap-2">
          <AppTypeFilter
            value={category}
            onValueChange={setCategory}
            categories={['all', ...categories]}
          />
          <TagFilterControl
            type="app"
            value={tagIds}
            options={tagOptions}
            onChange={setTagIds}
            showTagManagement={false}
            showLeadingIcon={false}
            triggerClassName="min-w-0"
          />
          <CreatorsFilterControl
            value={creatorIds}
            options={creatorOptions}
            onChange={setCreatorIds}
          />
          <AppSortSelect
            label={t(($) => $['endUser.sortBy'], { ns: 'app' })}
            value={sortOrder}
            options={sortOptions}
            onChange={setSortOrder}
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
            const selectionKey = retentionCandidateKey(candidate)
            const checked = selectedIds.has(selectionKey)
            const disabled = isPending || isUnavailable || (!checked && isAtLimit)
            const iconType = candidate.icon_type
            return (
              <li key={selectionKey}>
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
                        if (nextChecked) next.add(selectionKey)
                        else next.delete(selectionKey)
                        return next
                      })
                    }}
                  />
                  <AppIcon
                    icon={{
                      icon: candidate.icon ?? null,
                      icon_background: candidate.icon_background ?? null,
                      icon_type:
                        iconType === 'emoji' || iconType === 'image' || iconType === 'link'
                          ? iconType
                          : null,
                      icon_url: candidate.icon_url,
                    }}
                    size="small"
                  />
                  <span className="flex min-w-0 flex-col">
                    <span className="system-sm-medium wrap-break-word text-text-primary">
                      {candidate.name}
                    </span>
                    <span className="system-xs-regular text-text-secondary">
                      {getAppModeLabel(candidateMode(candidate), t)}
                    </span>
                  </span>
                </label>
              </li>
            )
          })}
        </ul>
      </div>
      <footer className="flex shrink-0 items-center justify-between gap-2 border-t border-divider-subtle px-6 py-4">
        <div role="status" className="min-w-0 ps-3">
          <p className="system-sm-medium text-text-primary">
            {labels.selection(selectedIds.size, limit)}
          </p>
          {isAtLimit && (
            <p className="system-xs-regular text-text-secondary">{labels.replaceHint}</p>
          )}
        </div>
        <div className="flex max-w-1/2 flex-col items-end gap-1">
          <p id={warningId} className="text-end system-xs-medium text-text-secondary">
            {labels.warning}
          </p>
          <Button
            type="submit"
            aria-describedby={warningId}
            variant="primary"
            disabled={!canConfirm}
            loading={isPending}
          >
            {labels.confirm}
          </Button>
        </div>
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
