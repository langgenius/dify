import type {
  DatasourceCredentialResponse,
  DatasourceProviderAuthResponse,
} from '@dify/contracts/api/console/auth/types.gen'
import type { ReactNode } from 'react'
import type { EditedApiKey } from '@/app/components/plugins/plugin-auth/authorize/api-key-dialog'
import type { PluginDetail } from '@/app/components/plugins/types'
import { AlertDialog, createAlertDialogHandle } from '@langgenius/dify-ui/alert-dialog'
import { Badge } from '@langgenius/dify-ui/badge'
import { createDialogHandle, Dialog } from '@langgenius/dify-ui/dialog'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { PluginIdentityArtwork } from '@/app/components/plugins/marketplace/plugin-identity-icon'
import { ApiKeyDialogContent } from '@/app/components/plugins/plugin-auth/authorize/api-key-dialog'
import { DeleteCredentialDialogContent } from '@/app/components/plugins/plugin-auth/delete-credential-dialog-content'
import { useDeletePluginCredentialHook } from '@/app/components/plugins/plugin-auth/hooks/use-credential'
import { useIsSavingApiKey } from '@/app/components/plugins/plugin-auth/hooks/use-credential-saving'
import { usePluginAuthAction } from '@/app/components/plugins/plugin-auth/hooks/use-plugin-auth-action'
import { AuthCategory } from '@/app/components/plugins/plugin-auth/types'
import { CollectionType } from '@/app/components/tools/types'
import { toast } from '@/app/notifications'
import { useCredentialPermissions } from '@/hooks/use-credential-permissions'
import { useRenderI18nObject } from '@/hooks/use-i18n'
import { openOAuthPopup } from '@/hooks/use-oauth'
import { consoleQuery } from '@/service/console'
import { invalidateQueryKeys } from '@/service/query-invalidation'
import Configure from './configure'
import Item from './item'
import DataSourcePluginActions from './plugin-actions'
import { providerConfigToFormSchema } from './utils'

const getPluginVersion = (uniqueIdentifier?: string) => {
  return uniqueIdentifier?.match(/:([^:@]+)@/)?.[1]
}

function CardHeader({ children }: { children: ReactNode }) {
  return (
    <div className="flex flex-wrap items-center gap-3 overflow-hidden px-3 pt-3 pb-2">
      {children}
    </div>
  )
}

function CredentialsHeading() {
  const { t } = useTranslation(['plugin'])

  return (
    <div className="flex h-4 items-center ps-3 system-xs-medium text-text-tertiary">
      {t(($) => $['auth.connectedWorkspace'], { ns: 'plugin' })}
      <div className="ms-3 h-px grow bg-divider-subtle"></div>
    </div>
  )
}

export function CardSkeleton() {
  return (
    <div aria-hidden className="rounded-xl bg-background-section-burn">
      <CardHeader>
        <Skeleton className="size-8 rounded-lg" />
        <div className="min-w-0 grow basis-40">
          <SkeletonText className="w-32 system-md-medium" />
        </div>
        <Skeleton className="h-8 w-28 rounded-lg" />
      </CardHeader>
      <CredentialsHeading />
      <div className="p-3 pt-2">
        <div className="flex h-10 items-center rounded-lg bg-components-panel-on-panel-item-bg ps-3 pe-1 shadow-xs">
          <SkeletonText className="w-28 system-sm-medium" />
        </div>
      </div>
    </div>
  )
}

type CardProps = {
  item: DatasourceProviderAuthResponse
  pluginDetail?: PluginDetail
  onPluginUpdate?: (isDelete?: boolean) => void
}

export function Card({ item, pluginDetail, onPluginUpdate }: CardProps) {
  const { t } = useTranslation(['common', 'datasetDocuments', 'plugin'])
  const queryClient = useQueryClient()
  const { canUseCredential, canCreateCredential, canManageCredential } = useCredentialPermissions()
  const renderI18nObject = useRenderI18nObject()
  const { icon, label, credentials_list, credential_schema } = item
  const providerLabel = renderI18nObject(label)
  const fallbackPluginVersion = getPluginVersion(item.plugin_unique_identifier)
  const pluginPayload = {
    category: AuthCategory.datasource,
    provider: `${item.plugin_id}/${item.name}`,
    providerType: CollectionType.datasource,
  }
  const { doingAction, handleRename, handleSetDefault } = usePluginAuthAction(pluginPayload)
  const [apiKeyDialog] = useState(() => createDialogHandle<EditedApiKey>())
  const isSavingApiKey = useIsSavingApiKey(pluginPayload)
  const [deleteDialog] = useState(() => createAlertDialogHandle<string>())
  const { mutateAsync: deleteCredential, isPending: isDeleting } =
    useDeletePluginCredentialHook(pluginPayload)
  const handleDelete = async (credentialId: string) => {
    if (isDeleting || doingAction || !canManageCredential) return
    try {
      await deleteCredential({ credential_id: credentialId })
    } catch {
      return
    }
    toast.success(t(($) => $['api.actionSuccess'], { ns: 'common' }))
    deleteDialog.close()
  }
  // The popup finishes outside this page, so no mutation refreshes what it changed.
  const refreshAfterOAuth = () => {
    void invalidateQueryKeys(queryClient, [
      consoleQuery.auth.plugin.datasource.list.get.key(),
      consoleQuery.auth.plugin.datasource.defaultList.get.key(),
      consoleQuery.auth.plugin.datasource.byProviderId.get.key({
        input: { params: { provider_id: pluginPayload.provider } },
      }),
      consoleQuery.rag.pipelines.datasourcePlugins.get.key(),
    ])
  }
  const { mutate: getPluginOAuthUrl } = useMutation(
    consoleQuery.oauth.plugin.byProviderId.datasource.getAuthorizationUrl.get.mutationOptions(),
  )
  const handleAction = (
    action: string,
    credentialItem: DatasourceCredentialResponse,
    renamePayload?: { credential_id: string; name: string },
  ) => {
    if (action === 'edit') {
      apiKeyDialog.openWithPayload({
        id: credentialItem.id,
        name: credentialItem.name,
        credentials: credentialItem.credential,
      })
    }
    if (action === 'delete') deleteDialog.openWithPayload(credentialItem.id)

    if (action === 'setDefault') void handleSetDefault(credentialItem.id)

    if (action === 'rename' && renamePayload) void handleRename(renamePayload)

    if (action === 'change') {
      getPluginOAuthUrl(
        {
          params: { provider_id: pluginPayload.provider },
          query: { credential_id: credentialItem.id },
        },
        {
          onSuccess: ({ authorization_url }) => {
            if (authorization_url) openOAuthPopup(authorization_url, refreshAfterOAuth)
          },
        },
      )
    }
  }

  return (
    <div className="rounded-xl bg-background-section-burn">
      <CardHeader>
        <div className="flex h-8 w-8 shrink-0 items-center justify-center overflow-hidden rounded-lg border-[0.5px] border-divider-regular bg-text-primary-on-surface p-1 shadow-xs backdrop-blur-sm">
          <PluginIdentityArtwork size={20} src={icon} className="size-5" category="datasource" />
        </div>
        <div className="flex min-w-0 grow basis-40 flex-wrap items-center gap-2">
          <h2 className="min-w-0 truncate system-md-medium text-text-primary">{providerLabel}</h2>
          <div className="flex min-w-0 shrink-0 flex-wrap items-center gap-1">
            {pluginDetail ? (
              <DataSourcePluginActions detail={pluginDetail} onUpdate={onPluginUpdate} />
            ) : (
              !!fallbackPluginVersion && (
                <Badge size="md">
                  {fallbackPluginVersion}
                  <span aria-hidden="true" className="i-ri-arrow-left-right-line size-3" />
                </Badge>
              )
            )}
          </div>
        </div>
        <div className="shrink-0">
          <Configure
            pluginPayload={pluginPayload}
            item={item}
            onOAuthUpdate={refreshAfterOAuth}
            disabled={!canCreateCredential}
          />
        </div>
      </CardHeader>
      <CredentialsHeading />
      {!!credentials_list.length && (
        <div className="space-y-1 p-3 pt-2">
          {credentials_list.map((credentialItem) => (
            <Item
              key={credentialItem.id}
              credentialItem={credentialItem}
              onAction={handleAction}
              canUseCredential={canUseCredential}
              canManageCredential={canManageCredential}
            />
          ))}
        </div>
      )}
      {!credentials_list.length && (
        <div className="p-3 pt-1">
          <div className="flex h-10 items-center justify-center rounded-[10px] bg-background-section system-xs-regular text-text-tertiary">
            {t(($) => $['auth.emptyAuth'], { ns: 'plugin' })}
          </div>
        </div>
      )}
      <AlertDialog
        handle={deleteDialog}
        onOpenChange={(open, details) => {
          if (!open && isDeleting && details.reason !== 'imperative-action') details.cancel()
        }}
      >
        {({ payload: credentialId }) => (
          <DeleteCredentialDialogContent
            isDeleting={isDeleting}
            disabled={!canManageCredential || doingAction}
            onConfirm={() => {
              if (credentialId) void handleDelete(credentialId)
            }}
          />
        )}
      </AlertDialog>
      <Dialog
        handle={apiKeyDialog}
        disablePointerDismissal
        onOpenChange={(open, details) => {
          if (!open && isSavingApiKey && details.reason !== 'imperative-action') details.cancel()
        }}
      >
        {({ payload: credential }) => (
          <ApiKeyDialogContent
            pluginPayload={pluginPayload}
            credential={credential}
            formSchemas={credential_schema.map(providerConfigToFormSchema)}
            disabled={!canManageCredential}
            onClose={() => apiKeyDialog.close()}
          />
        )}
      </Dialog>
    </div>
  )
}
