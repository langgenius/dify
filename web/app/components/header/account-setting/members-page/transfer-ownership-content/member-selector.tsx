'use client'
import type { AccountWithRoleResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { FC } from 'react'
import { Avatar, AvatarFallback, AvatarImage } from '@langgenius/dify-ui/avatar'
import { InputGroup, InputGroupAddon, InputGroupInput } from '@langgenius/dify-ui/input-group'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { useInfiniteQuery } from '@tanstack/react-query'
import { useDebounce } from 'ahooks'
import * as React from 'react'
import { useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { InfiniteScrollSentinel } from '@/app/components/base/infinite-scroll-sentinel'
import { consoleQuery } from '@/service/console'
import { getAvatarInitial } from '@/utils/avatar'

const MEMBER_SELECTOR_PAGE_SIZE = 20

type Props = Readonly<{
  value?: string
  onSelect: (value: string) => void
  exclude?: string[]
}>

export const MemberSelector: FC<Props> = ({ value, onSelect, exclude = [] }) => {
  const { t } = useTranslation(['common', 'workspaceMembers'])
  const [open, setOpen] = useState(false)
  const [searchValue, setSearchValue] = useState('')
  const [selectedAccount, setSelectedAccount] = useState<AccountWithRoleResponse | null>(null)
  const listRef = useRef<HTMLDivElement>(null)
  const searchLabel = t(($) => $['operation.search'], { ns: 'common' })
  const keyword = useDebounce(searchValue.trim(), { wait: 300 })

  const shouldLoadMembers = open || (Boolean(value) && selectedAccount?.id !== value)
  const membersQuery = useInfiniteQuery(
    consoleQuery.workspaces.current.members.paginated.get.infiniteOptions({
      input: (page: number) => ({
        query: {
          page,
          limit: MEMBER_SELECTOR_PAGE_SIZE,
          include_roles: false,
          ...(keyword ? { keyword } : {}),
        },
      }),
      initialPageParam: 1,
      getNextPageParam: (lastPage) => (lastPage.has_more ? lastPage.page + 1 : undefined),
      enabled: shouldLoadMembers,
    }),
  )

  const loadedAccounts = useMemo(() => {
    const seen = new Set<string>()
    const result: AccountWithRoleResponse[] = []
    for (const page of membersQuery.data?.pages ?? []) {
      for (const account of page.data) {
        if (seen.has(account.id)) continue
        seen.add(account.id)
        result.push(account)
      }
    }
    return result
  }, [membersQuery.data])

  const currentValue = useMemo(() => {
    if (!value) return null
    if (selectedAccount?.id === value) return selectedAccount
    return loadedAccounts.find((account) => account.id === value) ?? null
  }, [loadedAccounts, selectedAccount, value])

  const excludeSet = useMemo(() => new Set(exclude), [exclude])
  const visibleAccounts = useMemo(
    () => loadedAccounts.filter((account) => !excludeSet.has(account.id)),
    [excludeSet, loadedAccounts],
  )

  const isLoading = membersQuery.isLoading
  const showLoadError = membersQuery.isError && loadedAccounts.length === 0

  const handleOpenChange = (nextOpen: boolean) => {
    setOpen(nextOpen)
    if (!nextOpen) setSearchValue('')
  }

  return (
    <Popover open={open} onOpenChange={handleOpenChange}>
      <PopoverTrigger
        render={
          <button
            type="button"
            className="group flex cursor-pointer appearance-none items-center gap-1.5 rounded-lg bg-components-input-bg-normal px-2 py-1 text-start hover:bg-state-base-hover-alt data-popup-open:bg-state-base-hover-alt"
          />
        }
      >
        {!currentValue && (
          <span className="grow p-1 system-sm-regular text-components-input-text-placeholder">
            {t(($) => $['members.transferModal.transferPlaceholder'], { ns: 'workspaceMembers' })}
          </span>
        )}
        {currentValue && (
          <>
            <Avatar size="sm" aria-hidden="true">
              <AvatarFallback>{getAvatarInitial(currentValue.name)}</AvatarFallback>
              <AvatarImage
                src={(currentValue.avatar_url ?? currentValue.avatar) || undefined}
                alt=""
              />
            </Avatar>
            <span
              className="grow truncate system-sm-medium text-text-secondary"
              title={currentValue.name}
            >
              {currentValue.name}
            </span>
            <span dir="ltr" className="system-xs-regular text-text-quaternary">
              {currentValue.email}
            </span>
          </>
        )}
        <span
          aria-hidden
          className="i-ri-arrow-down-s-line size-4 text-text-quaternary group-hover:text-text-secondary group-data-popup-open:text-text-secondary"
        />
      </PopoverTrigger>
      <PopoverContent
        sideOffset={4}
        className="border-none bg-transparent p-0 shadow-none backdrop-blur-none"
      >
        <div className="min-w-93 rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg-blur shadow-lg backdrop-blur-xs">
          <div className="p-2 pb-1">
            <InputGroup>
              <InputGroupInput
                type="search"
                aria-label={searchLabel}
                autoComplete="off"
                className="[&::-webkit-search-cancel-button]:appearance-none [&::-webkit-search-decoration]:appearance-none"
                placeholder={searchLabel}
                value={searchValue}
                onValueChange={setSearchValue}
              />
              <InputGroupAddon className="ps-2 pe-0.5">
                <span
                  aria-hidden="true"
                  className="i-ri-search-line size-4 text-components-input-text-placeholder"
                />
              </InputGroupAddon>
            </InputGroup>
          </div>
          <div ref={listRef} className="max-h-70 overflow-y-auto p-1">
            {isLoading ? (
              <div className="px-3 py-6 text-center system-sm-regular text-text-tertiary">
                {t(($) => $.loading, { ns: 'common' })}
              </div>
            ) : showLoadError ? (
              <div
                role="alert"
                className="px-3 py-6 text-center system-sm-regular text-text-destructive-secondary"
              >
                {t(($) => $['dynamicSelect.error'], { ns: 'common' })}
              </div>
            ) : visibleAccounts.length === 0 && !membersQuery.hasNextPage ? (
              <div
                role="status"
                className="px-3 py-6 text-center system-sm-regular text-text-tertiary"
              >
                {t(($) => $['dynamicSelect.noData'], { ns: 'common' })}
              </div>
            ) : (
              <>
                {visibleAccounts.map((account) => (
                  <button
                    type="button"
                    key={account.id}
                    className="flex w-full cursor-pointer appearance-none items-center gap-2 rounded-lg py-1 ps-2 pe-3 text-start outline-hidden hover:bg-state-base-hover focus-visible:ring-2 focus-visible:ring-state-accent-solid"
                    onClick={() => {
                      setSelectedAccount(account)
                      onSelect(account.id)
                      handleOpenChange(false)
                    }}
                  >
                    <Avatar size="sm" aria-hidden="true">
                      <AvatarFallback>{getAvatarInitial(account.name)}</AvatarFallback>
                      <AvatarImage
                        src={(account.avatar_url ?? account.avatar) || undefined}
                        alt=""
                      />
                    </Avatar>
                    <span
                      className="grow truncate system-sm-medium text-text-secondary"
                      title={account.name}
                    >
                      {account.name}
                    </span>
                    <span dir="ltr" className="system-xs-regular text-text-quaternary">
                      {account.email}
                    </span>
                  </button>
                ))}
                {membersQuery.hasNextPage && (
                  <InfiniteScrollSentinel
                    scrollContainerRef={listRef}
                    preloadDistance={100}
                    canLoadMore={!membersQuery.isFetching && !membersQuery.isError}
                    onLoadMore={() => void membersQuery.fetchNextPage({ cancelRefetch: false })}
                  />
                )}
              </>
            )}
          </div>
        </div>
      </PopoverContent>
    </Popover>
  )
}
