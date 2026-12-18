'use client'

import type { DialogHandle } from '@langgenius/dify-ui/dialog'
import type { AgentConfigApiContext } from '../config-context'
import type { AgentSkill } from '@/features/agent-v2/agent-composer/form-state'
import { Badge } from '@langgenius/dify-ui/badge'
import { cn } from '@langgenius/dify-ui/cn'
import { DialogContent, DialogTrigger } from '@langgenius/dify-ui/dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from '@langgenius/dify-ui/menu'
import { useQueryClient } from '@tanstack/react-query'
import { useCallback, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { reportRequestError } from '@/app/query-error-toast'
import { consoleQuery } from '@/service/console'
import { downloadUrl } from '@/utils/download'
import { MissingReferenceWarning } from '../common/missing-reference-warning'
import { AgentSkillDetailBody } from './detail-dialog'
import { useAgentSkillDetail } from './use-skill-detail'

function AgentSkillPreviewSession({
  apiContext,
  canDownload,
  skill,
}: {
  apiContext: AgentConfigApiContext
  canDownload: boolean
  skill: AgentSkill
}) {
  const { t } = useTranslation(['agentV2'])
  const detail = useAgentSkillDetail({
    apiContext,
    canDownload,
    description: skill.description ?? t(($) => $['agentDetail.configure.skills.tip']),
    skill,
  })

  return <AgentSkillDetailBody skillName={skill.name} detail={detail} />
}

export function AgentSkillPreviewDialogContent({
  apiContext,
  canDownload,
  skill,
}: {
  apiContext: AgentConfigApiContext
  canDownload: boolean
  skill?: AgentSkill
}) {
  return (
    <DialogContent backdropProps={{ forceRender: true }} className="h-180 w-240 overflow-hidden">
      {skill && (
        <AgentSkillPreviewSession apiContext={apiContext} canDownload={canDownload} skill={skill} />
      )}
    </DialogContent>
  )
}

export function AgentSkillItem({
  apiContext,
  canDownload,
  canRemove,
  previewDialog,
  skill,
  onRemove,
}: {
  apiContext: AgentConfigApiContext
  canDownload: boolean
  canRemove: boolean
  previewDialog: DialogHandle<AgentSkill>
  skill: AgentSkill
  onRemove: (skillId: string) => void
}) {
  const { t } = useTranslation(['agentV2'])
  const { t: tCommon } = useTranslation(['common'])
  const queryClient = useQueryClient()
  const [isRemoveHighlighted, setIsRemoveHighlighted] = useState(false)
  const handleRemove = useCallback(() => {
    onRemove(skill.id)
  }, [onRemove, skill.id])
  const downloadSkill = useCallback(async () => {
    if (skill.isMissing) return

    if (apiContext.trialAppId) {
      const result = await queryClient.query({
        ...consoleQuery.trialApps.byAppId.agent.config.skills.byName.download.get.queryOptions({
          meta: { errorToast: false },
          input: {
            params: { app_id: apiContext.trialAppId, name: skill.name },
            query: { version_id: apiContext.versionId },
          },
        }),
      })
      downloadUrl({ url: result.url, fileName: skill.name })
      return
    }

    if (apiContext.workflow) {
      const result = await queryClient.query({
        ...consoleQuery.apps.byAppId.agent.config.skills.byName.download.get.queryOptions({
          meta: { errorToast: false },
          input: {
            params: {
              app_id: apiContext.workflow.appId,
              name: skill.name,
            },
            query: {
              node_id: apiContext.workflow.nodeId,
              draft_type: apiContext.draftType,
              version_id: apiContext.versionId,
            },
          },
        }),
      })
      downloadUrl({ url: result.url, fileName: skill.name })
      return
    }

    const result = await queryClient.query({
      ...consoleQuery.agent.byAgentId.config.skills.byName.download.get.queryOptions({
        meta: { errorToast: false },
        input: {
          params: {
            agent_id: apiContext.agentId,
            name: skill.name,
          },
          query: {
            draft_type: apiContext.draftType,
            version_id: apiContext.versionId,
          },
        },
      }),
    })
    downloadUrl({ url: result.url, fileName: skill.name })
  }, [apiContext, queryClient, skill.isMissing, skill.name])
  const handleDownload = useCallback(() => {
    void downloadSkill().catch((error: unknown) => reportRequestError(error))
  }, [downloadSkill])
  const onDownloadSkill = canDownload ? handleDownload : undefined
  const hasActions = (!skill.isMissing && !!onDownloadSkill) || canRemove

  return (
    <div
      data-agent-skill-row
      className={cn(
        'group relative h-8 overflow-hidden rounded-lg border-[0.5px] border-components-panel-border bg-components-panel-on-panel-item-bg shadow-xs shadow-shadow-shadow-3 focus-within:bg-components-panel-on-panel-item-bg-hover focus-within:shadow-sm hover:bg-components-panel-on-panel-item-bg-hover hover:shadow-sm',
        isRemoveHighlighted &&
          'border-state-destructive-border! bg-state-destructive-hover! shadow-xs!',
      )}
    >
      <DialogTrigger
        handle={previewDialog}
        payload={skill}
        disabled={skill.isMissing}
        render={
          <button
            type="button"
            aria-label={skill.name}
            className="flex h-full w-full min-w-0 items-center gap-1 rounded-lg px-2 py-1 text-start select-none focus-visible:-outline-offset-2 disabled:cursor-default"
          />
        }
      >
        <span
          aria-hidden
          className="i-custom-vender-agent-v2-building-blocks size-4 shrink-0 text-text-secondary"
        />
        <span className="w-0 min-w-0 flex-1 truncate system-sm-medium text-text-secondary decoration-divider-deep decoration-dotted group-focus-within:underline group-hover:underline">
          {skill.name}
        </span>
        {skill.isMissing ? (
          <span aria-hidden className="size-4 shrink-0" />
        ) : (
          <Badge
            className={cn(
              hasActions && 'group-focus-within:opacity-0 group-hover:opacity-0',
              'group-has-data-popup-open:opacity-0',
            )}
          >
            {t(($) => $['agentDetail.configure.skills.addMenu.upload.badge'])}
          </Badge>
        )}
      </DialogTrigger>
      {skill.isMissing && (
        <MissingReferenceWarning
          className="absolute inset-e-1 top-1/2 -translate-y-1/2"
          label={t(($) => $['agentDetail.configure.skills.missing'])}
        />
      )}
      {hasActions && (
        <Menu
          modal={false}
          onOpenChange={(open) => {
            if (!open) setIsRemoveHighlighted(false)
          }}
        >
          <MenuTrigger
            render={
              <IconButton
                data-agent-skill-actions
                aria-label={t(($) => $['agentDetail.configure.skills.moreActions'], {
                  name: skill.name,
                })}
                className={cn(
                  'pointer-events-none absolute inset-e-1 top-1/2 z-10 -translate-y-1/2 opacity-0 group-focus-within:pointer-events-auto group-focus-within:opacity-100 group-hover:pointer-events-auto group-hover:opacity-100 data-popup-open:pointer-events-auto data-popup-open:bg-state-base-hover data-popup-open:text-text-secondary data-popup-open:opacity-100',
                  isRemoveHighlighted && 'text-text-destructive!',
                )}
                onClick={(event) => event.stopPropagation()}
              >
                <span aria-hidden className="i-ri-more-fill size-4" />
              </IconButton>
            }
          />
          <MenuContent align="end" className="w-48">
            {!skill.isMissing && onDownloadSkill && (
              <MenuItem className="gap-2" onClick={onDownloadSkill}>
                <span
                  aria-hidden
                  className="i-ri-download-line size-4 shrink-0 text-text-tertiary"
                />
                <span>{tCommon(($) => $['operation.download'])}</span>
              </MenuItem>
            )}
            {!skill.isMissing && onDownloadSkill && canRemove && <MenuSeparator />}
            {canRemove && (
              <MenuItem
                data-agent-skill-remove-button
                className="group gap-2 data-highlighted:bg-state-destructive-hover data-highlighted:text-text-destructive"
                onClick={handleRemove}
                onFocus={() => setIsRemoveHighlighted(true)}
                onBlur={() => setIsRemoveHighlighted(false)}
                onMouseEnter={() => setIsRemoveHighlighted(true)}
                onMouseLeave={() => setIsRemoveHighlighted(false)}
              >
                <span
                  aria-hidden
                  className="i-ri-delete-bin-line size-4 shrink-0 text-text-tertiary group-data-highlighted:text-text-destructive"
                />
                <span>{tCommon(($) => $['operation.delete'])}</span>
              </MenuItem>
            )}
          </MenuContent>
        </Menu>
      )}
    </div>
  )
}
