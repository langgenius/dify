'use client'

import type { AgentSoulConfig } from '@dify/contracts/api/console/agent/types.gen'
import type {
  AgentBuildDraftChangedKey,
  AgentBuildDraftChangeItem,
  AgentBuildDraftChangeSummary,
} from './configuration/build-draft-changes-context'
import type { AgentConfigureSoulSource } from './state'
import type {
  AgentFileNode,
  AgentSoulConfigFormState,
} from '@/features/agent-v2/agent-composer/form-state'
import { ORPCError } from '@orpc/client'
import { queryOptions, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import isEqual from 'fast-deep-equal'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from '@/app/notifications'
import { reportRequestError } from '@/app/query-error-toast'
import { agentSoulConfigToFormState } from '@/features/agent-v2/agent-composer/conversions'
import { useAgentBuildDraftRefresh } from '@/features/agent-v2/build-draft-refresh'
import { consoleQuery } from '@/service/console'
import { isNotFoundError } from '@/service/http-error'
import { getErrorMessage } from '@/utils/error-message'
import { usePrepareAgentBuildDraftBeforeRun } from './use-agent-build-draft-run'

const BUILD_NOTE_FILE_ID = '__agent_config_build_note__'
const BUILD_NOTE_FILE_NAME = 'build_note.md'

const flattenFileNodes = (files: AgentFileNode[]): AgentFileNode[] =>
  files.flatMap((file) =>
    file.children?.length ? [file, ...flattenFileNodes(file.children)] : [file],
  )

function getItemDiff<TItem>({
  currentItems,
  nextItems,
  getIcon,
  getKey,
  getName,
}: {
  currentItems: readonly TItem[]
  nextItems: readonly TItem[]
  getIcon?: (item: TItem) => AgentBuildDraftChangeItem['icon']
  getKey: (item: TItem) => string
  getName: (item: TItem) => string
}): AgentBuildDraftChangeItem[] {
  const currentByKey = new Map(currentItems.map((item) => [getKey(item), item]))
  const nextByKey = new Map(nextItems.map((item) => [getKey(item), item]))
  const changes: AgentBuildDraftChangeItem[] = []

  for (const item of nextItems) {
    const key = getKey(item)
    const currentItem = currentByKey.get(key)
    if (!currentItem) {
      changes.push({
        id: key,
        name: getName(item),
        operation: 'added',
        icon: getIcon?.(item),
      })
      continue
    }

    if (!isEqual(item, currentItem)) {
      changes.push({
        id: key,
        name: getName(item),
        operation: 'updated',
        icon: getIcon?.(item),
      })
    }
  }

  for (const item of currentItems) {
    const key = getKey(item)
    if (nextByKey.has(key)) continue

    changes.push({
      id: key,
      name: getName(item),
      operation: 'removed',
      icon: getIcon?.(item),
    })
  }

  return changes
}

function getAgentBuildDraftChangeSummary({
  buildDraft,
  changedKeys,
  normalAgentSoulConfig,
  normalDraft,
}: {
  buildDraft: AgentSoulConfigFormState
  changedKeys: readonly AgentBuildDraftChangedKey[]
  normalAgentSoulConfig: AgentSoulConfig
  normalDraft: AgentSoulConfigFormState
}): AgentBuildDraftChangeSummary {
  const buildNoteChange = {
    id: BUILD_NOTE_FILE_ID,
    name: BUILD_NOTE_FILE_NAME,
    operation: normalAgentSoulConfig.config_note?.trim() ? 'updated' : 'added',
    icon: 'markdown',
    descriptionKey: 'agentDetail.configure.buildDraft.buildNoteDescription',
  } satisfies AgentBuildDraftChangeItem
  const fileChanges = [
    buildNoteChange,
    ...getItemDiff({
      currentItems: flattenFileNodes(normalDraft.files),
      nextItems: flattenFileNodes(buildDraft.files),
      getIcon: (file) => file.icon,
      getKey: (file) => file.configName ?? file.id ?? file.name,
      getName: (file) => file.name,
    }),
  ]
  const skillChanges = getItemDiff({
    currentItems: normalDraft.skills,
    nextItems: buildDraft.skills,
    getKey: (skill) => skill.id || skill.name,
    getName: (skill) => skill.name,
  })
  const envVariableChanges = getItemDiff({
    currentItems: normalDraft.envVariables,
    nextItems: buildDraft.envVariables,
    getKey: (variable) => variable.id || variable.key,
    getName: (variable) => variable.key,
  })

  return {
    changedKeys,
    changesCount: fileChanges.length + skillChanges.length + envVariableChanges.length,
    skills: skillChanges,
    files: fileChanges,
    envVariables: envVariableChanges,
  }
}

export function useAgentConfigureBuildDraftData({
  agentId,
  activeVersionId,
  composerAgentSoulConfig,
  isBuildMode,
  isViewingVersion,
  normalAgentSoulConfig,
  setSoulSourceOverride,
  soulSourceOverride,
}: {
  agentId: string
  activeVersionId: string | null | undefined
  composerAgentSoulConfig?: AgentSoulConfig
  isBuildMode: boolean
  isViewingVersion: boolean
  normalAgentSoulConfig?: AgentSoulConfig
  setSoulSourceOverride: (source: AgentConfigureSoulSource | null) => void
  soulSourceOverride: AgentConfigureSoulSource | null
}) {
  const { t } = useTranslation(['common'])
  const buildDraftQueryOptions = consoleQuery.agent.byAgentId.buildDraft.get.queryOptions({
    input: {
      params: { agent_id: agentId },
    },
    // The editor keeps the draft current: writes store their response, a build chat refetches it,
    // and leaving Build mode removes it. Another agent write, such as the conversation reset
    // that follows a discard, must not read the removed draft again.
    meta: { errorToast: false, invalidateAfterWrites: false },
  })
  const buildDraftQuery = useQuery(
    queryOptions({
      ...buildDraftQueryOptions,
      enabled:
        isBuildMode &&
        !isViewingVersion &&
        soulSourceOverride !== 'draft' &&
        soulSourceOverride !== 'view-version',
      retry: false,
      refetchOnReconnect: false,
      refetchOnWindowFocus: false,
    }),
  )
  const {
    data: buildDraftData,
    dataUpdatedAt: buildDraftDataUpdatedAt,
    error: buildDraftError,
    isPending: isBuildDraftPending,
    refetch: refetchBuildDraft,
  } = buildDraftQuery
  const buildDraftNotFound = isNotFoundError(buildDraftError)
  // Handled here rather than in a `queryFn`, which also sees cancelled requests: those never
  // become the query's error. A missing draft is expected and returns to the normal draft.
  useEffect(() => {
    if (!buildDraftError) return
    if (buildDraftNotFound) setSoulSourceOverride('draft')
    else
      reportRequestError(
        buildDraftError,
        t(($) => $['api.actionFailed']),
      )
  }, [buildDraftError, buildDraftNotFound, setSoulSourceOverride, t])
  const resolvedSoulSource: AgentConfigureSoulSource = isViewingVersion
    ? 'view-version'
    : (soulSourceOverride ?? (!buildDraftNotFound && !!buildDraftData ? 'build-draft' : 'draft'))
  const hasActiveBuildDraft = resolvedSoulSource === 'build-draft'
  const soulSource = !isBuildMode && hasActiveBuildDraft ? 'draft' : resolvedSoulSource
  const isBuildDraftActive = soulSource === 'build-draft'
  const buildDraftAgentSoulConfig = buildDraftData?.agent_soul
  const visibleAgentSoulConfig = isBuildDraftActive
    ? buildDraftAgentSoulConfig
    : normalAgentSoulConfig
  const buildDraftChangeSummary = useMemo<AgentBuildDraftChangeSummary>(() => {
    if (!buildDraftAgentSoulConfig || !composerAgentSoulConfig) {
      return {
        changedKeys: [],
        changesCount: 0,
        skills: [],
        files: [],
        envVariables: [],
      }
    }

    const normalDraft = agentSoulConfigToFormState(composerAgentSoulConfig)
    const buildDraft = agentSoulConfigToFormState(buildDraftAgentSoulConfig)
    const changedKeys = (Object.keys(buildDraft) as Array<keyof typeof buildDraft>).filter(
      (key) => !isEqual(buildDraft[key], normalDraft[key]),
    )

    return getAgentBuildDraftChangeSummary({
      buildDraft,
      changedKeys,
      normalAgentSoulConfig: composerAgentSoulConfig,
      normalDraft,
    })
  }, [buildDraftAgentSoulConfig, composerAgentSoulConfig])

  return {
    activeVersionId: isBuildDraftActive
      ? `build-draft:${buildDraftDataUpdatedAt}`
      : activeVersionId,
    agentSoulConfig: visibleAgentSoulConfig,
    buildDraftAgentSoulConfig,
    id: buildDraftData?.draft.id,
    changedKeys: buildDraftChangeSummary.changedKeys,
    changeSummary: buildDraftChangeSummary,
    changesCount: buildDraftChangeSummary.changesCount,
    hasActiveBuildDraft,
    isActive: isBuildDraftActive,
    isPending:
      isBuildMode &&
      !isViewingVersion &&
      soulSourceOverride !== 'draft' &&
      soulSourceOverride !== 'view-version' &&
      isBuildDraftPending,
    refetch: refetchBuildDraft,
    setSoulSourceOverride,
    soulSource,
  }
}

export function useAgentConfigureBuildDraftActions({
  agentId,
  buildDraftAgentSoulConfig,
  isActive,
  normalAgentSoulConfig,
  rebaseComposerDraft,
  refetchBuildDraft,
  refetchComposer,
  resetBuildChatSession,
  saveDraft,
  onComposerRebased,
  setSoulSourceOverride,
}: {
  agentId: string
  buildDraftAgentSoulConfig?: AgentSoulConfig
  isActive: boolean
  normalAgentSoulConfig?: AgentSoulConfig
  rebaseComposerDraft: (agentSoulConfig?: AgentSoulConfig) => void
  refetchBuildDraft: () => Promise<{ data?: { agent_soul?: AgentSoulConfig } }>
  refetchComposer: () => Promise<{ data?: { agent_soul?: AgentSoulConfig } }>
  resetBuildChatSession: () => Promise<void>
  saveDraft: () => Promise<void>
  onComposerRebased?: () => void
  setSoulSourceOverride: (source: AgentConfigureSoulSource | null) => void
}) {
  const { t: tCommon } = useTranslation(['common'])
  const queryClient = useQueryClient()
  const forceCheckoutBeforeNextBuildRunRef = useRef(false)
  const [isApplyingBuildDraftWorkflow, setIsApplyingBuildDraftWorkflow] = useState(false)
  const [buildApplyConflict, setBuildApplyConflict] = useState(false)
  const buildDraftQueryOptions = consoleQuery.agent.byAgentId.buildDraft.get.queryOptions({
    input: {
      params: {
        agent_id: agentId,
      },
    },
  })
  const finalizeBuildChatMutation = useMutation(
    consoleQuery.agent.byAgentId.buildChat.finalize.post.mutationOptions(),
  )
  const applyBuildDraftMutation = useMutation(
    consoleQuery.agent.byAgentId.buildDraft.apply.post.mutationOptions({
      meta: { errorToast: false },
      onError: (error) => {
        if (error instanceof ORPCError && error.code === 'agent_build_draft_conflict')
          setBuildApplyConflict(true)
        else reportRequestError(error)
      },
    }),
  )
  const discardBuildDraftMutation = useMutation(
    consoleQuery.agent.byAgentId.buildDraft.delete.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const { mutateAsync: finalizeBuildChatRequest } = finalizeBuildChatMutation
  const { mutateAsync: applyBuildDraftRequest } = applyBuildDraftMutation
  const { mutateAsync: discardBuildDraftRequest, isPending: isDiscardingBuildDraft } =
    discardBuildDraftMutation
  const { forceCheckoutBuildDraft, prepareBuildDraftBeforeRun } =
    usePrepareAgentBuildDraftBeforeRun({
      agentId,
      buildDraftAgentSoulConfig,
      isBuildDraftActive: isActive,
      rebaseComposerDraft,
      saveDraft,
      setSoulSourceOverride,
    })

  const { cancelBuildDraftRefresh, refreshBuildDraftAfterBuildChat } = useAgentBuildDraftRefresh({
    refetchBuildDraft,
    rebaseComposerDraft,
  })

  const prepareBuildDraftRun = useCallback(async () => {
    cancelBuildDraftRefresh()
    if (!forceCheckoutBeforeNextBuildRunRef.current) return prepareBuildDraftBeforeRun()

    await saveDraft()
    const buildDraft = await forceCheckoutBuildDraft()
    forceCheckoutBeforeNextBuildRunRef.current = false
    return buildDraft
  }, [cancelBuildDraftRefresh, forceCheckoutBuildDraft, prepareBuildDraftBeforeRun, saveDraft])

  const startFreshBuildSession = useCallback(async () => {
    cancelBuildDraftRefresh()
    setSoulSourceOverride('draft')
    try {
      await resetBuildChatSession()
      forceCheckoutBeforeNextBuildRunRef.current = true
      return true
    } catch (error) {
      toast.error(getErrorMessage(error) ?? tCommon(($) => $['api.actionFailed']))
      return false
    }
  }, [cancelBuildDraftRefresh, resetBuildChatSession, setSoulSourceOverride, tCommon])

  const exitBuildDraftMode = useCallback(
    async (shouldRefetchComposer: boolean) => {
      cancelBuildDraftRefresh()
      const didResetBuildChatSession = await resetBuildChatSession().then(
        () => true,
        (error: unknown) => {
          toast.error(getErrorMessage(error) ?? tCommon(($) => $['api.actionFailed']))
          return false
        },
      )
      let nextAgentSoulConfig = normalAgentSoulConfig
      if (shouldRefetchComposer) {
        const result = await refetchComposer()
        nextAgentSoulConfig = result.data?.agent_soul ?? normalAgentSoulConfig
      }
      setSoulSourceOverride('draft')
      queryClient.removeQueries({
        queryKey: buildDraftQueryOptions.queryKey,
      })
      rebaseComposerDraft(nextAgentSoulConfig)
      if (shouldRefetchComposer) onComposerRebased?.()
      return didResetBuildChatSession
    },
    [
      buildDraftQueryOptions.queryKey,
      cancelBuildDraftRefresh,
      normalAgentSoulConfig,
      onComposerRebased,
      queryClient,
      rebaseComposerDraft,
      refetchComposer,
      resetBuildChatSession,
      setSoulSourceOverride,
      tCommon,
    ],
  )

  const applyBuildDraft = async () => {
    setIsApplyingBuildDraftWorkflow(true)
    setBuildApplyConflict(false)
    try {
      await saveDraft()
      await finalizeBuildChatRequest({
        params: {
          agent_id: agentId,
        },
      })
      await applyBuildDraftRequest({
        params: {
          agent_id: agentId,
        },
      })
      if (await exitBuildDraftMode(true)) toast.success(tCommon(($) => $['api.actionSuccess']))
    } catch {
      // Each failed request already reports its backend error.
    } finally {
      setIsApplyingBuildDraftWorkflow(false)
    }
  }

  const discardBuildDraft = async () => {
    try {
      await discardBuildDraftRequest({
        params: {
          agent_id: agentId,
        },
      })
      if (await exitBuildDraftMode(false)) toast.success(tCommon(($) => $['api.actionSuccess']))
      return true
    } catch (error) {
      toast.error(getErrorMessage(error) ?? tCommon(($) => $['api.actionFailed']))
      return false
    }
  }

  return {
    applyBuildDraft,
    buildApplyConflict,
    cancelBuildDraftRefresh,
    discardBuildDraft,
    isApplyingBuildDraft: isApplyingBuildDraftWorkflow,
    isDiscardingBuildDraft,
    prepareBuildDraftBeforeRun: prepareBuildDraftRun,
    refreshBuildDraftAfterBuildChat,
    startFreshBuildSession,
  }
}
