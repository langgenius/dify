'use client'

import type {
  AgentAppPublishedReferenceResponse,
  AgentAppReferenceResponse,
} from '@dify/contracts/api/console/agent/types.gen'
import {
  Menu,
  MenuContent,
  MenuGroup,
  MenuGroupLabel,
  MenuLinkItem,
  MenuTrigger,
} from '@langgenius/dify-ui/menu'
import { useTranslation } from 'react-i18next'
import AppIcon from '@/app/components/base/app-icon'
import Link from '@/next/link'
import { getReferencedAppPath } from '../../agent-references'

export function AgentWorkflowReferencesMenu({
  agentName,
  references,
  referenceCount,
}: {
  agentName: string
  references: (AgentAppPublishedReferenceResponse | AgentAppReferenceResponse)[]
  referenceCount: number
}) {
  const { t } = useTranslation(['agentRoster'])

  return (
    <Menu modal={false}>
      <MenuTrigger className="pointer-events-auto relative -m-1 flex h-6 shrink-0 items-center gap-1 rounded-md p-1 before:pointer-events-none before:absolute before:inset-0 before:rounded-md before:content-[''] hover:before:bg-state-base-hover data-popup-open:before:bg-state-base-hover">
        <span
          aria-hidden
          className="i-custom-vender-agent-v2-plan size-3 shrink-0 text-text-tertiary"
        />
        <span className="sr-only">
          {t(($) => $['roster.references.trigger'], { ns: 'agentRoster', name: agentName })}:{' '}
        </span>
        <span className="system-xs-regular text-text-tertiary">{referenceCount}</span>
      </MenuTrigger>
      <MenuContent align="start" className="w-66">
        <MenuGroup>
          <MenuGroupLabel className="flex w-full min-w-0 truncate ps-3 pe-4 pt-2 pb-1.5 system-xs-medium normal-case">
            {t(($) => $['roster.references.label'], { ns: 'agentRoster', name: agentName })}
          </MenuGroupLabel>
          {references.map((reference) => {
            return (
              <MenuLinkItem
                key={reference.app_id}
                render={
                  <Link
                    href={getReferencedAppPath(
                      reference.app_id,
                      'agent_id' in reference ? reference.agent_id : null,
                    )}
                    target="_blank"
                    rel="noopener noreferrer"
                  />
                }
                className="group gap-2 py-1 pe-2.5 system-md-regular text-text-secondary"
              >
                <span aria-hidden className="shrink-0">
                  <AppIcon
                    size="tiny"
                    icon={{
                      icon_type: reference.app_icon_type,
                      icon: reference.app_icon,
                      icon_url: reference.app_icon,
                      icon_background: reference.app_icon_background,
                    }}
                  />
                </span>
                <span className="min-w-0 flex-1 truncate">{reference.app_name}</span>
                <span
                  aria-hidden
                  className="i-ri-external-link-line size-3 shrink-0 text-text-quaternary group-data-highlighted:text-text-secondary [&:dir(rtl)]:-scale-x-100"
                />
              </MenuLinkItem>
            )
          })}
        </MenuGroup>
      </MenuContent>
    </Menu>
  )
}
