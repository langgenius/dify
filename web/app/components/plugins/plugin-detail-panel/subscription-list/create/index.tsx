import type { TriggerPlugin } from '../types'
import type { TriggerSubscriptionBuilder } from '@/app/components/workflow/block-selector/types'
import { Badge } from '@langgenius/dify-ui/badge'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { createDialogHandle, Dialog, DialogTrigger } from '@langgenius/dify-ui/dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { Popover, PopoverContent, PopoverTitle, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useCallback, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LoadError } from '@/app/components/base/load-error'
import { toast } from '@/app/notifications'
import { openOAuthPopup } from '@/hooks/use-oauth'
import {
  initiateTriggerOAuthMutationOptions,
  triggerOAuthConfigQueryOptions,
  triggerProviderInfoQueryOptions,
  triggerSubscriptionsQueryOptions,
} from '@/service/trigger-queries'
import { useRequestErrorDescriber } from '@/service/use-request-error-message'
import { SupportedCreationMethods } from '../../../types'
import { CommonCreateModal } from './common-modal'
import styles from './index.module.css'
import { OAuthClientSettingsDialogContent } from './oauth-client'
import { CreateButtonType, DEFAULT_METHOD } from './types'

type Props = {
  plugin: TriggerPlugin
  buttonType?: CreateButtonType
  shape?: 'square' | 'circle'
}

const MAX_COUNT = 10

type CreateTypeOption = {
  value: SupportedCreationMethods
  label: string
  show: boolean
  extra?: React.ReactNode
  tag?: React.ReactNode
}

export const CreateSubscriptionButton = ({
  plugin,
  buttonType = CreateButtonType.FULL_BUTTON,
  shape = 'square',
}: Props) => {
  const { t } = useTranslation(['plugin', 'pluginTrigger'])
  const describeRequestError = useRequestErrorDescriber()
  const { provider } = plugin
  const { data: subscriptions } = useQuery(triggerSubscriptionsQueryOptions(provider))
  const subscriptionCount = subscriptions?.length || 0
  const [selectedCreateInfo, setSelectedCreateInfo] = useState<{
    type: SupportedCreationMethods
    builder?: TriggerSubscriptionBuilder
  } | null>(null)
  const [isCreateModalOpen, setIsCreateModalOpen] = useState(false)

  const [isPopoverOpen, setIsPopoverOpen] = useState(false)

  const {
    data: providerInfo,
    errorUpdateCount: providerInfoErrorCount,
    isFetching: isFetchingProviderInfo,
    refetch: refetchProviderInfo,
  } = useQuery(triggerProviderInfoQueryOptions(provider))
  const supportedMethods = useMemo(
    () => providerInfo?.supported_creation_methods || [],
    [providerInfo?.supported_creation_methods],
  )
  const { data: oauthConfig } = useQuery(
    triggerOAuthConfigQueryOptions(
      provider,
      supportedMethods.includes(SupportedCreationMethods.OAUTH),
    ),
  )
  const { mutate: initiateOAuth } = useMutation(initiateTriggerOAuthMutationOptions())

  const methodType = supportedMethods.length === 1 ? supportedMethods[0] : DEFAULT_METHOD

  const [clientSettingsDialog] = useState(() => createDialogHandle())

  const buttonTextMap = useMemo(() => {
    return {
      [SupportedCreationMethods.OAUTH]: t(($) => $['subscription.createButton.oauth'], {
        ns: 'pluginTrigger',
      }),
      [SupportedCreationMethods.APIKEY]: t(($) => $['subscription.createButton.apiKey'], {
        ns: 'pluginTrigger',
      }),
      [SupportedCreationMethods.MANUAL]: t(($) => $['subscription.createButton.manual'], {
        ns: 'pluginTrigger',
      }),
      [DEFAULT_METHOD]: t(($) => $['subscription.empty.button'], { ns: 'pluginTrigger' }),
    }
  }, [t])

  const methodDescriptionMap = {
    [SupportedCreationMethods.OAUTH]: t(
      ($) => $['subscription.addType.options.oauth.description'],
      {
        ns: 'pluginTrigger',
      },
    ),
    [SupportedCreationMethods.APIKEY]: t(
      ($) => $['subscription.addType.options.apikey.description'],
      {
        ns: 'pluginTrigger',
      },
    ),
    [SupportedCreationMethods.MANUAL]: t(
      ($) => $['subscription.addType.options.manual.description'],
      {
        ns: 'pluginTrigger',
      },
    ),
    [DEFAULT_METHOD]: '',
  }

  const allOptions = useMemo<CreateTypeOption[]>(() => {
    const showCustomBadge = oauthConfig?.custom_enabled && oauthConfig?.custom_configured

    return [
      {
        value: SupportedCreationMethods.OAUTH,
        label: t(($) => $['subscription.addType.options.oauth.title'], { ns: 'pluginTrigger' }),
        tag: !showCustomBadge ? null : (
          <Badge className="ms-1 me-0.5">{t(($) => $['auth.custom'], { ns: 'plugin' })}</Badge>
        ),
        extra: (
          <Tooltip>
            <TooltipTrigger
              render={
                <DialogTrigger
                  handle={clientSettingsDialog}
                  onClick={() => setIsPopoverOpen(false)}
                  render={
                    <IconButton
                      aria-label={t(($) => $['subscription.addType.options.oauth.clientSettings'], {
                        ns: 'pluginTrigger',
                      })}
                    >
                      <span
                        aria-hidden
                        className="i-ri-equalizer-2-line size-4 text-text-tertiary"
                      />
                    </IconButton>
                  }
                />
              }
            />
            <TooltipContent>
              {t(($) => $['subscription.addType.options.oauth.clientSettings'], {
                ns: 'pluginTrigger',
              })}
            </TooltipContent>
          </Tooltip>
        ),
        show: supportedMethods.includes(SupportedCreationMethods.OAUTH),
      },
      {
        value: SupportedCreationMethods.APIKEY,
        label: t(($) => $['subscription.addType.options.apikey.title'], { ns: 'pluginTrigger' }),
        show: supportedMethods.includes(SupportedCreationMethods.APIKEY),
      },
      {
        value: SupportedCreationMethods.MANUAL,
        label: t(($) => $['subscription.addType.options.manual.description'], {
          ns: 'pluginTrigger',
        }),
        extra: (
          <Infotip>
            <InfotipTrigger
              aria-label={t(($) => $['subscription.addType.options.manual.description'], {
                ns: 'pluginTrigger',
              })}
            />
            <InfotipContent
              aria-label={t(($) => $['subscription.addType.options.manual.description'], {
                ns: 'pluginTrigger',
              })}
            >
              {t(($) => $['subscription.addType.options.manual.tip'], { ns: 'pluginTrigger' })}
            </InfotipContent>
          </Infotip>
        ),
        show: supportedMethods.includes(SupportedCreationMethods.MANUAL),
      },
    ]
  }, [t, oauthConfig, supportedMethods, clientSettingsDialog])
  const visibleOptions = useMemo(() => {
    return allOptions.filter((option) => option.show)
  }, [allOptions])
  const shouldAllowSelect =
    methodType === DEFAULT_METHOD ||
    (methodType === SupportedCreationMethods.OAUTH && supportedMethods.length === 1)

  const showCreateModal = useCallback(
    (createInfo: { type: SupportedCreationMethods; builder?: TriggerSubscriptionBuilder }) => {
      setSelectedCreateInfo(createInfo)
      setIsCreateModalOpen(true)
    },
    [],
  )

  const hideCreateModal = useCallback(() => {
    setIsCreateModalOpen(false)
  }, [])

  const onChooseCreateType = async (type: SupportedCreationMethods) => {
    if (type === SupportedCreationMethods.OAUTH) {
      if (oauthConfig?.configured) {
        initiateOAuth(provider, {
          onSuccess: (response) => {
            openOAuthPopup(response.authorization_url, (callbackData) => {
              if (callbackData) {
                toast.success(
                  t(($) => $['modal.oauth.authorization.authSuccess'], { ns: 'pluginTrigger' }),
                )
                showCreateModal({
                  type: SupportedCreationMethods.OAUTH,
                  builder: response.subscription_builder,
                })
              }
            })
          },
          onError: (error) => {
            toast.error(
              describeRequestError(
                error,
                t(($) => $['modal.oauth.authorization.authFailed'], { ns: 'pluginTrigger' }),
              ),
            )
          },
        })
      } else {
        clientSettingsDialog.open(null)
      }
    } else {
      showCreateModal({
        type,
      })
    }
  }

  const handleCreateTypeSelect = (value: SupportedCreationMethods) => {
    setIsPopoverOpen(false)
    void onChooseCreateType(value)
  }

  const onClickCreate = (e: React.MouseEvent<HTMLButtonElement>) => {
    if (subscriptionCount >= MAX_COUNT) {
      e.stopPropagation()
      return
    }

    if (!methodType || methodType === DEFAULT_METHOD) return

    e.stopPropagation()
    e.preventDefault()
    void onChooseCreateType(methodType)
  }

  if (!providerInfo && providerInfoErrorCount > 0) {
    return (
      <LoadError
        variant="inline"
        className="ms-auto min-w-0"
        isRetrying={isFetchingProviderInfo}
        onRetry={() => void refetchProviderInfo()}
      />
    )
  }

  if (!supportedMethods.length) return null

  const fullCreateButton = (
    <Button
      variant="primary"
      size="md"
      className={cn(
        'h-full min-w-0 flex-1 rounded-lg px-0 shadow-none inset-ring-0',
        methodType === SupportedCreationMethods.OAUTH && 'rounded-e-none',
      )}
      onClick={shouldAllowSelect ? undefined : onClickCreate}
    >
      <span aria-hidden className="me-2 i-ri-add-line size-4" />
      {buttonTextMap[methodType!]}
      {methodType === SupportedCreationMethods.OAUTH &&
        oauthConfig?.custom_enabled &&
        oauthConfig?.custom_configured && (
          <Badge tone="on-surface" className="ms-1 me-0.5">
            {t(($) => $['auth.custom'], { ns: 'plugin' })}
          </Badge>
        )}
    </Button>
  )

  const iconCreateButton = (
    <IconButton
      aria-label={buttonTextMap[methodType!]}
      onClick={shouldAllowSelect ? undefined : onClickCreate}
      disabled={subscriptionCount >= MAX_COUNT}
      focusableWhenDisabled
      className={cn(
        subscriptionCount >= MAX_COUNT &&
          shape === 'square' &&
          'data-disabled:hover:bg-state-base-hover',
        shape === 'circle' && cn('rounded-full', styles.highlightedIconButton),
      )}
    >
      <span aria-hidden className="i-ri-add-line size-4" />
    </IconButton>
  )

  return (
    <>
      <Popover
        open={shouldAllowSelect && subscriptionCount < MAX_COUNT ? isPopoverOpen : false}
        onOpenChange={(nextOpen) => {
          if (nextOpen && (!shouldAllowSelect || subscriptionCount >= MAX_COUNT)) return
          setIsPopoverOpen(nextOpen)
        }}
      >
        {buttonType === CreateButtonType.FULL_BUTTON ? (
          <div className="flex h-8 w-full min-w-0 grow items-center rounded-lg bg-components-button-primary-bg text-components-button-primary-text shadow-primary-button inset-ring-[0.5px] inset-ring-components-button-primary-border">
            {shouldAllowSelect ? <PopoverTrigger render={fullCreateButton} /> : fullCreateButton}
            {methodType === SupportedCreationMethods.OAUTH && (
              <>
                <div className="h-4 w-px shrink-0 bg-text-primary-on-surface opacity-15" />
                <Tooltip>
                  <TooltipTrigger
                    render={
                      <DialogTrigger
                        handle={clientSettingsDialog}
                        render={
                          <Button
                            variant="primary"
                            size="md"
                            aria-label={t(
                              ($) => $['subscription.addType.options.oauth.clientSettings'],
                              {
                                ns: 'pluginTrigger',
                              },
                            )}
                            className="h-full shrink-0 rounded-s-none rounded-e-lg px-2 shadow-none inset-ring-0"
                          >
                            <span
                              aria-hidden
                              className="i-ri-equalizer-2-line size-4 text-components-button-primary-text"
                            />
                          </Button>
                        }
                      />
                    }
                  />
                  <TooltipContent>
                    {t(($) => $['subscription.addType.options.oauth.clientSettings'], {
                      ns: 'pluginTrigger',
                    })}
                  </TooltipContent>
                </Tooltip>
              </>
            )}
          </div>
        ) : (
          <Tooltip>
            <TooltipTrigger
              disabled={!(supportedMethods?.length === 1 || subscriptionCount >= MAX_COUNT)}
              render={
                shouldAllowSelect ? <PopoverTrigger render={iconCreateButton} /> : iconCreateButton
              }
            />
            <TooltipContent>
              {subscriptionCount >= MAX_COUNT
                ? t(($) => $['subscription.maxCount'], { ns: 'pluginTrigger', num: MAX_COUNT })
                : methodDescriptionMap[methodType!]}
            </TooltipContent>
          </Tooltip>
        )}
        {shouldAllowSelect && (
          <PopoverContent
            align={buttonType === CreateButtonType.FULL_BUTTON ? 'start' : 'end'}
            sideOffset={4}
            className="bg-components-panel-bg-blur p-1 backdrop-blur-[5px]"
          >
            <PopoverTitle className="sr-only">{buttonTextMap[methodType!]}</PopoverTitle>
            <div className="flex flex-col">
              {visibleOptions.map((option) => (
                <div
                  key={option.value}
                  className={cn('flex items-center gap-1', option.extra && 'pe-1')}
                >
                  <Button
                    variant="ghost"
                    size="md"
                    className="min-w-0 flex-1 justify-start px-2 font-normal text-text-secondary"
                    onClick={() => handleCreateTypeSelect(option.value)}
                  >
                    <span className="me-8 flex grow items-center gap-1 truncate px-1">
                      {option.label}
                      {option.tag}
                    </span>
                  </Button>
                  {option.extra}
                </div>
              ))}
            </div>
          </PopoverContent>
        )}
      </Popover>
      {selectedCreateInfo ? (
        <CommonCreateModal
          plugin={plugin}
          open={isCreateModalOpen}
          createType={selectedCreateInfo.type}
          builder={selectedCreateInfo.builder}
          onClose={hideCreateModal}
        />
      ) : null}
      <Dialog handle={clientSettingsDialog} disablePointerDismissal>
        <OAuthClientSettingsDialogContent
          provider={provider}
          onClose={() => clientSettingsDialog.close()}
          showOAuthCreateModal={(builder) => {
            showCreateModal({
              type: SupportedCreationMethods.OAUTH,
              builder,
            })
          }}
        />
      </Dialog>
    </>
  )
}
