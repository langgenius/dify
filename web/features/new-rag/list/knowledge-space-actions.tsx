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
    <div className="pointer-events-none absolute inset-e-[-0.5px] top-[-0.5px] flex h-16 w-30 items-start justify-end bg-[linear-gradient(67deg,var(--color-components-card-bg-alt-transparent)_0%,var(--color-components-card-bg-alt)_75%)] p-2 opacity-0 group-focus-within:opacity-100 group-hover:opacity-100 has-data-popup-open:opacity-100 rtl:bg-[linear-gradient(293deg,var(--color-components-card-bg-alt-transparent)_0%,var(--color-components-card-bg-alt)_75%)] [@media(hover:none)]:opacity-100">
      <div className="pointer-events-none flex items-center overflow-hidden rounded-[10px] border-[0.5px] border-components-actionbar-border bg-components-actionbar-bg p-0.5 shadow-lg backdrop-blur-xs group-focus-within:pointer-events-auto group-hover:pointer-events-auto has-data-popup-open:pointer-events-auto [@media(hover:none)]:pointer-events-auto">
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
      </div>
    </div>
  )
}
