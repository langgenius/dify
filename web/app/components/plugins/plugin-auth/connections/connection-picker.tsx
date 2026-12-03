import type { ReactNode } from 'react'
import type { CredentialTypeEnum as CredentialType } from '../types'
import { Avatar, AvatarFallback } from '@langgenius/dify-ui/avatar'
import { Button } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { Popover, PopoverContent, PopoverTitle, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { useId } from 'react'
import { useTranslation } from 'react-i18next'
import Badge from '@/app/components/base/badge'
import ConnectionSelectTrigger from '@/app/components/share/connections/connection-select-trigger'
import { CredentialTypeEnum } from '../types'

export type ConnectionPickerOption = {
  id: string
  name: string
  subtitle: string
  method?: CredentialType
  isDefault?: boolean
  disabled?: boolean
  info?: string
  reauthorizationRequired?: boolean
}

type ConnectionPickerGroup = {
  label: string
  items: ConnectionPickerOption[]
}

export type ConnectionPickerLoadError = {
  onRetry: () => void
  isRetrying?: boolean
}

type ConnectionPickerAction = {
  onClick: () => void
  disabled?: boolean
}

type ConnectionPickerProps = {
  variant?: 'card' | 'inline'
  warning?: boolean
  groups: ConnectionPickerGroup[]
  selected?: ConnectionPickerOption
  fallbackName: string
  unavailable?: boolean
  disabled?: boolean
  loadError?: ConnectionPickerLoadError
  open: boolean
  onOpenChange: (open: boolean) => void
  onSelect: (id: string) => void
  renderActions?: (id: string) => ReactNode
  actions?: {
    addOAuth?: ConnectionPickerAction
    addApiKey?: ConnectionPickerAction
    oauthClientSettings?: ConnectionPickerAction
  }
}

const ConnectionPicker = ({
  variant = 'card',
  warning,
  groups,
  selected,
  fallbackName,
  unavailable,
  disabled,
  loadError,
  open,
  onOpenChange,
  onSelect,
  renderActions,
  actions,
}: ConnectionPickerProps) => {
  const { t } = useTranslation(['plugin', 'common'])
  const pickerId = useId()
  const selectedName = selected?.name || fallbackName
  const selectedSubtitle =
    selected?.subtitle ??
    (unavailable ? t(($) => $['auth.unavailable'], { ns: 'plugin' }) : undefined)
  const methodLabel = (method: CredentialType) =>
    method === CredentialTypeEnum.OAUTH2
      ? t(($) => $['auth.connection.oauth'], { ns: 'plugin' })
      : t(($) => $['auth.connection.apiKey'], { ns: 'plugin' })

  return (
    <Popover open={open} onOpenChange={onOpenChange}>
      {variant === 'inline' ? (
        <PopoverTrigger
          disabled={disabled}
          render={
            <ConnectionSelectTrigger
              connectionName={selectedName}
              methodLabel={
                selected?.method === CredentialTypeEnum.API_KEY
                  ? methodLabel(selected.method)
                  : undefined
              }
              warning={warning || unavailable || selected?.reauthorizationRequired}
            />
          }
        />
      ) : (
        <PopoverTrigger
          disabled={disabled}
          className="flex min-h-13 w-full items-center gap-0.5 rounded-lg bg-components-input-bg-normal px-1 py-1.5 text-start hover:bg-state-base-hover-alt data-popup-open:bg-state-base-hover-alt"
        >
          <span className="flex size-6 shrink-0 items-center justify-center" aria-hidden>
            <Avatar size="xs" className="border-[0.5px] border-divider-regular">
              <AvatarFallback className="bg-components-icon-bg-blue-soft text-xs text-text-accent">
                {selectedName[0]?.toLocaleUpperCase()}
              </AvatarFallback>
            </Avatar>
          </span>
          <span className="flex min-w-0 grow flex-col gap-0.5 px-1 py-0.75">
            {/* The connection picker discloses the complete name through its wrapping rows. */}
            <span
              className={cn(
                'system-sm-regular text-components-input-text-filled',
                selected ? 'truncate' : 'wrap-anywhere whitespace-normal',
                unavailable && 'text-text-destructive',
              )}
            >
              {selectedName}
            </span>
            {selectedSubtitle && (
              <span className="truncate system-xs-regular text-text-tertiary">
                {selectedSubtitle}
              </span>
            )}
          </span>
          {selected?.isDefault && (
            <Badge className="shrink-0">{t(($) => $['auth.default'], { ns: 'plugin' })}</Badge>
          )}
          <span
            aria-hidden
            className="me-1 i-ri-arrow-down-s-line size-4 shrink-0 text-text-tertiary"
          />
        </PopoverTrigger>
      )}
      <PopoverContent
        align="end"
        sideOffset={4}
        className="max-h-(--available-height) w-90 max-w-(--available-width) overflow-y-auto bg-components-panel-bg-blur p-1 backdrop-blur-[5px]"
      >
        <PopoverTitle className="sr-only">
          {t(($) => $['auth.authorization'], { ns: 'plugin' })}
        </PopoverTitle>
        {loadError ? (
          <div className="flex flex-col items-center gap-3 px-4 py-6">
            <p role="status" className="system-xs-regular text-text-tertiary">
              {t(($) => $['auth.connection.loadError'], { ns: 'plugin' })}
            </p>
            <Button onClick={loadError.onRetry} loading={loadError.isRetrying}>
              {t(($) => $['operation.retry'], { ns: 'common' })}
            </Button>
          </div>
        ) : (
          <>
            <div
              className={cn(
                'space-y-0.5',
                variant === 'inline' && 'max-h-72 overflow-y-auto overscroll-contain',
              )}
            >
              {groups
                .filter((group) => group.items.length > 0)
                .map((group, groupIndex) => {
                  const groupLabelId = `${pickerId}-group-${groupIndex}`
                  return (
                    <div key={group.label} role="group" aria-labelledby={groupLabelId}>
                      <div
                        id={groupLabelId}
                        className="px-2 pt-2 pb-1 system-xs-regular text-text-tertiary"
                      >
                        {group.label}
                      </div>
                      <div className="space-y-0.5">
                        {group.items.map((option) => {
                          const isSelected = selected?.id === option.id
                          return (
                            <div
                              key={option.id}
                              className={cn(
                                'flex items-center rounded-lg pe-2 hover:bg-state-base-hover',
                                variant === 'inline' ? 'min-h-9' : 'min-h-12.5',
                                isSelected && variant === 'card' && 'bg-background-section-burn',
                              )}
                            >
                              <Button
                                variant="ghost"
                                aria-pressed={isSelected}
                                // Match the connection row's 8px spacing rather than a compact action label.
                                className={cn(
                                  'h-auto min-w-0 grow justify-start gap-2 p-2 text-start hover:bg-transparent',
                                  variant === 'inline' && 'py-1.5',
                                )}
                                disabled={option.disabled}
                                onClick={() => onSelect(option.id)}
                              >
                                <span
                                  aria-hidden
                                  className="flex size-3.5 shrink-0 items-center justify-center"
                                >
                                  {isSelected && (
                                    <span
                                      aria-hidden
                                      className="i-ri-check-line size-3.5 text-text-accent"
                                    />
                                  )}
                                </span>
                                <span className="flex min-w-0 grow flex-col gap-0.5">
                                  <span
                                    className={cn(
                                      'wrap-anywhere whitespace-normal text-components-input-text-filled',
                                      variant === 'inline'
                                        ? 'system-sm-regular'
                                        : 'system-sm-medium',
                                    )}
                                  >
                                    {option.name}
                                  </span>
                                  {variant === 'card' && (
                                    <span className="truncate system-xs-regular text-text-tertiary">
                                      {option.subtitle}
                                    </span>
                                  )}
                                  {option.reauthorizationRequired && (
                                    <span className="system-xs-regular text-text-warning">
                                      {t(($) => $['auth.connection.reauthorizationRequired'], {
                                        ns: 'plugin',
                                      })}
                                    </span>
                                  )}
                                </span>
                                {option.isDefault && variant === 'card' && (
                                  <Badge className="shrink-0">
                                    {t(($) => $['auth.default'], { ns: 'plugin' })}
                                  </Badge>
                                )}
                                {option.method && variant === 'card' && (
                                  <span className="shrink-0 system-xs-regular text-text-tertiary">
                                    {methodLabel(option.method)}
                                  </span>
                                )}
                              </Button>
                              {option.info && (
                                <Infotip>
                                  <InfotipTrigger
                                    aria-labelledby={groupLabelId}
                                    iconVariant="information"
                                    size="lg"
                                    className="text-text-tertiary"
                                  />
                                  <InfotipContent aria-labelledby={groupLabelId}>
                                    {option.info}
                                  </InfotipContent>
                                </Infotip>
                              )}
                              {renderActions?.(option.id)}
                            </div>
                          )
                        })}
                      </div>
                    </div>
                  )
                })}
            </div>
            {actions && (
              <div className="space-y-1 px-1 pt-2 pb-0.5">
                <div className="flex gap-2">
                  {actions.addOAuth && (
                    <Button
                      className="min-w-0 flex-1"
                      disabled={actions.addOAuth.disabled}
                      onClick={actions.addOAuth.onClick}
                    >
                      {t(($) => $['auth.addOAuth'], { ns: 'plugin' })}
                    </Button>
                  )}
                  {actions.addApiKey && (
                    <Button
                      className="min-w-0 flex-1"
                      disabled={actions.addApiKey.disabled}
                      onClick={actions.addApiKey.onClick}
                    >
                      {t(($) => $['auth.common.addApiKey'], { ns: 'plugin' })}
                    </Button>
                  )}
                </div>
                {actions.oauthClientSettings && (
                  <Button
                    variant="ghost"
                    className="w-full"
                    disabled={actions.oauthClientSettings.disabled}
                    onClick={actions.oauthClientSettings.onClick}
                  >
                    <span aria-hidden className="i-ri-equalizer-2-line size-4" />
                    {t(($) => $['auth.connection.oauthClientSettings'], { ns: 'plugin' })}
                  </Button>
                )}
              </div>
            )}
          </>
        )}
      </PopoverContent>
    </Popover>
  )
}

export default ConnectionPicker
