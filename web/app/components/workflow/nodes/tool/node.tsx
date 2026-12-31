import type { ToolNodeType } from './types'
import type { Node, NodeProps } from '@/app/components/workflow/types'
import { useTranslation } from 'react-i18next'
import { useNodes } from 'reactflow'
import { FormTypeEnum } from '@/app/components/header/account-setting/model-provider-page/declarations'
import { InstallPluginButton } from '@/app/components/workflow/nodes/_base/components/install-plugin-button'
import { useNodePluginInstallation } from '../../hooks/use-node-plugin-installation'
import { isToolAuthorizationRequired } from './auth'
import useCurrentToolCollection from './hooks/use-current-tool-collection'
import { useToolAuthorization } from './hooks/use-tool-authorization'

const Node = ({ id, data }: NodeProps<ToolNodeType>) => {
  const { t } = useTranslation(['workflow', 'plugin'])
  const { tool_configurations, paramSchemas } = data
  const toolConfigs = Object.keys(tool_configurations || {})
  const { isChecking, isMissing, uniqueIdentifier, canInstall, onInstallSuccess, shouldDim } =
    useNodePluginInstallation(data)
  const { currCollection } = useCurrentToolCollection(data.provider_type, data.provider_id)
  const showInstallButton = !isChecking && isMissing && canInstall && uniqueIdentifier
  const authorization = useToolAuthorization(id, data)
  const ownAuthorization =
    authorization?.status === 'resolved' && authorization.sourceNodeId === id
      ? authorization
      : undefined
  const authErrors =
    ownAuthorization?.authorizationTab === 'app-user-auth'
      ? ownAuthorization.appUserDraft.errors
      : undefined
  const authorizationWarnings: string[] = []
  if (authorization?.status === 'invalid')
    authorizationWarnings.push(t(($) => $['panel.selectReuseNode'], { ns: 'workflow' }))
  else if (
    ownAuthorization?.authorizationTab === 'workspace-auth' &&
    isToolAuthorizationRequired(data.provider_type, currCollection)
  )
    authorizationWarnings.push(t(($) => $['nodes.tool.authorizationRequired'], { ns: 'workflow' }))
  if (authErrors?.methods)
    authorizationWarnings.push(t(($) => $['auth.appUser.selectMethod'], { ns: 'plugin' }))
  if (authErrors?.oauthClient)
    authorizationWarnings.push(t(($) => $['auth.appUser.clientRequired'], { ns: 'plugin' }))
  if (authErrors?.description)
    authorizationWarnings.push(t(($) => $['auth.appUser.descriptionRequired'], { ns: 'plugin' }))
  const hasAuthorizationWarnings = authorizationWarnings.length > 0

  const nodes: Node[] = useNodes()

  const hasConfigs = toolConfigs.length > 0

  if (!showInstallButton && !hasConfigs && !hasAuthorizationWarnings) return null

  return (
    <div className="relative mb-1 px-3 py-1">
      {showInstallButton && (
        <div className="pointer-events-auto absolute inset-e-3 -top-8 z-40">
          <InstallPluginButton
            size="sm"
            className="font-medium! text-text-accent!"
            extraIdentifiers={
              [data.plugin_id, data.provider_id, data.provider_name].filter(Boolean) as string[]
            }
            uniqueIdentifier={uniqueIdentifier}
            onSuccess={onInstallSuccess}
          />
        </div>
      )}
      {(hasConfigs || hasAuthorizationWarnings) && (
        <div className="space-y-0.5" aria-disabled={shouldDim}>
          {hasConfigs &&
            toolConfigs.map((key) => (
              <div
                key={key}
                className="flex h-6 items-center justify-between space-x-1 rounded-md bg-workflow-block-parma-bg px-1 text-xs font-normal text-text-secondary"
              >
                <div
                  title={key}
                  className="max-w-25 shrink-0 truncate text-xs font-medium text-text-tertiary uppercase"
                >
                  {key}
                </div>
                {typeof tool_configurations[key].value === 'string' && (
                  <div
                    title={tool_configurations[key].value}
                    className="w-0 shrink-0 grow truncate text-end text-xs font-normal text-text-secondary"
                  >
                    {paramSchemas?.find((i) => i.name === key)?.type === FormTypeEnum.secretInput
                      ? '********'
                      : tool_configurations[key].value}
                  </div>
                )}
                {typeof tool_configurations[key].value === 'number' && (
                  <div
                    title={
                      Number.isNaN(tool_configurations[key].value)
                        ? ''
                        : tool_configurations[key].value
                    }
                    className="w-0 shrink-0 grow truncate text-end text-xs font-normal text-text-secondary"
                  >
                    {Number.isNaN(tool_configurations[key].value)
                      ? ''
                      : tool_configurations[key].value}
                  </div>
                )}
                {Array.isArray(tool_configurations[key].value) &&
                  (() => {
                    const varRef = tool_configurations[key].value as string[]
                    const refNodeId = varRef[0]
                    const refVarName = varRef.slice(1).join('.')
                    const refNode =
                      tool_configurations[key].type === 'variable'
                        ? nodes.find((n) => n.id === refNodeId)
                        : undefined
                    const display = refNode
                      ? `${refNode.data.title} / ${refVarName}`
                      : varRef.join(', ')
                    return (
                      <div
                        title={display}
                        className="w-0 shrink-0 grow truncate text-end text-xs font-normal text-text-secondary"
                      >
                        {display}
                      </div>
                    )
                  })()}
                {typeof tool_configurations[key] !== 'string' &&
                  tool_configurations[key]?.type === FormTypeEnum.modelSelector && (
                    <div
                      title={tool_configurations[key].model}
                      className="w-0 shrink-0 grow truncate text-end text-xs font-normal text-text-secondary"
                    >
                      {tool_configurations[key].model}
                    </div>
                  )}
                {typeof tool_configurations[key].value === 'object' &&
                  !Array.isArray(tool_configurations[key].value) &&
                  tool_configurations[key].value !== null &&
                  tool_configurations[key].value.model && (
                    <div
                      title={String(tool_configurations[key].value.model)}
                      className="w-0 shrink-0 grow truncate text-end text-xs font-normal text-text-secondary"
                    >
                      {String(tool_configurations[key].value.model)}
                    </div>
                  )}
              </div>
            ))}
          {authorizationWarnings.map((warning) => (
            <div
              key={warning}
              className="flex min-h-6 items-center rounded-md border-[0.5px] border-state-warning-active bg-state-warning-hover px-1.5 py-1"
            >
              <span className="me-1 size-1 shrink-0 rounded-xs bg-text-warning-secondary" />
              <div className="grow system-xs-medium wrap-anywhere text-text-warning">{warning}</div>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

export default Node
