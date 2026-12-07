import type { FC } from 'react'
import * as React from 'react'
import { useTranslation } from 'react-i18next'

const NoData: FC = () => {
  const { t } = useTranslation(['share'])
  return (
    <div className="flex size-full flex-col items-center justify-center">
      <span aria-hidden="true" className="i-ri-sparkling-fill size-12 text-text-empty-state-icon" />
      <div className="mt-2 system-sm-regular text-text-quaternary">
        {t(($) => $['generation.noData'], { ns: 'share' })}
      </div>
    </div>
  )
}
export default React.memo(NoData)
