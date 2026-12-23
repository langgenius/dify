'use client'

import type { WorkspaceMemberListItemResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import { Avatar, AvatarFallback, AvatarGroup, AvatarImage } from '@langgenius/dify-ui/avatar'
import { Button } from '@langgenius/dify-ui/button'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import {
  Select,
  SelectClear,
  SelectEmpty,
  SelectFilterProvider,
  SelectIcon,
  SelectInput,
  SelectInputGroup,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectList,
  SelectPopup,
  SelectPortal,
  SelectPositioner,
  SelectTrigger,
  SelectValue,
  useSelectFilter,
} from '@langgenius/dify-ui/select'
import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useId, useMemo, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { consoleQuery } from '@/service/console'
import { getAvatarInitial } from '@/utils/avatar'
import { CREATOR_FILTER_MAX_SELECTION } from './creator-filter-query'

type CreatorFilterProps = {
  value: string[]
  onChange: (value: string[]) => void
}

const formatCreatorLabel = (creator: Pick<WorkspaceMemberListItemResponse, 'name' | 'email'>) =>
  [creator.name, creator.email].filter(Boolean).join(' ')

export function CreatorFilter({ value, onChange }: CreatorFilterProps) {
  const { t } = useTranslation(['dataset'])
  const { t: tApp } = useTranslation(['app'])
  const { t: tCommon } = useTranslation(['common'])
  const { data: currentUserId } = useSuspenseQuery({
    ...userProfileQueryOptions(),
    select: (data) => data.profile.id,
  })
  const { data, isError, isPending, refetch } = useQuery(
    consoleQuery.workspaces.current.members.get.queryOptions({ input: {} }),
  )
  const { contains } = useSelectFilter({ sensitivity: 'base', ignorePunctuation: false })
  const triggerRef = useRef<HTMLButtonElement>(null)
  const selectionLimitId = useId()
  const label = t(($) => $['creatorFilter.creators'])
  const triggerLabel = value.length > 0 ? `${label}: ${value.length}` : label
  const hasInitialError = isError && data === undefined
  const hasRefetchError = isError && data !== undefined
  const selectionAtLimit = value.length >= CREATOR_FILTER_MAX_SELECTION

  const creators = useMemo(() => {
    return [...(data?.accounts ?? [])]
      .filter((member) => member.status !== 'pending')
      .sort((left, right) => {
        if (left.id === currentUserId) return -1
        if (right.id === currentUserId) return 1
        return left.name.localeCompare(right.name)
      })
  }, [currentUserId, data?.accounts])

  const creatorsById = useMemo(
    () => new Map(creators.map((creator) => [creator.id, creator])),
    [creators],
  )

  const creatorItems = useMemo(
    () =>
      creators.map((creator) => ({
        value: creator.id,
        label: creator.name,
      })),
    [creators],
  )

  const clearSelection = () => {
    onChange([])
    // The clear button unmounts with the selection, so keep focus on the filter it belongs to.
    triggerRef.current?.focus()
  }

  return (
    <SelectFilterProvider filter={contains} autoHighlight>
      <Select<string, true>
        multiple
        items={creatorItems}
        value={value}
        onValueChange={(nextValue) => {
          if (nextValue.length <= CREATOR_FILTER_MAX_SELECTION) onChange(nextValue)
        }}
      >
        <div className="relative inline-flex h-8 items-stretch">
          <SelectTrigger
            ref={triggerRef}
            aria-label={triggerLabel}
            className="w-auto gap-0 border-[0.5px] border-transparent px-2 py-0 whitespace-nowrap text-text-tertiary transition-colors not-data-placeholder:border-components-button-secondary-border not-data-placeholder:bg-components-button-secondary-bg not-data-placeholder:pe-7 not-data-placeholder:shadow-xs hover:bg-components-input-bg-hover not-data-placeholder:hover:bg-state-base-hover focus-visible:bg-components-input-bg-hover not-data-placeholder:focus-visible:bg-state-base-hover data-placeholder:text-text-tertiary data-popup-open:bg-components-input-bg-hover not-data-placeholder:data-popup-open:bg-state-base-hover motion-reduce:transition-none"
          >
            <SelectValue<string, true> className="flex grow-0 items-center">
              {(selected) => {
                const count = selected?.length ?? 0
                const visibleCreators = selected
                  ? selected.flatMap((creatorId) => {
                      const creator = creatorsById.get(creatorId)
                      return creator ? [creator] : []
                    })
                  : []
                return (
                  <>
                    <span className="px-1 system-sm-regular text-text-tertiary">{label}</span>
                    {visibleCreators.length > 0 ? (
                      <AvatarGroup size="xs">
                        {visibleCreators.slice(0, 3).map((creator) => (
                          <Avatar key={creator.id} aria-hidden="true">
                            <AvatarFallback>{getAvatarInitial(creator.name)}</AvatarFallback>
                            <AvatarImage src={creator.avatar_url || undefined} alt="" />
                          </Avatar>
                        ))}
                      </AvatarGroup>
                    ) : null}
                    {count > 0 ? (
                      <span className="px-1 text-xs font-medium text-text-tertiary">+{count}</span>
                    ) : null}
                  </>
                )
              }}
            </SelectValue>
            {value.length === 0 ? <SelectIcon /> : null}
          </SelectTrigger>
          {value.length > 0 ? (
            <IconButton
              type="button"
              size="sm"
              aria-label={tApp(($) => $['studio.filters.reset'])}
              className="absolute inset-e-1 top-1/2 -translate-y-1/2"
              onClick={clearSelection}
            >
              <span aria-hidden="true" className="i-ri-close-circle-fill size-3.5" />
            </IconButton>
          ) : null}
        </div>
        <SelectPortal>
          <SelectPositioner>
            <SelectPopup aria-label={label} className="w-[min(17.5rem,var(--available-width))]">
              <SelectInputGroup>
                <span
                  aria-hidden="true"
                  className="i-ri-search-line size-4 shrink-0 text-components-input-text-placeholder"
                />
                <SelectInput
                  enterKeyHint="search"
                  spellCheck={false}
                  aria-label={tApp(($) => $['studio.filters.searchCreators'])}
                  placeholder={tApp(($) => $['studio.filters.searchCreators'])}
                  disabled={isPending || hasInitialError}
                />
                <SelectClear />
              </SelectInputGroup>
              {hasRefetchError ? (
                <div
                  role="alert"
                  className="mx-2 mt-1 flex items-center justify-between gap-2 rounded-md bg-state-destructive-hover px-2 py-1 system-sm-regular text-text-tertiary"
                >
                  <span>{tCommon(($) => $.error)}</span>
                  <Button size="sm" variant="ghost" onClick={() => void refetch()}>
                    {tCommon(($) => $['operation.retry'])}
                  </Button>
                </div>
              ) : null}
              {selectionAtLimit ? (
                <div
                  id={selectionLimitId}
                  role="status"
                  className="px-3 pt-2 system-xs-regular text-text-destructive"
                >
                  {t(($) => $['creatorFilter.maxCreators'])}: {CREATOR_FILTER_MAX_SELECTION}
                </div>
              ) : null}
              {isPending ? (
                <div
                  role="status"
                  className="flex h-20 items-center justify-center gap-2 px-3 system-sm-regular text-text-tertiary"
                >
                  <span
                    aria-hidden="true"
                    className="i-ri-loader-2-line size-4 animate-spin motion-reduce:animate-none"
                  />
                  <span>{tCommon(($) => $.loading)}</span>
                </div>
              ) : hasInitialError ? (
                <div
                  role="alert"
                  className="flex h-20 flex-col items-center justify-center gap-1 px-3 text-center"
                >
                  <span className="system-sm-regular text-text-tertiary">
                    {tCommon(($) => $.error)}
                  </span>
                  <Button size="sm" variant="ghost" onClick={() => void refetch()}>
                    {tCommon(($) => $['operation.retry'])}
                  </Button>
                </div>
              ) : (
                <>
                  <SelectEmpty>
                    {tCommon(($) => $['operation.noSearchResults'], { content: label })}
                  </SelectEmpty>
                  <SelectList aria-label={label} className="max-h-60">
                    {creators.map((creator) => {
                      const selectionDisabled = selectionAtLimit && !value.includes(creator.id)
                      return (
                        <SelectItem<string>
                          key={creator.id}
                          value={creator.id}
                          label={formatCreatorLabel(creator)}
                          disabled={selectionDisabled}
                          aria-describedby={selectionDisabled ? selectionLimitId : undefined}
                        >
                          <SelectItemText className="flex items-center gap-2 font-normal">
                            <Avatar
                              size="xs"
                              aria-hidden="true"
                              className="border-[0.5px] border-divider-regular"
                            >
                              <AvatarFallback>{getAvatarInitial(creator.name)}</AvatarFallback>
                              <AvatarImage src={creator.avatar_url || undefined} alt="" />
                            </Avatar>
                            <span className="min-w-0 flex-1 truncate system-sm-regular">
                              {creator.name}
                            </span>
                            {creator.id === currentUserId ? (
                              <span className="shrink-0 system-sm-regular text-text-quaternary">
                                {tApp(($) => $['studio.filters.you'])}
                              </span>
                            ) : null}
                          </SelectItemText>
                          <SelectItemIndicator />
                        </SelectItem>
                      )
                    })}
                  </SelectList>
                </>
              )}
            </SelectPopup>
          </SelectPositioner>
        </SelectPortal>
      </Select>
    </SelectFilterProvider>
  )
}
