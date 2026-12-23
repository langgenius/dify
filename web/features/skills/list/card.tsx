'use client'

import type { SkillResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from '@langgenius/dify-ui/menu'
import { useMutation } from '@tanstack/react-query'
import { useId, useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { CardStatus } from '@/app/components/base/card-status'
import {
  ResourceCard,
  ResourceCardActions,
  ResourceCardDescription,
  ResourceCardFooter,
  ResourceCardFooterSeparator,
  ResourceCardFooterText,
  ResourceCardHeader,
  ResourceCardHeading,
  ResourceCardLink,
  ResourceCardSubtitle,
  ResourceCardTags,
  ResourceCardTitle,
} from '@/app/components/base/resource-card'
import { toast } from '@/app/notifications'
import { useFormatTimeFromNow } from '@/hooks/use-format-time-from-now'
import Link from '@/next/link'
import { useRouter } from '@/next/navigation'
import { consoleQuery } from '@/service/console'
import { downloadBlob } from '@/utils/download'
import { getErrorMessage } from '@/utils/error-message'
import { fetchSkillArchiveBlob } from '../client'
import { getSkillErrorCode } from '../error'
import { SkillCardTags } from './skill-card-tags'

function SkillIcon() {
  return (
    <div className="flex size-10 shrink-0 items-center justify-center rounded-[10px] border-[0.5px] border-divider-regular bg-background-default">
      <span aria-hidden className="i-custom-vender-main-nav-skill size-5 text-text-secondary" />
    </div>
  )
}

export function SkillCard({
  canDelete,
  canEdit,
  skill,
  onDelete,
  onOpenTagManagement,
}: {
  canDelete: boolean
  canEdit: boolean
  skill: SkillResponse
  onDelete: (item: HTMLLIElement | null) => void
  onOpenTagManagement: () => void
}) {
  const { t } = useTranslation(['skill'])
  const { t: tCommon } = useTranslation(['common'])
  const { formatTimeFromNow } = useFormatTimeFromNow()
  const router = useRouter()
  const cardRef = useRef<HTMLLIElement>(null)
  const nameId = useId()
  const descriptionId = useId()
  const draftStatusId = useId()
  const duplicateMutation = useMutation(
    consoleQuery.workspaces.current.skills.bySkillId.duplicate.post.mutationOptions({
      meta: { errorToast: false },
    }),
  )
  const exportMutation = useMutation({
    meta: { errorToast: false },
    mutationFn: () => fetchSkillArchiveBlob(skill.id),
    onSuccess: (blob) => {
      downloadBlob({ data: blob, fileName: `${skill.name}.zip` })
    },
    onError: (error) => {
      toast.error(getErrorMessage(error) ?? tCommon(($) => $['operation.downloadFailed']))
    },
  })
  const isDraft = !skill.latest_published_version_id
  const accessibleDescriptionIds = isDraft ? `${draftStatusId} ${descriptionId}` : descriptionId
  const updatedAt = formatTimeFromNow(skill.updated_at * 1000)
  const publishedAt = skill.latest_published_at
    ? formatTimeFromNow(skill.latest_published_at * 1000)
    : undefined

  const handleDuplicate = () => {
    if (duplicateMutation.isPending) return

    duplicateMutation.mutate(
      {
        params: {
          skill_id: skill.id,
        },
      },
      {
        onSuccess: (copiedSkill) => {
          router.push(`/skills/${copiedSkill.id}?rename=true`)
        },
        onError: (error) => {
          toast.error(
            getSkillErrorCode(error) === 'skill_limit_exceeded'
              ? t(($) => $['skillManagement.errors.workspaceLimit'])
              : (getErrorMessage(error) ?? t(($) => $['skillManagement.duplicateFailed'])),
          )
        },
      },
    )
  }

  const handleExport = () => {
    if (exportMutation.isPending) return

    exportMutation.mutate()
  }

  return (
    <ResourceCard ref={cardRef} aria-labelledby={nameId}>
      <ResourceCardLink
        render={<Link href={`/skills/${skill.id}`} />}
        aria-labelledby={nameId}
        aria-describedby={accessibleDescriptionIds}
      >
        <ResourceCardHeader>
          <SkillIcon />
          <ResourceCardHeading>
            <ResourceCardTitle id={nameId}>{skill.display_name}</ResourceCardTitle>
            {!skill.name.startsWith('untitled-skill-') && (
              <ResourceCardSubtitle>{skill.name}</ResourceCardSubtitle>
            )}
          </ResourceCardHeading>
        </ResourceCardHeader>
        <ResourceCardDescription id={descriptionId}>
          {skill.description.trim()
            ? skill.description
            : t(($) => $['skillManagement.noDescription'])}
        </ResourceCardDescription>
      </ResourceCardLink>
      {isDraft && (
        <CardStatus id={draftStatusId}>{t(($) => $['skillManagement.draft'])}</CardStatus>
      )}
      <ResourceCardActions>
        <Menu modal={false}>
          <MenuTrigger
            render={
              <IconButton
                aria-label={t(($) => $['skillManagement.moreActions'], {
                  name: skill.display_name,
                })}
                size="lg"
                className="data-popup-open:bg-state-base-hover"
              >
                <span aria-hidden className="i-ri-more-fill size-4.5" />
              </IconButton>
            }
          />
          <MenuContent align="end" className="w-40">
            {canEdit && (
              <MenuItem className="gap-2" onClick={handleDuplicate}>
                <span
                  aria-hidden
                  className="i-ri-file-copy-line size-4 shrink-0 text-text-tertiary"
                />
                <span>{tCommon(($) => $['operation.duplicate'])}</span>
              </MenuItem>
            )}
            <MenuItem className="gap-2" disabled={exportMutation.isPending} onClick={handleExport}>
              <span
                aria-hidden
                className="i-ri-download-2-line size-4 shrink-0 text-text-tertiary"
              />
              <span>{tCommon(($) => $['operation.export'])}</span>
            </MenuItem>
            {canDelete && (
              <>
                <MenuSeparator />
                <MenuItem
                  variant="destructive"
                  className="gap-2"
                  onClick={() => onDelete(cardRef.current)}
                >
                  <span aria-hidden className="i-ri-delete-bin-line size-4 shrink-0" />
                  <span>{tCommon(($) => $['operation.delete'])}</span>
                </MenuItem>
              </>
            )}
          </MenuContent>
        </Menu>
      </ResourceCardActions>
      <ResourceCardTags>
        <SkillCardTags
          skillId={skill.id}
          tags={skill.tags ?? []}
          onOpenTagManagement={onOpenTagManagement}
        />
      </ResourceCardTags>
      <ResourceCardFooter>
        <span className="shrink-0">
          {t(($) => $['skillManagement.referenceCount'], { count: skill.reference_count ?? 0 })}
        </span>
        <ResourceCardFooterSeparator />
        <ResourceCardFooterText>
          {isDraft
            ? t(($) => $['skillManagement.editedAt'], { time: updatedAt })
            : t(($) => $['skillManagement.publishedAt'], { time: publishedAt ?? '-' })}
        </ResourceCardFooterText>
      </ResourceCardFooter>
    </ResourceCard>
  )
}
