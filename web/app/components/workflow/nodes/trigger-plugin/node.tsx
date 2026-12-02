import type { FC } from 'react'
import type { PluginTriggerNodeType } from './types'
import type { NodeProps } from '@/app/components/workflow/types'
import * as React from 'react'
import { useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import NodeStatus from '@/app/components/base/node-status'
import { NodeStatusEnum } from '@/app/components/base/node-status/types'
import { InstallPluginButton } from '@/app/components/workflow/nodes/_base/components/install-plugin-button'
import { useNodePluginInstallation } from '../../hooks/use-node-plugin-installation'
import useConfig from './use-config'

const formatConfigValue = (rawValue: unknown): string => {
  if (rawValue === null || rawValue === undefined) return ''

  if (typeof rawValue === 'string' || typeof rawValue === 'number' || typeof rawValue === 'boolean')
    return String(rawValue)

  if (Array.isArray(rawValue)) return rawValue.join('.')

  if (typeof rawValue === 'object') {
    const { value } = rawValue as { value?: unknown }
    if (value === null || value === undefined) return ''
    if (typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean')
      return String(value)
    if (Array.isArray(value)) return value.join('.')
    try {
      return JSON.stringify(value)
    } catch {
      return ''
    }
  }

  return ''
}

const Node: FC<NodeProps<PluginTriggerNodeType>> = ({ id, data }) => {
  const { subscriptions } = useConfig(id, data)
  const { config = {}, subscription_id } = data
  const configKeys = Object.keys(config)
  const { isChecking, isMissing, uniqueIdentifier, canInstall, onInstallSuccess, shouldDim } =
    useNodePluginInstallation(data)
  const showInstallButton = !isChecking && isMissing && canInstall && uniqueIdentifier

  const { t } = useTranslation(['pluginTrigger'])

  const isValidSubscription = useMemo(() => {
    return subscription_id && subscriptions?.some((sub) => sub.id === subscription_id)
  }, [subscription_id, subscriptions])

  return (
    <div className="relative mb-1 px-3 py-1">
      {showInstallButton && (
        <div className="pointer-events-auto absolute inset-e-3 -top-8 z-40">
          <InstallPluginButton
            size="small"
            extraIdentifiers={
              [data.plugin_id, data.provider_id, data.provider_name].filter(Boolean) as string[]
            }
            className="font-medium! text-text-accent!"
            uniqueIdentifier={uniqueIdentifier}
            onSuccess={onInstallSuccess}
          />
        </div>
      )}
      <div className="space-y-0.5" aria-disabled={shouldDim}>
        {!isValidSubscription && (
          <NodeStatus
            status={NodeStatusEnum.warning}
            message={t(($) => $['node.status.warning'], { ns: 'pluginTrigger' })}
          />
        )}
        {isValidSubscription &&
          configKeys.map((key, index) => (
            <div
              key={index}
              className="flex h-6 items-center justify-between space-x-1 rounded-md bg-workflow-block-parma-bg px-1 text-xs font-normal text-text-secondary"
            >
              <div
                title={key}
                className="max-w-25 shrink-0 truncate text-xs font-medium text-text-tertiary uppercase"
              >
                {key}
              </div>
              <div
                title={formatConfigValue(config[key])}
                className="w-0 shrink-0 grow truncate text-end text-xs font-normal text-text-secondary"
              >
                {(() => {
                  const displayValue = formatConfigValue(config[key])
                  if (displayValue.includes('secret')) return '********'
                  return displayValue
                })()}
              </div>
            </div>
          ))}
      </div>
    </div>
  )
}

export default React.memo(Node)
