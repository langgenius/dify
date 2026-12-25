import type { SkillDetailResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import {
  AlertDialog,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  createAlertDialogHandle,
} from '@langgenius/dify-ui/alert-dialog'
import { skipToken, useMutation, useQuery } from '@tanstack/react-query'
import { useLayoutEffect, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link } from 'react-router'
import { TextLink } from '@/app/components/base/text-link'
import { toast } from '@/app/notifications'
import useDocumentTitle from '@/hooks/use-document-title'
import { consoleQuery } from '@/service/console'
import { getErrorMessage } from '@/utils/error-message'
import { runWithCleanup } from '@/utils/run-with-cleanup'
import { useSkillPermissions } from '../permissions'
import { SkillBuilderPanel } from './builder/panel'
import { deriveSkillDetailFromDraftFiles, haveSameDraftFiles } from './draft'
import { SkillFileEditor } from './files/editor'
import { isDirectory } from './files/file-format'
import { SkillFileTree } from './files/tree'
import { findFileByPath, getFirstTextFile } from './files/tree-model'
import { createSkillDraftMutationCoordinator } from './mutations'
import { SkillBuilderSkeleton, SkillEditorSkeleton } from './skeleton'
import { SkillVersionPanel } from './versions/panel'

type SaveConflictPayload = {
  onConfirm: () => void | Promise<void>
}

function SaveConflictDialogContent({
  onConfirm,
  onConfirmed,
}: {
  onConfirm: () => void | Promise<void>
  onConfirmed: () => void
}) {
  const { t } = useTranslation(['skill'])
  const [reloading, setReloading] = useState(false)

  const handleReload = async () => {
    if (reloading) return

    setReloading(true)
    await runWithCleanup(
      async () => {
        await onConfirm()
        onConfirmed()
      },
      () => {
        setReloading(false)
      },
    )
  }

  return (
    <>
      <AlertDialogHeader>
        <AlertDialogTitle>
          {t(($) => $['skillManagement.detail.saveConflictConfirmTitle'])}
        </AlertDialogTitle>
        <AlertDialogDescription>
          {t(($) => $['skillManagement.detail.saveConflictConfirmDescription'])}
        </AlertDialogDescription>
      </AlertDialogHeader>
      <AlertDialogFooter>
        <AlertDialogConfirmButton
          loading={reloading}
          tone="default"
          onClick={() => {
            void handleReload()
          }}
        >
          {t(($) => $['skillManagement.detail.saveConflictReload'])}
        </AlertDialogConfirmButton>
      </AlertDialogFooter>
    </>
  )
}

export function SkillDetailPage({ skillId }: { skillId: string }) {
  const { t } = useTranslation(['skill'])
  const { canEdit, canPublish, canDelete } = useSkillPermissions()
  const [selectedPath, setSelectedPath] = useState<string>()
  const [openFilePaths, setOpenFilePaths] = useState<string[]>([])
  const [previewFilePath, setPreviewFilePath] = useState<string>()
  const [rightPanelMode, setRightPanelMode] = useState<'builder' | 'hidden' | 'versions'>('builder')
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false)
  const [selectedVersionId, setSelectedVersionId] = useState<string | null>()
  const [draftDetailOverride, setDraftDetailOverride] = useState<SkillDetailResponse>()
  const [hasLocalUnpublishedChanges, setHasLocalUnpublishedChanges] = useState(false)
  const [saveConflictHandle] = useState(() => createAlertDialogHandle<SaveConflictPayload>())
  const [publishedOverride, setPublishedOverride] = useState<{
    id: string
    publishedAt: number
    versionNumber: number
  } | null>(null)
  const draftMutationCoordinator = useMemo(
    () =>
      createSkillDraftMutationCoordinator(skillId, (nextDetail) =>
        // A file write returns the whole draft, which becomes the detail the page shows. A tag or
        // name write returns the skill without its files; its PATCH policy merges it into the
        // cached detail and refetches it, so the page goes back to the cache.
        setDraftDetailOverride(
          nextDetail.files ? deriveSkillDetailFromDraftFiles(nextDetail) : undefined,
        ),
      ),
    [skillId],
  )
  const skillDetailQueryOptions = consoleQuery.workspaces.current.skills.bySkillId.get.queryOptions(
    {
      input: {
        params: {
          skill_id: skillId,
        },
      },
    },
  )
  const detailQuery = useQuery(skillDetailQueryOptions)
  const versionsQuery = useQuery(
    consoleQuery.workspaces.current.skills.bySkillId.versions.get.queryOptions({
      input: {
        params: {
          skill_id: skillId,
        },
      },
    }),
  )
  const versions = versionsQuery.data?.data ?? []
  const defaultVersionId =
    rightPanelMode === 'versions'
      ? (versions.find((version) => version.is_latest)?.id ?? versions[0]?.id ?? null)
      : null
  const activeVersionId = selectedVersionId === undefined ? defaultVersionId : selectedVersionId
  const versionDetailQuery = useQuery({
    ...consoleQuery.workspaces.current.skills.bySkillId.versions.byVersionId.get.queryOptions({
      input: activeVersionId
        ? { params: { skill_id: skillId, version_id: activeVersionId } }
        : skipToken,
    }),
  })
  const publishMutation = useMutation(
    consoleQuery.workspaces.current.skills.bySkillId.publish.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const queriedDetail = detailQuery.data
  const [prevSkillId, setPrevSkillId] = useState(skillId)
  let effectiveDraftDetailOverride = draftDetailOverride
  if (prevSkillId !== skillId) {
    setPrevSkillId(skillId)
    effectiveDraftDetailOverride = undefined
    setDraftDetailOverride(undefined)
    setHasLocalUnpublishedChanges(false)
    setPublishedOverride(null)
  } else if (
    draftDetailOverride &&
    queriedDetail &&
    // Writes in the same second share an `updated_at`, so a query at that timestamp replaces the
    // pinned draft only once it holds the same files; its tags and name are then current.
    (queriedDetail.updated_at > draftDetailOverride.updated_at ||
      (queriedDetail.updated_at === draftDetailOverride.updated_at &&
        haveSameDraftFiles(queriedDetail, draftDetailOverride)))
  ) {
    effectiveDraftDetailOverride = undefined
    setDraftDetailOverride(undefined)
  }
  const baseDetail = effectiveDraftDetailOverride ?? queriedDetail
  const detail = useMemo<SkillDetailResponse | undefined>(() => {
    if (!baseDetail || !publishedOverride) return baseDetail

    return {
      ...baseDetail,
      latest_published_at: publishedOverride.publishedAt,
      latest_published_version_id: publishedOverride.id,
      latest_published_version_number: publishedOverride.versionNumber,
    }
  }, [baseDetail, publishedOverride])
  // The queue can advance independently of rendering. Synchronize newer details after each commit.
  useLayoutEffect(() => {
    if (
      detail &&
      (!draftMutationCoordinator.latestDetail ||
        detail.updated_at > draftMutationCoordinator.latestDetail.updated_at)
    )
      draftMutationCoordinator.updateLatestDetail(detail)
  })
  const draftFiles = detail?.files ?? []
  const readonlyFiles = versionDetailQuery.data?.files ?? []
  const activeFiles = activeVersionId ? readonlyFiles : draftFiles
  const fallbackFile = getFirstTextFile(activeFiles)
  const manifestFile = findFileByPath(activeFiles, 'SKILL.md') ?? fallbackFile
  const activeSelectedPath =
    selectedPath && findFileByPath(activeFiles, selectedPath) ? selectedPath : fallbackFile?.path
  const selectedFile = findFileByPath(activeFiles, activeSelectedPath)
  const orderedOpenPaths = [
    manifestFile?.path,
    ...openFilePaths,
    previewFilePath,
    activeSelectedPath,
  ].filter((path, index, paths): path is string => !!path && paths.indexOf(path) === index)
  const openFiles = orderedOpenPaths
    .map((path) => findFileByPath(activeFiles, path))
    .filter((file): file is NonNullable<typeof file> => !!file && !isDirectory(file))
  const selectedVersion = versions.find((version) => version.id === activeVersionId)

  useDocumentTitle(detail?.display_name ?? t(($) => $['skillManagement.title']))

  const handleDraftDetailChange = (nextDetail: SkillDetailResponse) => {
    setDraftDetailOverride(deriveSkillDetailFromDraftFiles(nextDetail))
  }

  const handleOpenFile = (
    path: string,
    availableFiles = activeFiles,
    mode: 'pinned' | 'preview' = 'pinned',
  ) => {
    const targetFile = findFileByPath(availableFiles, path)
    if (!targetFile || isDirectory(targetFile)) return

    setSelectedPath(path)
    if (mode === 'preview' && path !== manifestFile?.path && !openFilePaths.includes(path)) {
      setPreviewFilePath(path)
      return
    }

    if (path === previewFilePath) setPreviewFilePath(undefined)
    setOpenFilePaths((currentPaths) =>
      currentPaths.includes(path) ? currentPaths : [...currentPaths, path],
    )
  }

  const handleCloseFile = (path: string) => {
    if (path === manifestFile?.path) return

    const nextPaths = openFilePaths.filter((currentPath) => currentPath !== path)
    setOpenFilePaths(nextPaths)
    if (path === previewFilePath) setPreviewFilePath(undefined)

    if (path === activeSelectedPath) {
      const nextSelectedPath =
        nextPaths.at(-1) ??
        (previewFilePath !== path ? previewFilePath : undefined) ??
        manifestFile?.path
      setSelectedPath(nextSelectedPath)
    }
  }

  const handlePromoteFile = (path: string) => {
    if (path !== previewFilePath) return

    setPreviewFilePath(undefined)
    setOpenFilePaths((currentPaths) =>
      currentPaths.includes(path) ? currentPaths : [...currentPaths, path],
    )
  }

  const handlePublish = () => {
    if (publishMutation.isPending) return

    publishMutation.mutate(
      {
        params: {
          skill_id: skillId,
        },
        body: {},
      },
      {
        onSuccess: (version) => {
          toast.success(t(($) => $['skillManagement.detail.publishSuccess']))
          setPublishedOverride({
            id: version.id,
            publishedAt: version.created_at,
            versionNumber: version.version_number,
          })
          setHasLocalUnpublishedChanges(false)
        },
        onError: (error) => {
          toast.error(getErrorMessage(error) ?? t(($) => $['skillManagement.detail.publishFailed']))
        },
      },
    )
  }
  const handleVersionRestored = () => {
    setSelectedVersionId(null)
    setRightPanelMode('builder')
    setSelectedPath(undefined)
    setOpenFilePaths([])
    setPreviewFilePath(undefined)
  }

  const handleExitVersion = () => {
    setSelectedVersionId(undefined)
    setRightPanelMode('builder')
    setSelectedPath(undefined)
    setOpenFilePaths([])
    setPreviewFilePath(undefined)
  }

  const handleOpenVersions = () => {
    setSelectedVersionId(undefined)
    setRightPanelMode('versions')
    setSelectedPath(undefined)
    setOpenFilePaths([])
    setPreviewFilePath(undefined)
  }

  if (detailQuery.isError) {
    return (
      <div className="flex h-0 min-w-0 grow items-center justify-center bg-background-body p-6">
        <div className="flex flex-col items-center gap-3">
          <span aria-hidden className="i-ri-error-warning-line size-8 text-text-quaternary" />
          <p className="system-sm-regular text-text-tertiary">
            {t(($) => $['skillManagement.detail.loadFailed'])}
          </p>
          <TextLink render={<Link to="/skills" />} className="system-sm-medium">
            {t(($) => $['skillManagement.detail.back'])}
          </TextLink>
        </div>
      </div>
    )
  }

  return (
    <div className="flex h-0 min-w-0 grow overflow-hidden bg-background-body">
      <div className="flex min-h-0 min-w-0 flex-1">
        <SkillFileTree
          canDelete={canDelete}
          canEdit={canEdit}
          collapsed={sidebarCollapsed}
          detail={detail}
          draftMutationCoordinator={draftMutationCoordinator}
          files={activeFiles}
          onCollapsedChange={setSidebarCollapsed}
          onSelect={handleOpenFile}
          readonly={!!activeVersionId || !canEdit}
          selectedPath={activeSelectedPath}
          skillId={skillId}
        />
        {detail ? (
          <SkillFileEditor
            canPublish={canPublish}
            key={skillId}
            detail={detail}
            file={selectedFile}
            draftMutationCoordinator={draftMutationCoordinator}
            hasLocalUnpublishedChanges={hasLocalUnpublishedChanges}
            onCloseFile={handleCloseFile}
            onDraftDetailChange={handleDraftDetailChange}
            onSaveConflictConfirm={(onConfirm) => {
              saveConflictHandle.openWithPayload({ onConfirm })
            }}
            onLocalUnpublishedChangesChange={setHasLocalUnpublishedChanges}
            onPromoteFile={handlePromoteFile}
            onOpenBuilder={
              canEdit && rightPanelMode === 'hidden'
                ? () => setRightPanelMode('builder')
                : undefined
            }
            onOpenVersions={handleOpenVersions}
            onPublish={handlePublish}
            onVersionRestored={handleVersionRestored}
            onExitVersion={handleExitVersion}
            onSelectFile={handleOpenFile}
            openFiles={openFiles}
            previewFilePath={previewFilePath}
            publishing={publishMutation.isPending}
            readonly={!!activeVersionId || !canEdit}
            selectedPath={activeSelectedPath}
            selectedVersion={selectedVersion}
            selectedVersionId={activeVersionId}
            skillId={skillId}
          />
        ) : (
          <SkillEditorSkeleton canEdit={canEdit} />
        )}
        <AlertDialog
          handle={saveConflictHandle}
          onOpenChange={(open, details) => {
            if (!open && details.reason !== 'imperative-action') details.cancel()
          }}
        >
          {({ payload }) => (
            <AlertDialogContent>
              {payload && (
                <SaveConflictDialogContent
                  onConfirm={payload.onConfirm}
                  onConfirmed={() => saveConflictHandle.close()}
                />
              )}
            </AlertDialogContent>
          )}
        </AlertDialog>
        {canEdit &&
          rightPanelMode === 'builder' &&
          (detail ? (
            <SkillBuilderPanel
              detail={detail}
              selectedFile={selectedFile}
              skillId={skillId}
              onDraftDetailChange={handleDraftDetailChange}
              onClose={() => setRightPanelMode('hidden')}
            />
          ) : (
            <SkillBuilderSkeleton />
          ))}
        {rightPanelMode === 'versions' && (
          <SkillVersionPanel
            skillId={skillId}
            versions={versions}
            selectedVersionId={activeVersionId}
            onClose={handleExitVersion}
            onSelect={(versionId) => {
              setSelectedVersionId(versionId)
              setSelectedPath(undefined)
              setOpenFilePaths([])
            }}
          />
        )}
      </div>
    </div>
  )
}
