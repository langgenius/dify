'use client'

import type { ComponentProps, ReactNode } from 'react'
import type { ContactImProviderDefinition } from './types'
import { Button } from '@langgenius/dify-ui/button'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { ContactChannelIcon } from '../management/channel-icon'
import { ContactImProvider } from './types'

type ContactImProviderCardBaseProps = {
  description: string
  provider: ContactImProviderDefinition
}

type ContactImAvailableProviderCardProps = ContactImProviderCardBaseProps & {
  actionAriaLabel: string
  actionDisabled: boolean
  actionLabel: string
  mode: 'available'
  showAddIcon?: boolean
  onAction: () => void
}

type ContactImConfiguredProviderCardProps = ContactImProviderCardBaseProps & {
  actionDisabled: boolean
  configureAriaLabel: string
  deleteAriaLabel: string
  mode: 'configured'
  onConfigure: () => void
  onDelete: () => void
}

export type ContactImProviderCardProps =
  | ContactImAvailableProviderCardProps
  | ContactImConfiguredProviderCardProps

function ProviderCardLayout({
  actions,
  description,
  icon,
  name,
  ...props
}: Omit<ComponentProps<'div'>, 'children' | 'className'> & {
  actions: ReactNode
  description: ReactNode
  icon: ReactNode
  name: ReactNode
}) {
  return (
    <div
      className="rounded-3.75 flex min-h-16 w-full items-center gap-3 bg-third-party-model-bg-default py-3 ps-3 pe-4 inset-ring-[0.5px] inset-ring-components-panel-border"
      {...props}
    >
      {icon}
      <div className="min-w-0 flex-1">
        <div className="system-md-semibold text-text-primary">{name}</div>
        <div className="system-xs-regular text-text-tertiary">{description}</div>
      </div>
      {actions}
    </div>
  )
}

export function ContactImProviderCardSkeleton() {
  return (
    <ProviderCardLayout
      aria-hidden="true"
      icon={<Skeleton className="size-10" />}
      name={<SkeletonText className="w-24" />}
      description={<SkeletonText className="w-64" />}
      actions={<Skeleton className="h-8 w-24 rounded-lg" />}
    />
  )
}

export function ContactImProviderCard(props: ContactImProviderCardProps) {
  const { description, provider } = props

  return (
    <ProviderCardLayout
      role="group"
      aria-label={provider.displayName}
      name={provider.displayName}
      description={description}
      icon={
        <div className="rounded-2.5 flex size-10 shrink-0 items-center justify-center overflow-hidden border border-divider-regular bg-components-panel-on-panel-item-bg backdrop-blur-xs">
          {provider.provider === ContactImProvider.Email ? (
            <span aria-hidden className="i-ri-mail-send-fill size-6 text-text-accent" />
          ) : (
            <ContactChannelIcon
              provider={provider.provider === 'ding_talk' ? 'dingtalk' : provider.provider}
              className="size-8"
            />
          )}
        </div>
      }
      actions={
        props.mode === 'configured' ? (
          <div className="flex shrink-0 items-center gap-2">
            <span aria-hidden="true" className="ms-1 h-3 w-px bg-divider-regular" />
            <div className="flex items-center gap-1">
              <IconButton
                aria-label={props.configureAriaLabel}
                disabled={props.actionDisabled}
                size="lg"
                onClick={props.onConfigure}
              >
                <span aria-hidden="true" className="i-ri-equalizer-2-line size-4" />
              </IconButton>
              <IconButton
                aria-label={props.deleteAriaLabel}
                disabled={props.actionDisabled}
                size="md"
                tone="destructive"
                onClick={props.onDelete}
              >
                <span aria-hidden="true" className="i-ri-delete-bin-line size-4" />
              </IconButton>
            </div>
          </div>
        ) : (
          <Button
            aria-label={props.actionAriaLabel}
            className="shrink-0"
            disabled={props.actionDisabled}
            variant={props.showAddIcon ? 'secondary-accent' : 'secondary'}
            onClick={props.onAction}
          >
            {props.showAddIcon && <span aria-hidden="true" className="i-ri-add-line size-4" />}
            {props.actionLabel}
          </Button>
        )
      }
    />
  )
}
