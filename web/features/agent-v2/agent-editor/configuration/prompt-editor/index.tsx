import type { AgentPromptCallAgents, AgentPromptMentionActions } from './agent-mentions'
import type { AgentPromptSlashActions } from './agent-slash-menu'
import type { RosterReferenceToken } from '@/app/components/base/prompt-editor/plugins/roster-reference-block/utils'
import type {
  AgentFileNode,
  AgentSkill,
  AgentTool,
} from '@/features/agent-v2/agent-composer/form-state'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Infotip, InfotipContent, InfotipTrigger } from '@langgenius/dify-ui/infotip'
import { Kbd } from '@langgenius/dify-ui/kbd'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useQuery } from '@tanstack/react-query'
import { useClipboard } from 'foxact/use-clipboard'
import { useAtom, useAtomValue, useSetAtom } from 'jotai'
import { useId, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import AppIcon from '@/app/components/base/app-icon'
import PromptEditor from '@/app/components/base/prompt-editor'
import BlockIcon from '@/app/components/workflow/block-icon'
import { BlockEnum } from '@/app/components/workflow/types'
import { toast } from '@/app/notifications'
import {
  agentComposerKnowledgeRetrievalsAtom,
  getVisibleKnowledgeRetrievals,
} from '@/features/agent-v2/agent-composer/store-modules/knowledge'
import { agentComposerPromptAtom } from '@/features/agent-v2/agent-composer/store-modules/prompt'
import {
  addProviderToolsAtom,
  agentComposerToolsAtom,
} from '@/features/agent-v2/agent-composer/store-modules/tools'
import { ENABLE_AGENT_CLI_TOOLS } from '@/features/agent-v2/agent-editor/feature-flags'
import { agentKnowledgeFsEnabledAtom } from '@/features/knowledge-fs-availability/state'
import { consoleQuery } from '@/service/console'
import { useAgentCollaborationContext } from '../../collaboration/context'
import { AgentCollaborators } from '../../collaboration/presence'
import { AgentPromptPresence } from '../../collaboration/prompt-presence'
import { useAgentOrchestrateAddActions } from '../add-actions-context'
import { useCallAgentReferences } from '../call-agents/queries'
import { useCallAgentPresentation } from '../call-agents/use-agent-presentation'
import { AgentConfigureTipContent } from '../common/tip-content'
import {
  useAgentConfigFiles,
  useAgentConfigSkills,
  useAgentWorkspaceSkillBindings,
} from '../config-context'
import { useAgentOrchestrateReadOnly } from '../read-only-context'
import { AgentPromptMentions } from './agent-mentions'
import { AgentPromptSlashMenuPlugin } from './agent-slash-menu'
import { useAgentPromptToolIconResolver } from './hooks'

const promptToolbarActionClassName =
  'flex shrink-0 items-center gap-px rounded-md py-1 ps-1.25 pe-0.75 system-xs-medium whitespace-nowrap hover:text-text-secondary focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid'

function AgentPromptPlaceholder({ insertLabel, text }: { insertLabel: string; text: string }) {
  return (
    <span className="flex items-center gap-0.5 system-sm-regular whitespace-nowrap text-components-input-text-placeholder">
      <span>{text}</span>
      <Kbd>/</Kbd>
      <span className="underline decoration-dotted underline-offset-2">{insertLabel}</span>
    </span>
  )
}

function getProviderToolFromToken(token: RosterReferenceToken, tools: AgentTool[]) {
  if (token.kind !== 'tool' && token.kind !== 'tool-all') return

  return tools.find(
    (tool) =>
      tool.kind === 'provider' &&
      (token.id === tool.id ||
        token.id === `${tool.id}/*` ||
        tool.actions.some((action) => token.id === `${tool.id}/${action.toolName}`)),
  )
}

const flattenFileNodes = (files: AgentFileNode[]): AgentFileNode[] =>
  files.flatMap((file) => (file.children?.length ? flattenFileNodes(file.children) : [file]))

function AgentPromptRosterReferenceIcon({
  token,
  tools,
  getConfiguredToolIcons,
}: {
  token: RosterReferenceToken
  tools: AgentTool[]
  getConfiguredToolIcons: ReturnType<
    typeof useAgentPromptToolIconResolver
  >['getConfiguredToolIcons']
}) {
  if (token.kind === 'cli_tool') {
    return (
      <span
        aria-hidden
        className="i-ri-terminal-box-line size-3.5 shrink-0 text-text-primary-on-surface"
      />
    )
  }

  const providerTool = getProviderToolFromToken(token, tools)
  if (!providerTool || providerTool.kind !== 'provider') return null

  const { icon, iconDark } = getConfiguredToolIcons(providerTool)

  if (icon || iconDark) {
    return (
      <BlockIcon
        className="shrink-0"
        type={BlockEnum.Tool}
        size="xs"
        toolIcon={icon}
        toolIconDark={iconDark}
        toolProviderType={providerTool.providerType}
      />
    )
  }

  return <span aria-hidden className={cn('size-3.5 shrink-0', providerTool.iconClassName)} />
}

function AgentPromptCallAgentIcon({
  candidate,
  name,
}: {
  candidate: AgentPromptCallAgents['candidates'][number]
  name: string
}) {
  const { icon } = useCallAgentPresentation({ id: candidate.agent_id, kind: candidate.kind }, name)
  return (
    <AppIcon
      icon={icon}
      size="xs"
      shape="circle"
      className="size-3.5 text-[11px]"
      fallback={
        candidate.kind === 'external'
          ? { content: '🔗', background: 'var(--color-components-icon-bg-midnight-soft)' }
          : { content: '🤖', background: 'var(--color-components-icon-bg-violet-soft)' }
      }
    />
  )
}

export function AgentPromptEditor({
  callAgents,
}: {
  callAgents?: AgentPromptCallAgents & { canReadReferences: boolean }
} = {}) {
  const collaboration = useAgentCollaborationContext()
  const { t } = useTranslation(['agentV2', 'workflowAgent'])
  const readOnly = useAgentOrchestrateReadOnly()
  const callAgentCandidates = callAgents?.candidates
  const { data: references } = useCallAgentReferences(
    callAgents?.canReadReferences && callAgents.candidates.length ? callAgents.agentId : undefined,
  )
  const { data: enableSkill } = useQuery(
    consoleQuery.features.get.queryOptions({
      select: (features) => features.enable_skill,
    }),
  )
  const [value, setValue] = useAtom(agentComposerPromptAtom)
  const { skills: embeddedSkills } = useAgentConfigSkills()
  const workspaceSkillBindingsQuery = useAgentWorkspaceSkillBindings()
  const skills = useMemo<AgentSkill[]>(() => {
    const workspaceSkills = workspaceSkillBindingsQuery.data?.data ?? []
    const workspaceSkillNames = new Set(workspaceSkills.map((skill) => skill.name))

    return [
      ...workspaceSkills.map((skill) => ({
        id: skill.name,
        name: skill.display_name || skill.name,
        description: skill.description,
      })),
      ...embeddedSkills.filter((skill) => !workspaceSkillNames.has(skill.name)),
    ]
  }, [embeddedSkills, workspaceSkillBindingsQuery.data?.data])
  const { files } = useAgentConfigFiles()
  const tools = useAtomValue(agentComposerToolsAtom)
  const addProviderTools = useSetAtom(addProviderToolsAtom)
  const { getConfiguredToolIcons } = useAgentPromptToolIconResolver()
  const retrievals = useAtomValue(agentComposerKnowledgeRetrievalsAtom)
  const knowledgeEnabled = useAtomValue(agentKnowledgeFsEnabledAtom)
  const addActions = useAgentOrchestrateAddActions()

  const promptPlaceholder = (
    <AgentPromptPlaceholder
      text={t(($) => $['agentDetail.configure.prompt.placeholder'])}
      insertLabel={t(($) => $['agentDetail.configure.prompt.insert.label']).toLocaleLowerCase()}
    />
  )
  const { copied, copy } = useClipboard({
    timeout: 2000,
    onCopyError: () => {
      toast.error(t(($) => $['agentDetail.configure.prompt.copyFailed']))
    },
  })

  const [isSlashMenuOpen, setIsSlashMenuOpen] = useState(false)
  const [isAgentPickerOpen, setIsAgentPickerOpen] = useState(false)
  const slashMenuId = useId()
  const agentPickerId = useId()
  const slashMenuActionsRef = useRef<AgentPromptSlashActions>(null)
  const slashToolbarButtonRef = useRef<HTMLButtonElement>(null)
  const agentMentionActionsRef = useRef<AgentPromptMentionActions>(null)
  const canMentionAgents = !readOnly && !!callAgents?.onAdd

  const configuredReferenceIds = useMemo(() => {
    const skillIds = new Set<string>()
    skills.forEach((skill) => {
      skillIds.add(skill.id)
      skillIds.add(encodeURIComponent(skill.id))
      if (skill.skillMdKey) {
        skillIds.add(skill.skillMdKey)
        skillIds.add(encodeURIComponent(skill.skillMdKey))
      }
    })

    const fileIds = new Set<string>()
    flattenFileNodes(files).forEach((file) => {
      fileIds.add(file.id)
      fileIds.add(encodeURIComponent(file.id))
      if (file.driveKey) {
        fileIds.add(file.driveKey)
        fileIds.add(encodeURIComponent(file.driveKey))
      }
    })

    return {
      skills: skillIds,
      files: fileIds,
      knowledge: new Set(retrievals.map((retrieval) => retrieval.id)),
      cliTools: new Set(tools.flatMap((tool) => (tool.kind === 'cli' ? [tool.id] : []))),
    }
  }, [files, retrievals, skills, tools])

  const handleAgentPickerOpenChange = (open: boolean) => {
    setIsAgentPickerOpen(open)
    if (open) slashMenuActionsRef.current?.close()
  }

  const renderRosterReferenceIcon = (token: RosterReferenceToken) => {
    if (token.kind === 'agent') {
      const candidate = callAgentCandidates?.find(
        ({ agent_id }) => agent_id.toLowerCase() === token.id,
      )
      return candidate && <AgentPromptCallAgentIcon candidate={candidate} name={token.label} />
    }

    if (!ENABLE_AGENT_CLI_TOOLS && token.kind === 'cli_tool') return null

    if (token.kind !== 'tool' && token.kind !== 'tool-all' && token.kind !== 'cli_tool') return null

    if (
      (token.kind === 'tool' || token.kind === 'tool-all') &&
      !getProviderToolFromToken(token, tools)
    )
      return null

    return (
      <AgentPromptRosterReferenceIcon
        token={token}
        tools={tools}
        getConfiguredToolIcons={getConfiguredToolIcons}
      />
    )
  }

  const getRosterReferenceLabel = (token: RosterReferenceToken) => {
    if (token.kind !== 'skill') return undefined

    return skills.find((skill) =>
      [skill.id, skill.skillMdKey].some(
        (id) => id !== undefined && (id === token.id || encodeURIComponent(id) === token.id),
      ),
    )?.name
  }

  const getRosterReferenceWarning = (token: RosterReferenceToken) => {
    if (token.kind === 'agent') {
      if (!callAgentCandidates) return undefined
      const candidate = callAgentCandidates.find(
        ({ agent_id }) => agent_id.toLowerCase() === token.id,
      )
      if (!candidate) return t(($) => $['agentDetail.configure.prompt.agentNotInCallAgents'])
      const reference = references?.items.find(
        ({ target }) => target.kind === candidate.kind && target.id.toLowerCase() === token.id,
      )
      if (reference?.state === 'disabled')
        return t(($) => $['agentDetail.configure.prompt.agentDisabled'])
      if (reference && reference.state !== 'available')
        return t(($) => $['agentDetail.access.status.unavailable'])
      return undefined
    }

    const warning = t(($) => $['agentDetail.configure.prompt.referenceMissing'], {
      name: token.label,
    })

    if (token.kind === 'skill')
      return configuredReferenceIds.skills.has(token.id) ? undefined : warning

    if (token.kind === 'file')
      return configuredReferenceIds.files.has(token.id) ? undefined : warning

    if (token.kind === 'knowledge')
      return configuredReferenceIds.knowledge.has(token.id) ? undefined : warning

    if (token.kind === 'cli_tool')
      return ENABLE_AGENT_CLI_TOOLS && configuredReferenceIds.cliTools.has(token.id)
        ? undefined
        : warning

    if (token.kind === 'tool' || token.kind === 'tool-all')
      return getProviderToolFromToken(token, tools) ? undefined : warning
  }

  return (
    <section className="flex flex-col gap-1 py-3" aria-labelledby="agent-configure-prompt-label">
      <div className="flex items-center gap-2">
        <div className="flex min-h-6 min-w-0 flex-1 items-center gap-0.5">
          <h3
            id="agent-configure-prompt-label"
            className="truncate system-sm-semibold-uppercase text-text-secondary"
          >
            {t(($) => $['agentDetail.configure.prompt.label'])}
          </h3>
          <Infotip>
            <InfotipTrigger aria-labelledby="agent-configure-prompt-label" />
            <InfotipContent aria-labelledby="agent-configure-prompt-label" className="max-w-64">
              <AgentConfigureTipContent type="prompt" />
            </InfotipContent>
          </Infotip>
        </div>
        <AgentCollaborators section="prompt" />
        <Tooltip>
          <TooltipTrigger
            closeOnClick={false}
            render={
              <IconButton
                aria-label={
                  copied
                    ? t(($) => $['agentDetail.configure.prompt.copied'])
                    : t(($) => $['agentDetail.configure.prompt.copy'])
                }
                className="shrink-0"
                onClick={() => void copy(value)}
              >
                <span
                  aria-hidden
                  className={copied ? 'i-ri-check-line size-4' : 'i-ri-clipboard-line size-4'}
                />
              </IconButton>
            }
          />
          <TooltipContent>
            {copied
              ? t(($) => $['agentDetail.configure.prompt.copied'])
              : t(($) => $['agentDetail.configure.prompt.copy'])}
          </TooltipContent>
        </Tooltip>
      </div>

      <div
        className={cn(
          'group min-h-28 overflow-hidden rounded-[10px] border-[1.5px] border-transparent bg-components-input-bg-normal pt-1 focus-within:border-components-input-border-active-prompt-1 focus-within:bg-components-input-bg-active focus-within:shadow-xs focus-within:shadow-shadow-shadow-3',
          (isSlashMenuOpen || (canMentionAgents && isAgentPickerOpen)) &&
            'border-components-input-border-active-prompt-1 bg-components-input-bg-active shadow-xs shadow-shadow-shadow-3',
        )}
      >
        <div className="min-h-26 overflow-y-auto px-3 pt-0.5">
          <PromptEditor
            instanceId="agent-configure-prompt-editor"
            aria-controls={
              canMentionAgents && isAgentPickerOpen
                ? agentPickerId
                : isSlashMenuOpen
                  ? slashMenuId
                  : undefined
            }
            aria-haspopup="dialog"
            aria-labelledby="agent-configure-prompt-label"
            compact
            wrapperClassName="min-h-26"
            className={cn('min-h-26 text-text-primary', readOnly && 'cursor-not-allowed')}
            placeholder={promptPlaceholder}
            placeholderClassName="top-0! truncate"
            editable={!readOnly}
            value={value}
            onChange={collaboration?.enabled ? undefined : setValue}
            variableBlock={{
              show: true,
            }}
            rosterReferenceBlock={{
              show: true,
              getLabel: getRosterReferenceLabel,
              renderIcon: renderRosterReferenceIcon,
              getWarning: getRosterReferenceWarning,
            }}
            disableSlashPicker
            disableBracePicker
          >
            <AgentPromptPresence enabled={!readOnly} />
            <AgentPromptSlashMenuPlugin
              ref={slashMenuActionsRef}
              pickerId={slashMenuId}
              readOnly={readOnly}
              skills={skills}
              files={files}
              configuredTools={tools}
              knowledgeRetrievals={getVisibleKnowledgeRetrievals(retrievals, knowledgeEnabled)}
              canAddWorkspaceSkill={enableSkill === true}
              toolbarButtonRef={slashToolbarButtonRef}
              onAddProviderTools={addProviderTools}
              onAddCliTool={addActions.cli}
              onAddFile={addActions.files}
              onAddKnowledge={addActions.knowledge}
              onAddSkill={addActions.skills}
              onOpenChange={setIsSlashMenuOpen}
            />
            {!readOnly && callAgents?.onAdd && (
              <AgentPromptMentions
                ref={agentMentionActionsRef}
                agentId={callAgents.agentId}
                candidates={callAgents.candidates}
                onAdd={callAgents.onAdd}
                pickerId={agentPickerId}
                onPickerOpenChange={handleAgentPickerOpenChange}
              />
            )}
          </PromptEditor>
        </div>
        {!readOnly && (
          <div
            data-agent-prompt-toolbar
            className={cn(
              'flex h-8 shrink-0 items-center justify-between px-3 text-text-tertiary opacity-0 transition-opacity group-focus-within:opacity-100',
              (isSlashMenuOpen || (canMentionAgents && isAgentPickerOpen)) && 'opacity-100',
            )}
          >
            <div className="flex min-w-0 items-center gap-1">
              <button
                ref={slashToolbarButtonRef}
                type="button"
                aria-haspopup="dialog"
                aria-expanded={isSlashMenuOpen}
                aria-controls={isSlashMenuOpen ? slashMenuId : undefined}
                className={promptToolbarActionClassName}
                onMouseDown={(event) => {
                  if (isSlashMenuOpen) event.preventDefault()
                }}
                onClick={() => {
                  if (isSlashMenuOpen) slashMenuActionsRef.current?.close()
                  else slashMenuActionsRef.current?.openFromToolbar()
                }}
              >
                <span aria-hidden className="i-ri-slash-commands-2 size-3.5" />
                <span className="px-0.75">
                  {t(($) => $['agentDetail.configure.prompt.insert.label'])}
                </span>
              </button>
              {canMentionAgents && (
                <button
                  type="button"
                  aria-haspopup="dialog"
                  aria-expanded={isAgentPickerOpen}
                  aria-controls={isAgentPickerOpen ? agentPickerId : undefined}
                  className={promptToolbarActionClassName}
                  onClick={() => agentMentionActionsRef.current?.insertMention()}
                >
                  <span aria-hidden className="i-ri-at-line size-3.5" />
                  <span className="px-0.75">
                    {t(($) => $['nodes.agent.task.mention'], { ns: 'workflowAgent' })}
                  </span>
                </button>
              )}
            </div>
            <div className="rounded-sm border border-divider-regular bg-background-default px-1 system-2xs-regular text-text-tertiary">
              {value.length}
            </div>
          </div>
        )}
      </div>
    </section>
  )
}

export function AgentTemplatePromptEditor() {
  const { t } = useTranslation(['agentV2'])
  const labelId = useId()
  const value = useAtomValue(agentComposerPromptAtom)
  const tools = useAtomValue(agentComposerToolsAtom)
  const providerTypes = new Set(
    tools.filter((tool) => tool.kind === 'provider').map((tool) => tool.providerType),
  )
  const { getConfiguredToolIcons } = useAgentPromptToolIconResolver(providerTypes)

  return (
    <section className="flex flex-col gap-1 py-3" aria-labelledby={labelId}>
      <div className="flex items-center gap-0.5">
        <h3 id={labelId} className="system-sm-semibold-uppercase text-text-secondary">
          {t(($) => $['agentDetail.configure.prompt.label'])}
        </h3>
        <Infotip>
          <InfotipTrigger aria-labelledby={labelId} />
          <InfotipContent aria-labelledby={labelId} className="max-w-64">
            <AgentConfigureTipContent type="prompt" />
          </InfotipContent>
        </Infotip>
      </div>
      <PromptEditor
        instanceId="agent-template-prompt"
        aria-labelledby={labelId}
        compact
        editable={false}
        value={value}
        variableBlock={{ show: true }}
        rosterReferenceBlock={{
          show: true,
          renderIcon: (token) => {
            if (!getProviderToolFromToken(token, tools)) return null

            return (
              <AgentPromptRosterReferenceIcon
                token={token}
                tools={tools}
                getConfiguredToolIcons={getConfiguredToolIcons}
              />
            )
          },
        }}
        disableSlashPicker
        disableBracePicker
        wrapperClassName="rounded-[10px] bg-components-input-bg-normal px-3 pt-2 pb-9"
        className="min-h-26 text-text-primary"
      />
    </section>
  )
}
