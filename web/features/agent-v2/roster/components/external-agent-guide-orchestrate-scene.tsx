'use client'

import type { SceneScript } from './external-agent-guide-scene-context'
import type { ExternalAgentGuideSceneProps } from './external-agent-guide-scene-frame'
import { Badge } from '@langgenius/dify-ui/badge'
import { cn } from '@langgenius/dify-ui/cn'
import { useTranslation } from 'react-i18next'
import AppIcon from '@/app/components/base/app-icon'
import BlockIcon from '@/app/components/workflow/block-icon'
import { BlockEnum } from '@/app/components/workflow/types'
import { sampleAgent, sampleDifyAgents } from './external-agent-guide-sample'
import {
  sceneFocusRingClassName,
  useSceneBeat,
  useSceneHovered,
  useSceneTarget,
} from './external-agent-guide-scene-context'
import { ExternalAgentGuideSceneFrame } from './external-agent-guide-scene-frame'

const beats = { selector: 1.9, external: 2.8 }
const script: SceneScript<keyof typeof beats, 'agent' | 'external' | 'row' | 'menus'> = {
  duration: 4.9,
  beats,
  path: [
    [0, { x: 0.3, y: 0.92 }],
    [1.6, 'agent'],
    [2.4, 'agent'],
    [2.6, 'external'],
    [beats.external, 'external'],
    [3.4, 'row'],
  ],
  shots: [
    [0, { zoom: 1 }],
    [0.8, { zoom: 1.6, x: { on: 'menus' }, y: { on: 'menus' } }],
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
  playback,
  onPlaybackChange,
}: ExternalAgentGuideSceneProps) {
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
        <StartNode />
        <Menus />
      </div>
    </ExternalAgentGuideSceneFrame>
  )
}

/** The node the menu adds after, so the wide shot reads as a workflow canvas. */
function StartNode() {
  const { t } = useTranslation(['workflow'])
  return (
    <div className="absolute inset-s-20 top-40 flex w-60 items-center gap-2 rounded-2xl border-[0.5px] border-components-panel-border bg-components-panel-bg px-3 py-3 shadow-xs">
      <BlockIcon className="shrink-0" type={BlockEnum.Start} />
      <span className="truncate system-sm-semibold text-text-primary">
        {t(($) => $['blocks.start'], { ns: 'workflow' })}
      </span>
      <span
        aria-hidden
        className="absolute -inset-e-2.5 top-1/2 flex size-5 -translate-y-1/2 items-center justify-center rounded-full bg-components-button-primary-bg text-text-primary-on-surface"
      >
        <span className="i-ri-add-line size-3" />
      </span>
    </div>
  )
}

/** The add-node menu and the agent selector it opens, placed as the canvas shows them. */
function Menus() {
  const menusRef = useSceneTarget('menus')
  return (
    <div ref={menusRef} className="absolute inset-s-80 top-30 h-108 w-195.5">
      <BlockMenu />
      <AgentSelector />
    </div>
  )
}

function BlockMenu() {
  const { t } = useTranslation(['workflow'])
  const agentRef = useSceneTarget('agent')
  const agentHovered = useSceneHovered('agent')
  const selectorOpen = useSceneBeat() >= beats.selector

  return (
    <div className="absolute inset-s-0 top-0 w-100 overflow-hidden rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg shadow-lg">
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

function AgentSelector() {
  const { t } = useTranslation(['agentRoster', 'navigation'])
  const beat = useSceneBeat()
  const open = beat >= beats.selector
  const externalTab = beat >= beats.external
  const externalRef = useSceneTarget('external')
  const externalHovered = useSceneHovered('external')
  const rowRef = useSceneTarget('row')
  const rowHovered = useSceneHovered('row')

  return (
    <div
      className={cn(
        'absolute inset-s-101.5 top-[89px] flex w-92 origin-top-left flex-col rounded-xl border-[0.5px] border-components-panel-border bg-components-panel-bg shadow-lg rtl:origin-top-right',
        open
          ? 'scale-100 opacity-100 duration-150 motion-safe:transition-[opacity,scale]'
          : 'scale-95 opacity-0',
      )}
    >
      <div className="p-2">
        <div
          className={cn(
            searchControlClassName,
            sceneFocusRingClassName,
            'outline-state-accent-solid',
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
              <span className="truncate system-sm-medium text-text-secondary">
                {sampleAgent.name}
              </span>
              <span className="shrink-0 system-xs-regular text-text-quaternary">
                {t(($) => $['roster.nodeSelector.source.external'])}
              </span>
            </span>
          </div>
        ) : (
          sampleDifyAgents.map((agent) => (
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
