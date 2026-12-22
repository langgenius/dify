'use client'

import { Button } from '@langgenius/dify-ui/button'
import { useTranslation } from 'react-i18next'

type StepTwoFooterProps = {
  isSetting?: boolean
  isCreating: boolean
  onPrevious: () => void
  onCreate: () => void
  onCancel?: () => void
}

export const StepTwoFooter = ({
  isSetting,
  isCreating,
  onPrevious,
  onCreate,
  onCancel,
}: StepTwoFooterProps) => {
  const { t } = useTranslation(['datasetCreation'])

  if (!isSetting) {
    return (
      <div className="mt-8 flex flex-wrap items-center gap-y-2 py-2">
        <Button onClick={onPrevious}>
          <span aria-hidden="true" className="i-ri-arrow-left-line size-4" />
          {t(($) => $['stepTwo.previousStep'], { ns: 'datasetCreation' })}
        </Button>
        <Button className="ms-auto" loading={isCreating} variant="primary" onClick={onCreate}>
          {t(($) => $['stepTwo.nextStep'], { ns: 'datasetCreation' })}
        </Button>
      </div>
    )
  }

  return (
    <div className="mt-8 flex flex-wrap items-center gap-y-2 py-2">
      <Button loading={isCreating} variant="primary" onClick={onCreate}>
        {t(($) => $['stepTwo.save'], { ns: 'datasetCreation' })}
      </Button>
      <Button className="ms-2" onClick={onCancel}>
        {t(($) => $['stepTwo.cancel'], { ns: 'datasetCreation' })}
      </Button>
    </div>
  )
}
