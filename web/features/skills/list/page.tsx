import type { UIEvent } from 'react'
import type { SkillGridState } from './grid'
import { createDialogHandle, Dialog, DialogContent } from '@langgenius/dify-ui/dialog'
import { keepPreviousData, useInfiniteQuery, useMutation } from '@tanstack/react-query'
import { useDebouncedValue } from 'foxact/use-debounced-value'
import { useQueryState } from 'nuqs'
import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useNavigate } from 'react-router'
import { toast } from '@/app/notifications'
import { TagManagementDialogContent } from '@/features/tag-management/tag-management-dialog'
import useDocumentTitle from '@/hooks/use-document-title'
import { consoleQuery } from '@/service/console'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { getSkillErrorCode, getSkillErrorDetailString } from '../error'
import { useSkillPermissions } from '../permissions'
import { SkillGrid } from './grid'
import { ImportSkillDialogForm } from './import-dialog'
import { skillsListInfiniteOptions } from './queries'
import { skillKeywordQueryParser, skillQueryParamNames, skillTagQueryParser } from './query-params'
import { SkillsToolbar } from './toolbar'

export default function SkillsPage() {
  const titleId = useId()
  const { t } = useTranslation(['skill'])
  const describeRequestError = useRequestErrorDescriber()
  const navigate = useNavigate()
  const { canDeleteSkill, canEdit } = useSkillPermissions()
  const [importHandle] = useState(() => createDialogHandle())
  const [tagManagementHandle] = useState(() => createDialogHandle())
  const listViewportRef = useRef<HTMLDivElement>(null)
  const [keyword] = useQueryState(skillQueryParamNames.keyword, skillKeywordQueryParser)
  const [selectedTags] = useQueryState(skillQueryParamNames.tag, skillTagQueryParser)
  const debouncedKeyword = useDebouncedValue(keyword.trim(), 300)
  const createMutation = useMutation(
    consoleQuery.workspaces.current.skills.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const importMutation = useMutation(
    consoleQuery.workspaces.current.skills.import.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const skillsQuery = useInfiniteQuery({
    ...skillsListInfiniteOptions({
      keyword: debouncedKeyword,
      selectedTags,
    }),
    placeholderData: keepPreviousData,
  })
  const skills = skillsQuery.data?.pages.flatMap((page) => page.data ?? []) ?? []
  const { fetchNextPage, hasNextPage, isFetchingNextPage, isPlaceholderData } = skillsQuery
  // An old empty result says nothing about the new filter.
  const isPending = skillsQuery.isPending || (isPlaceholderData && skills.length === 0)

  useDocumentTitle(t(($) => $['skillManagement.title']))

  const handleCreate = () => {
    if (createMutation.isPending || importMutation.isPending) return

    createMutation.mutate(
      {
        body: {},
      },
      {
        onSuccess: (skill) => {
          void navigate(`/skills/${skill.id}`)
        },
        onError: (error) => {
          toast.error(
            getSkillErrorCode(error) === 'skill_limit_exceeded'
              ? t(($) => $['skillManagement.errors.workspaceLimit'])
              : describeRequestError(
                  error,
                  t(($) => $['skillManagement.createFailed']),
                ),
          )
        },
      },
    )
  }

  const handleImport = (file: File) => {
    if (!canEdit || importMutation.isPending || createMutation.isPending) return

    importMutation.mutate(
      {
        body: {
          file,
        },
      },
      {
        onSuccess: (skill) => {
          importHandle.close()
          void navigate(`/skills/${skill.id}`)
        },
        onError: (error) => {
          const errorCode = getSkillErrorCode(error)
          if (errorCode === 'skill_name_conflict') {
            toast.error(
              t(($) => $['skillManagement.errors.nameConflict'], {
                name: getSkillErrorDetailString(error, 'name') ?? '',
              }),
            )
            return
          }
          if (errorCode === 'skill_limit_exceeded') {
            toast.error(t(($) => $['skillManagement.errors.workspaceLimit']))
            return
          }
          if (errorCode === 'missing_skill_md') {
            toast.error(t(($) => $['skillManagement.errors.missingSkillMd']))
            return
          }
          toast.error(
            describeRequestError(
              error,
              t(($) => $['skillManagement.importFailed']),
            ),
          )
        },
      },
    )
  }

  const handleListScroll = (event: UIEvent<HTMLDivElement>) => {
    const target = event.currentTarget
    const scrollBottom = target.scrollHeight - target.scrollTop - target.clientHeight
    if (
      scrollBottom < 80 &&
      hasNextPage &&
      !skillsQuery.isFetching &&
      !skillsQuery.isFetchNextPageError
    )
      void fetchNextPage()
  }

  useLayoutEffect(() => {
    if (isPlaceholderData && listViewportRef.current) listViewportRef.current.scrollTop = 0
  }, [isPlaceholderData])

  useEffect(() => {
    const viewport = listViewportRef.current
    if (
      !viewport ||
      viewport.clientHeight === 0 ||
      isPending ||
      skillsQuery.isFetching ||
      skillsQuery.isFetchNextPageError ||
      !hasNextPage
    )
      return

    // An empty page never fills the viewport, whatever the empty state's height.
    if (
      skills.length === 0 ||
      viewport.scrollHeight - viewport.scrollTop - viewport.clientHeight < 80
    )
      void fetchNextPage()
  }, [
    fetchNextPage,
    hasNextPage,
    isPending,
    skills.length,
    skillsQuery.isFetching,
    skillsQuery.isFetchNextPageError,
  ])

  const isFiltered = !!debouncedKeyword || selectedTags.length > 0
  const skillGridState: SkillGridState = isPending
    ? { status: 'pending' }
    : skillsQuery.isLoadingError || (skills.length === 0 && skillsQuery.isRefetchError)
      ? {
          status: 'error',
          isRetrying: skillsQuery.isFetching,
          onRetry: () => void skillsQuery.refetch(),
        }
      : {
          status: 'ready',
          content:
            skills.length === 0
              ? {
                  kind: 'empty',
                  emptyState: isFiltered ? 'filtered' : 'skills',
                  actions:
                    canEdit && !isFiltered
                      ? {
                          creating: createMutation.isPending,
                          importing: importMutation.isPending,
                          onCreate: handleCreate,
                          onImport: () => importHandle.open(null),
                        }
                      : undefined,
                }
              : {
                  kind: 'list',
                  skills,
                  pagination: skillsQuery.isFetchNextPageError
                    ? {
                        status: 'error',
                        isRetrying: isFetchingNextPage,
                        onRetry: () => void fetchNextPage(),
                      }
                    : isFetchingNextPage
                      ? { status: 'loading' }
                      : { status: 'none' },
                  refresh: skillsQuery.isRefetchError
                    ? {
                        status: 'error',
                        isRetrying: skillsQuery.isFetching,
                        onRetry: () => void skillsQuery.refetch(),
                      }
                    : { status: 'none' },
                  cardActions: {
                    canDeleteSkill,
                    canEdit,
                    onOpenTagManagement: () => tagManagementHandle.open(null),
                  },
                },
          isFetching: skillsQuery.isFetching,
        }

  return (
    <div
      role="region"
      aria-labelledby={titleId}
      ref={listViewportRef}
      tabIndex={-1}
      className="flex h-0 min-w-0 grow flex-col overflow-x-hidden overflow-y-auto overscroll-contain bg-background-body outline-hidden"
      onScroll={handleListScroll}
    >
      <div className="sticky top-0 z-10 shrink-0 bg-background-body px-8 pt-4 pb-2">
        <div className="flex h-6 min-w-0 items-center justify-between gap-4">
          <h1
            id={titleId}
            className="min-w-0 flex-1 truncate text-[18px]/[21.6px] font-semibold text-text-primary"
          >
            {t(($) => $['skillManagement.title'])}
          </h1>
        </div>
        <div className="mt-3.5">
          <SkillsToolbar
            canEdit={canEdit}
            creating={createMutation.isPending}
            importing={importMutation.isPending}
            onCreate={handleCreate}
            onImport={() => importHandle.open(null)}
            onOpenTagManagement={() => tagManagementHandle.open(null)}
          />
        </div>
      </div>

      <div className="flex-1 px-8 pt-2 pb-8">
        <SkillGrid state={skillGridState} />
      </div>
      <Dialog
        handle={importHandle}
        onOpenChange={(open, details) => {
          if (!open && importMutation.isPending && details.reason !== 'imperative-action')
            details.cancel()
        }}
      >
        <DialogContent>
          <ImportSkillDialogForm importing={importMutation.isPending} onImport={handleImport} />
        </DialogContent>
      </Dialog>
      <Dialog handle={tagManagementHandle}>
        <TagManagementDialogContent type="skill" />
      </Dialog>
    </div>
  )
}
