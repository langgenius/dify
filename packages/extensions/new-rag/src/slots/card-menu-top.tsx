import type { DatasetCardItem } from '@dify/web-sdk/datasets'
import type { RefObject } from 'react'
import { MenuItem, MenuSeparator } from '@langgenius/dify-ui/menu'
import { useTranslation } from 'react-i18next'
import { useKnowledgeUpgrade } from '../upgrade/knowledge-upgrade-context-value'

export function DatasetsCardMenuTopSlot({
  canEdit,
  dataset,
  triggerRef,
}: {
  dataset: DatasetCardItem
  triggerRef: RefObject<HTMLButtonElement | null>
  canEdit: boolean
}) {
  const { t } = useTranslation(['knowledgeUpgrade'])
  const knowledgeUpgrade = useKnowledgeUpgrade()
  const canUpgrade =
    knowledgeUpgrade.enabled && canEdit && dataset.knowledge_fs_upgrade?.can_upgrade === true

  if (!canUpgrade) return null

  return (
    <>
      <MenuItem
        className="gap-2 text-text-accent"
        onClick={() => knowledgeUpgrade.requestUpgrade(dataset, triggerRef)}
      >
        <span aria-hidden className="i-ri-arrow-up-circle-line size-4" />
        {t(($) => $['upgrade.menuLabel'], { ns: 'knowledgeUpgrade' })}
      </MenuItem>
      <MenuSeparator />
    </>
  )
}
