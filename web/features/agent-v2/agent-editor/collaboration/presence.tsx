'use client'

import type { FocusEvent, PointerEvent, ReactNode } from 'react'
import type { AgentPresence } from './client'
import { AvatarGroup } from '@langgenius/dify-ui/avatar'
import { Button } from '@langgenius/dify-ui/button'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { skipToken, useQuery } from '@tanstack/react-query'
import { uniqBy } from 'es-toolkit'
import { useTranslation } from 'react-i18next'
import { CollaboratorAvatar } from '@/app/components/workflow/collaboration/components/collaborator-avatar'
import { CollaboratorPill } from '@/app/components/workflow/collaboration/components/collaborator-pill'
import { consoleQuery } from '@/service/console'
import {
  AgentCollaborationSectionContext,
  getOtherEditorTabs,
  useAgentCollaborationContext,
} from './context'

function AgentCollaboratorAvatar({ user }: { user: AgentPresence }) {
  const { data } = useQuery(
    consoleQuery.account.avatar.get.queryOptions({
      input: user.avatar ? { query: { avatar: user.avatar } } : skipToken,
    }),
  )
  return (
    <CollaboratorAvatar
      size="sm"
      collaborator={{ id: user.user_id, name: user.name, avatarUrl: data?.avatar_url }}
    />
  )
}

export function AgentCollaborators({ section }: { section?: string }) {
  const collaboration = useAgentCollaborationContext()
  const { t } = useTranslation(['agentV2', 'workflow'])
  if (!collaboration?.enabled || collaboration.status !== 'ready') return null
  const users = section
    ? uniqBy(getOtherEditorTabs(collaboration, section), (user) => user.user_id)
    : collaboration.users
  if (!users.length) return null
  const visible = users.length > 3 ? users.slice(0, 2) : users
  const avatars = visible.map((user) => (
    <Tooltip key={section ? user.user_id : user.session_id}>
      <TooltipTrigger
        render={<span role="img" aria-label={user.name} className="flex rounded-full" />}
      >
        <AgentCollaboratorAvatar user={user} />
      </TooltipTrigger>
      <TooltipContent>{user.name}</TooltipContent>
    </Tooltip>
  ))
  const overflowCount = users.length - visible.length
  if (!overflowCount) {
    return (
      <AvatarGroup
        data-agent-collaborators={section}
        size="sm"
        aria-label={t(($) => $['agentDetail.configure.collaboration.online'])}
      >
        {avatars}
      </AvatarGroup>
    )
  }

  const label = t(($) => $['collaboration.viewCollaborators'], {
    ns: 'workflow',
    count: users.length,
  })
  return (
    <Popover>
      <PopoverTrigger
        data-agent-collaborators={section}
        aria-label={label}
        nativeButton={false}
        render={
          <CollaboratorPill
            overflowCount={overflowCount}
            className="w-fit shrink-0 cursor-pointer hover:bg-state-base-hover"
          >
            {avatars}
          </CollaboratorPill>
        }
      />
      <PopoverContent
        data-agent-collaborators={section}
        aria-label={label}
        align="start"
        sideOffset={4}
        className="max-h-50 w-60 overflow-y-auto bg-components-panel-bg-blur p-1 backdrop-blur-[10px]"
      >
        <ul>
          {users.map((user) => (
            <li
              key={section ? user.user_id : user.session_id}
              className="flex items-center gap-2 px-2 py-1 system-sm-regular text-text-primary"
            >
              <AgentCollaboratorAvatar user={user} />
              <span className="wrap-anywhere">{user.name}</span>
            </li>
          ))}
        </ul>
      </PopoverContent>
    </Popover>
  )
}

export function AgentCollaborationStatus() {
  const collaboration = useAgentCollaborationContext()
  const { t } = useTranslation(['agentV2'])
  if (!collaboration?.enabled || collaboration.status === 'ready') return null
  return (
    <div
      role="status"
      className="flex items-center gap-2 border-b border-divider-subtle px-4 py-2 system-xs-regular text-text-warning"
    >
      <span>
        {collaboration.status === 'connecting'
          ? t(($) => $['agentDetail.configure.collaboration.connecting'])
          : collaboration.status === 'offline'
            ? t(($) => $['agentDetail.configure.collaboration.offline'])
            : t(($) => $['agentDetail.configure.collaboration.error'])}
      </span>
      {collaboration.status !== 'connecting' && (
        <Button size="sm" onClick={collaboration.reconnect}>
          {t(($) => $['agentDetail.configure.collaboration.reconnect'])}
        </Button>
      )}
    </div>
  )
}

/** Focus and pointer ownership remain local; awareness contains no draft content. */
export function AgentCollaborationSection({
  section,
  children,
}: {
  section: string
  children: ReactNode
}) {
  const collaboration = useAgentCollaborationContext()
  const enterSection = (event: FocusEvent<HTMLDivElement> | PointerEvent<HTMLDivElement>) => {
    // Inspecting the roster must not add the viewer to the section.
    if (event.target instanceof Element && event.target.closest('[data-agent-collaborators]'))
      return
    // Lexical reports the Prompt and its cursor together. A section-only event
    // would erase that cursor on refocus or a click at the same position.
    if (
      section === 'prompt' &&
      event.target instanceof HTMLElement &&
      event.target.isContentEditable
    )
      return
    collaboration?.setPresence(section)
  }
  return (
    <AgentCollaborationSectionContext value={section}>
      <div
        onFocusCapture={enterSection}
        onPointerDownCapture={enterSection}
        onBlurCapture={(event) => {
          if (event.currentTarget.contains(event.relatedTarget)) return
          if (
            event.relatedTarget instanceof HTMLElement &&
            event.relatedTarget.dataset.agentCollaborators === section
          )
            return
          // Switching tabs hides the location without leaving the current section.
          if (!event.relatedTarget && !event.currentTarget.ownerDocument.hasFocus()) return
          collaboration?.setPresence(null)
        }}
      >
        {children}
      </div>
    </AgentCollaborationSectionContext>
  )
}
