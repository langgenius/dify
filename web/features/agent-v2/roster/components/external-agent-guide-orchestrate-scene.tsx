'use client'

import type { ExternalAgentGuidePlayback, SceneScript } from './external-agent-guide-scene-context'
import { Badge } from '@langgenius/dify-ui/badge'
import { cn } from '@langgenius/dify-ui/cn'
import { useTranslation } from 'react-i18next'
import AppIcon from '@/app/components/base/app-icon'
import { useTimeline } from '@/app/components/base/timeline/use-timeline'
import BlockIcon from '@/app/components/workflow/block-icon'
import { BlockEnum } from '@/app/components/workflow/types'
import { useSceneHovered, useSceneTarget, within } from './external-agent-guide-scene-context'
import { ExternalAgentGuideSceneFrame } from './external-agent-guide-scene-frame'

const selectorOpensAt = 1.1
const externalFrom = 2
const script: SceneScript<'agent' | 'external' | 'row'> = {
  stage: { width: 709, height: 399 },
  duration: 3.9,
  path: [
    [0, { x: 0.3, y: 0.92 }],
    [0.8, 'agent'],
    [1.4, 'agent'],
    [1.9, 'external'],
    [2.2, 'external'],
    [2.6, 'row'],
  ],
}
const blockGroups = [
  {
    label: null,
    blocks: [BlockEnum.AgentV2, BlockEnum.LLM, BlockEnum.KnowledgeRetrieval, BlockEnum.End],
  },
  { label: 'question-understand', blocks: [BlockEnum.QuestionClassifier] },
  { label: 'logic', blocks: [BlockEnum.IfElse, BlockEnum.Iteration, BlockEnum.Loop] },
] as const
const blockTabs = ['blocks', 'tools', 'start', 'snippets'] as const
const searchControlClassName =
  'flex h-8 items-center gap-1 rounded-lg bg-components-input-bg-normal px-2 system-sm-regular text-components-input-text-placeholder'

/** Hovering Agent in the add-node menu and picking an external agent from its selector. */
export function ExternalAgentGuideOrchestrateScene({
  agentName,
  difyAgents,
  playback,
  onPlaybackChange,
}: {
  agentName: string
  difyAgents: readonly { name: string; role: string; icon: string; background: string }[]
  playback: ExternalAgentGuidePlayback
  onPlaybackChange: (playback: ExternalAgentGuidePlayback) => void
}) {
  return (
    <ExternalAgentGuideSceneFrame
      script={script}
      playback={playback}
      onPlaybackChange={onPlaybackChange}
    >
      <div
        className="absolute inset-0 bg-workflow-canvas-workflow-bg"
        style={{
          backgroundImage:
            'radial-gradient(var(--color-workflow-canvas-workflow-dot-color) 1px, transparent 1px)',
          backgroundSize: '14px 14px',
        }}
      >
        <BlockMenu />
        <AgentSelector agentName={agentName} difyAgents={difyAgents} />
      </div>
    </ExternalAgentGuideSceneFrame>
  )
}

function BlockMenu() {
  const { t } = useTranslation(['workflow'])
  const agentRef = useSceneTarget('agent')
  const agentHovered = useSceneHovered('agent')
  const selectorOpen = useTimeline(within(selectorOpensAt))

  return (
    <div className="absolute inset-s-2.5 top-4 w-100 overflow-hidden rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg shadow-lg">
      <div className="flex w-full min-w-0 bg-background-section-burn ps-1 pt-1">
        {blockTabs.map((tab, index) => (
          <span
            key={tab}
            className={cn(
              'me-0.5 flex h-8 items-center rounded-t-lg px-3 system-sm-medium',
              index === 0 ? 'bg-components-panel-bg text-text-accent' : 'text-text-tertiary',
            )}
          >
            {t(($) => $[`tabs.${tab}`], { ns: 'workflow' })}
          </span>
        ))}
      </div>
      <div className="m-2">
        <div className={searchControlClassName}>
          <span aria-hidden className="i-ri-search-line size-4 shrink-0" />
          <span className="truncate">{t(($) => $['tabs.searchBlock'], { ns: 'workflow' })}</span>
        </div>
      </div>
      <div className="border-t border-divider-subtle p-1">
        {blockGroups.map((group) => (
          <div key={group.label ?? 'default'} className="mb-1 last-of-type:mb-0">
            {group.label && (
              <div className="flex h-5.5 items-start px-3 text-xs font-medium text-text-tertiary">
                {t(($) => $[`tabs.${group.label}`], { ns: 'workflow' })}
              </div>
            )}
            {group.blocks.map((type) =>
              type === BlockEnum.AgentV2 ? (
                <div
                  key={type}
                  ref={agentRef}
                  className={cn(
                    'flex h-8 items-center rounded-lg px-3',
                    (agentHovered || selectorOpen) && 'bg-state-base-hover',
                  )}
                >
                  <BlockIcon className="me-2 shrink-0" type={type} />
                  <span className="min-w-0 grow truncate system-sm-medium text-text-secondary">
                    {t(($) => $[`blocks.${type}`], { ns: 'workflow' })}
                  </span>
                  <span
                    aria-hidden
                    className="i-custom-vender-solid-general-arrow-down-round-fill size-4 shrink-0 -rotate-90 text-text-tertiary"
                  />
                </div>
              ) : (
                <div key={type} className="flex h-8 items-center rounded-lg px-3">
                  <BlockIcon className="me-2 shrink-0" type={type} />
                  <span className="min-w-0 grow truncate text-sm text-text-secondary">
                    {t(($) => $[`blocks.${type}`], { ns: 'workflow' })}
                  </span>
                </div>
              ),
            )}
          </div>
        ))}
      </div>
    </div>
  )
}

function AgentSelector({
  agentName,
  difyAgents,
}: {
  agentName: string
  difyAgents: readonly { name: string; role: string; icon: string; background: string }[]
}) {
  const { t } = useTranslation(['agentRoster', 'navigation'])
  const open = useTimeline(within(selectorOpensAt))
  const externalTab = useTimeline(within(externalFrom))
  const externalRef = useSceneTarget('external')
  const externalHovered = useSceneHovered('external')
  const rowRef = useSceneTarget('row')
  const rowHovered = useSceneHovered('row')

  return (
    <div
      className={cn(
        'absolute inset-s-103.5 top-[105px] flex w-92 origin-top-left flex-col rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg shadow-lg rtl:origin-top-right',
        open
          ? 'scale-100 opacity-100 transition-[opacity,scale] duration-150 motion-reduce:transition-none'
          : 'scale-95 opacity-0',
      )}
    >
      <div className="p-2">
        <div
          className={cn(
            searchControlClassName,
            'bg-components-input-bg-active outline-2 outline-state-accent-solid outline-solid',
          )}
        >
          <span aria-hidden className="i-ri-search-line size-4 shrink-0" />
          <span className="min-w-0 flex-1 truncate">
            {t(($) => $['roster.nodeSelector.searchPlaceholder'])}
          </span>
          <span aria-hidden className="h-3.5 w-px bg-divider-regular" />
          <span aria-hidden className="i-ri-price-tag-3-line size-4 shrink-0" />
        </div>
      </div>
      <div className="flex h-8 items-center gap-0.5 border-b border-divider-subtle px-3">
        {(['all', 'dify', 'external'] as const).map((tab) => {
          const active = tab === (externalTab ? 'external' : 'all')
          return (
            <span
              key={tab}
              ref={tab === 'external' ? externalRef : undefined}
              className={cn(
                'flex h-6 items-center gap-1 rounded-md px-2 py-1 system-xs-medium',
                active ? 'bg-state-base-hover-alt text-text-primary' : 'text-text-tertiary',
                tab === 'external' && externalHovered && !active && 'text-text-secondary',
              )}
            >
              {t(($) => $[`roster.nodeSelector.tabs.${tab}`])}
              {tab === 'external' && (
                <Badge size="xs">{t(($) => $['menus.status'], { ns: 'navigation' })}</Badge>
              )}
            </span>
          )
        })}
      </div>
      <div className="flex min-h-26 flex-col p-1">
        {externalTab ? (
          <div
            ref={rowRef}
            className={cn(
              'flex min-h-8 items-center gap-2 rounded-lg py-1.5 ps-3 pe-2',
              rowHovered && 'bg-components-button-ghost-bg-hover',
            )}
          >
            <AppIcon
              size="tiny"
              shape="circle"
              fallback={{
                content: '🔗',
                background: 'var(--color-components-icon-bg-midnight-soft)',
              }}
            />
            <span className="flex min-w-0 flex-1 items-center gap-2">
              <span className="truncate system-sm-medium text-text-secondary">{agentName}</span>
              <span className="shrink-0 system-xs-regular text-text-quaternary">
                {t(($) => $['roster.nodeSelector.source.external'])}
              </span>
            </span>
          </div>
        ) : (
          difyAgents.map((agent) => (
            <div
              key={agent.name}
              className="flex min-h-8 items-center gap-2 rounded-lg py-1.5 ps-3 pe-2"
            >
              <AppIcon
                size="small"
                icon={{ icon_type: 'emoji', icon: agent.icon, icon_background: agent.background }}
              />
              <span className="flex min-w-0 flex-1 flex-col">
                <span className="flex min-w-0 items-center gap-2">
                  <span className="truncate system-sm-medium text-text-secondary">
                    {agent.name}
                  </span>
                  <span className="shrink-0 system-xs-regular text-text-quaternary">
                    {t(($) => $['roster.nodeSelector.source.dify'])}
                  </span>
                </span>
                <span className="truncate system-xs-regular text-text-tertiary">{agent.role}</span>
              </span>
            </div>
          ))
        )}
      </div>
      {!externalTab && (
        <div className="border-t border-divider-subtle p-1">
          <div className="flex h-8 items-center gap-2 rounded-lg ps-3 pe-2 system-xs-medium text-text-secondary">
            <span aria-hidden className="i-ri-add-line size-4 shrink-0 text-text-tertiary" />
            {t(($) => $['roster.nodeSelector.startFromScratch'])}
          </div>
        </div>
      )}
      <div className="flex h-8 items-center border-t border-divider-subtle px-4 system-xs-medium text-text-tertiary">
        {t(($) => $['roster.nodeSelector.manageInAgentConsole'])}
        <span aria-hidden className="ms-0.5 i-ri-arrow-right-up-line size-3" />
      </div>
    </div>
  )
}
