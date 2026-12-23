'use client'

import {
  Avatar,
  AvatarFallback,
  AvatarGroup,
  AvatarGroupCount,
  AvatarImage,
} from '@langgenius/dify-ui/avatar'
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

type CreatorsFilterProps = {
  value: string[]
  onChange: (value: string[]) => void
}

type CreatorOption = {
  id: string
  name: string
  email?: string | null
  avatarUrl: string | null
  isYou?: boolean
}

const formatCreatorLabel = (creator: CreatorOption) =>
  [creator.name, creator.email].filter(Boolean).join(' ')

const CreatorsFilter = ({ value, onChange }: CreatorsFilterProps) => {
  const { data: currentUserId } = useSuspenseQuery({
    ...userProfileQueryOptions(),
    select: (data) => data.profile.id,
  })
  const { data: membersData } = useQuery(
    consoleQuery.workspaces.current.members.get.queryOptions({ input: {} }),
  )

  const creators = useMemo(() => {
    return [...(membersData?.accounts ?? [])]
      .filter((member) => member.status !== 'pending')
      .sort((left, right) => {
        if (left.id === currentUserId) return -1
        if (right.id === currentUserId) return 1
        return left.name.localeCompare(right.name)
      })
      .map((member) => ({
        id: member.id,
        name: member.name,
        email: member.email,
        avatarUrl: member.avatar_url,
        isYou: member.id === currentUserId,
      }))
  }, [currentUserId, membersData?.accounts])

  return <CreatorsFilterControl options={creators} value={value} onChange={onChange} />
}

export function CreatorsFilterControl({
  options: creators,
  value,
  onChange,
  disabled,
}: CreatorsFilterProps & { options: readonly CreatorOption[]; disabled?: boolean }) {
  const { t } = useTranslation(['app', 'common'])
  const { contains } = useSelectFilter({ sensitivity: 'base', ignorePunctuation: false })
  const triggerRef = useRef<HTMLButtonElement>(null)
  const selectedCountId = useId()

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

  const handleSelectionClear = () => {
    onChange([])
    // The clear button unmounts with the selection, so keep focus on the filter it belongs to.
    triggerRef.current?.focus()
  }

  const selectedCount = value.length
  const creatorFilterLabel = t(($) => $['studio.filters.creators'], { ns: 'app' })
  const resetLabel = t(($) => $['studio.filters.reset'], { ns: 'app' })
  const searchCreatorsLabel = t(($) => $['studio.filters.searchCreators'], { ns: 'app' })
  const youLabel = t(($) => $['studio.filters.you'], { ns: 'app' })

  return (
    <SelectFilterProvider filter={contains} autoHighlight>
      <Select<string, true>
        multiple
        disabled={disabled}
        items={creatorItems}
        value={value}
        onValueChange={(nextValue) => onChange(nextValue)}
      >
        <div className="relative inline-flex h-8 items-stretch">
          <SelectTrigger
            ref={triggerRef}
            aria-label={creatorFilterLabel}
            aria-describedby={selectedCount > 0 ? selectedCountId : undefined}
            className="w-auto gap-0 border-[0.5px] border-transparent px-2 py-0 whitespace-nowrap text-text-tertiary transition-colors not-data-placeholder:border-components-button-secondary-border not-data-placeholder:bg-components-button-secondary-bg not-data-placeholder:pe-7 not-data-placeholder:shadow-xs hover:bg-components-input-bg-hover not-data-placeholder:hover:bg-state-base-hover focus-visible:bg-components-input-bg-hover not-data-placeholder:focus-visible:bg-state-base-hover data-placeholder:text-text-tertiary data-popup-open:bg-components-input-bg-hover not-data-placeholder:data-popup-open:bg-state-base-hover motion-reduce:transition-none"
          >
            <SelectValue<string, true> className="flex grow-0 items-center">
              {(selected) => {
                const count = selected?.length ?? 0
                const visibleAvatarCreators = selected
                  ? selected
                      .flatMap((creatorId) => {
                        const creator = creatorsById.get(creatorId)
                        return creator ? [creator] : []
                      })
                      .slice(0, 3)
                  : []
                const remainingCount = count - visibleAvatarCreators.length
                return (
                  <>
                    <span aria-hidden="true" className="flex min-w-0 items-center">
                      <span className="px-1 system-sm-regular text-text-tertiary">
                        {creatorFilterLabel}
                      </span>
                      {count > 0 ? (
                        <AvatarGroup size="xs">
                          {visibleAvatarCreators.map((creator) => (
                            <Avatar key={creator.id} aria-hidden="true">
                              <AvatarFallback>{getAvatarInitial(creator.name)}</AvatarFallback>
                              <AvatarImage src={creator.avatarUrl || undefined} alt="" />
                            </Avatar>
                          ))}
                          {remainingCount > 0 ? (
                            <AvatarGroupCount>+{remainingCount}</AvatarGroupCount>
                          ) : null}
                        </AvatarGroup>
                      ) : null}
                    </span>
                    {count > 0 ? (
                      <span id={selectedCountId} className="sr-only">
                        {t(($) => $['dynamicSelect.selected'], {
                          ns: 'common',
                          count,
                        })}
                      </span>
                    ) : null}
                  </>
                )
              }}
            </SelectValue>
            {selectedCount === 0 ? <SelectIcon /> : null}
          </SelectTrigger>
          {selectedCount > 0 ? (
            <IconButton
              type="button"
              disabled={disabled}
              size="sm"
              aria-label={resetLabel}
              className="absolute inset-e-1 top-1/2 -translate-y-1/2"
              onClick={handleSelectionClear}
            >
              <span aria-hidden="true" className="i-ri-close-circle-fill size-3.5" />
            </IconButton>
          ) : null}
        </div>
        <SelectPortal>
          <SelectPositioner>
            <SelectPopup
              aria-label={creatorFilterLabel}
              className="w-[min(17.5rem,var(--available-width))]"
            >
              <SelectInputGroup>
                <span
                  aria-hidden="true"
                  className="i-ri-search-line size-4 shrink-0 text-components-input-text-placeholder"
                />
                <SelectInput
                  enterKeyHint="search"
                  autoCorrect="off"
                  autoCapitalize="none"
                  spellCheck={false}
                  aria-label={searchCreatorsLabel}
                  placeholder={searchCreatorsLabel}
                />
                <SelectClear />
              </SelectInputGroup>
              <SelectEmpty>
                {t(($) => $['operation.noSearchResults'], {
                  ns: 'common',
                  content: creatorFilterLabel,
                })}
              </SelectEmpty>
              <SelectList aria-label={creatorFilterLabel} className="max-h-60">
                {creators.map((creator) => (
                  <SelectItem<string>
                    key={creator.id}
                    value={creator.id}
                    label={formatCreatorLabel(creator)}
                  >
                    <SelectItemText className="flex items-center gap-2 font-normal">
                      <Avatar
                        size="xs"
                        aria-hidden="true"
                        className="border-[0.5px] border-divider-regular"
                      >
                        <AvatarFallback>{getAvatarInitial(creator.name)}</AvatarFallback>
                        <AvatarImage src={creator.avatarUrl || undefined} alt="" />
                      </Avatar>
                      <span className="min-w-0 flex-1 truncate system-sm-regular">
                        {creator.name}
                      </span>
                      {creator.isYou ? (
                        <span className="shrink-0 system-sm-regular text-text-quaternary">
                          {youLabel}
                        </span>
                      ) : null}
                    </SelectItemText>
                    <SelectItemIndicator />
                  </SelectItem>
                ))}
              </SelectList>
            </SelectPopup>
          </SelectPositioner>
        </SelectPortal>
      </Select>
    </SelectFilterProvider>
  )
}

export default CreatorsFilter
