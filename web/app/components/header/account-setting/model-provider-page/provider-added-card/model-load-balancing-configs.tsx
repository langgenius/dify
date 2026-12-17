import type { Dispatch, SetStateAction } from 'react'
import type {
  Credential,
  CustomConfigurationModelFixedFields,
  CustomModelCredential,
  ModelCredential,
  ModelLoadBalancingConfig,
  ModelLoadBalancingConfigEntry,
  ModelProvider,
} from '../declarations'
import type { CredentialSaved } from '@/app/components/header/account-setting/model-provider-page/model-modal/handle'
import { Badge } from '@langgenius/dify-ui/badge'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { StatusDot } from '@langgenius/dify-ui/status-dot'
import { Switch } from '@langgenius/dify-ui/switch'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useCallback, useId, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import GridMask from '@/app/components/base/grid-mask'
import UpgradeBtn from '@/app/components/billing/upgrade-btn'
import s from '@/app/components/custom/style.module.css'
import AddCredentialInLoadBalancing from '@/app/components/header/account-setting/model-provider-page/model-auth/add-credential-in-load-balancing'
import { isCurrentWorkspaceManagerAtom } from '@/context/workspace-state'
import { subscriptionDowngradePreview } from '@/features/subscription-downgrade/preview-config'
import { canManageDowngradeBilling } from '@/features/subscription-downgrade/upgrade-permission'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { consoleQuery } from '@/service/console'
import { ConfigurationMethodEnum } from '../declarations'
import CooldownTimer from './cooldown-timer'

type ModelLoadBalancingConfigsProps = {
  draftConfig?: ModelLoadBalancingConfig
  setDraftConfig: Dispatch<SetStateAction<ModelLoadBalancingConfig | undefined>>
  provider: ModelProvider
  configurationMethod: ConfigurationMethodEnum
  currentCustomConfigurationModelFixedFields?: CustomConfigurationModelFixedFields
  withSwitch?: boolean
  className?: string
  modelCredential: ModelCredential
  onUpdate?: CredentialSaved
  onRemove?: (credentialId: string) => void
  model: CustomModelCredential
}

const ModelLoadBalancingConfigs = ({
  draftConfig,
  setDraftConfig,
  provider,
  model,
  configurationMethod,
  currentCustomConfigurationModelFixedFields,
  withSwitch = false,
  className,
  modelCredential,
  onUpdate,
  onRemove,
}: ModelLoadBalancingConfigsProps) => {
  const loadBalancingLabelId = useId()

  const { t } = useTranslation(['common', 'modelProvider', 'billing'])
  const isCurrentWorkspaceManager = useAtomValue(isCurrentWorkspaceManagerAtom)
  const { data: deploymentEdition } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: ({ deployment_edition }) => deployment_edition,
  })
  const providerFormSchemaPredefined =
    configurationMethod === ConfigurationMethodEnum.predefinedModel
  const { data: modelLoadBalancingEnabled } = useQuery(
    consoleQuery.features.get.queryOptions({
      select: (features) => features.model_load_balancing_enabled,
    }),
  )
  // TODO(subscription-downgrade-preview): Use the real plan entitlement and upgrade permission once available.
  const preview = deploymentEdition === 'CLOUD' && subscriptionDowngradePreview.enabled
  const canUpgrade = !preview || canManageDowngradeBilling(isCurrentWorkspaceManager)

  const updateConfigEntry = useCallback(
    (
      index: number,
      modifier: (entry: ModelLoadBalancingConfigEntry) => ModelLoadBalancingConfigEntry | undefined,
    ) => {
      setDraftConfig((prev) => {
        if (!prev) return prev
        const newConfigs = [...prev.configs]
        const modifiedConfig = modifier(newConfigs[index]!)
        if (modifiedConfig) newConfigs[index] = modifiedConfig
        else newConfigs.splice(index, 1)
        return {
          ...prev,
          configs: newConfigs,
        }
      })
    },
    [setDraftConfig],
  )

  const addConfigEntry = useCallback(
    (credential: Credential) => {
      setDraftConfig((prev) => {
        if (!prev) return prev
        return {
          ...prev,
          configs: [
            ...prev.configs,
            {
              credential_id: credential.credential_id,
              enabled: true,
              name: credential.credential_name ?? '',
              credentials: {},
            },
          ],
        }
      })
    },
    [setDraftConfig],
  )

  const toggleModalBalancing = useCallback(
    (enabled: boolean) => {
      if ((modelLoadBalancingEnabled || !enabled) && draftConfig) {
        setDraftConfig({
          ...draftConfig,
          enabled,
        })
      }
    },
    [draftConfig, modelLoadBalancingEnabled, setDraftConfig],
  )

  const toggleConfigEntryEnabled = useCallback(
    (index: number, state?: boolean) => {
      updateConfigEntry(index, (entry) => ({
        ...entry,
        enabled: typeof state === 'boolean' ? state : !entry.enabled,
      }))
    },
    [updateConfigEntry],
  )

  const clearCountdown = useCallback(
    (index: number) => {
      updateConfigEntry(index, (entry) => {
        const updatedEntry = {
          ...entry,
          in_cooldown: false,
        }
        delete updatedEntry.ttl
        return updatedEntry
      })
    },
    [updateConfigEntry],
  )

  const validDraftConfigList = useMemo(() => {
    if (!draftConfig) return []
    return draftConfig.configs
  }, [draftConfig])

  const handleRemove = useCallback(
    (credentialId: string) => {
      const index = draftConfig?.configs.findIndex(
        (item) => item.credential_id === credentialId && item.name !== '__inherit__',
      )
      if (typeof index === 'number' && index > -1) updateConfigEntry(index, () => undefined)
      onRemove?.(credentialId)
    },
    [draftConfig?.configs, updateConfigEntry, onRemove],
  )

  if (!draftConfig) return null

  return (
    <>
      <div
        className={cn(
          'relative min-h-16 rounded-xl border bg-components-panel-bg transition-colors',
          withSwitch || !draftConfig.enabled
            ? 'border-components-panel-border'
            : 'border-util-colors-blue-blue-600',
          className,
        )}
        data-testid="load-balancing-main-panel"
        inert={preview || undefined}
      >
        {!withSwitch && !draftConfig.enabled && modelLoadBalancingEnabled && (
          <button
            type="button"
            className="absolute inset-0 z-10 rounded-xl focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-state-accent-solid"
            aria-labelledby={loadBalancingLabelId}
            onClick={() => toggleModalBalancing(true)}
            data-testid="load-balancing-select-mode"
          />
        )}
        <div className="flex items-center gap-2 px-3.75 py-3 select-none">
          <div className="flex h-8 w-8 shrink-0 grow-0 items-center justify-center rounded-lg border border-util-colors-indigo-indigo-100 bg-util-colors-indigo-indigo-50 text-util-colors-blue-blue-600">
            <div className="i-custom-vender-line-financeAndECommerce-balance h-4 w-4" />
          </div>
          <div className="grow">
            <div className="flex items-center gap-1 text-sm text-text-primary">
              <span id={loadBalancingLabelId}>
                {t(($) => $['modelProvider.loadBalancing'], { ns: 'modelProvider' })}
              </span>
              <Infotip>
                <InfotipTrigger
                  aria-labelledby={loadBalancingLabelId}
                  className="relative z-20"
                  size="sm"
                />
                <InfotipContent aria-labelledby={loadBalancingLabelId}>
                  {t(($) => $['modelProvider.loadBalancingInfo'], { ns: 'modelProvider' })}
                </InfotipContent>
              </Infotip>
            </div>
            <div className="text-xs text-text-tertiary">
              {t(($) => $['modelProvider.loadBalancingDescription'], { ns: 'modelProvider' })}
            </div>
          </div>
          {withSwitch && (
            <Switch
              aria-labelledby={loadBalancingLabelId}
              checked={Boolean(draftConfig.enabled)}
              size="lg"
              className="ms-3 justify-self-end"
              disabled={!modelLoadBalancingEnabled && !draftConfig.enabled}
              onCheckedChange={(value) => toggleModalBalancing(value)}
              data-testid="load-balancing-switch-main"
            />
          )}
        </div>
        {draftConfig.enabled && (
          <div className="flex flex-col gap-1 px-3 pb-3">
            {validDraftConfigList.map((config, index) => {
              const isProviderManaged = config.name === '__inherit__'
              const entryLabelId = `${loadBalancingLabelId}-entry-${index}`
              const removeLabelId = `${loadBalancingLabelId}-remove-${index}`
              const credential = modelCredential.available_credentials.find(
                (c) => c.credential_id === config.credential_id,
              )
              return (
                <div
                  key={config.id || index}
                  className="group flex h-10 items-center rounded-lg border border-components-panel-border bg-components-panel-on-panel-item-bg px-3 shadow-xs"
                >
                  <div className="flex grow items-center">
                    <div className="me-2 flex size-3 items-center justify-center">
                      {config.in_cooldown && Boolean(config.ttl) ? (
                        <CooldownTimer
                          secondsRemaining={config.ttl}
                          onFinish={() => clearCountdown(index)}
                        />
                      ) : (
                        <Tooltip>
                          <TooltipTrigger
                            render={
                              <StatusDot
                                status={credential?.not_allowed_to_use ? 'disabled' : 'success'}
                              />
                            }
                          />
                          <TooltipContent>
                            {t(($) => $['modelProvider.apiKeyStatusNormal'], {
                              ns: 'modelProvider',
                            })}
                          </TooltipContent>
                        </Tooltip>
                      )}
                    </div>
                    <div id={entryLabelId} className="me-1 text-[13px] text-text-secondary">
                      {isProviderManaged
                        ? t(($) => $['modelProvider.defaultConfig'], { ns: 'modelProvider' })
                        : config.name}
                    </div>
                    {isProviderManaged && providerFormSchemaPredefined && (
                      <Badge className="ms-2">
                        {t(($) => $['modelProvider.providerManaged'], { ns: 'modelProvider' })}
                      </Badge>
                    )}
                    {credential?.from_enterprise && <Badge className="ms-2">Enterprise</Badge>}
                  </div>
                  <div className="flex items-center gap-1">
                    {!isProviderManaged && (
                      <>
                        <div className="flex items-center gap-1 opacity-0 transition-opacity group-focus-within:opacity-100 group-hover:opacity-100">
                          <Tooltip>
                            <TooltipTrigger
                              render={
                                <IconButton
                                  size="lg"
                                  aria-labelledby={`${removeLabelId} ${entryLabelId}`}
                                  className="bg-components-button-secondary-bg text-text-tertiary hover:bg-components-button-secondary-bg-hover"
                                  onClick={() => updateConfigEntry(index, () => undefined)}
                                  data-testid={`load-balancing-remove-${config.id || index}`}
                                >
                                  <span
                                    aria-hidden="true"
                                    className="i-ri-indeterminate-circle-line size-4"
                                  />
                                </IconButton>
                              }
                            />
                            <TooltipContent>
                              {t(($) => $['operation.remove'], { ns: 'common' })}
                            </TooltipContent>
                          </Tooltip>
                          <span id={removeLabelId} className="sr-only">
                            {t(($) => $['operation.remove'], { ns: 'common' })}
                          </span>
                        </div>
                      </>
                    )}
                    {(config.credential_id || config.name === '__inherit__') && (
                      <>
                        <span className="me-2 h-3 border-e border-e-divider-subtle" />
                        <Switch
                          aria-labelledby={entryLabelId}
                          checked={credential?.not_allowed_to_use ? false : Boolean(config.enabled)}
                          size="md"
                          className="justify-self-end"
                          onCheckedChange={(value) => toggleConfigEntryEnabled(index, value)}
                          disabled={credential?.not_allowed_to_use}
                          data-testid={`load-balancing-switch-${config.id || index}`}
                        />
                      </>
                    )}
                  </div>
                </div>
              )
            })}
            <AddCredentialInLoadBalancing
              provider={provider}
              model={model}
              configurationMethod={configurationMethod}
              currentCustomConfigurationModelFixedFields={
                currentCustomConfigurationModelFixedFields
              }
              modelCredential={modelCredential}
              onSelectCredential={addConfigEntry}
              onUpdate={onUpdate}
              onRemove={handleRemove}
            />
          </div>
        )}
        {draftConfig.enabled && validDraftConfigList.length < 2 && (
          <div className="flex h-8.5 items-center rounded-b-xl border-t border-t-divider-subtle bg-components-panel-bg px-6 text-xs text-text-secondary">
            <div className="me-1 i-custom-vender-solid-alertsAndFeedback-alert-triangle h-3 w-3 text-[#f79009]" />
            {t(($) => $['modelProvider.loadBalancingLeastKeyWarning'], { ns: 'modelProvider' })}
          </div>
        )}
      </div>

      {deploymentEdition === 'CLOUD' && (preview || modelLoadBalancingEnabled === false) && (
        <GridMask canvasClassName="rounded-xl!">
          <div className="mt-2 flex h-14 items-center justify-between rounded-xl border-[0.5px] border-components-panel-border px-4 shadow-md">
            <div className={cn('text-gradient text-sm/tight font-semibold', s.textGradient)}>
              {canUpgrade
                ? t(($) => $['modelProvider.upgradeForLoadBalancing'], { ns: 'modelProvider' })
                : t(($) => $['planLimit.contactWorkspaceAdmin'], { ns: 'billing' })}
            </div>
            {canUpgrade && <UpgradeBtn />}
          </div>
        </GridMask>
      )}
    </>
  )
}

export default ModelLoadBalancingConfigs
