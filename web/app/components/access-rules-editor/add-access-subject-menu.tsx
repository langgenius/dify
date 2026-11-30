'use client'

import { Avatar, AvatarFallback, AvatarImage } from '@langgenius/dify-ui/avatar'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Menu,
  MenuContent,
  MenuFilterProvider,
  MenuInput,
  MenuInputGroup,
  MenuItem,
  MenuList,
  MenuTrigger,
} from '@langgenius/dify-ui/menu'
import { useInfiniteQuery } from '@tanstack/react-query'
import { useDebounce } from 'ahooks'
import { memo, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { InfiniteScrollSentinel } from '@/app/components/base/infinite-scroll-sentinel'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { consoleQuery } from '@/service/console'
import { getAvatarInitial } from '@/utils/avatar'
import { DEFAULT_ACCESS_POLICY_ID } from './constants'

const MEMBER_PICKER_PAGE_SIZE = 20

type AddAccessSubjectMenuProps = {
  disabled?: boolean
  existingAccountIds?: string[]
  updatingAccountId: string | null
  onAddAccessSubject: (accountId: string, accessPolicyIds: string[]) => void
}

type AddAccessSubjectMenuContentProps = {
  searchText: string
  existingAccountIds: string[]
  updatingAccountId: string | null
  onAddAccessSubject: (accountId: string, accessPolicyIds: string[]) => void
}

// Mounted only while the menu is open, so the member list loads on demand.
function AddAccessSubjectMenuContent({
  searchText,
  existingAccountIds,
  updatingAccountId,
  onAddAccessSubject,
}: AddAccessSubjectMenuContentProps) {
  const { t } = useTranslation(['common', 'permission'])
  const listRef = useRef<HTMLDivElement>(null)
  const keyword = useDebounce(searchText.trim(), { wait: 300 })
  const membersQuery = useInfiniteQuery(
    consoleQuery.workspaces.current.members.paginated.get.infiniteOptions({
      input: (page: number) => ({
        query: {
          page,
          limit: MEMBER_PICKER_PAGE_SIZE,
          include_roles: false,
          ...(keyword ? { keyword } : {}),
        },
      }),
      initialPageParam: 1,
      getNextPageParam: (lastPage) => (lastPage.has_more ? lastPage.page + 1 : undefined),
    }),
  )
  const existingAccountIdSet = new Set(existingAccountIds)
  const members = useMemo(() => {
    const seen = new Set<string>()
    const result = []
    for (const page of membersQuery.data?.pages ?? []) {
      for (const member of page.data) {
        if (seen.has(member.id)) continue
        seen.add(member.id)
        result.push(member)
      }
    }
    return result
  }, [membersQuery.data])
  const isLoading = membersQuery.isPending
  const showLoadError = membersQuery.isError && members.length === 0

  const addLabel = t(($) => $['operation.add'], { ns: 'common' })
  const addedLabel = t(($) => $['operation.added'], { ns: 'common' })

  return (
    <>
      <MenuInputGroup>
        <span
          aria-hidden="true"
          className="i-ri-search-line size-4 shrink-0 text-components-input-text-placeholder"
        />
        <MenuInput
          aria-label={t(($) => $['operation.search'], { ns: 'common' })}
          placeholder={t(($) => $['placeholder.search'], { ns: 'common' })}
        />
      </MenuInputGroup>
      {showLoadError && (
        <div
          role="alert"
          className="px-3 py-6 text-center system-sm-regular text-text-destructive-secondary"
        >
          {t(($) => $['dynamicSelect.error'], { ns: 'common' })}
        </div>
      )}
      {isLoading && <LoadingPlaceholder className="h-20 p-1" />}
      {!isLoading && !showLoadError && members.length === 0 && (
        <div role="status" className="px-3 py-2 system-sm-regular text-text-tertiary">
          {t(($) => $['accessRule.noAvailableMembers'], { ns: 'permission' })}
        </div>
      )}
      {/* ARIA requires a `menu` that has no items yet because they are loading to be marked busy. */}
      <MenuList ref={listRef} aria-busy={isLoading || undefined}>
        {members.map((member) => {
          const isAdded = existingAccountIdSet.has(member.id)
          const isUpdating = updatingAccountId === member.id
          const memberName = member.name || member.email

          return (
            <MenuItem
              key={member.id}
              // Keyboard typeahead matches the name and email, not the row's action text.
              label={`${member.name || ''} ${member.email || ''}`}
              disabled={isAdded || updatingAccountId !== null}
              closeOnClick={false}
              // Only an added member reads as spent; a pending add blocks the others without dimming them.
              className={cn(
                'h-auto min-h-10 gap-2 py-1 ps-2 pe-3',
                isAdded ? 'data-disabled:opacity-50' : 'data-disabled:opacity-100',
              )}
              onClick={() => onAddAccessSubject(member.id, [DEFAULT_ACCESS_POLICY_ID])}
            >
              <Avatar size="sm" aria-hidden="true">
                <AvatarFallback className="bg-components-icon-bg-blue-solid">
                  {getAvatarInitial(memberName)}
                </AvatarFallback>
                <AvatarImage src={(member.avatar_url ?? member.avatar) || undefined} alt="" />
              </Avatar>
              <span className="min-w-0 flex-1">
                <span
                  className="block truncate system-sm-medium text-text-secondary"
                  title={memberName}
                >
                  {memberName}
                </span>
                <span
                  className="block truncate system-xs-regular text-text-tertiary"
                  title={member.email}
                >
                  {member.email}
                </span>
              </span>
              {isAdded ? (
                <span className="shrink-0 system-xs-regular text-text-tertiary">{addedLabel}</span>
              ) : isUpdating ? (
                <span className="i-ri-loader-2-line size-3.5 shrink-0 animate-spin" aria-hidden />
              ) : (
                <span className="shrink-0 system-xs-medium text-text-accent">{`+ ${addLabel}`}</span>
              )}
            </MenuItem>
          )
        })}
        {membersQuery.hasNextPage && (
          <InfiniteScrollSentinel
            scrollContainerRef={listRef}
            preloadDistance={100}
            canLoadMore={!membersQuery.isFetching && !membersQuery.isError}
            onLoadMore={() => void membersQuery.fetchNextPage({ cancelRefetch: false })}
          />
        )}
      </MenuList>
    </>
  )
}

function AddAccessSubjectMenu({
  disabled = false,
  existingAccountIds,
  updatingAccountId,
  onAddAccessSubject,
}: AddAccessSubjectMenuProps) {
  const { t } = useTranslation(['common', 'permission'])
  const [searchText, setSearchText] = useState('')
  const isLoadingExisting = existingAccountIds === undefined

  return (
    <MenuFilterProvider filter={null} value={searchText} onValueChange={setSearchText}>
      <Menu
        onOpenChange={(open) => {
          if (!open) setSearchText('')
        }}
      >
        <MenuTrigger
          disabled={disabled}
          render={
            <Button
              variant="primary"
              size="medium"
              disabled={disabled}
              loading={!disabled && isLoadingExisting}
            />
          }
        >
          <span className="i-ri-add-line size-3.5" aria-hidden />
          <span>{t(($) => $['operation.add'], { ns: 'common' })}</span>
        </MenuTrigger>
        <MenuContent
          sideOffset={8}
          aria-label={t(($) => $['accessRule.addMembersTitle'], { ns: 'permission' })}
          className="w-86 max-w-[calc(100vw-32px)]"
        >
          {existingAccountIds !== undefined && (
            <AddAccessSubjectMenuContent
              searchText={searchText}
              existingAccountIds={existingAccountIds}
              updatingAccountId={updatingAccountId}
              onAddAccessSubject={onAddAccessSubject}
            />
          )}
        </MenuContent>
      </Menu>
    </MenuFilterProvider>
  )
}

export default memo(AddAccessSubjectMenu)
