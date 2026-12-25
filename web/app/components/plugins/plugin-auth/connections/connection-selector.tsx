import type { Credential, PluginPayload } from '../types'
import type { ConnectionActionsDataSource } from './connection-actions'
import type { ConnectionPickerLoadError, ConnectionPickerOption } from './connection-picker'
import type { CredentialPermission } from '@/models/permission'
import { Button } from '@langgenius/dify-ui/button'
import { createDialogHandle, Dialog } from '@langgenius/dify-ui/dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { createMenuHandle } from '@langgenius/dify-ui/menu'
import { memo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { PermissionLevel } from '@/models/permission'
import { ApiKeyDialogContent } from '../authorize/api-key-dialog'
import { useIsSavingApiKey } from '../hooks/use-credential-saving'
import { CredentialTypeEnum } from '../types'
import ConnectionActions, { ConnectionActionsTrigger } from './connection-actions'
import ConnectionPicker from './connection-picker'

export type ConnectionSelectorDataSource = {
  variant?: 'card' | 'inline'
  warning?: boolean
  credentials: Credential[]
  selectedCredential?: Credential
  // UI status supplied explicitly by the source, separate from visibility and query errors.
  connectionStatusById?: Readonly<Record<string, 'reauthorization-required'>>
  workspaceDefault?: {
    option: ConnectionPickerOption
    selected: boolean
    select: () => void
  }
  fallbackName: string
  unavailable?: boolean
  disabled?: boolean
  loadError?: ConnectionPickerLoadError
  canUse: boolean
  canCreate: boolean
  canOAuth: boolean
  canApiKey: boolean
  allowCustom: boolean
  oauthDisabled?: boolean
  providerName?: string
  subtitle: (credential?: Credential) => string
  select: (credential: Credential) => void
  /** The API key dialog stays pending until this settles. */
  onCreated: (credentialId?: string) => Promise<void>
  addOAuth: () => void
  openOAuthClientSettings: () => void
  // Workspace keeps its selection trigger while credentials refresh.
  emptyState?: 'picker' | 'actions'
  pluginPayload: PluginPayload
  defaultVisibility?: CredentialPermission
  connectionActions: ConnectionActionsDataSource
}

const ConnectionSelector = ({ dataSource }: { dataSource: ConnectionSelectorDataSource }) => {
  const { t } = useTranslation(['common', 'plugin', 'datasetSettings'])
  const [open, setOpen] = useState(false)
  const [connectionActionsHandle] = useState(() => createMenuHandle<Credential>())
  const [apiKeyDialog] = useState(() => createDialogHandle())
  const isSavingApiKey = useIsSavingApiKey(dataSource.pluginPayload)
  const { credentials, workspaceDefault } = dataSource
  const toOption = (credential: Credential): ConnectionPickerOption => ({
    id: credential.id,
    name: credential.name,
    subtitle: dataSource.subtitle(credential),
    method: credential.credential_type ?? CredentialTypeEnum.API_KEY,
    isDefault: credential.is_default,
    disabled: !dataSource.canUse || credential.not_allowed_to_use,
    reauthorizationRequired:
      dataSource.connectionStatusById?.[credential.id] === 'reauthorization-required',
    info: credential.from_other_member
      ? t(($) => $['auth.onlyAtCreationHintTooltip'], { ns: 'plugin' })
      : undefined,
  })
  const groups = [
    {
      label: t(($) => $['userProfile.workspace'], { ns: 'common' }),
      items: credentials.filter(
        (credential) =>
          credential.visibility !== PermissionLevel.onlyMe && !credential.from_other_member,
      ),
    },
    {
      label: t(($) => $['form.permissionsOnlyMe'], { ns: 'datasetSettings' }),
      items: credentials.filter(
        (credential) =>
          credential.visibility === PermissionLevel.onlyMe && !credential.from_other_member,
      ),
    },
    {
      label: t(($) => $['auth.connection.otherMembers'], { ns: 'plugin' }),
      items: credentials.filter((credential) => credential.from_other_member),
    },
  ].map((group) => ({ ...group, items: group.items.map(toOption) }))
  if (workspaceDefault) groups[0]?.items.unshift(workspaceDefault.option)
  const selected = dataSource.selectedCredential
    ? toOption(dataSource.selectedCredential)
    : undefined
  const selectedOption = workspaceDefault?.selected
    ? {
        ...(selected ?? workspaceDefault.option),
        id: workspaceDefault.option.id,
        name: selected?.name ?? dataSource.fallbackName,
      }
    : selected
  const addOAuth = () => {
    if (!dataSource.allowCustom || dataSource.oauthDisabled) return
    setOpen(false)
    dataSource.addOAuth()
  }
  const addApiKey = () => {
    if (!dataSource.allowCustom || !dataSource.canCreate) return
    setOpen(false)
    apiKeyDialog.open(null)
  }
  const openOAuthClientSettings = () => {
    if (!dataSource.allowCustom || dataSource.oauthDisabled) return
    setOpen(false)
    dataSource.openOAuthClientSettings()
  }

  return (
    <>
      {credentials.length || dataSource.emptyState === 'picker' ? (
        <ConnectionPicker
          variant={dataSource.variant}
          warning={dataSource.warning}
          open={open && !dataSource.disabled}
          onOpenChange={(nextOpen) => setOpen(nextOpen && !dataSource.disabled)}
          disabled={dataSource.disabled}
          groups={groups}
          selected={selectedOption}
          fallbackName={dataSource.fallbackName}
          unavailable={dataSource.unavailable}
          loadError={dataSource.loadError}
          onSelect={(id) => {
            if (workspaceDefault && id === workspaceDefault.option.id) {
              if (!dataSource.canUse || workspaceDefault.option.disabled) return
              workspaceDefault.select()
              setOpen(false)
              return
            }
            const credential = credentials.find((item) => item.id === id)
            if (!credential || !dataSource.canUse || credential.not_allowed_to_use) return
            dataSource.select(credential)
            setOpen(false)
          }}
          renderActions={(id) => {
            const credential = credentials.find((item) => item.id === id)
            return credential ? (
              <ConnectionActionsTrigger
                handle={connectionActionsHandle}
                credential={credential}
                dataSource={dataSource.connectionActions}
              />
            ) : null
          }}
          actions={
            dataSource.allowCustom
              ? {
                  addOAuth: dataSource.canOAuth
                    ? { onClick: addOAuth, disabled: dataSource.oauthDisabled }
                    : undefined,
                  addApiKey: dataSource.canApiKey
                    ? { onClick: addApiKey, disabled: !dataSource.canCreate }
                    : undefined,
                  oauthClientSettings: dataSource.canOAuth
                    ? { onClick: openOAuthClientSettings, disabled: dataSource.oauthDisabled }
                    : undefined,
                }
              : undefined
          }
        />
      ) : (
        <div className="flex items-center gap-2">
          {dataSource.canOAuth && (
            <div className="flex min-w-0 flex-1">
              <Button
                variant="primary"
                className="h-8 min-w-0 flex-1 rounded-e-none"
                disabled={!dataSource.allowCustom || dataSource.oauthDisabled}
                onClick={addOAuth}
              >
                {t(($) => $['auth.addOAuth'], { ns: 'plugin' })}
              </Button>
              <div
                aria-hidden
                className="h-4 w-px shrink-0 self-center bg-text-primary-on-surface opacity-15"
              />
              <IconButton
                variant="primary"
                size="lg"
                className="shrink-0 rounded-s-none"
                disabled={!dataSource.allowCustom || dataSource.oauthDisabled}
                aria-label={t(($) => $['auth.oauthClientSettings'], { ns: 'plugin' })}
                onClick={openOAuthClientSettings}
              >
                <span aria-hidden className="i-ri-equalizer-2-line size-4" />
              </IconButton>
            </div>
          )}
          {dataSource.canOAuth && dataSource.canApiKey && (
            <span className="system-2xs-medium-uppercase text-text-tertiary">
              {t(($) => $['auth.appUser.connectionOr'], { ns: 'plugin' })}
            </span>
          )}
          {dataSource.canApiKey && (
            <Button
              variant={dataSource.canOAuth ? 'secondary-accent' : 'primary'}
              className="min-w-0 flex-1"
              disabled={!dataSource.allowCustom || !dataSource.canCreate}
              onClick={addApiKey}
            >
              {t(($) => $['auth.common.addApiKey'], { ns: 'plugin' })}
            </Button>
          )}
        </div>
      )}
      <ConnectionActions
        handle={connectionActionsHandle}
        dataSource={dataSource.connectionActions}
        pluginPayload={dataSource.pluginPayload}
        providerName={dataSource.providerName}
        onAction={() => setOpen(false)}
      />
      <Dialog
        handle={apiKeyDialog}
        disablePointerDismissal
        onOpenChange={(open, details) => {
          if (!open && isSavingApiKey && details.reason !== 'imperative-action') details.cancel()
        }}
      >
        <ApiKeyDialogContent
          pluginPayload={dataSource.pluginPayload}
          defaultVisibility={dataSource.defaultVisibility}
          disabled={!dataSource.canCreate}
          onClose={() => apiKeyDialog.close()}
          onCreated={dataSource.onCreated}
        />
      </Dialog>
    </>
  )
}

export default memo(ConnectionSelector)
