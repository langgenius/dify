'use client'
import type { ReactNode } from 'react'
import type { SnippetListItem } from '@/types/snippet'
import {
  AlertDialog,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@langgenius/dify-ui/alert-dialog'
import { Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from '@langgenius/dify-ui/menu'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { StudioListLink } from '@/app/components/apps/list-navigation'
import { CreateSnippetDialog } from '@/app/components/snippets/create-snippet-dialog'
import {
  canCreateAndModifySnippets,
  canManageSnippets,
} from '@/app/components/snippets/utils/permission'
import { toast } from '@/app/notifications'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { TagSelector } from '@/features/tag-management/tag-selector'
import { consoleQuery } from '@/service/console'
import { downloadBlob } from '@/utils/download'
import { getErrorMessage } from '@/utils/error-message'
import { formatTime } from '@/utils/time'

type SnippetCardContentProps = {
  name: ReactNode
  updated: ReactNode
  description: ReactNode
}

function SnippetCardContent({ name, updated, description }: SnippetCardContentProps) {
  return (
    <>
      <div className="flex h-16.5 shrink-0 grow-0 flex-col justify-center px-3.5 pt-3.5 pb-3">
        <div className="flex items-center text-sm/5 font-semibold text-text-secondary">{name}</div>
        <div className="flex items-center gap-1 text-2xs leading-4.5 font-medium text-text-tertiary">
          {updated}
        </div>
      </div>
      <div className="h-22.5 px-3.5 text-xs leading-normal text-text-tertiary">{description}</div>
    </>
  )
}

export function SnippetCardSkeleton() {
  return (
    <div className="relative col-span-1 h-40 rounded-xl border border-solid border-components-card-border bg-components-card-bg shadow-sm">
      <SnippetCardContent
        name={<SkeletonText className="w-2/5 text-sm/5" />}
        updated={<SkeletonText className="w-3/5 text-2xs leading-4.5" />}
        description={
          <>
            <SkeletonText className="w-full text-xs leading-normal" />
            <SkeletonText className="w-3/4 text-xs leading-normal" />
          </>
        }
      />
      <div className="absolute inset-s-0 inset-e-0 bottom-1 flex h-10.5 items-center ps-4.5 pe-1.5 pt-1 pb-1.5">
        <Skeleton className="h-5 w-16 rounded-[5px]" />
      </div>
    </div>
  )
}

type Props = {
  snippet: SnippetListItem
  onOpenTagManagement?: () => void
  onRefresh?: () => void
  onTagsChange?: () => void
}

const SnippetCard = ({
  snippet,
  onOpenTagManagement = () => {},
  onRefresh,
  onTagsChange,
}: Props) => {
  const { t } = useTranslation(['snippet', 'datasetDocuments'])
  const { t: tCommon } = useTranslation(['common'])
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const { data: membersData } = useQuery(
    consoleQuery.workspaces.current.members.get.queryOptions({ input: {} }),
  )
  const [isEditDialogOpen, setIsEditDialogOpen] = useState(false)
  const [isDeleteDialogOpen, setIsDeleteDialogOpen] = useState(false)
  const updateSnippetMutation = useMutation(
    consoleQuery.workspaces.current.customizedSnippets.bySnippetId.patch.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const exportSnippetMutation = useMutation(
    consoleQuery.workspaces.current.customizedSnippets.bySnippetId.export.get.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const deleteSnippetMutation = useMutation(
    consoleQuery.workspaces.current.customizedSnippets.bySnippetId.delete.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const canCreateAndModifySnippet = canCreateAndModifySnippets(workspacePermissionKeys)
  const canManageSnippet = canManageSnippets(workspacePermissionKeys)
  const canShowOperations = canCreateAndModifySnippet || canManageSnippet

  const memberNameById = useMemo(() => {
    return new Map((membersData?.accounts ?? []).map((member) => [member.id, member.name]))
  }, [membersData?.accounts])

  const updatedByName =
    (snippet.updated_by ? memberNameById.get(snippet.updated_by) : undefined) ||
    (snippet.created_by ? memberNameById.get(snippet.created_by) : undefined) ||
    t(($) => $.unknownUser)

  const updatedAt = snippet.updated_at || snippet.created_at
  const updatedAtText = formatTime({
    date: updatedAt > 1_000_000_000_000 ? updatedAt : updatedAt * 1000,
    dateFormat: `${t(($) => $['segment.dateTimeFormat'], { ns: 'datasetDocuments' })}`,
  })
  const initialValue = useMemo(
    () => ({
      name: snippet.name,
      description: snippet.description ?? undefined,
    }),
    [snippet.description, snippet.name],
  )

  const handleOpenEditDialog = () => {
    setIsEditDialogOpen(true)
  }

  const handleExportSnippet = async () => {
    if (!canCreateAndModifySnippet) return

    try {
      const data = await exportSnippetMutation.mutateAsync({
        params: { snippet_id: snippet.id },
        query: { include_secret: 'false' },
      })
      const file = new Blob([data], { type: 'application/yaml' })
      downloadBlob({ data: file, fileName: `${snippet.name}.yml` })
    } catch (error) {
      toast.error(getErrorMessage(error) ?? t(($) => $.exportFailed))
    }
  }

  const handleDeleteSnippet = () => {
    deleteSnippetMutation.mutate(
      {
        params: { snippet_id: snippet.id },
      },
      {
        onSuccess: () => {
          setIsDeleteDialogOpen(false)
          onRefresh?.()
        },
        onError: (error) => {
          toast.error(error instanceof Error ? error.message : t(($) => $.deleteFailed))
        },
      },
    )
  }

  const handleUpdateSnippet = ({ name, description }: { name: string; description: string }) => {
    updateSnippetMutation.mutate(
      {
        params: { snippet_id: snippet.id },
        body: {
          name,
          description,
        },
      },
      {
        onSuccess: () => {
          setIsEditDialogOpen(false)
          onRefresh?.()
        },
        onError: (error) => {
          toast.error(error instanceof Error ? error.message : t(($) => $.editFailed))
        },
      },
    )
  }

  return (
    <>
      <article className="group relative col-span-1 inline-flex h-40 w-full cursor-pointer flex-col rounded-xl border border-solid border-components-card-border bg-components-card-bg shadow-sm transition-shadow duration-200 ease-in-out hover:shadow-lg">
        <StudioListLink
          href={`/snippets/${snippet.id}/orchestrate`}
          className="flex min-h-0 flex-1 flex-col"
        >
          <SnippetCardContent
            name={
              <div className="truncate" title={snippet.name}>
                {snippet.name}
              </div>
            }
            updated={
              <>
                <div className="truncate" title={updatedByName}>
                  {updatedByName}
                </div>
                <div>·</div>
                <div className="truncate" title={updatedAtText}>
                  {updatedAtText}
                </div>
              </>
            }
            description={
              <div className="line-clamp-2" title={snippet.description ?? undefined}>
                {snippet.description}
              </div>
            }
          />
        </StudioListLink>

        <div className="absolute inset-s-0 inset-e-0 bottom-1 flex h-10.5 shrink-0 items-center ps-3.5 pe-1.5 pt-1 pb-1.5">
          <div className="flex w-0 grow items-center gap-1">
            <div className="me-10.25 min-w-0 grow">
              <TagSelector
                type="snippet"
                targetId={snippet.id}
                value={snippet.tags}
                contextLabel={snippet.name}
                onOpenTagManagement={onOpenTagManagement}
                onTagsChange={onTagsChange}
                canBindOrUnbindTags={canManageSnippet}
              />
            </div>
          </div>
          {canShowOperations && (
            <div className="pointer-events-none absolute inset-e-1.5 top-1/2 flex -translate-y-1/2 items-center opacity-0 transition-opacity group-focus-within:pointer-events-auto group-focus-within:opacity-100 group-hover:pointer-events-auto group-hover:opacity-100 has-data-popup-open:pointer-events-auto has-data-popup-open:opacity-100">
              <div className="mx-1 h-3.5 w-px shrink-0 bg-divider-regular" />
              <Menu modal={false}>
                <MenuTrigger
                  aria-label={tCommon(($) => $['operation.moreActionsFor'], {
                    ns: 'common',
                    name: snippet.name,
                  })}
                  className="flex size-8 items-center justify-center rounded-md border-none bg-transparent p-2 hover:bg-state-base-hover focus-visible:bg-state-base-hover data-popup-open:bg-state-base-hover data-popup-open:shadow-none"
                  onClick={(e) => {
                    e.stopPropagation()
                    e.preventDefault()
                  }}
                >
                  <div className="flex size-8 items-center justify-center rounded-md">
                    <span aria-hidden className="i-ri-more-fill size-4 text-text-tertiary" />
                  </div>
                </MenuTrigger>
                <MenuContent align="end" className="w-54">
                  {canCreateAndModifySnippet && (
                    <>
                      <MenuItem className="gap-2 px-3" onClick={handleOpenEditDialog}>
                        <span className="system-sm-regular text-text-secondary">
                          {t(($) => $['menu.editInfo'])}
                        </span>
                      </MenuItem>
                      <MenuItem className="gap-2 px-3" onClick={handleExportSnippet}>
                        <span className="system-sm-regular text-text-secondary">
                          {t(($) => $['menu.exportSnippet'])}
                        </span>
                      </MenuItem>
                    </>
                  )}
                  {canManageSnippet && (
                    <>
                      {canCreateAndModifySnippet && <MenuSeparator />}
                      <MenuItem
                        variant="destructive"
                        className="gap-2 px-3"
                        onClick={() => setIsDeleteDialogOpen(true)}
                      >
                        <span className="system-sm-regular">
                          {t(($) => $['menu.deleteSnippet'])}
                        </span>
                      </MenuItem>
                    </>
                  )}
                </MenuContent>
              </Menu>
            </div>
          )}
        </div>
      </article>
      {isEditDialogOpen && (
        <CreateSnippetDialog
          isOpen={isEditDialogOpen}
          initialValue={initialValue}
          title={t(($) => $.editDialogTitle)}
          confirmText={tCommon(($) => $['operation.save'], { ns: 'common' })}
          isSubmitting={updateSnippetMutation.isPending}
          onClose={() => setIsEditDialogOpen(false)}
          onConfirm={handleUpdateSnippet}
        />
      )}
      <AlertDialog open={isDeleteDialogOpen} onOpenChange={setIsDeleteDialogOpen}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>{t(($) => $.deleteConfirmTitle)}</AlertDialogTitle>
            <AlertDialogDescription>{t(($) => $.deleteConfirmContent)}</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancelButton disabled={deleteSnippetMutation.isPending}>
              {tCommon(($) => $['operation.cancel'], { ns: 'common' })}
            </AlertDialogCancelButton>
            <AlertDialogConfirmButton
              loading={deleteSnippetMutation.isPending}
              onClick={handleDeleteSnippet}
            >
              {t(($) => $['menu.deleteSnippet'])}
            </AlertDialogConfirmButton>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  )
}

export default SnippetCard
