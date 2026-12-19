'use client'

import type { DeliveryMethod } from '../../types'
import { Badge } from '@langgenius/dify-ui/badge'
import { cn } from '@langgenius/dify-ui/cn'
import { Dialog, DialogTrigger } from '@langgenius/dify-ui/dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { memo, useMemo } from 'react'
import { Trans, useTranslation } from 'react-i18next'
import { v4 as uuid4 } from 'uuid'
import { TextLink } from '@/app/components/base/text-link'
import useWorkflowNodes from '@/app/components/workflow/store/workflow/use-nodes'
import { isTriggerWorkflow } from '@/app/components/workflow/utils/workflow-entry'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { consoleQuery } from '@/service/console'
import { DeliveryMethodType } from '../../types'
import { EmailUpgradeDialogContent } from './email-upgrade-dialog-content'

const i18nPrefix = 'nodes.humanInput'

type MethodSelectorProps = {
  data: DeliveryMethod[]
  onAdd: (method: DeliveryMethod) => void
}

const MethodSelector = ({ data, onAdd }: MethodSelectorProps) => {
  const { t } = useTranslation(['workflowHumanInput'])
  const { data: deploymentEdition } = useSuspenseQuery({
    ...systemFeaturesQueryOptions(),
    select: ({ deployment_edition }) => deployment_edition,
  })
  const { data: humanInputEmailDeliveryEnabled } = useQuery(
    consoleQuery.features.get.queryOptions({
      select: (features) => features.human_input_email_delivery_enabled,
    }),
  )
  const nodes = useWorkflowNodes()

  const webAppDeliveryInfo = useMemo(() => {
    const isTriggerMode = isTriggerWorkflow(nodes)
    return {
      disabled: isTriggerMode || data.some((method) => method.type === DeliveryMethodType.WebApp),
      added: data.some((method) => method.type === DeliveryMethodType.WebApp),
      isTriggerMode,
    }
  }, [data, nodes])

  const emailDeliveryInfo = useMemo(() => {
    return {
      noPermission: humanInputEmailDeliveryEnabled === false,
      added: data.some((method) => method.type === DeliveryMethodType.Email),
    }
  }, [data, humanInputEmailDeliveryEnabled])

  const emailOptionClassName = cn(
    'relative flex w-full items-center gap-1 rounded-lg p-1 ps-3 text-start hover:bg-state-base-hover',
    (emailDeliveryInfo.added || humanInputEmailDeliveryEnabled === undefined) &&
      'cursor-not-allowed bg-transparent hover:bg-transparent',
  )

  const emailOptionContent = (
    <>
      <div
        className={cn(
          'rounded-sm border border-divider-regular bg-components-icon-bg-blue-solid p-1',
          emailDeliveryInfo.added && 'opacity-50',
        )}
      >
        <span aria-hidden className="i-ri-mail-send-fill size-4 text-text-primary-on-surface" />
      </div>
      <div className={cn('p-1', emailDeliveryInfo.added && 'opacity-50')}>
        <div className="mb-0.5 truncate system-sm-medium text-text-primary">
          {t(($) => $[`${i18nPrefix}.deliveryMethod.types.email.title`], {
            ns: 'workflowHumanInput',
          })}
        </div>
        <div className="truncate system-xs-regular text-text-tertiary">
          {t(($) => $[`${i18nPrefix}.deliveryMethod.types.email.description`], {
            ns: 'workflowHumanInput',
          })}
        </div>
      </div>
      {emailDeliveryInfo.added && (
        <div className="absolute inset-e-3 top-3.25 system-xs-regular text-text-tertiary">
          {t(($) => $[`${i18nPrefix}.deliveryMethod.added`], { ns: 'workflowHumanInput' })}
        </div>
      )}
    </>
  )

  return (
    <Popover>
      <PopoverTrigger
        render={
          <IconButton
            aria-label={t(($) => $[`${i18nPrefix}.deliveryMethod.title`], {
              ns: 'workflowHumanInput',
            })}
            className="data-popup-open:bg-state-base-hover"
          >
            <span aria-hidden="true" className="i-ri-add-line size-4" />
          </IconButton>
        }
      />
      <PopoverContent
        align="end"
        sideOffset={4}
        className="border-none bg-transparent p-0 shadow-none backdrop-blur-none"
      >
        <div className="w-90 rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg-blur shadow-lg backdrop-blur-xs">
          <div className="p-1">
            <button
              type="button"
              className={cn(
                'relative flex w-full items-center gap-1 rounded-lg p-1 ps-3 text-start hover:bg-state-base-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
                webAppDeliveryInfo.disabled &&
                  'cursor-not-allowed bg-transparent hover:bg-transparent',
              )}
              onClick={() => {
                if (webAppDeliveryInfo.disabled) return
                onAdd({
                  id: uuid4(),
                  type: DeliveryMethodType.WebApp,
                  enabled: true,
                })
              }}
            >
              <div
                className={cn(
                  'rounded-sm border border-divider-regular bg-components-icon-bg-indigo-solid p-1',
                  webAppDeliveryInfo.disabled && 'opacity-50',
                )}
              >
                <span
                  aria-hidden
                  className="i-ri-robot-2-fill size-4 text-text-primary-on-surface"
                />
              </div>
              <div className={cn('p-1', webAppDeliveryInfo.disabled && 'opacity-50')}>
                <div className="mb-0.5 truncate system-sm-medium text-text-primary">
                  {t(($) => $[`${i18nPrefix}.deliveryMethod.types.webapp.title`], {
                    ns: 'workflowHumanInput',
                  })}
                </div>
                <div className="truncate system-xs-regular text-text-tertiary">
                  {t(($) => $[`${i18nPrefix}.deliveryMethod.types.webapp.description`], {
                    ns: 'workflowHumanInput',
                  })}
                </div>
              </div>
              {webAppDeliveryInfo.added && (
                <div className="absolute inset-e-3 top-3.25 system-xs-regular text-text-tertiary">
                  {t(($) => $[`${i18nPrefix}.deliveryMethod.added`], { ns: 'workflowHumanInput' })}
                </div>
              )}
              {webAppDeliveryInfo.isTriggerMode && !webAppDeliveryInfo.added && (
                <div className="absolute inset-e-3 top-3.25 system-xs-regular text-text-tertiary">
                  {t(($) => $[`${i18nPrefix}.deliveryMethod.notAvailableInTriggerMode`], {
                    ns: 'workflowHumanInput',
                  })}
                </div>
              )}
            </button>
            {emailDeliveryInfo.noPermission ? (
              <Dialog>
                <DialogTrigger className={emailOptionClassName}>{emailOptionContent}</DialogTrigger>
                <EmailUpgradeDialogContent />
              </Dialog>
            ) : (
              <button
                type="button"
                className={cn(
                  emailOptionClassName,
                  'focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid',
                )}
                onClick={() => {
                  if (humanInputEmailDeliveryEnabled === undefined || emailDeliveryInfo.added)
                    return
                  onAdd({
                    id: uuid4(),
                    type: DeliveryMethodType.Email,
                    enabled: false,
                  })
                }}
              >
                {emailOptionContent}
              </button>
            )}
            {/* Slack */}
            <div
              className={cn(
                'relative flex cursor-pointer items-center gap-1 rounded-lg p-1 ps-3 hover:bg-state-base-hover',
                'cursor-not-allowed bg-transparent hover:bg-transparent',
              )}
            >
              <div
                className={cn(
                  'rounded-sm border border-divider-regular bg-background-default-dodge p-1',
                  'opacity-50',
                )}
              >
                <span
                  aria-hidden
                  className="i-custom-public-other-slack size-4 text-text-primary-on-surface"
                />
              </div>
              <div className={cn('p-1', 'opacity-50')}>
                <div className="mb-0.5 truncate system-sm-medium text-text-primary">
                  {t(($) => $[`${i18nPrefix}.deliveryMethod.types.slack.title`], {
                    ns: 'workflowHumanInput',
                  })}
                </div>
                <div className="truncate system-xs-regular text-text-tertiary">
                  {t(($) => $[`${i18nPrefix}.deliveryMethod.types.slack.description`], {
                    ns: 'workflowHumanInput',
                  })}
                </div>
              </div>
              <div className="absolute inset-e-2 top-2">
                <Badge size="xs">COMING SOON</Badge>
              </div>
            </div>
            {/* Teams */}
            <div
              className={cn(
                'relative flex cursor-pointer items-center gap-1 rounded-lg p-1 ps-3 hover:bg-state-base-hover',
                'cursor-not-allowed bg-transparent hover:bg-transparent',
              )}
            >
              <div
                className={cn(
                  'rounded-sm border border-divider-regular bg-background-default-dodge p-1',
                  'opacity-50',
                )}
              >
                <span
                  aria-hidden
                  className="i-custom-public-other-teams size-4 text-text-primary-on-surface"
                />
              </div>
              <div className={cn('p-1', 'opacity-50')}>
                <div className="mb-0.5 truncate system-sm-medium text-text-primary">
                  {t(($) => $[`${i18nPrefix}.deliveryMethod.types.teams.title`], {
                    ns: 'workflowHumanInput',
                  })}
                </div>
                <div className="truncate system-xs-regular text-text-tertiary">
                  {t(($) => $[`${i18nPrefix}.deliveryMethod.types.teams.description`], {
                    ns: 'workflowHumanInput',
                  })}
                </div>
              </div>
              <div className="absolute inset-e-2 top-2">
                <Badge size="xs">COMING SOON</Badge>
              </div>
            </div>
            {/* Discord */}
            <div
              className={cn(
                'relative flex cursor-pointer items-center gap-1 rounded-lg p-1 ps-3 hover:bg-state-base-hover',
                'cursor-not-allowed bg-transparent hover:bg-transparent',
              )}
            >
              <div
                className={cn(
                  'rounded-sm border border-divider-regular bg-components-icon-bg-indigo-solid p-0.5',
                  'opacity-50',
                )}
              >
                <span
                  aria-hidden
                  className="i-ri-discord-fill size-5 text-text-primary-on-surface"
                />
              </div>
              <div className={cn('p-1', 'opacity-50')}>
                <div className="mb-0.5 truncate system-sm-medium text-text-primary">
                  {t(($) => $[`${i18nPrefix}.deliveryMethod.types.discord.title`], {
                    ns: 'workflowHumanInput',
                  })}
                </div>
                <div className="truncate system-xs-regular text-text-tertiary">
                  {t(($) => $[`${i18nPrefix}.deliveryMethod.types.discord.description`], {
                    ns: 'workflowHumanInput',
                  })}
                </div>
              </div>
              <div className="absolute inset-e-2 top-2">
                <Badge size="xs">COMING SOON</Badge>
              </div>
            </div>
          </div>
        </div>
        {deploymentEdition === 'CLOUD' && (
          <div className="mt-1 rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg-blur shadow-lg backdrop-blur-xs">
            <div className="flex items-center gap-2 px-4 py-3">
              <div
                className={cn(
                  'rounded-sm border border-divider-regular bg-components-icon-bg-midnight-solid p-1',
                )}
              >
                <span
                  aria-hidden
                  className="i-ri-lightbulb-flash-fill size-4 text-text-primary-on-surface"
                />
              </div>
              <div className="system-sm-regular text-text-secondary">
                <div>
                  {t(($) => $[`${i18nPrefix}.deliveryMethod.contactTip1`], {
                    ns: 'workflowHumanInput',
                  })}
                </div>
                <Trans
                  i18nKey={($) => $[`${i18nPrefix}.deliveryMethod.contactTip2`]}
                  ns="workflowHumanInput"
                  components={{
                    email: <TextLink href="mailto:support@dify.ai">support@dify.ai</TextLink>,
                  }}
                />
              </div>
            </div>
          </div>
        )}
      </PopoverContent>
    </Popover>
  )
}
export default memo(MethodSelector)
