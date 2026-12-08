'use client'

import type { EvaluationResourceType } from './types'
import { useTranslation } from 'react-i18next'
import UpgradeCard from '@/app/components/billing/upgrade-card'
import EvaluationPreviewLayout from './preview-layout'

type EvaluationUpgradePreviewProps = {
  resourceType: EvaluationResourceType
}

/**
 * The empty Evaluation page for plans without Evaluation. Every Evaluation API rejects those
 * workspaces, so it shows the read-only preview with a card that offers the upgrade.
 */
const EvaluationUpgradePreview = ({ resourceType }: EvaluationUpgradePreviewProps) => {
  const { t } = useTranslation(['evaluation'])

  return (
    <EvaluationPreviewLayout
      resourceType={resourceType}
      footer={
        <UpgradeCard
          className="mt-2 xl:max-w-175"
          title={t(($) => $['upgradePreview.title'])}
          description={t(($) => $['upgradePreview.description'])}
          loc="evaluation-preview"
        />
      }
    />
  )
}

export default EvaluationUpgradePreview
