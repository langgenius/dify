import type { DeleteMCPDialogPayload } from '../delete-mcp-dialog-content'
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
import { Button } from '@langgenius/dify-ui/button'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { SheetClose, SheetTitle } from '@langgenius/dify-ui/sheet'
import { StatusDot } from '@langgenius/dify-ui/status-dot'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import copy from 'copy-to-clipboard'
import { useEffect, useEffectEvent, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LoadError } from '@/app/components/base/load-error'
import Icon from '@/app/components/plugins/card/base/card-icon'
import { useCanManageMCP } from '@/app/components/tools/hooks/use-tool-permissions'
import { openOAuthPopup } from '@/hooks/use-oauth'
import { consoleQuery } from '@/service/console'
import { selectToolProviderTools } from '../../utils/query-select'
import { DeleteMCPDialogContent } from '../delete-mcp-dialog-content'
import OperationMenu from './operation-menu'
import ToolItem, { MCPToolItemSkeleton } from './tool-item'

type Props = {
  detail: ToolWithProvider
  onEdit: (providerID: string) => void
  onDeleted: (deleted: DeleteMCPDialogPayload) => void
  getAdjacentCards: (providerID: string) => HTMLElement[]
  /** Starts authorization when the content mounts, for a server that was just saved. */
  authorizeOnOpen: boolean
  onAuthorizeStarted: () => void
}

const MCPDetailContent = ({
  detail,
  onEdit,
  onDeleted,
  getAdjacentCards,
  authorizeOnOpen,
  onAuthorizeStarted,
}: Props) => {
  const { t } = useTranslation(['common', 'tools'])
  const canManageMCP = useCanManageMCP()
  const queryClient = useQueryClient()
  const updateButtonRef = useRef<HTMLButtonElement>(null)
  const closeButtonRef = useRef<HTMLButtonElement>(null)
  const [deleteDialog] = useState(() => createAlertDialogHandle<DeleteMCPDialogPayload>())
  const [isShowUpdateConfirm, setIsShowUpdateConfirm] = useState(false)

  const toolsQuery = useQuery(
    consoleQuery.workspaces.current.toolProvider.mcp.tools.byProviderId.get.queryOptions({
      input: { params: { provider_id: detail.id } },
      enabled: detail.is_team_authorization,
      select: selectToolProviderTools,
      meta: { errorToast: false },
    }),
  )
  const { mutate: updateTools, isPending: isUpdating } = useMutation(
    consoleQuery.workspaces.current.toolProvider.mcp.update.byProviderId.get.mutationOptions({
      onSuccess: () => setIsShowUpdateConfirm(false),
    }),
  )
  const { mutate: authorizeMcp, isPending: isAuthorizing } = useMutation(
    consoleQuery.workspaces.current.toolProvider.mcp.auth.post.mutationOptions({
      onSuccess: (response, { body }) => {
        const refreshTools = () => updateTools({ params: { provider_id: body.provider_id } })
        if (response.result === 'success') refreshTools()
        else if (response.authorization_url)
          openOAuthPopup(response.authorization_url, refreshTools)
      },
    }),
  )
  const deleteOperation = consoleQuery.workspaces.current.toolProvider.mcp.delete
  const { mutate: deleteMCP, isPending: isDeleting } = useMutation(
    deleteOperation.mutationOptions(),
  )
  const hasPendingDeletion = () =>
    queryClient.isMutating({ mutationKey: deleteOperation.mutationKey(), exact: true }) > 0
  const toolList = toolsQuery.data?.tools ?? []

  const handleUpdateTools = () => updateTools({ params: { provider_id: detail.id } })

  const handleDeleteConfirm = (payload: DeleteMCPDialogPayload) => {
    if (!canManageMCP || hasPendingDeletion()) return

    deleteMCP(
      { query: { provider_id: payload.id } },
      {
        onSuccess: (response) => {
          if ((response as { result?: string }).result !== 'success') return

          onDeleted(payload)
          deleteDialog.close()
        },
      },
    )
  }

  const handleAuthorize = () => {
    onAuthorizeStarted()
    authorizeMcp({ body: { provider_id: detail.id } })
  }

  const hasAuthorizedOnOpenRef = useRef(false)
  const authorizeOnMount = useEffectEvent(handleAuthorize)
  useEffect(() => {
    if (!authorizeOnOpen || hasAuthorizedOnOpenRef.current) return

    hasAuthorizedOnOpenRef.current = true
    authorizeOnMount()
  }, [authorizeOnOpen])

  const identifierLabel = t(($) => $['mcp.identifier'], { ns: 'tools' })
  const serverUrlLabel = t(($) => $['mcp.modal.serverUrl'], { ns: 'tools' })

  return (
    <>
      <div className="shrink-0 border-b border-divider-subtle bg-components-panel-bg p-4 pb-3">
        <div className="flex">
          <Icon src={detail.icon} darkSrc={detail.icon_dark} category="mcp" />
          <div className="ms-3 w-0 grow">
            <div className="flex h-5 items-center">
              <SheetTitle className="sr-only">{detail.name}</SheetTitle>
              <div aria-hidden="true" className="truncate system-md-semibold text-text-primary">
                {detail.name}
              </div>
            </div>
            <div className="mt-0.5 flex items-center gap-1">
              <Tooltip>
                <TooltipTrigger
                  render={
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      className="h-auto shrink-0 rounded bg-transparent p-0 text-start system-xs-regular text-text-secondary hover:bg-transparent"
                      onClick={() => copy(detail.server_identifier || '')}
                    >
                      {detail.server_identifier}
                      <span className="sr-only"> {identifierLabel}</span>
                    </Button>
                  }
                />
                <TooltipContent>{identifierLabel}</TooltipContent>
              </Tooltip>
              <div className="shrink-0 system-xs-regular text-text-quaternary">·</div>
              <Tooltip>
                <TooltipTrigger
                  render={
                    <div className="truncate system-xs-regular text-text-secondary">
                      <span className="sr-only">{`${serverUrlLabel}: `}</span>
                      {detail.server_url}
                    </div>
                  }
                />
                <TooltipContent>{serverUrlLabel}</TooltipContent>
              </Tooltip>
            </div>
          </div>
          <div className="flex gap-1">
            {canManageMCP && (
              <OperationMenu
                onEdit={() => onEdit(detail.id)}
                onRemove={() =>
                  deleteDialog.openWithPayload({
                    id: detail.id,
                    name: detail.name,
                    adjacentFocusTargets: getAdjacentCards(detail.id),
                  })
                }
              />
            )}
            <SheetClose
              ref={closeButtonRef}
              render={
                <IconButton size="lg" aria-label={t(($) => $['operation.close'], { ns: 'common' })}>
                  <span aria-hidden className="i-ri-close-line size-4" />
                </IconButton>
              }
            />
          </div>
        </div>
        <div className="mt-5">
          {!isAuthorizing && detail.is_team_authorization && (
            <Button
              variant="secondary"
              className="w-full"
              onClick={handleAuthorize}
              disabled={!canManageMCP}
            >
              <StatusDot status="success" />
              {t(($) => $['auth.authorized'], { ns: 'tools' })}
            </Button>
          )}
          {!detail.is_team_authorization && !isAuthorizing && (
            <Button
              variant="primary"
              className="w-full"
              onClick={handleAuthorize}
              disabled={!canManageMCP}
            >
              {t(($) => $['mcp.authorize'], { ns: 'tools' })}
            </Button>
          )}
          {isAuthorizing && (
            <Button variant="primary" className="w-full" disabled>
              <span aria-hidden className="i-ri-loader-2-line size-4 animate-spin" />
              {t(($) => $['mcp.authorizing'], { ns: 'tools' })}
            </Button>
          )}
        </div>
      </div>
      <div className="flex min-h-0 flex-1 flex-col">
        {(toolsQuery.isLoading || isUpdating) && (
          <>
            <div className="flex shrink-0 justify-between gap-2 px-4 pt-2 pb-1">
              <div role="status" className="flex h-6 items-center">
                {!isUpdating && (
                  <div className="system-sm-semibold-uppercase text-text-secondary">
                    {t(($) => $['mcp.gettingTools'], { ns: 'tools' })}
                  </div>
                )}
                {isUpdating && (
                  <div className="system-sm-semibold-uppercase text-text-secondary">
                    {t(($) => $['mcp.updateTools'], { ns: 'tools' })}
                  </div>
                )}
              </div>
              <div></div>
            </div>
            <div className="flex min-h-0 w-full flex-1 flex-col gap-2 overflow-hidden px-4 pb-4">
              {Array.from({ length: 5 }, (_, index) => (
                <MCPToolItemSkeleton key={index} />
              ))}
            </div>
          </>
        )}
        {!isUpdating && detail.is_team_authorization && toolsQuery.isLoadingError && (
          <div className="flex size-full flex-col items-center justify-center">
            <LoadError
              isRetrying={toolsQuery.isFetching}
              onRetry={() => void toolsQuery.refetch()}
            />
          </div>
        )}
        {!isUpdating && detail.is_team_authorization && toolsQuery.data && !toolList.length && (
          <div className="flex size-full flex-col items-center justify-center">
            <div className="mb-3 system-sm-regular text-text-tertiary">
              {t(($) => $['mcp.toolsEmpty'], { ns: 'tools' })}
            </div>
            <Button
              ref={updateButtonRef}
              variant="primary"
              onClick={handleUpdateTools}
              disabled={!canManageMCP}
            >
              {t(($) => $['mcp.getTools'], { ns: 'tools' })}
            </Button>
          </div>
        )}
        {!isUpdating && toolList.length > 0 && (
          <>
            <div className="flex shrink-0 justify-between gap-2 px-4 pt-2 pb-1">
              <div className="flex h-6 items-center">
                {toolList.length > 1 && (
                  <div className="system-sm-semibold-uppercase text-text-secondary">
                    {t(($) => $['mcp.toolsNum'], { ns: 'tools', count: toolList.length })}
                  </div>
                )}
                {toolList.length === 1 && (
                  <div className="system-sm-semibold-uppercase text-text-secondary">
                    {t(($) => $['mcp.onlyTool'], { ns: 'tools' })}
                  </div>
                )}
              </div>
              <div>
                <Button
                  ref={updateButtonRef}
                  size="sm"
                  onClick={() => setIsShowUpdateConfirm(true)}
                  disabled={!canManageMCP}
                >
                  <span aria-hidden className="i-ri-loop-left-line size-3.5" />
                  {t(($) => $['mcp.update'], { ns: 'tools' })}
                </Button>
              </div>
            </div>
            <div className="flex min-h-0 w-full flex-1 flex-col gap-2 overflow-y-auto overscroll-contain px-4 pb-4">
              {toolList.map((tool) => (
                <ToolItem key={`${detail.id}${tool.name}`} tool={tool} />
              ))}
            </div>
          </>
        )}

        {!isUpdating && !detail.is_team_authorization && (
          <div className="flex size-full flex-col items-center justify-center">
            {!isAuthorizing && (
              <div className="mb-1 system-md-medium text-text-secondary">
                {t(($) => $['mcp.authorizingRequired'], { ns: 'tools' })}
              </div>
            )}
            {isAuthorizing && (
              <div className="mb-1 system-md-medium text-text-secondary">
                {t(($) => $['mcp.authorizing'], { ns: 'tools' })}
              </div>
            )}
            <div className="system-sm-regular text-text-tertiary">
              {t(($) => $['mcp.authorizeTip'], { ns: 'tools' })}
            </div>
          </div>
        )}
      </div>
      <AlertDialog
        open={canManageMCP && isShowUpdateConfirm}
        onOpenChange={(open, eventDetails) => {
          if (isUpdating) {
            eventDetails.cancel()
            return
          }
          if (!open) setIsShowUpdateConfirm(false)
        }}
      >
        <AlertDialogContent finalFocus={() => updateButtonRef.current ?? closeButtonRef.current}>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {t(($) => $['mcp.toolUpdateConfirmTitle'], { ns: 'tools' })}
            </AlertDialogTitle>
            <AlertDialogDescription>
              {t(($) => $['mcp.toolUpdateConfirmContent'], { ns: 'tools' })}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancelButton disabled={isUpdating}>
              {t(($) => $['operation.cancel'], { ns: 'common' })}
            </AlertDialogCancelButton>
            <AlertDialogConfirmButton
              tone="default"
              loading={isUpdating}
              onClick={handleUpdateTools}
            >
              {t(($) => $['operation.confirm'], { ns: 'common' })}
            </AlertDialogConfirmButton>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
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
            />
          )
        }
      </AlertDialog>
    </>
  )
}

export default MCPDetailContent
