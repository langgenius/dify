'use client'

import type {
  AgentSkillBindingItemResponse,
  SkillResponse,
} from '@dify/contracts/api/console/workspaces/types.gen'
import type { UIEvent } from 'react'
import type { AgentOrchestrateAddActionOptions } from '../add-actions-context'
import type { AgentSkill } from '@/features/agent-v2/agent-composer/form-state'
import { Badge } from '@langgenius/dify-ui/badge'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { createDialogHandle, Dialog } from '@langgenius/dify-ui/dialog'
import { InputGroup, InputGroupAddon, InputGroupInput } from '@langgenius/dify-ui/input-group'
import {
  Menu,
  MenuContent,
  MenuItem,
  MenuLinkItem,
  MenuSeparator,
  MenuTrigger,
} from '@langgenius/dify-ui/menu'
import {
  createPopoverHandle,
  Popover,
  PopoverContent,
  PopoverTrigger,
} from '@langgenius/dify-ui/popover'
import { SkeletonText } from '@langgenius/dify-ui/skeleton'
import { keepPreviousData, useInfiniteQuery, useMutation, useQuery } from '@tanstack/react-query'
import { noop } from 'es-toolkit/function'
import { useDebouncedValue } from 'foxact/use-debounced-value'
import { useAtomValue, useSetAtom } from 'jotai'
import { useCallback, useId, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { SearchInputClear } from '@/app/components/base/search-input'
import { useSearchInput } from '@/app/components/base/search-input/use-search-input'
import { toast } from '@/app/notifications'
import {
  agentComposerSkillsAtom,
  removeAgentSkillAtom,
  upsertAgentSkillAtom,
} from '@/features/agent-v2/agent-composer/store-modules/skills'
import { getSkillErrorCode, getSkillErrorDetailString } from '@/features/skills/error'
import { TagFilter } from '@/features/tag-management/tag-filter'
import Link from '@/next/link'
import { consoleQuery } from '@/service/console'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { useRegisterAgentOrchestrateAddAction } from '../add-actions-context'
import { ConfigureSectionEmpty } from '../common/empty'
import { ConfigureSection } from '../common/section'
import { AgentConfigureTipContent } from '../common/tip-content'
import { useAgentConfigApiContext, useAgentConfigSkills } from '../config-context'
import { useAgentOrchestrateReadOnly } from '../read-only-context'
import { AgentSkillItem, AgentSkillPreviewDialogContent } from './item'
import { AgentSkillUploadDialog } from './upload-dialog'

const WORKSPACE_SKILLS_PAGE_SIZE = 20
const MAX_AGENT_LIBRARY_SKILLS = 20

function AgentSkillAddMenuItem({
  badge,
  description,
  disabled,
  iconClassName,
  label,
  onClick,
}: {
  badge?: string
  description: string
  disabled?: boolean
  iconClassName: string
  label: string
  onClick: () => void
}) {
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={onClick}
      className="flex w-full min-w-0 items-start gap-3 rounded-lg px-2 py-2 text-start outline-hidden hover:not-disabled:bg-state-base-hover focus-visible:bg-state-base-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid disabled:cursor-not-allowed disabled:opacity-50"
    >
      <span
        aria-hidden
        className={cn('mt-0.5 size-4 shrink-0 text-text-secondary', iconClassName)}
      />
      <span className="flex min-w-0 flex-1 flex-col gap-0.5">
        <span className="flex min-w-0 items-center gap-2">
          <span className="truncate system-sm-medium text-text-secondary">{label}</span>
          {badge && <Badge>{badge}</Badge>}
        </span>
        <span className="line-clamp-2 system-xs-regular text-text-tertiary">{description}</span>
      </span>
    </button>
  )
}

function WorkspaceSkillIcon() {
  return (
    <span className="flex size-6 shrink-0 items-center justify-center rounded-md border-[0.5px] border-effects-icon-border bg-background-default-dodge p-1 backdrop-blur-xs">
      <span
        aria-hidden
        className="i-custom-vender-agent-v2-building-blocks size-4 text-text-secondary"
      />
    </span>
  )
}

function WorkspaceSkillRow({
  unavailable,
  isAdded,
  isPending,
  onSelect,
  onPreview,
  selected,
  skill,
}: {
  unavailable: boolean
  isAdded: boolean
  isPending: boolean
  onSelect: (skill: SkillResponse) => void
  onPreview: (skill: SkillResponse) => void
  selected: boolean
  skill: SkillResponse
}) {
  const { t } = useTranslation(['agentV2'])
  const cannotAdd = unavailable || isAdded || isPending

  return (
    <button
      type="button"
      aria-disabled={cannotAdd}
      onClick={() => {
        onPreview(skill)
        if (!cannotAdd) onSelect(skill)
      }}
      onFocus={() => onPreview(skill)}
      onMouseEnter={() => onPreview(skill)}
      className={cn(
        'flex h-8 w-full min-w-0 items-center gap-1 rounded-lg ps-3 pe-2.5 text-start outline-hidden hover:bg-state-base-hover focus-visible:bg-state-base-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
        selected && 'bg-state-base-hover',
        isPending && 'cursor-wait opacity-60',
      )}
    >
      <WorkspaceSkillIcon />
      <span className="w-0 min-w-0 flex-1 truncate system-sm-medium text-text-secondary">
        {skill.display_name}
      </span>
      {isAdded && (
        <span className="shrink-0 system-xs-medium text-text-tertiary">
          {t(($) => $['agentDetail.configure.skills.workspaceSelector.added'])}
        </span>
      )}
      {!isAdded && unavailable && (
        <span className="shrink-0 system-xs-medium text-text-tertiary">
          {t(($) => $['agentDetail.configure.skills.workspaceSelector.draft'])}
        </span>
      )}
    </button>
  )
}

function WorkspaceSkillRowsSkeleton({ count }: { count: number }) {
  const { t } = useTranslation(['common'])

  return (
    <div role="status" aria-label={t(($) => $.loading)}>
      {Array.from({ length: count }, (_, index) => (
        <div key={index} className="flex h-8 w-full items-center gap-1 ps-3 pe-2.5">
          <WorkspaceSkillIcon />
          <SkeletonText className="w-1/2 system-sm-medium" />
        </div>
      ))}
    </div>
  )
}

function WorkspaceSkillPreview({ skill }: { skill?: SkillResponse }) {
  const { t } = useTranslation(['agentV2'])

  if (!skill) {
    return (
      <div className="flex min-h-32 items-center justify-center px-6 text-center system-xs-regular text-text-tertiary">
        {t(($) => $['agentDetail.configure.skills.workspaceSelector.empty'])}
      </div>
    )
  }

  return (
    <div className="flex max-h-107 flex-col gap-2 overflow-y-auto px-3 pt-3 pb-4">
      <div className="flex min-w-0 flex-col items-start gap-1">
        <WorkspaceSkillIcon />
        <div className="min-w-0 flex-1">
          <div className="truncate system-md-medium text-text-primary">{skill.display_name}</div>
          <div className="truncate system-xs-regular text-text-tertiary">{skill.name}</div>
        </div>
      </div>
      {!!skill.tags?.length && (
        <div className="flex flex-wrap gap-1">
          {skill.tags.slice(0, 5).map((tag) => (
            <Badge key={tag}>{tag}</Badge>
          ))}
        </div>
      )}
      <p className="system-xs-regular text-text-secondary">{skill.description}</p>
      {(skill.updated_by_name || skill.created_by_name) && (
        <div className="mt-auto system-xs-regular text-text-tertiary">
          {skill.updated_by_name || skill.created_by_name}
        </div>
      )}
    </div>
  )
}

function WorkspaceSkillSelector({
  boundSkillIds,
  isBindingPending,
  onSelect,
}: {
  boundSkillIds: string[]
  isBindingPending: boolean
  onSelect: (skill: SkillResponse) => void
}) {
  const { t } = useTranslation(['agentV2'])
  const { t: tCommon } = useTranslation(['common'])
  const [keyword, setKeyword] = useState('')
  const {
    inputProps: searchInputProps,
    canClear: canClearSearch,
    clearProps: searchClearProps,
  } = useSearchInput({ value: keyword, onValueChange: setKeyword })
  const [selectedTagIds, setSelectedTagIds] = useState<string[]>([])
  const [previewSkillId, setPreviewSkillId] = useState<string | undefined>(undefined)
  const selectorRef = useRef<HTMLDivElement>(null)
  const debouncedKeyword = useDebouncedValue(keyword.trim(), 300)
  const { data: tagList = [] } = useQuery(
    consoleQuery.tags.get.queryOptions({
      input: {
        query: {
          type: 'skill',
        },
      },
    }),
  )
  const tagNameById = useMemo(() => new Map(tagList.map((tag) => [tag.id, tag.name])), [tagList])
  const selectedTagNames = useMemo(
    () => selectedTagIds.flatMap((tagId) => tagNameById.get(tagId) ?? []),
    [selectedTagIds, tagNameById],
  )
  const skillsQuery = useInfiniteQuery({
    ...consoleQuery.workspaces.current.skills.get.infiniteOptions({
      input: (pageParam) => ({
        query: {
          limit: WORKSPACE_SKILLS_PAGE_SIZE,
          page: Number(pageParam),
          ...(debouncedKeyword ? { keyword: debouncedKeyword } : {}),
          ...(selectedTagNames.length ? { tag: selectedTagNames } : {}),
        },
      }),
      getNextPageParam: (lastPage) => (lastPage.has_more ? (lastPage.page ?? 1) + 1 : undefined),
      initialPageParam: 1,
      placeholderData: keepPreviousData,
    }),
  })
  const boundSkillIdSet = useMemo(() => new Set(boundSkillIds), [boundSkillIds])
  const skills =
    skillsQuery.data?.pages
      .flatMap((page) => page.data ?? [])
      .filter((skill) => Boolean(skill.latest_published_version_id)) ?? []
  const previewSkill = skills.find((skill) => skill.id === previewSkillId) ?? skills[0]
  const hasNextPage = skillsQuery.hasNextPage ?? false
  const isFetchingNextPage = skillsQuery.isFetchingNextPage
  const fetchNextPage = skillsQuery.fetchNextPage

  const handleListScroll = useCallback(
    (event: UIEvent<HTMLDivElement>) => {
      const target = event.currentTarget
      const scrollBottom = target.scrollHeight - target.scrollTop - target.clientHeight
      if (scrollBottom < 80 && hasNextPage && !isFetchingNextPage) void fetchNextPage()
    },
    [fetchNextPage, hasNextPage, isFetchingNextPage],
  )

  return (
    <div ref={selectorRef} className="relative h-130 w-[320px]">
      <div className="flex h-full w-full flex-col overflow-hidden rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg shadow-lg backdrop-blur-[5px]">
        <div className="border-b border-divider-subtle p-2">
          <InputGroup>
            <InputGroupInput
              {...searchInputProps}
              name="query"
              autoComplete="off"
              enterKeyHint="search"
              aria-label={tCommon(($) => $['operation.search'])}
              placeholder={t(($) => $['agentDetail.configure.skills.workspaceSelector.search'])}
            />
            <InputGroupAddon>
              <span
                className="i-ri-search-line size-4 text-components-input-text-placeholder"
                aria-hidden="true"
              />
            </InputGroupAddon>
            <InputGroupAddon align="inline-end" className="gap-1">
              {canClearSearch && (
                <SearchInputClear
                  {...searchClearProps}
                  aria-label={tCommon(($) => $['operation.clear'])}
                />
              )}
              <TagFilter
                iconOnly
                type="skill"
                value={selectedTagIds}
                onChange={setSelectedTagIds}
                portalProps={{ container: selectorRef }}
                showTagManagement={false}
                triggerClassName="bg-transparent hover:bg-state-base-hover focus-visible:bg-state-base-hover data-popup-open:bg-state-base-hover"
              />
            </InputGroupAddon>
          </InputGroup>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto p-1" onScroll={handleListScroll}>
          {skillsQuery.isPending && <WorkspaceSkillRowsSkeleton count={6} />}
          {!skillsQuery.isPending && skills.length === 0 && (
            <div className="flex h-full items-center justify-center px-4 text-center system-xs-regular text-text-tertiary">
              {t(($) => $['agentDetail.configure.skills.workspaceSelector.empty'])}
            </div>
          )}
          {!skillsQuery.isPending &&
            skills.map((skill) => (
              <WorkspaceSkillRow
                key={skill.id}
                unavailable={!skill.latest_published_version_id}
                isAdded={boundSkillIdSet.has(skill.id)}
                isPending={isBindingPending}
                selected={previewSkill?.id === skill.id}
                skill={skill}
                onPreview={(skill) => setPreviewSkillId(skill.id)}
                onSelect={onSelect}
              />
            ))}
          {skillsQuery.isFetchingNextPage && <WorkspaceSkillRowsSkeleton count={2} />}
        </div>
        <Link
          href="/skills"
          className="flex h-8 items-center gap-0.5 border-t border-divider-subtle px-4 system-xs-medium text-text-tertiary outline-hidden hover:bg-state-base-hover hover:text-text-secondary focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
        >
          <span>{t(($) => $['agentDetail.configure.skills.workspaceSelector.manage'])}</span>
          <span aria-hidden className="i-ri-arrow-right-up-line size-3" />
        </Link>
      </div>
      <div className="absolute -inset-s-61 top-13 w-60 overflow-hidden rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg-blur shadow-lg backdrop-blur-[5px]">
        <WorkspaceSkillPreview skill={previewSkill} />
      </div>
    </div>
  )
}

function WorkspaceAgentSkillItem({
  canRemove,
  skill,
  onRemove,
}: {
  canRemove: boolean
  skill: AgentSkillBindingItemResponse
  onRemove: (skillId: string) => void
}) {
  const { t } = useTranslation(['agentV2'])
  const readOnly = useAgentOrchestrateReadOnly()
  const [isRemoveHighlighted, setIsRemoveHighlighted] = useState(false)
  const displayName = skill.display_name || skill.name

  return (
    <div
      data-workspace-skill-row
      className={cn(
        'group relative h-8 overflow-hidden rounded-lg border-[0.5px] border-components-panel-border bg-components-panel-on-panel-item-bg shadow-xs shadow-shadow-shadow-3 hover:bg-components-panel-on-panel-item-bg-hover hover:shadow-sm',
        isRemoveHighlighted &&
          'border-state-destructive-border! bg-state-destructive-hover! shadow-xs!',
      )}
    >
      <Link
        href={`/skills/${skill.id}`}
        target="_blank"
        rel="noreferrer"
        className="flex h-full w-full min-w-0 items-center gap-1 rounded-lg px-2 py-1 text-start outline-hidden select-none focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
      >
        <span
          aria-hidden
          className="i-custom-vender-agent-v2-building-blocks size-4 shrink-0 text-text-secondary"
        />
        <span className="flex w-0 min-w-0 flex-1 items-center gap-1">
          <span className="min-w-0 truncate system-sm-medium text-text-secondary">
            {displayName}
          </span>
          <span
            aria-hidden
            className="i-ri-arrow-right-up-line size-3.5 shrink-0 text-text-quaternary opacity-0 group-focus-within:opacity-100 group-hover:opacity-100"
          />
        </span>
        <span
          className={cn(
            'shrink-0 system-xs-regular text-text-tertiary',
            !readOnly && 'group-focus-within:opacity-0 group-hover:opacity-0',
            'group-has-data-popup-open:opacity-0',
          )}
        >
          {skill.name}
        </span>
      </Link>
      <Menu
        modal={false}
        onOpenChange={(open) => {
          if (!open) setIsRemoveHighlighted(false)
        }}
      >
        <MenuTrigger
          aria-label={t(($) => $['agentDetail.configure.skills.moreActions'], {
            name: displayName,
          })}
          className={cn(
            'pointer-events-none absolute inset-e-1 top-1/2 flex size-6 -translate-y-1/2 items-center justify-center rounded-md text-text-tertiary opacity-0 group-focus-within:pointer-events-auto group-focus-within:opacity-100 group-hover:pointer-events-auto group-hover:opacity-100 hover:bg-state-base-hover hover:text-text-secondary data-popup-open:pointer-events-auto data-popup-open:bg-state-base-hover data-popup-open:text-text-secondary data-popup-open:opacity-100',
            isRemoveHighlighted && 'text-text-destructive!',
          )}
          onClick={(event) => event.stopPropagation()}
        >
          <span aria-hidden className="i-ri-more-fill size-4" />
        </MenuTrigger>
        <MenuContent align="end" className="w-48">
          <MenuLinkItem
            className="gap-2"
            render={<Link href={`/skills/${skill.id}`} target="_blank" rel="noreferrer" />}
          >
            <span
              aria-hidden
              className="i-ri-arrow-right-up-line size-4 shrink-0 text-text-tertiary"
            />
            <span>{t(($) => $['agentDetail.configure.skills.openInLibrary'])}</span>
          </MenuLinkItem>
          {canRemove && (
            <>
              <MenuSeparator />
              <MenuItem
                data-workspace-skill-remove-action
                className="group gap-2 data-highlighted:bg-state-destructive-hover data-highlighted:text-text-destructive"
                onClick={() => onRemove(skill.id)}
                onFocus={() => setIsRemoveHighlighted(true)}
                onBlur={() => setIsRemoveHighlighted(false)}
                onMouseEnter={() => setIsRemoveHighlighted(true)}
                onMouseLeave={() => setIsRemoveHighlighted(false)}
              >
                <span
                  aria-hidden
                  className="i-ri-delete-bin-line size-4 shrink-0 text-text-tertiary group-data-highlighted:text-text-destructive"
                />
                <span>{t(($) => $['agentDetail.configure.skills.removeAction'])}</span>
              </MenuItem>
            </>
          )}
        </MenuContent>
      </Menu>
    </div>
  )
}

type AgentSkillAddMenuView = 'menu' | 'workspace-selector'

function AgentSkillAddPopoverPanel({
  boundSkillIds,
  enableSkill,
  getInitialView,
  isBindingPending,
  onOpenUpload,
  onSelectWorkspaceSkill,
}: {
  boundSkillIds: string[]
  enableSkill: boolean
  getInitialView: () => AgentSkillAddMenuView
  isBindingPending: boolean
  onOpenUpload: () => void
  onSelectWorkspaceSkill: (skill: SkillResponse) => void
}) {
  const { t } = useTranslation(['agentV2'])
  const [view, setView] = useState<AgentSkillAddMenuView>(getInitialView)

  if (view === 'menu') {
    return (
      <div className="w-70 rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg-blur p-1 shadow-lg backdrop-blur-[5px]">
        {enableSkill && (
          <AgentSkillAddMenuItem
            iconClassName="i-custom-vender-agent-v2-building-blocks"
            label={t(($) => $['agentDetail.configure.skills.addMenu.workspace.label'])}
            description={t(($) => $['agentDetail.configure.skills.addMenu.workspace.description'])}
            onClick={() => setView('workspace-selector')}
          />
        )}
        <AgentSkillAddMenuItem
          badge={t(($) => $['agentDetail.configure.skills.addMenu.upload.badge'])}
          iconClassName="i-ri-upload-cloud-2-line"
          label={t(($) => $['agentDetail.configure.skills.addMenu.upload.label'])}
          description={t(($) => $['agentDetail.configure.skills.addMenu.upload.description'])}
          onClick={onOpenUpload}
        />
      </div>
    )
  }

  if (!enableSkill) return null

  return (
    <div className="w-[320px]">
      <WorkspaceSkillSelector
        boundSkillIds={boundSkillIds}
        isBindingPending={isBindingPending}
        onSelect={onSelectWorkspaceSkill}
      />
    </div>
  )
}

export function AgentSkills() {
  const { t } = useTranslation(['agentV2'])
  const { t: tSkill } = useTranslation(['skill'])
  const { t: tCommon } = useTranslation(['common'])
  const describeRequestError = useRequestErrorDescriber()

  const skillsListId = 'agent-configure-skills-list'
  const addTriggerId = useId()
  const readOnly = useAgentOrchestrateReadOnly()
  const [addMenuPopover] = useState(() => createPopoverHandle<AgentSkillAddMenuView>())
  const [uploadDialog] = useState(() => createDialogHandle())
  const [previewDialog] = useState(() => createDialogHandle<AgentSkill>())
  const pendingAddMenuViewRef = useRef<AgentSkillAddMenuView>('menu')
  const promptAddCallbackRef = useRef<AgentOrchestrateAddActionOptions['onAdded']>(undefined)
  const apiContext = useAgentConfigApiContext()
  const { data: enableSkill } = useQuery(
    consoleQuery.features.get.queryOptions({
      select: (features) => features.enable_skill,
    }),
  )
  const skills = useAtomValue(agentComposerSkillsAtom)
  const upsertAgentSkill = useSetAtom(upsertAgentSkillAtom)
  const removeAgentSkill = useSetAtom(removeAgentSkillAtom)
  const { mutate: deleteAgentSkill } = useMutation(
    consoleQuery.agent.byAgentId.config.skills.byName.delete.mutationOptions(),
  )
  const { mutate: deleteAppSkill } = useMutation(
    consoleQuery.apps.byAppId.agent.config.skills.byName.delete.mutationOptions(),
  )
  const agentSkillBindingsQueryOptions =
    consoleQuery.workspaces.current.agents.byAgentId.skills.get.queryOptions({
      input: {
        params: {
          agent_id: apiContext.agentId,
        },
      },
    })
  const agentSkillBindingsQuery = useQuery({
    ...agentSkillBindingsQueryOptions,
    enabled: enableSkill === true,
  })
  const hasLoadedAgentSkillBindings = agentSkillBindingsQuery.data !== undefined
  const { isPending: isReplacingAgentSkillBindings, mutate: replaceAgentSkillBindings } =
    useMutation(
      consoleQuery.workspaces.current.agents.byAgentId.skills.put.mutationOptions({
        meta: { errorToast: false },
      }),
    )
  const workspaceSkills = agentSkillBindingsQuery.data?.data ?? []
  const boundSkillIds =
    agentSkillBindingsQuery.data?.skill_ids ?? workspaceSkills.map((skill) => skill.id)
  const hasSkills = skills.length > 0 || workspaceSkills.length > 0
  const replaceWorkspaceSkillBindings = useCallback(
    (skillIds: string[], onSuccess?: () => void) => {
      if (readOnly || !hasLoadedAgentSkillBindings) return

      replaceAgentSkillBindings(
        {
          params: {
            agent_id: apiContext.agentId,
          },
          body: {
            skill_ids: skillIds,
          },
        },
        {
          onError: (error) => {
            const errorCode = getSkillErrorCode(error)
            if (errorCode === 'too_many_agent_skills') {
              toast.error(
                t(($) => $['agentDetail.configure.skills.workspaceSelector.limitReached']),
              )
              return
            }
            if (errorCode === 'skill_name_conflict') {
              toast.error(
                tSkill(($) => $['skillManagement.errors.nameConflict'], {
                  name: getSkillErrorDetailString(error, 'name') ?? '',
                }),
              )
              return
            }
            toast.error(
              describeRequestError(
                error,
                t(($) => $['agentDetail.configure.skills.workspaceSelector.saveFailed']),
              ),
            )
          },
          onSuccess: () => {
            onSuccess?.()
          },
        },
      )
    },
    [
      apiContext.agentId,
      describeRequestError,
      hasLoadedAgentSkillBindings,
      readOnly,
      replaceAgentSkillBindings,
      t,
      tSkill,
    ],
  )

  const handlePromptAdd = useCallback(
    (options?: AgentOrchestrateAddActionOptions) => {
      promptAddCallbackRef.current = options?.onAdded
      if (options?.skillSource === 'library' && enableSkill) {
        pendingAddMenuViewRef.current = 'workspace-selector'
        addMenuPopover.open(addTriggerId)
        return
      }

      if (options?.skillSource === 'upload') {
        uploadDialog.open(null)
        return
      }

      pendingAddMenuViewRef.current = 'menu'
      addMenuPopover.open(addTriggerId)
    },
    [addMenuPopover, addTriggerId, enableSkill, uploadDialog],
  )
  useRegisterAgentOrchestrateAddAction('skills', handlePromptAdd)

  const getInitialAddMenuView = useCallback(() => pendingAddMenuViewRef.current, [])

  const handleOpenUploadFromMenu = useCallback(() => {
    addMenuPopover.close()
    uploadDialog.open(null)
  }, [addMenuPopover, uploadDialog])

  const handleUploaded = useCallback(
    (skill: AgentSkill) => {
      upsertAgentSkill(skill)
      promptAddCallbackRef.current?.([skill])
      promptAddCallbackRef.current = undefined
    },
    [upsertAgentSkill],
  )

  const handleSelectWorkspaceSkill = useCallback(
    (skill: SkillResponse) => {
      if (
        !enableSkill ||
        !hasLoadedAgentSkillBindings ||
        !skill.latest_published_version_id ||
        boundSkillIds.includes(skill.id)
      )
        return
      if (boundSkillIds.length >= MAX_AGENT_LIBRARY_SKILLS) {
        toast.error(t(($) => $['agentDetail.configure.skills.workspaceSelector.limitReached']))
        return
      }

      replaceWorkspaceSkillBindings([...boundSkillIds, skill.id], () => {
        promptAddCallbackRef.current?.([
          {
            description: skill.description,
            id: skill.name,
            name: skill.display_name,
          },
        ])
        promptAddCallbackRef.current = undefined
        addMenuPopover.close()
      })
    },
    [
      addMenuPopover,
      boundSkillIds,
      enableSkill,
      hasLoadedAgentSkillBindings,
      replaceWorkspaceSkillBindings,
      t,
    ],
  )

  const handleUploadOpenChange = useCallback((open: boolean) => {
    if (!open) promptAddCallbackRef.current = undefined
  }, [])

  const handleRemoveWorkspaceSkill = useCallback(
    (skillId: string) => {
      replaceWorkspaceSkillBindings(boundSkillIds.filter((item) => item !== skillId))
    },
    [boundSkillIds, replaceWorkspaceSkillBindings],
  )

  const handleRemoveSkill = useCallback(
    (skillId: string) => {
      const skill = skills.find((item) => item.id === skillId)
      if (!skill) return

      const onSuccess = () => {
        removeAgentSkill(skillId)
      }
      if (apiContext.workflow) {
        deleteAppSkill(
          {
            params: {
              app_id: apiContext.workflow.appId,
              name: skill.name,
            },
            query: {
              node_id: apiContext.workflow.nodeId,
              draft_type: apiContext.draftType,
              version_id: apiContext.versionId,
            },
          },
          { onSuccess },
        )
        return
      }

      deleteAgentSkill(
        {
          params: {
            agent_id: apiContext.agentId,
            name: skill.name,
          },
          query: {
            draft_type: apiContext.draftType,
            version_id: apiContext.versionId,
          },
        },
        { onSuccess },
      )
    },
    [apiContext, deleteAgentSkill, deleteAppSkill, removeAgentSkill, skills],
  )

  return (
    <>
      <ConfigureSection
        label={t(($) => $['agentDetail.configure.skills.label'])}
        labelId="agent-configure-skills-label"
        buildDraftChangeSection="skills"
        panelId={skillsListId}
        tip={<AgentConfigureTipContent type="skills" />}
        panelContentClassName="flex flex-col gap-1"
        actions={
          !readOnly && (
            <Popover
              handle={addMenuPopover}
              onOpenChange={(open, details) => {
                if (!open && details.reason !== 'imperative-action')
                  promptAddCallbackRef.current = undefined
              }}
              onOpenChangeComplete={(open) => {
                if (!open) pendingAddMenuViewRef.current = 'menu'
              }}
            >
              <PopoverTrigger
                id={addTriggerId}
                render={
                  <Button
                    aria-label={t(($) => $['agentDetail.configure.skills.add'])}
                    variant="ghost"
                    size="sm"
                    className="shrink-0 gap-1 px-2 data-popup-open:bg-state-base-hover"
                  >
                    <span aria-hidden className="i-ri-add-line size-3.5" />
                    <span>{tCommon(($) => $['operation.add'])}</span>
                  </Button>
                }
              />
              <PopoverContent
                align="end"
                sideOffset={4}
                className="overflow-visible border-none bg-transparent p-0 shadow-none"
              >
                <AgentSkillAddPopoverPanel
                  boundSkillIds={boundSkillIds}
                  enableSkill={Boolean(enableSkill)}
                  getInitialView={getInitialAddMenuView}
                  isBindingPending={!hasLoadedAgentSkillBindings || isReplacingAgentSkillBindings}
                  onOpenUpload={handleOpenUploadFromMenu}
                  onSelectWorkspaceSkill={handleSelectWorkspaceSkill}
                />
              </PopoverContent>
            </Popover>
          )
        }
      >
        {!hasSkills ? (
          <ConfigureSectionEmpty
            title={t(($) => $['agentDetail.configure.skills.empty.title'])}
            description={t(($) => $['agentDetail.configure.skills.empty.description'])}
          />
        ) : (
          <>
            {workspaceSkills.map((skill) => (
              <WorkspaceAgentSkillItem
                key={skill.id}
                canRemove={!readOnly}
                skill={skill}
                onRemove={handleRemoveWorkspaceSkill}
              />
            ))}
            {skills.map((skill) => (
              <AgentSkillItem
                key={skill.id}
                apiContext={apiContext}
                canDownload
                canRemove={!readOnly}
                previewDialog={previewDialog}
                skill={skill}
                onRemove={handleRemoveSkill}
              />
            ))}
          </>
        )}
      </ConfigureSection>
      <Dialog handle={previewDialog}>
        {({ payload }) => (
          <AgentSkillPreviewDialogContent apiContext={apiContext} canDownload skill={payload} />
        )}
      </Dialog>
      <AgentSkillUploadDialog
        apiContext={apiContext}
        handle={uploadDialog}
        onOpenChange={handleUploadOpenChange}
        onUploaded={handleUploaded}
      />
    </>
  )
}

export function AgentTemplateSkills() {
  const { t } = useTranslation(['agentV2'])
  const labelId = useId()
  const { apiContext, skills } = useAgentConfigSkills()
  const [previewDialog] = useState(() => createDialogHandle<AgentSkill>())

  return (
    <>
      <ConfigureSection
        label={t(($) => $['agentDetail.configure.skills.label'])}
        labelId={labelId}
        tip={<AgentConfigureTipContent type="skills" />}
      >
        {skills.length === 0 ? (
          <ConfigureSectionEmpty
            title={t(($) => $['agentDetail.configure.skills.empty.title'])}
            description={t(($) => $['agentDetail.configure.skills.empty.description'])}
          />
        ) : (
          <ul className="flex flex-col gap-1">
            {skills.map((skill) => (
              <li key={skill.id}>
                <AgentSkillItem
                  apiContext={apiContext}
                  canDownload={false}
                  canRemove={false}
                  previewDialog={previewDialog}
                  skill={skill}
                  onRemove={noop}
                />
              </li>
            ))}
          </ul>
        )}
      </ConfigureSection>
      <Dialog handle={previewDialog}>
        {({ payload }) => (
          <AgentSkillPreviewDialogContent
            apiContext={apiContext}
            canDownload={false}
            skill={payload}
          />
        )}
      </Dialog>
    </>
  )
}
