'use client'
import type { ComponentProps } from 'react'
import type { ToolsContentInset } from '../content-inset'
import type { Collection } from '@/app/components/tools/types'
import type { ToolWithProvider } from '@/app/components/workflow/types'
import {
  AlertDialog,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  createAlertDialogHandle,
} from '@langgenius/dify-ui/alert-dialog'
import { cn } from '@langgenius/dify-ui/cn'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { STEP_BY_STEP_TOUR_TARGETS } from '@/app/components/step-by-step-tour/target-registry'
import { useCanManageMCP } from '@/app/components/tools/hooks/use-tool-permissions'
import ToolCardSkeletonGrid from '@/app/components/tools/provider/tool-card-skeleton'
import { consoleQuery } from '@/service/console'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import { getAdjacentFocusTargets } from '@/utils/get-adjacent-focus-targets'
import { toolsContentInsetClassNames, toolsUnifiedContentFrameClassName } from '../content-inset'
import { selectToolsWithProvider } from '../utils/query-select'
import NewMCPCard from './create-card'
import MCPDetailPanel from './detail/provider-detail'
import MCPModal from './modal'
import MCPCard from './provider-card'

type Props = Readonly<{
  providers?: Collection[]
  isLoading?: boolean
  searchText: string
  contentInset?: ToolsContentInset
  createdProviderId?: string
  onCreatedProviderHandled?: () => void
  showCreateCard?: boolean
}>

type MCPModalConfirmPayload = Parameters<ComponentProps<typeof MCPModal>['onConfirm']>[0]
type MutationResult = {
  result?: string
}
type DeleteMCPDialogPayload = {
  id: string
  name: string
  adjacentFocusTargets: HTMLElement[]
  fallbackFocus: { current: HTMLElement | null }
}
const EMPTY_MCP_TOOLS: ToolWithProvider[] = []

const MCPList = ({
  providers,
  isLoading: isLoadingProviders,
  searchText,
  contentInset = 'default',
  createdProviderId,
  onCreatedProviderHandled,
  showCreateCard = true,
}: Props) => {
  const { t } = useTranslation(['common', 'tools'])
  const canManageMCP = useCanManageMCP()
  const fallbackMCPToolsQuery = useQuery(
    consoleQuery.workspaces.current.tools.mcp.get.queryOptions({
      enabled: providers === undefined,
      select: selectToolsWithProvider,
    }),
  )
  const list = providers ?? fallbackMCPToolsQuery.data ?? EMPTY_MCP_TOOLS
  const isLoading = isLoadingProviders ?? fallbackMCPToolsQuery.isLoading
  const queryClient = useQueryClient()
  // Refreshes the catalogs after a provider is opened from elsewhere or its tools are fetched.
  const refreshProviders = useCallback(
    () =>
      invalidateQueryKeys(queryClient, [
        consoleQuery.workspaces.current.toolProviders.get.key(),
        consoleQuery.workspaces.current.tools.mcp.get.key(),
      ]),
    [queryClient],
  )
  const [isTriggerAuthorize, setIsTriggerAuthorize] = useState<boolean>(false)

  const filteredList = useMemo(() => {
    return list.filter((collection) => {
      if (collection.type !== 'mcp') return false
      if (searchText) return collection.name.toLowerCase().includes(searchText.toLowerCase())
      return true
    }) as ToolWithProvider[]
  }, [list, searchText])

  const listRef = useRef<HTMLDivElement>(null)
  const cardItemsRef = useRef(new Map<string, HTMLDivElement>())
  const [deleteDialog] = useState(() => createAlertDialogHandle<DeleteMCPDialogPayload>())
  const [isDeleteDialogOpen, setIsDeleteDialogOpen] = useState(false)
  const [currentProviderID, setCurrentProviderID] = useState<string>()
  const [editingProviderID, setEditingProviderID] = useState<string>()

  const currentProvider = list.find((provider) => provider.id === currentProviderID)
  const editingProvider = list.find((provider) => provider.id === editingProviderID)
  const detailProvider = editingProvider || isDeleteDialogOpen ? undefined : currentProvider
  const { mutateAsync: updateMCP } = useMutation(
    consoleQuery.workspaces.current.toolProvider.mcp.put.mutationOptions(),
  )
  const deleteMCPOperation = consoleQuery.workspaces.current.toolProvider.mcp.delete
  const deleteMutationFilter = { mutationKey: deleteMCPOperation.mutationKey(), exact: true }
  const {
    mutate: deleteMCP,
    isPending: isDeleting,
    reset: resetDeleteMCP,
  } = useMutation(deleteMCPOperation.mutationOptions())

  const handleCreate = (provider: ToolWithProvider) => {
    if (!canManageMCP) return

    setCurrentProviderID(provider.id)
    setIsTriggerAuthorize(true)
  }

  useEffect(() => {
    if (!canManageMCP || !createdProviderId) return

    let isActive = true

    const openCreatedProvider = async () => {
      try {
        await refreshProviders()
        if (!isActive) return

        setCurrentProviderID(createdProviderId)
        setIsTriggerAuthorize(true)
      } finally {
        if (isActive) onCreatedProviderHandled?.()
      }
    }

    void openCreatedProvider()

    return () => {
      isActive = false
    }
  }, [canManageMCP, createdProviderId, onCreatedProviderHandled, refreshProviders])

  const handleEdit = (providerID: string) => {
    if (!canManageMCP) return

    setEditingProviderID(providerID)
  }

  const handleEditConfirm = async (form: MCPModalConfirmPayload) => {
    if (!canManageMCP || !editingProvider) return

    const res = (await updateMCP({
      body: { ...form, provider_id: editingProvider.id },
    })) as MutationResult
    if (res.result !== 'success') return

    setCurrentProviderID(editingProvider.id)
    setIsTriggerAuthorize(true)
    setEditingProviderID(undefined)
  }

  const handleDelete = (providerID: string) => {
    if (!canManageMCP) return
    const provider = list.find((item) => item.id === providerID)
    if (!provider) return

    deleteDialog.openWithPayload({
      id: provider.id,
      name: provider.name,
      adjacentFocusTargets: getAdjacentFocusTargets(
        cardItemsRef.current.get(providerID),
        (sibling) => sibling.querySelector<HTMLElement>(':scope > button, :scope > div > button'),
      ),
      fallbackFocus: { current: null },
    })
  }

  const handleDeleteConfirm = (payload: DeleteMCPDialogPayload) => {
    if (!canManageMCP || isDeleting || queryClient.isMutating(deleteMutationFilter) > 0) return

    deleteMCP(
      { body: { provider_id: payload.id } },
      {
        onSuccess: (res) => {
          if ((res as MutationResult).result !== 'success') return

          setCurrentProviderID((current) => (current === payload.id ? undefined : current))
          payload.fallbackFocus.current = listRef.current
          deleteDialog.close()
        },
      },
    )
  }
  const contentPaddingClassName = toolsContentInsetClassNames[contentInset]
  const contentFrameClassName = cn(contentPaddingClassName, toolsUnifiedContentFrameClassName)
  return (
    <>
      <div
        ref={listRef}
        tabIndex={-1}
        className={cn(
          'relative grid shrink-0 grid-cols-1 content-start gap-4 pt-2 pb-4 focus-visible:outline-2 focus-visible:outline-state-accent-solid sm:grid-cols-2 md:grid-cols-3',
          contentFrameClassName,
          isLoading && 'h-[calc(100vh-136px)] overflow-hidden',
        )}
      >
        {!isLoading && canManageMCP && showCreateCard && <NewMCPCard handleCreate={handleCreate} />}
        {isLoading ? (
          <ToolCardSkeletonGrid variant="mcp" />
        ) : (
          filteredList.map((provider, index) => (
            <div
              key={provider.id}
              ref={(node) => {
                if (node) cardItemsRef.current.set(provider.id, node)
                else cardItemsRef.current.delete(provider.id)
              }}
              data-step-by-step-tour-target={
                index === 0 ? STEP_BY_STEP_TOUR_TARGETS.integrationMcpFirstCard : undefined
              }
            >
              <MCPCard
                data={provider}
                currentProvider={detailProvider as ToolWithProvider}
                handleSelect={setCurrentProviderID}
                onEdit={handleEdit}
                onDelete={handleDelete}
              />
            </div>
          ))
        )}
      </div>
      {detailProvider && (
        <MCPDetailPanel
          detail={detailProvider as ToolWithProvider}
          onHide={() => setCurrentProviderID(undefined)}
          onUpdate={refreshProviders}
          onEdit={handleEdit}
          onDelete={handleDelete}
          isTriggerAuthorize={isTriggerAuthorize}
          onFirstCreate={() => setIsTriggerAuthorize(false)}
        />
      )}
      {editingProvider && (
        <MCPModal
          data={editingProvider as ToolWithProvider}
          show
          onConfirm={handleEditConfirm}
          onHide={() => setEditingProviderID(undefined)}
        />
      )}
      <AlertDialog
        handle={deleteDialog}
        onOpenChange={(open, eventDetails) => {
          if (
            !open &&
            eventDetails.reason !== 'imperative-action' &&
            (isDeleting || queryClient.isMutating(deleteMutationFilter) > 0)
          ) {
            eventDetails.cancel()
            return
          }
          setIsDeleteDialogOpen(open)
        }}
        onOpenChangeComplete={(open) => {
          if (!open) resetDeleteMCP()
        }}
      >
        {({ payload }) => (
          <AlertDialogContent
            finalFocus={() => {
              const fallback = payload?.fallbackFocus.current
              if (!fallback) return true
              const target =
                payload.adjacentFocusTargets.find((element) => element.isConnected) ??
                fallback.querySelector<HTMLElement>(':scope > div > button') ??
                fallback
              target.focus({ preventScroll: true })
              return false
            }}
          >
            {payload && (
              <>
                <AlertDialogHeader>
                  <AlertDialogTitle>{t(($) => $['mcp.delete'], { ns: 'tools' })}</AlertDialogTitle>
                  <AlertDialogDescription>
                    {t(($) => $['mcp.deleteConfirmTitle'], { ns: 'tools', mcp: payload.name })}
                  </AlertDialogDescription>
                </AlertDialogHeader>
                <AlertDialogFooter>
                  <AlertDialogCancelButton disabled={isDeleting}>
                    {t(($) => $['operation.cancel'], { ns: 'common' })}
                  </AlertDialogCancelButton>
                  <AlertDialogConfirmButton
                    loading={isDeleting}
                    onClick={() => handleDeleteConfirm(payload)}
                  >
                    {t(($) => $['operation.confirm'], { ns: 'common' })}
                  </AlertDialogConfirmButton>
                </AlertDialogFooter>
              </>
            )}
          </AlertDialogContent>
        )}
      </AlertDialog>
    </>
  )
}
export default MCPList
