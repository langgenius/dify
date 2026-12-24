import type { usePluginAuth } from '../hooks/use-plugin-auth'
import type { PluginPayload } from '../types'
import type { WorkspaceConnectionSelectorProps } from './workspace-connection-selector'
import { useQueryState } from 'nuqs'
import { useTranslation } from 'react-i18next'
import {
  settingsQueryParamName,
  settingsQueryParser,
} from '@/app/components/header/account-setting/query-params'
import { useCredentialPermissions } from '@/hooks/use-credential-permissions'
import { LoadError } from '../../plugin-detail-panel/subscription-list/load-error'
import Authorize from '../authorize'
import Authorized from '../authorized'
import { AuthCategory } from '../types'
import WorkspaceConnectionSelector from './workspace-connection-selector'

type WorkspaceAuthProps = {
  pluginPayload: PluginPayload
  authorization: ReturnType<typeof usePluginAuth>
  nodeAuth?: Omit<WorkspaceConnectionSelectorProps, 'pluginPayload' | 'authorization'>
  showDescription?: boolean
}

const WorkspaceAuth = ({
  pluginPayload,
  authorization,
  nodeAuth,
  showDescription = false,
}: WorkspaceAuthProps) => {
  const { t } = useTranslation(['plugin'])
  const [, setSettingsDestination] = useQueryState(settingsQueryParamName, settingsQueryParser)
  const { canCreateCredential } = useCredentialPermissions()
  const {
    isAuthorized,
    canOAuth,
    canApiKey,
    credentials,
    invalidPluginCredentialInfo,
    loadError,
    notAllowCustomCredential,
  } = authorization
  const showPermissionHint =
    !isAuthorized &&
    !canCreateCredential &&
    !notAllowCustomCredential &&
    pluginPayload.category === AuthCategory.tool &&
    (canOAuth || canApiKey)

  if (nodeAuth && (isAuthorized || loadError))
    return (
      <WorkspaceConnectionSelector
        pluginPayload={pluginPayload}
        authorization={authorization}
        {...nodeAuth}
      />
    )

  if (isAuthorized) {
    return (
      <Authorized
        pluginPayload={pluginPayload}
        credentials={credentials}
        canOAuth={canOAuth}
        canApiKey={canApiKey}
        onUpdate={invalidPluginCredentialInfo}
        notAllowCustomCredential={notAllowCustomCredential}
      />
    )
  }

  return (
    <>
      {showDescription && (
        <p className="mb-2 system-xs-regular text-text-tertiary">
          {t(($) => $['auth.workspaceAuthDescription'], { ns: 'plugin' })}
        </p>
      )}
      {loadError && !canOAuth && !canApiKey ? (
        <LoadError isRetrying={loadError.isRetrying} onRetry={loadError.onRetry} />
      ) : (
        <Authorize
          pluginPayload={pluginPayload}
          canOAuth={canOAuth}
          canApiKey={canApiKey}
          onUpdate={invalidPluginCredentialInfo}
          notAllowCustomCredential={notAllowCustomCredential}
        />
      )}
      {showPermissionHint && (
        <div className="mt-2 rounded-lg border border-divider-subtle bg-background-section-burn px-2.5 py-2">
          <div className="flex items-start gap-2">
            <span
              aria-hidden
              className="mt-0.5 i-ri-lock-2-line size-3.5 shrink-0 text-text-tertiary"
            />
            <div className="min-w-0 grow">
              <div className="system-xs-medium text-text-secondary">
                {t(($) => $['auth.permissionHint.title'], { ns: 'plugin' })}
              </div>
              <div className="mt-0.5 system-xs-regular text-text-tertiary">
                {t(($) => $['auth.permissionHint.description'], { ns: 'plugin' })}
              </div>
              <div className="mt-1.5">
                <button
                  type="button"
                  className="-ms-1.5 rounded-md px-1.5 py-0.5 system-xs-medium text-text-accent hover:bg-state-base-hover focus-visible:outline-1 focus-visible:outline-offset-0 focus-visible:outline-components-input-border-active focus-visible:outline-solid"
                  onClick={() => setSettingsDestination('members')}
                >
                  {t(($) => $['auth.permissionHint.action'], { ns: 'plugin' })}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </>
  )
}

export default WorkspaceAuth
