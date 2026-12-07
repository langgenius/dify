'use client'
import { Button } from '@langgenius/dify-ui/button'
import { memo } from 'react'
import { useTranslation } from 'react-i18next'

type IModalFootProps = {
  onConfirm?: () => void
  confirmType?: 'button' | 'submit'
  onCancel: () => void
}

const ModalFoot = ({ onConfirm, onCancel, confirmType = 'button' }: IModalFootProps) => {
  const { t } = useTranslation(['common'])
  return (
    <div className="flex justify-end gap-2">
      <Button type="button" onClick={onCancel}>
        {t(($) => $['operation.cancel'], { ns: 'common' })}
      </Button>
      <Button type={confirmType} variant="primary" onClick={onConfirm}>
        {t(($) => $['operation.save'], { ns: 'common' })}
      </Button>
    </div>
  )
}
export default memo(ModalFoot)
