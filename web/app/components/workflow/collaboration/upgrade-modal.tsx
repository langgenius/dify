import { Dialog } from '@langgenius/dify-ui/dialog'
import { useAtomValue, useSetAtom } from 'jotai'
import { useTranslation } from 'react-i18next'
import { PlanUpgradeDialogContent } from '@/app/components/billing/plan-upgrade-dialog-content'
import { collaborationUpgradeClickedAtom, collaborationUpgradeDialogAtom } from './upgrade-state'

export function CollaborationUpgradeModal() {
  const { t } = useTranslation(['billing'])
  const dialog = useAtomValue(collaborationUpgradeDialogAtom)
  const trackUpgradeClick = useSetAtom(collaborationUpgradeClickedAtom)
  if (!dialog) return null

  return (
    <Dialog handle={dialog}>
      <PlanUpgradeDialogContent
        iconClassName="i-ri-group-line"
        loc="workflow-collaboration-upgrade-modal"
        onUpgrade={trackUpgradeClick}
        title={t(($) => $['upgrade.workflowCollaboration.title'], { ns: 'billing' })}
        description={t(($) => $['upgrade.workflowCollaboration.description'], { ns: 'billing' })}
      />
    </Dialog>
  )
}
