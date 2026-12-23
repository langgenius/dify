import { Button } from '@langgenius/dify-ui/button'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'

type ActionsProps = {
  runDisabled?: boolean
  onProcess: () => void
}

const Actions = ({ onProcess, runDisabled }: ActionsProps) => {
  const { t } = useTranslation(['datasetPipeline'])

  return (
    <div className="flex items-center justify-end">
      <Button variant="primary" onClick={onProcess} disabled={runDisabled}>
        {t(($) => $['operations.saveAndProcess'], { ns: 'datasetPipeline' })}
      </Button>
    </div>
  )
}

export default memo(Actions)
