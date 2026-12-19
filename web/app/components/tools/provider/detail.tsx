'use client'

import type {
  Collection,
  CustomCollectionBackend,
  Tool,
  WorkflowToolProviderRequest,
  WorkflowToolProviderResponse,
} from '../types'
import type { WorkflowToolDrawerPayload } from '@/app/components/tools/workflow-tool'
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
import { Button, buttonVariants } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import {
  Drawer,
  DrawerContent,
  DrawerPopup,
  DrawerPortal,
  DrawerTitle,
  DrawerViewport,
} from '@langgenius/dify-ui/drawer'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { StatusDot } from '@langgenius/dify-ui/status-dot'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import { LoadingPlaceholder } from '@/app/components/base/loading-placeholder'
import { ConfigurationMethodEnum } from '@/app/components/header/account-setting/model-provider-page/declarations'
import { modelCredentialDialog } from '@/app/components/header/account-setting/model-provider-page/model-modal/handle'
import { modelProviderDetailsQueryOptions } from '@/app/components/header/account-setting/model-provider-page/utils'
import Icon from '@/app/components/plugins/card/base/card-icon'
import Description from '@/app/components/plugins/card/base/description'
import OrgInfo from '@/app/components/plugins/card/base/org-info'
import EditCustomToolModal from '@/app/components/tools/edit-custom-collection-modal'
import { useCanManageTools } from '@/app/components/tools/hooks/use-tool-permissions'
import {
  selectBuiltinProviderTools,
  selectCustomCollection,
  selectWorkflowToolDetail,
} from '@/app/components/tools/utils/query-select'
import {
  toCustomCollectionUpdateBody,
  toWorkflowToolUpdateBody,
} from '@/app/components/tools/utils/request-body'
import { WorkflowToolDrawer } from '@/app/components/tools/workflow-tool'
import { reportRequestError } from '@/app/query-error-toast'
import { useCredentialPermissions } from '@/hooks/use-credential-permissions'
import { getPluginLanguage } from '@/i18n/metadata'
import { consoleClient, consoleQuery } from '@/service/console'
import { basePath } from '@/utils/var'
import { AuthHeaderPrefix, AuthType, CollectionType } from '../types'
import ToolItem from './tool-item'

const toolProvider = consoleClient.workspaces.current.toolProvider
const toolProviderQuery = consoleQuery.workspaces.current.toolProvider

type Props = {
  collection: Collection
  onHide: () => void
  onRefreshData: () => void
}

const ProviderDetail = ({ collection, onHide, onRefreshData }: Props) => {
  const { t } = useTranslation(['common', 'plugin', 'tools'])
  const locale = useLocale()
  const language = getPluginLanguage(locale)

  const isAuthed = collection.is_team_authorization
  const isBuiltIn = collection.type === CollectionType.builtIn
  const isModel = collection.type === CollectionType.model
  const { canUseCredential, canCreateCredential } = useCredentialPermissions()
  const canOpenCredentialSettings = isAuthed ? canUseCredential : canCreateCredential
  const canManageTools = useCanManageTools()
  const requestKey = `${collection.type}:${collection.id}:${collection.name}:${canManageTools}`
  const activeRequestKeyRef = useRef<string | null>(null)
  const [settledKey, setSettledKey] = useState<string | null>(null)
  const [readyProviderKey, setReadyProviderKey] = useState<string | null>(null)
  const isDetailLoading = settledKey !== requestKey
  const isProviderDetailReady = readyProviderKey === requestKey

  // Built-in providers without a plugin never require credentials, so only model providers
  // open a credential dialog here. Plugin providers use the plugin detail panel instead.
  const { data: modelProvider } = useQuery(
    consoleQuery.workspaces.current.modelProviders.summary.get.queryOptions({
      select: (response) => response.data.find((provider) => provider.provider === collection?.id),
    }),
  )
  const queryClient = useQueryClient()
  const showSettingAuthModal = async () => {
    if (!canOpenCredentialSettings || !isModel || !modelProvider) return

    try {
      const response = await queryClient.query({
        ...modelProviderDetailsQueryOptions(),
        staleTime: 'static',
      })
      const provider = response.data.find((item) => item.provider === modelProvider.provider)
      if (!provider) return
      modelCredentialDialog.openWithPayload({
        provider,
        configurateMethod: ConfigurationMethodEnum.predefinedModel,
        onSave: () => {
          onRefreshData()
        },
      })
    } catch {
      // The query cache reports the failed provider lookup.
    }
  }
  // custom provider
  const [customCollection, setCustomCollection] = useState<
    CustomCollectionBackend | WorkflowToolProviderResponse | null
  >(null)
  const [isShowEditCollectionToolModal, setIsShowEditCustomCollectionModal] = useState(false)
  const [showConfirmDelete, setShowConfirmDelete] = useState(false)

  const getCustomProvider = useCallback(
    (isActive: () => boolean = () => true): Promise<boolean> => {
      if (!canManageTools) return Promise.resolve(true)

      return toolProvider.api.get
        .get({ query: { provider: collection.name } })
        .then(selectCustomCollection)
        .then((res) => {
          if (!isActive()) return false
          if (
            res.credentials.auth_type === AuthType.apiKey &&
            !res.credentials.api_key_header_prefix
          ) {
            if (res.credentials.api_key_value)
              res.credentials.api_key_header_prefix = AuthHeaderPrefix.custom
          }
          setCustomCollection({
            ...res,
            labels: collection.labels,
            provider: collection.name,
          })
          return true
        })
        .catch((error: unknown) => {
          if (isActive()) reportRequestError(error)
          return false
        })
    },
    [canManageTools, collection.labels, collection.name],
  )

  // A successful write refreshes the cached tool-provider reads, such as the action lists the
  // settings drawer opens, and the policy refreshes the workflow tool catalog.
  const { mutateAsync: updateCustomCollection } = useMutation(
    toolProviderQuery.api.update.post.mutationOptions(),
  )
  const { mutateAsync: saveWorkflowToolProvider } = useMutation(
    toolProviderQuery.workflow.update.post.mutationOptions(),
  )

  const doUpdateCustomToolCollection = async (data: CustomCollectionBackend) => {
    if (!canManageTools) return

    try {
      await updateCustomCollection({ body: toCustomCollectionUpdateBody(data) })
    } catch (error) {
      reportRequestError(error)
      return
    }
    onRefreshData()
    const reloadKey = requestKey
    setSettledKey(null)
    setReadyProviderKey(null)
    const reloaded = await getCustomProvider(() => activeRequestKeyRef.current === reloadKey)
    if (activeRequestKeyRef.current === reloadKey) {
      if (reloaded) {
        // Use fresh data from form submission to avoid race condition with collection.labels
        setCustomCollection((prev) => (prev ? { ...prev, labels: data.labels } : null))
        setReadyProviderKey(reloadKey)
      }
      setSettledKey(reloadKey)
      setIsShowEditCustomCollectionModal(false)
    }
  }
  // workflow provider
  const [workflowToolDrawerOpen, setWorkflowToolDrawerOpen] = useState(false)
  const getWorkflowToolProvider = useCallback(
    (isActive: () => boolean = () => true): Promise<boolean> => {
      return toolProvider.workflow.get
        .get({ query: { workflow_tool_id: collection.id } })
        .then(selectWorkflowToolDetail)
        .then((res) => {
          if (!isActive()) return false
          const payload = {
            ...res,
            parameters:
              res.tool?.parameters.map((item) => {
                return {
                  name: item.name,
                  description: item.llm_description,
                  form: item.form,
                  required: item.required,
                  type: item.type,
                }
              }) || [],
            labels: res.tool?.labels || [],
          }
          setCustomCollection(payload)
          return true
        })
        .catch((error: unknown) => {
          if (isActive()) reportRequestError(error)
          return false
        })
    },
    [collection.id],
  )
  const updateWorkflowToolProvider = async (
    data: WorkflowToolProviderRequest &
      Partial<{
        workflow_app_id: string
        workflow_tool_id: string
      }>,
  ) => {
    if (!canManageTools) return

    try {
      await saveWorkflowToolProvider({ body: toWorkflowToolUpdateBody(data) })
    } catch (error) {
      reportRequestError(error)
      return
    }
    onRefreshData()
    const reloadKey = requestKey
    setWorkflowToolDrawerOpen(false)
    setSettledKey(null)
    setReadyProviderKey(null)
    const reloaded = await getWorkflowToolProvider(() => activeRequestKeyRef.current === reloadKey)
    if (activeRequestKeyRef.current === reloadKey) {
      if (reloaded) setReadyProviderKey(reloadKey)
      setSettledKey(reloadKey)
    }
  }
  const { mutate: removeCustomTool, isPending: isDeletingCustomTool } = useMutation(
    consoleQuery.workspaces.current.toolProvider.api.delete.post.mutationOptions({
      onSuccess: () => {
        setIsShowEditCustomCollectionModal(false)
        setShowConfirmDelete(false)
        onRefreshData()
      },
    }),
  )
  const { mutate: removeWorkflowTool, isPending: isDeletingWorkflowTool } = useMutation(
    consoleQuery.workspaces.current.toolProvider.workflow.delete.post.mutationOptions({
      onSuccess: () => {
        setWorkflowToolDrawerOpen(false)
        setShowConfirmDelete(false)
        onRefreshData()
      },
    }),
  )
  const isDeleting = isDeletingCustomTool || isDeletingWorkflowTool
  const handleConfirmDelete = () => {
    if (!canManageTools || isDeleting) return
    if (collection.type === CollectionType.custom)
      removeCustomTool({ body: { provider: collection.name } })
    else if (collection.type === CollectionType.workflow)
      removeWorkflowTool({ body: { workflow_tool_id: collection.id } })
  }

  // ToolList
  const [toolList, setToolList] = useState<Tool[]>([])
  const getProviderToolList = useCallback(
    (isActive: () => boolean = () => true) => {
      if (collection.type === CollectionType.workflow) return Promise.resolve()

      const request =
        collection.type === CollectionType.builtIn
          ? toolProvider.builtin.byProvider.tools.get({ params: { provider: collection.name } })
          : toolProvider.api.tools.get({ query: { provider: collection.name } })
      return request
        .then(selectBuiltinProviderTools)
        .then((list) => {
          if (isActive()) setToolList(list)
        })
        .catch((error: unknown) => {
          if (isActive()) reportRequestError(error)
        })
    },
    [collection.name, collection.type],
  )
  const visibleToolList = collection.type === CollectionType.workflow ? [] : toolList

  useEffect(() => {
    activeRequestKeyRef.current = requestKey
    let active = true
    const isActive = () => active
    const providerLoaded =
      collection.type === CollectionType.custom && canManageTools
        ? getCustomProvider(isActive)
        : collection.type === CollectionType.workflow
          ? getWorkflowToolProvider(isActive)
          : Promise.resolve(true)

    void Promise.all([providerLoaded, getProviderToolList(isActive)]).then(([isProviderLoaded]) => {
      if (!active) return
      setReadyProviderKey(isProviderLoaded ? requestKey : null)
      setSettledKey(requestKey)
    })

    return () => {
      active = false
      if (activeRequestKeyRef.current === requestKey) activeRequestKeyRef.current = null
    }
  }, [
    canManageTools,
    collection.type,
    getCustomProvider,
    getProviderToolList,
    getWorkflowToolProvider,
    requestKey,
  ])

  return (
    <Drawer
      open={!!collection}
      modal={false}
      disablePointerDismissal
      swipeDirection="right"
      onOpenChange={(open) => {
        if (!open) onHide()
      }}
    >
      <DrawerPortal>
        <DrawerViewport className="pointer-events-none">
          <DrawerPopup
            className={cn(
              'pointer-events-auto touch-auto justify-start bg-components-panel-bg! p-0! shadow-xl data-[swipe-direction=right]:top-2 data-[swipe-direction=right]:right-2 data-[swipe-direction=right]:bottom-2 data-[swipe-direction=right]:h-[calc(100dvh-16px)] data-[swipe-direction=right]:w-100 data-[swipe-direction=right]:max-w-[calc(100vw-1rem)] data-[swipe-direction=right]:rounded-2xl',
            )}
          >
            <DrawerContent>
              <div className="flex h-full flex-col p-4">
                <div className="shrink-0">
                  <div className="mb-3 flex">
                    <Icon
                      src={collection.icon}
                      darkSrc={collection.icon_dark}
                      category={collection.type === CollectionType.mcp ? 'mcp' : 'tool'}
                    />
                    <div className="ms-3 w-0 grow">
                      <div className="flex h-5 items-center">
                        <DrawerTitle
                          className="truncate system-md-semibold text-text-secondary"
                          title={collection.label[language]}
                        >
                          {collection.label[language]}
                        </DrawerTitle>
                      </div>
                      <div className="mt-0.5 mb-1 flex h-4 items-center justify-between">
                        {collection.type === CollectionType.workflow ||
                        collection.type === CollectionType.custom ? (
                          <div className="truncate system-xs-regular text-text-tertiary">
                            {collection.author &&
                              `${t(($) => $.author, { ns: 'tools' })} ${collection.author}`}
                          </div>
                        ) : (
                          <OrgInfo
                            packageNameClassName="w-auto"
                            orgName={collection.author}
                            packageName={collection.name}
                          />
                        )}
                      </div>
                    </div>
                    <div className="flex gap-1">
                      <IconButton
                        aria-label={t(($) => $['operation.close'], { ns: 'common' })}
                        onClick={onHide}
                      >
                        <span aria-hidden="true" className="i-ri-close-line size-4" />
                      </IconButton>
                    </div>
                  </div>
                </div>
                {!!collection.description[language] && (
                  <Description
                    text={collection.description[language]}
                    descriptionLineRows={2}
                  ></Description>
                )}
                <div className="-mx-4 flex gap-1 border-b-[0.5px] border-divider-subtle px-4">
                  {/* An editor without the loaded provider would save an empty collection over it. */}
                  {collection.type === CollectionType.custom &&
                    !isDetailLoading &&
                    ((isProviderDetailReady && customCollection) || !canManageTools) && (
                      <Button
                        className={cn('my-3 w-full shrink-0')}
                        onClick={() => setIsShowEditCustomCollectionModal(true)}
                        disabled={!canManageTools}
                      >
                        <span
                          aria-hidden
                          className="i-ri-equalizer-2-line size-4 text-components-button-secondary-text"
                        />
                        <div className="system-sm-medium text-text-secondary">
                          {t(($) => $['createTool.editAction'], { ns: 'tools' })}
                        </div>
                      </Button>
                    )}
                  {collection.type === CollectionType.workflow &&
                    !isDetailLoading &&
                    isProviderDetailReady &&
                    customCollection && (
                      <>
                        <a
                          href={`${basePath}/app/${(customCollection as WorkflowToolProviderResponse).workflow_app_id}/workflow`}
                          rel="noreferrer"
                          target="_blank"
                          className={cn(
                            buttonVariants({ variant: 'primary' }),
                            'my-3 h-8 min-w-0 flex-1 rounded-lg py-2',
                          )}
                        >
                          <span className="min-w-0 truncate system-sm-medium">
                            {t(($) => $.openInStudio, { ns: 'tools' })}
                          </span>
                          <span
                            aria-hidden
                            className="i-ri-arrow-right-up-line size-4 shrink-0 rtl:-scale-x-100"
                          />
                        </a>
                        <Button
                          variant="secondary"
                          className={cn('my-3 h-8 min-w-0 flex-1 rounded-lg py-2')}
                          onClick={() => setWorkflowToolDrawerOpen(true)}
                          disabled={!canManageTools}
                        >
                          <span
                            aria-hidden
                            className="i-ri-equalizer-2-line size-4 shrink-0 text-components-button-secondary-text"
                          />
                          <span className="min-w-0 truncate system-sm-medium text-components-button-secondary-text">
                            {t(($) => $['createTool.editAction'], { ns: 'tools' })}
                          </span>
                        </Button>
                      </>
                    )}
                </div>
                <div className="flex min-h-0 flex-1 flex-col pt-3">
                  {isDetailLoading && (
                    <div className="flex h-50">
                      <LoadingPlaceholder className="h-full" />
                    </div>
                  )}
                  {!isDetailLoading && (
                    <>
                      <div className="shrink-0">
                        {(collection.type === CollectionType.builtIn ||
                          collection.type === CollectionType.model) &&
                          isAuthed && (
                            <div className="mb-1 flex h-6 items-center justify-between system-sm-semibold-uppercase text-text-secondary">
                              {t(($) => $['detailPanel.actionNum'], {
                                ns: 'plugin',
                                num: visibleToolList.length,
                                action: visibleToolList.length > 1 ? 'actions' : 'action',
                              })}
                              {isModel && (
                                <Button
                                  variant="secondary"
                                  size="sm"
                                  onClick={showSettingAuthModal}
                                  disabled={!canOpenCredentialSettings}
                                >
                                  <StatusDot status="success" />
                                  {t(($) => $['auth.authorized'], { ns: 'tools' })}
                                </Button>
                              )}
                            </div>
                          )}
                        {isModel && !isAuthed && (
                          <>
                            <div className="system-sm-semibold-uppercase text-text-secondary">
                              <span className="">
                                {t(($) => $.includeToolNum, {
                                  ns: 'tools',
                                  num: visibleToolList.length,
                                  action: visibleToolList.length > 1 ? 'actions' : 'action',
                                }).toLocaleUpperCase()}
                              </span>
                              <span className="px-1">·</span>
                              <span className="text-util-colors-orange-orange-600">
                                {t(($) => $['auth.setup'], { ns: 'tools' }).toLocaleUpperCase()}
                              </span>
                            </div>
                            <Button
                              variant="primary"
                              className={cn('my-3 w-full shrink-0')}
                              onClick={showSettingAuthModal}
                              disabled={!canOpenCredentialSettings}
                            >
                              {t(($) => $['auth.unauthorized'], { ns: 'tools' })}
                            </Button>
                          </>
                        )}
                        {collection.type === CollectionType.custom && (
                          <div className="system-sm-semibold-uppercase text-text-secondary">
                            <span className="">
                              {t(($) => $.includeToolNum, {
                                ns: 'tools',
                                num: visibleToolList.length,
                                action: visibleToolList.length > 1 ? 'actions' : 'action',
                              }).toLocaleUpperCase()}
                            </span>
                          </div>
                        )}
                        {collection.type === CollectionType.workflow && (
                          <div className="system-sm-semibold-uppercase text-text-secondary">
                            <span className="">
                              {t(($) => $['createTool.toolInput.title'], {
                                ns: 'tools',
                              }).toLocaleUpperCase()}
                            </span>
                          </div>
                        )}
                      </div>
                      <div className="mt-1 flex-1 overflow-y-auto py-2">
                        {collection.type !== CollectionType.workflow &&
                          visibleToolList.map((tool) => (
                            <ToolItem
                              key={tool.name}
                              disabled={false}
                              collection={collection}
                              tool={tool}
                              isBuiltIn={isBuiltIn}
                            />
                          ))}
                        {collection.type === CollectionType.workflow &&
                          isProviderDetailReady &&
                          (customCollection as WorkflowToolProviderResponse)?.tool?.parameters.map(
                            (item) => (
                              <div key={item.name} className="mb-1 py-1">
                                <div className="mb-1 flex items-center gap-2">
                                  <span className="code-sm-semibold text-text-secondary">
                                    {item.name}
                                  </span>
                                  <span className="system-xs-regular text-text-tertiary">
                                    {item.type}
                                  </span>
                                  <span className="system-xs-medium text-text-warning-secondary">
                                    {item.required
                                      ? t(($) => $['createTool.toolInput.required'], {
                                          ns: 'tools',
                                        })
                                      : ''}
                                  </span>
                                </div>
                                <div className="system-xs-regular text-text-tertiary">
                                  {item.llm_description}
                                </div>
                              </div>
                            ),
                          )}
                      </div>
                    </>
                  )}
                </div>
                {canManageTools && (
                  <EditCustomToolModal
                    open={isShowEditCollectionToolModal}
                    payload={customCollection}
                    onHide={() => setIsShowEditCustomCollectionModal(false)}
                    onEdit={doUpdateCustomToolCollection}
                    onRemove={() => setShowConfirmDelete(true)}
                  />
                )}
                {canManageTools && (
                  <WorkflowToolDrawer
                    open={workflowToolDrawerOpen}
                    payload={customCollection as unknown as WorkflowToolDrawerPayload}
                    onHide={() => setWorkflowToolDrawerOpen(false)}
                    onRemove={() => setShowConfirmDelete(true)}
                    onSave={updateWorkflowToolProvider}
                  />
                )}
                <AlertDialog
                  open={showConfirmDelete}
                  onOpenChange={(open, eventDetails) => {
                    if (!open && isDeleting) {
                      eventDetails.cancel()
                      return
                    }
                    if (!open) setShowConfirmDelete(false)
                  }}
                >
                  <AlertDialogContent>
                    <AlertDialogHeader>
                      <AlertDialogTitle>
                        {t(($) => $['createTool.deleteToolConfirmTitle'], { ns: 'tools' })}
                      </AlertDialogTitle>
                      <AlertDialogDescription>
                        {t(($) => $['createTool.deleteToolConfirmContent'], { ns: 'tools' })}
                      </AlertDialogDescription>
                    </AlertDialogHeader>
                    <AlertDialogFooter>
                      <AlertDialogCancelButton disabled={isDeleting}>
                        {t(($) => $['operation.cancel'], { ns: 'common' })}
                      </AlertDialogCancelButton>
                      <AlertDialogConfirmButton loading={isDeleting} onClick={handleConfirmDelete}>
                        {t(($) => $['operation.confirm'], { ns: 'common' })}
                      </AlertDialogConfirmButton>
                    </AlertDialogFooter>
                  </AlertDialogContent>
                </AlertDialog>
              </div>
            </DrawerContent>
          </DrawerPopup>
        </DrawerViewport>
      </DrawerPortal>
    </Drawer>
  )
}
export default ProviderDetail
