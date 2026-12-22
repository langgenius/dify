'use client'

import type { KnowledgeFsSpaceListItemResponse } from '@dify/contracts/api/console/knowledge-fs/types.gen'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import {
  Menu,
  MenuContent,
  MenuItem,
  MenuLinkItem,
  MenuSeparator,
  MenuTrigger,
} from '@langgenius/dify-ui/menu'
import { useTranslation } from 'react-i18next'
import { KnowledgeCardActions } from '@/app/components/base/knowledge-card'
import Link from '@/next/link'
import { newKnowledgeSettingsPath } from '../routes'

export function KnowledgeSpaceActions({
  knowledgeSpace,
  onDelete,
}: {
  knowledgeSpace: KnowledgeFsSpaceListItemResponse
  onDelete: () => void
}) {
  const { t: tCommon } = useTranslation(['common'])
  const canEdit = knowledgeSpace.permission_keys.includes('knowledge_space_edit')
  const canDelete = knowledgeSpace.permission_keys.includes('knowledge_space_delete')
  if (!canEdit && !canDelete) return null

  return (
    <KnowledgeCardActions>
      <Menu modal={false}>
        <MenuTrigger
          render={
            <IconButton
              aria-label={tCommon(($) => $['operation.moreActionsFor'], {
                name: knowledgeSpace.technical_summary?.name ?? knowledgeSpace.control_space_id,
              })}
              size="lg"
              className="data-popup-open:bg-state-base-hover"
            >
              <span aria-hidden className="i-ri-more-fill size-4.5 text-text-tertiary" />
            </IconButton>
          }
        />
        <MenuContent align="end" className="min-w-46.5">
          {canEdit && (
            <MenuLinkItem
              render={<Link href={newKnowledgeSettingsPath(knowledgeSpace.control_space_id)} />}
            >
              <span aria-hidden className="me-1 i-ri-edit-line size-4 text-text-tertiary" />
              {tCommon(($) => $['operation.edit'])}
            </MenuLinkItem>
          )}
          {canDelete && (
            <>
              {canEdit && <MenuSeparator />}
              <MenuItem variant="destructive" onClick={onDelete}>
                <span aria-hidden className="me-1 i-ri-delete-bin-line size-4" />
                {tCommon(($) => $['operation.delete'])}
              </MenuItem>
            </>
          )}
        </MenuContent>
      </Menu>
    </KnowledgeCardActions>
  )
}
