import type { ReactNode } from 'react'
import type { DeleteMCPDialogPayload } from './delete-mcp-dialog-content'
import type { ToolWithProvider } from '@/app/components/workflow/types'
import { AlertDialog, createAlertDialogHandle } from '@langgenius/dify-ui/alert-dialog'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { createDialogHandle, Dialog, DialogTrigger } from '@langgenius/dify-ui/dialog'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LoadError } from '@/app/components/base/load-error'
import { ToolProviderScrollArea } from '@/app/components/integrations/tool-provider-scroll-area'
import { ToolProviderToolbar } from '@/app/components/integrations/tool-provider-toolbar'
import { STEP_BY_STEP_TOUR_TARGETS } from '@/app/components/step-by-step-tour/target-registry'
import { useCanManageMCP } from '@/app/components/tools/hooks/use-tool-permissions'
import { useDocLink } from '@/context/i18n'
import { consoleQuery } from '@/service/console'
import { getAdjacentFocusTargets } from '@/utils/get-adjacent-focus-targets'
import { toolsContentInsetClassNames, toolsUnifiedContentFrameClassName } from '../content-inset'
import { CreateEntryCard, CreateEntryCardButton } from '../provider/create-entry-card'
import { selectToolsWithProvider } from '../utils/query-select'
import { DeleteMCPDialogContent } from './delete-mcp-dialog-content'
import MCPDetailPanel from './detail/provider-detail'
import { MCPDialogContent } from './modal'
import MCPCard, { MCPCardSkeleton } from './provider-card'

type MCPListProps = {
  layout: (parts: { body: ReactNode; toolbar: ReactNode }) => ReactNode
}

type MutationResult = {
  result?: string
}

export function MCPList({ layout }: MCPListProps) {
  const { t } = useTranslation(['tools'])
  const docLink = useDocLink()
  const canManageMCP = useCanManageMCP()
  const queryClient = useQueryClient()
  const [keywords, setKeywords] = useState('')
  const providersQuery = useQuery(
    consoleQuery.workspaces.current.toolProviders.get.queryOptions({
      input: { query: { type: 'mcp' } },
      select: selectToolsWithProvider,
      meta: { errorToast: false },
    }),
  )
  const filteredProviders = providersQuery.data?.filter(({ name }) =>
    name.toLowerCase().includes(keywords.toLowerCase()),
  )

  const listRef = useRef<HTMLDivElement>(null)
  const cardItemsRef = useRef(new Map<string, HTMLDivElement>())
  const deletedAdjacentCardsRef = useRef<HTMLElement[] | null>(null)
  const [createDialog] = useState(() => createDialogHandle())
  const [deleteDialog] = useState(() => createAlertDialogHandle<DeleteMCPDialogPayload>())
  const [current, setCurrent] = useState<{ id: string; authorizeOnOpen: boolean }>()
  // The edited provider outlives `open`, so the dialog keeps its content while it closes.
  const [editing, setEditing] = useState<{ open: boolean; provider: ToolWithProvider }>()

  const findProvider = (id: string | undefined) =>
    providersQuery.data?.find((provider) => provider.id === id)
  // The detail makes way for the edit dialog and returns after it.
  const detailProvider = editing?.open ? undefined : findProvider(current?.id)

  const creation = useMutation(
    consoleQuery.workspaces.current.toolProvider.mcp.post.mutationOptions(),
  )
  const update = useMutation(consoleQuery.workspaces.current.toolProvider.mcp.put.mutationOptions())
  const deleteOperation = consoleQuery.workspaces.current.toolProvider.mcp.delete
  const { mutate: deleteMCP, isPending: isDeleting } = useMutation(
    deleteOperation.mutationOptions(),
  )
  const hasPendingDeletion = () =>
    queryClient.isMutating({ mutationKey: deleteOperation.mutationKey(), exact: true }) > 0

  const closeEditDialog = () => setEditing((session) => session && { ...session, open: false })

  const handleEdit = (providerID: string) => {
    const provider = findProvider(providerID)
    if (provider) setEditing({ open: true, provider })
  }

  const getAdjacentCards = (providerID: string) =>
    getAdjacentFocusTargets(cardItemsRef.current.get(providerID), (sibling) =>
      sibling.querySelector<HTMLElement>(':scope > button, :scope > div > button'),
    )

  const handleDelete = (providerID: string) => {
    const provider = findProvider(providerID)
    if (!provider) return

    deleteDialog.openWithPayload({
      id: provider.id,
      name: provider.name,
      adjacentFocusTargets: getAdjacentCards(providerID),
    })
  }

  const handleDeleted = ({ id, adjacentFocusTargets }: DeleteMCPDialogPayload) => {
    setCurrent((selection) => (selection?.id === id ? undefined : selection))
    deletedAdjacentCardsRef.current = adjacentFocusTargets
  }

  const handleDeleteConfirm = (payload: DeleteMCPDialogPayload) => {
    if (hasPendingDeletion()) return

    deleteMCP(
      { query: { provider_id: payload.id } },
      {
        onSuccess: (response) => {
          if ((response as MutationResult).result !== 'success') return

          handleDeleted(payload)
          deleteDialog.close()
        },
      },
    )
  }

  const getFocusAfterDeletion = () => {
    const adjacentCards = deletedAdjacentCardsRef.current
    deletedAdjacentCardsRef.current = null
    const list = listRef.current
    if (!adjacentCards || !list) return true

    const target =
      adjacentCards.find((element) => element.isConnected) ??
      list.querySelector<HTMLElement>(':scope > div > button') ??
      list
    target.focus({ preventScroll: true })
    return false
  }

  return (
    <>
      {layout({
        toolbar: (
          <ToolProviderToolbar keywords={keywords} onKeywordsChange={setKeywords}>
            {canManageMCP && (
              <DialogTrigger
                handle={createDialog}
                render={
                  <Button
                    variant="secondary"
                    className="px-3!"
                    data-step-by-step-tour-target={STEP_BY_STEP_TOUR_TARGETS.integrationMcpAdd}
                    title={t(($) => $['mcp.create.cardTitle'], { ns: 'tools' })}
                  />
                }
              >
                <span aria-hidden className="i-ri-add-line size-4 shrink-0" />
                {t(($) => $['mcp.create.cardTitle'], { ns: 'tools' })}
              </DialogTrigger>
            )}
          </ToolProviderToolbar>
        ),
        body: (
          <ToolProviderScrollArea isLoading={providersQuery.isPending}>
            {providersQuery.isLoadingError ? (
              <LoadError
                isRetrying={providersQuery.isFetching}
                onRetry={() => void providersQuery.refetch()}
              />
            ) : (
              <div
                ref={listRef}
                tabIndex={-1}
                className={cn(
                  'relative grid shrink-0 grid-cols-1 content-start gap-4 pt-2 pb-4 focus-visible:outline-2 focus-visible:outline-state-accent-solid sm:grid-cols-2 md:grid-cols-3',
                  toolsContentInsetClassNames.compact,
                  toolsUnifiedContentFrameClassName,
                  providersQuery.isPending && 'h-[calc(100vh-136px)] overflow-hidden',
                )}
              >
                {providersQuery.isPending &&
                  Array.from({ length: 6 }, (_, index) => <MCPCardSkeleton key={index} />)}
                {providersQuery.data?.length === 0 && canManageMCP && (
                  <CreateEntryCard
                    linkText={t(($) => $['mcp.create.cardLink'], { ns: 'tools' })}
                    linkUrl={docLink('/use-dify/workspace/tools#mcp')}
                  >
                    <DialogTrigger
                      handle={createDialog}
                      render={
                        <CreateEntryCardButton
                          title={t(($) => $['mcp.create.cardTitle'], { ns: 'tools' })}
                        />
                      }
                    />
                  </CreateEntryCard>
                )}
                {filteredProviders?.map((provider, index) => (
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
                      currentProvider={detailProvider}
                      handleSelect={(id) => setCurrent({ id, authorizeOnOpen: false })}
                      onEdit={handleEdit}
                      onDelete={handleDelete}
                    />
                  </div>
                ))}
              </div>
            )}
          </ToolProviderScrollArea>
        ),
      })}
      <MCPDetailPanel
        detail={detailProvider}
        onHide={() => setCurrent(undefined)}
        onEdit={handleEdit}
        onDeleted={handleDeleted}
        getAdjacentCards={getAdjacentCards}
        finalFocus={getFocusAfterDeletion}
        authorizeOnOpen={!!current?.authorizeOnOpen}
        onAuthorizeStarted={() =>
          setCurrent((selection) => selection && { ...selection, authorizeOnOpen: false })
        }
      />
      {canManageMCP && (
        <>
          <Dialog handle={createDialog} disablePointerDismissal>
            <MCPDialogContent
              isSaving={creation.isPending}
              onSave={(info) =>
                creation.mutate(
                  { body: info },
                  {
                    onSuccess: ({ id }) => {
                      createDialog.close()
                      setCurrent({ id, authorizeOnOpen: true })
                    },
                  },
                )
              }
            />
          </Dialog>
          <Dialog
            open={!!editing?.open}
            disablePointerDismissal
            onOpenChange={(open) => {
              if (!open) closeEditDialog()
            }}
          >
            {editing && (
              <MCPDialogContent
                key={editing.provider.id}
                data={editing.provider}
                isSaving={update.isPending}
                onSave={(info) =>
                  update.mutate(
                    { body: { ...info, provider_id: editing.provider.id } },
                    {
                      onSuccess: (response) => {
                        if ((response as MutationResult).result !== 'success') return

                        closeEditDialog()
                        setCurrent({ id: editing.provider.id, authorizeOnOpen: true })
                      },
                    },
                  )
                }
              />
            )}
          </Dialog>
        </>
      )}
      <AlertDialog
        handle={deleteDialog}
        onOpenChange={(open, details) => {
          if (!open && details.reason !== 'imperative-action' && hasPendingDeletion())
            details.cancel()
        }}
      >
        {({ payload }) =>
          payload && (
            <DeleteMCPDialogContent
              name={payload.name}
              isDeleting={isDeleting}
              onConfirm={() => handleDeleteConfirm(payload)}
              finalFocus={getFocusAfterDeletion}
            />
          )
        }
      </AlertDialog>
    </>
  )
}
