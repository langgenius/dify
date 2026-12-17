'use client'

import type { TenantListItemResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import { cn } from '@langgenius/dify-ui/cn'
import { Collapsible, CollapsiblePanel, CollapsibleTrigger } from '@langgenius/dify-ui/collapsible'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import {
  Menu,
  MenuContent,
  MenuRadioGroup,
  MenuRadioItem,
  MenuRadioItemIndicator,
  MenuTrigger,
} from '@langgenius/dify-ui/menu'
import { useEffect, useId, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { SearchInput } from '@/app/components/base/search-input'
import { WorkspaceAvatar } from '@/app/components/base/workspace-avatar'
import { WorkspaceMenuItemContent } from './workspace-menu-content'

const workspaceSwitchActionIconWrapClassName = 'flex size-5 shrink-0 items-center justify-center'
const workspaceSwitchActionIconClassName = 'size-3.5 shrink-0'
const workspaceSwitchListClassName = 'max-h-[240px] overflow-y-auto overscroll-contain scroll-py-1'
type WorkspaceSort = 'lastOpened' | 'createdAt'

const getWorkspaceName = (workspace: TenantListItemResponse) => workspace.name || workspace.id
const getWorkspaceCreatedAt = (workspace: TenantListItemResponse) => workspace.created_at ?? 0
const getWorkspaceLastOpenedAt = (workspace: TenantListItemResponse) =>
  workspace.last_opened_at ?? 0

function WorkspaceSwitchControls({
  disabled,
  labelId,
  searchText,
  sort,
  onSearchTextChange,
  onSortChange,
}: {
  disabled: boolean
  labelId: string
  searchText: string
  sort: WorkspaceSort
  onSearchTextChange: (value: string) => void
  onSortChange: (value: WorkspaceSort) => void
}) {
  const { t } = useTranslation(['common', 'navigation'])
  const [searchOpen, setSearchOpen] = useState(false)
  const searchInputRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    if (searchOpen) searchInputRef.current?.focus()
  }, [searchOpen])

  const sortMenuLabel = t(($) => $['mainNav.workspace.sort.openMenu'], {
    ns: 'navigation',
  })
  const sortOptions: Array<{ value: WorkspaceSort; label: string }> = [
    {
      value: 'lastOpened',
      label: t(($) => $['mainNav.workspace.sort.lastOpened'], {
        ns: 'navigation',
      }),
    },
    {
      value: 'createdAt',
      label: t(($) => $['mainNav.workspace.sort.createdTime'], {
        ns: 'navigation',
      }),
    },
  ]

  return (
    <Collapsible open={searchOpen} onOpenChange={setSearchOpen}>
      <div className="flex items-start gap-0.5 py-1 ps-3 pe-2">
        <div className="flex min-w-0 flex-1 items-center justify-center py-1">
          <span
            id={labelId}
            className="min-w-0 flex-1 truncate system-xs-medium-uppercase text-text-tertiary"
          >
            {t(($) => $['userProfile.workspace'], { ns: 'common' })}
          </span>
        </div>
        <Menu>
          <MenuTrigger
            disabled={disabled}
            className="data-popup-open:bg-state-base-hover data-popup-open:text-text-secondary"
            render={
              <IconButton aria-label={sortMenuLabel}>
                <span aria-hidden className={workspaceSwitchActionIconWrapClassName}>
                  <span className={cn('i-ri-sort-desc', workspaceSwitchActionIconClassName)} />
                </span>
              </IconButton>
            }
          />
          <MenuContent
            align="end"
            className="w-40 bg-components-panel-bg-blur! backdrop-blur-[5px]"
          >
            <MenuRadioGroup<WorkspaceSort> value={sort} onValueChange={onSortChange}>
              {sortOptions.map((option) => (
                <MenuRadioItem<WorkspaceSort>
                  key={option.value}
                  value={option.value}
                  className="h-8 gap-1 px-2 py-1"
                >
                  <span className="flex size-4 shrink-0 items-center justify-center">
                    <MenuRadioItemIndicator className="ms-0" />
                  </span>
                  <span className="min-w-0 flex-1 truncate px-1 system-md-regular text-text-secondary">
                    {option.label}
                  </span>
                </MenuRadioItem>
              ))}
            </MenuRadioGroup>
          </MenuContent>
        </Menu>
        <CollapsibleTrigger
          disabled={disabled}
          className="text-text-secondary data-panel-open:bg-state-base-hover"
          render={
            <IconButton aria-label={t(($) => $['operation.search'], { ns: 'common' })}>
              <span aria-hidden className={workspaceSwitchActionIconWrapClassName}>
                <span className={cn('i-ri-search-line', workspaceSwitchActionIconClassName)} />
              </span>
            </IconButton>
          }
        />
      </div>
      <CollapsiblePanel>
        <div className="px-2 pt-0.5 pb-2">
          <SearchInput
            ref={searchInputRef}
            value={searchText}
            onValueChange={onSearchTextChange}
            placeholder={t(($) => $['mainNav.workspace.searchPlaceholder'], { ns: 'navigation' })}
          />
        </div>
      </CollapsiblePanel>
    </Collapsible>
  )
}

type WorkspaceSwitcherProps = {
  workspaces?: TenantListItemResponse[]
  isPending: boolean
  onSwitchWorkspace: (workspaceId: string) => void
}

export function WorkspaceSwitcher({
  workspaces,
  isPending,
  onSwitchWorkspace,
}: WorkspaceSwitcherProps) {
  const { t } = useTranslation(['common', 'navigation', 'billing'])
  const workspaceListLabelId = useId()
  const [workspaceSearchText, setWorkspaceSearchText] = useState('')
  const [workspaceSort, setWorkspaceSort] = useState<WorkspaceSort>('lastOpened')
  const displayedWorkspaces = useMemo(() => {
    const normalizedSearchText = workspaceSearchText.trim().toLowerCase()
    const filteredWorkspaces = normalizedSearchText
      ? (workspaces?.filter((workspace) =>
          getWorkspaceName(workspace).toLowerCase().includes(normalizedSearchText),
        ) ?? [])
      : [...(workspaces ?? [])]

    if (workspaceSort === 'createdAt')
      return filteredWorkspaces.sort((a, b) => getWorkspaceCreatedAt(b) - getWorkspaceCreatedAt(a))

    return filteredWorkspaces.sort((a, b) => {
      return (
        getWorkspaceLastOpenedAt(b) - getWorkspaceLastOpenedAt(a) ||
        getWorkspaceCreatedAt(b) - getWorkspaceCreatedAt(a)
      )
    })
  }, [workspaceSearchText, workspaceSort, workspaces])

  if (!isPending && !workspaces) return null

  return (
    <div className="p-1 pb-2">
      <WorkspaceSwitchControls
        disabled={isPending}
        labelId={workspaceListLabelId}
        searchText={workspaceSearchText}
        sort={workspaceSort}
        onSearchTextChange={setWorkspaceSearchText}
        onSortChange={setWorkspaceSort}
      />
      <div aria-busy={isPending} className={workspaceSwitchListClassName}>
        {isPending ? (
          <div
            role="status"
            aria-label={t(($) => $.loading, { ns: 'common' })}
            className="flex h-8 items-center justify-center"
          >
            <span
              aria-hidden
              className="i-ri-loader-2-line size-4 animate-spin text-text-tertiary motion-reduce:animate-none"
            />
          </div>
        ) : displayedWorkspaces.length === 0 ? (
          <div
            role="status"
            className="flex h-8 items-center px-3 system-xs-regular text-text-tertiary"
          >
            {t(($) => $['mainNav.workspace.noResults'], {
              ns: 'navigation',
            })}
          </div>
        ) : (
          <ul aria-labelledby={workspaceListLabelId}>
            {displayedWorkspaces.map((workspace) => {
              const workspaceName = getWorkspaceName(workspace)
              const disabled = workspace.member_status === 'disabled'

              return (
                <li key={workspace.id}>
                  <button
                    type="button"
                    disabled={disabled}
                    aria-current={workspace.current ? 'true' : undefined}
                    title={workspaceName}
                    className="group flex h-8 w-full items-center gap-2 rounded-lg px-3 py-1 text-start outline-hidden not-disabled:hover:bg-state-base-hover focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-state-accent-solid focus-visible:outline-solid disabled:opacity-60"
                    onClick={() => {
                      onSwitchWorkspace(workspace.id)
                    }}
                  >
                    <WorkspaceMenuItemContent
                      icon={<WorkspaceAvatar name={workspaceName} size="xs" />}
                      label={workspaceName}
                      trailingClassName={disabled ? 'w-auto' : 'hidden group-aria-current:flex'}
                      trailing={
                        disabled ? (
                          <span className="system-xs-regular text-text-tertiary">
                            {t(($) => $['plansCommon.unavailable'], { ns: 'billing' })}
                          </span>
                        ) : (
                          <span aria-hidden className="i-ri-check-line size-4 text-text-accent" />
                        )
                      }
                    />
                  </button>
                </li>
              )
            })}
          </ul>
        )}
      </div>
    </div>
  )
}
