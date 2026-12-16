'use client'

import { useTranslation } from 'react-i18next'
import UpgradeCard from '@/app/components/billing/upgrade-card'

const UploadMultipleFilesUpgradeCard = () => {
  const { t } = useTranslation(['billing'])

  return (
    <UpgradeCard
      title={t(($) => $['upgrade.uploadMultipleFiles.title'], { ns: 'billing' })}
      description={t(($) => $['upgrade.uploadMultipleFiles.description'], { ns: 'billing' })}
      loc="upload-multiple-files"
    />
  )
}

export default UploadMultipleFilesUpgradeCard
