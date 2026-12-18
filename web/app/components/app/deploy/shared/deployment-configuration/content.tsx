'use client'

import type { DeploymentDialogRequest } from '../../types'
import type { DeploymentVersion } from '../../utils/version'
import type { DeploymentConfigurationQueryState } from './use-deployment-configuration-queries'
import type { DeploymentConfigurationValuesController } from './use-deployment-configuration-values'
import { cn } from '@langgenius/dify-ui/cn'
import { Spinner } from '@langgenius/dify-ui/spinner'
import { useTranslation } from 'react-i18next'
import { getErrorMessage } from '@/utils/error-message'
import { CredentialsSection } from './credentials-section'
import { DeploymentPrecheckAlert } from './deployment-precheck-alert'
import { EnvironmentVariablesSection } from './environment-variables-section'
import { TriggerSubscriptionsSection } from './trigger-subscriptions-section'

function ConfigurationError({ messages }: { messages: string[] }) {
  const { t } = useTranslation(['common'])

  return (
    <div role="alert" className="flex gap-2 text-text-destructive">
      <span aria-hidden className="mt-0.5 i-ri-error-warning-fill size-4 shrink-0" />
      <div className="min-w-0">
        <p className="system-sm-semibold">{t(($) => $.error)}</p>
        <ul className="mt-1 list-disc space-y-1 ps-4 system-xs-regular">
          {messages.map((message) => (
            <li key={message} className="wrap-break-word">
              {message}
            </li>
          ))}
        </ul>
      </div>
    </div>
  )
}

export function DeploymentConfigurationContent({
  compact = false,
  configurationValues,
  onConfigurationChange,
  queryState,
  request,
  version,
}: {
  compact?: boolean
  configurationValues: DeploymentConfigurationValuesController
  onConfigurationChange: () => void
  queryState: DeploymentConfigurationQueryState
  request: DeploymentDialogRequest
  version: DeploymentVersion
}) {
  const { t } = useTranslation(['deployments'])
  const { t: tCommon } = useTranslation(['common'])
  const horizontalPaddingClassName = compact ? 'px-4' : 'px-6'
  const {
    deploymentOptions,
    deploymentOptionsError,
    isLoadingDeploymentOptions,
    isPrecheckBlocked,
    isPrechecking,
    precheck,
    precheckError,
  } = queryState
  const {
    getCredential,
    getEnvironmentVariableSelection,
    setCredential,
    setEnvironmentVariableSelection,
  } = configurationValues
  const unsupportedNodes = precheck?.unsupported_nodes ?? []
  const showPrecheckAlert = !isPrechecking && !precheckError && isPrecheckBlocked
  const showConfiguration = Boolean(deploymentOptions)
  const hasCredentialSlots = Boolean(deploymentOptions?.credential_slots.length)
  const triggerSlots = deploymentOptions?.trigger_subscription_slots ?? []

  return (
    <>
      <div
        className={cn(
          'shrink-0 pt-2',
          showPrecheckAlert ? 'pb-0' : 'border-b border-divider-regular pb-4',
          horizontalPaddingClassName,
        )}
      >
        <div className="flex items-center justify-between gap-3 rounded-xl bg-background-section p-3">
          <div className="flex min-w-0 flex-1 items-center gap-2">
            <span aria-hidden className="i-ri-stack-line size-3.5 shrink-0 text-text-tertiary" />
            <span className="truncate system-sm-medium text-text-secondary">{version.name}</span>
          </div>
          <span
            aria-hidden
            className="i-ri-arrow-right-line size-3.5 shrink-0 text-text-tertiary"
          />
          <div className="flex min-w-0 flex-1 items-center justify-end gap-2">
            <span aria-hidden className="i-ri-instance-line size-3.5 shrink-0 text-text-tertiary" />
            <span className="truncate system-sm-medium text-text-secondary">
              {request.environment}
            </span>
          </div>
        </div>
      </div>

      <div
        aria-busy={isPrechecking || isLoadingDeploymentOptions}
        className="min-h-0 flex-1 overflow-y-auto"
      >
        {isPrechecking && (
          <div className="flex w-full items-center justify-center py-8">
            <Spinner aria-label={tCommon(($) => $.loading)} />
          </div>
        )}
        {!isPrechecking && precheckError && (
          <div className={cn('py-4', horizontalPaddingClassName)}>
            <ConfigurationError
              messages={[getErrorMessage(precheckError) ?? tCommon(($) => $.error)]}
            />
          </div>
        )}
        {showPrecheckAlert && (
          <div
            className={cn('border-b border-divider-regular pt-2 pb-4', horizontalPaddingClassName)}
          >
            <DeploymentPrecheckAlert nodes={unsupportedNodes} />
          </div>
        )}
        {isLoadingDeploymentOptions && (
          <div className="flex w-full items-center justify-center py-8">
            <Spinner aria-label={tCommon(($) => $.loading)} />
          </div>
        )}
        {!isLoadingDeploymentOptions && deploymentOptionsError && (
          <div className={cn('py-4', horizontalPaddingClassName)}>
            <ConfigurationError
              messages={[
                getErrorMessage(deploymentOptionsError) ??
                  t(($) => $['deployDrawer.bindingOptionsFailed']),
              ]}
            />
          </div>
        )}
        {showConfiguration && (
          <>
            <CredentialsSection
              credentialSlots={deploymentOptions?.credential_slots ?? []}
              getCredential={getCredential}
              horizontalPaddingClassName={horizontalPaddingClassName}
              onChange={(key, value) => {
                setCredential(key, value)
                onConfigurationChange()
              }}
            />
            {triggerSlots.length > 0 && (
              <TriggerSubscriptionsSection
                slots={triggerSlots}
                className={cn(
                  horizontalPaddingClassName,
                  hasCredentialSlots && 'border-t border-divider-regular',
                )}
                selections={configurationValues.triggerSubscriptions}
                onChange={(nodeId, value) => {
                  configurationValues.setTriggerSubscription(nodeId, value)
                  onConfigurationChange()
                }}
              />
            )}
            <EnvironmentVariablesSection
              environmentVariableGroups={deploymentOptions?.environment_variable_groups ?? []}
              getEnvironmentVariableSelection={getEnvironmentVariableSelection}
              hasPreviousSection={hasCredentialSlots || triggerSlots.length > 0}
              horizontalPaddingClassName={horizontalPaddingClassName}
              setEnvironmentVariableSelection={(workflowId, key, value) => {
                setEnvironmentVariableSelection(workflowId, key, value)
                onConfigurationChange()
              }}
            />
          </>
        )}
      </div>
    </>
  )
}
