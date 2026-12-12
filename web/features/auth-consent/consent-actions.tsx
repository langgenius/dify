'use client'

import { Button } from '@langgenius/dify-ui/button'
import { useTranslation } from 'react-i18next'

type Props = {
  allowLabel: string
  onAllow: () => void
  onCancel: () => void
  pending: boolean
  allowDisabled?: boolean
}

export function ConsentActions({ allowLabel, onAllow, onCancel, pending, allowDisabled }: Props) {
  const { t } = useTranslation(['common'])
  return (
    <div className="flex flex-col gap-2">
      <Button
        variant="primary"
        size="large"
        className="w-full"
        disabled={allowDisabled}
        loading={pending}
        onClick={onAllow}
      >
        {allowLabel}
      </Button>
      <Button
        variant="secondary"
        size="large"
        className="w-full"
        loading={pending}
        onClick={onCancel}
      >
        {t(($) => $['operation.cancel'])}
      </Button>
    </div>
  )
}
