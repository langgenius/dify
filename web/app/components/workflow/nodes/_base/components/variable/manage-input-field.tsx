import { RiAddLine } from '@remixicon/react'
import { useTranslation } from 'react-i18next'

type ManageInputFieldProps = {
  onManage: () => void
}

const ManageInputField = ({ onManage }: ManageInputFieldProps) => {
  const { t } = useTranslation(['pipeline'])

  return (
    <div className="flex items-center border-t border-divider-subtle pt-1">
      <button
        type="button"
        className="flex h-8 grow items-center px-3 text-start focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
        onClick={onManage}
      >
        <RiAddLine className="me-1 size-4 text-text-tertiary" />
        <div
          className="truncate system-xs-medium text-text-tertiary"
          title="Create user input field"
        >
          {t(($) => $['inputField.create'], { ns: 'pipeline' })}
        </div>
      </button>
      <div className="mx-1 h-3 w-px shrink-0 bg-divider-regular"></div>
      <button
        type="button"
        className="flex h-8 shrink-0 items-center justify-center px-3 system-xs-medium text-text-tertiary focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
        onClick={onManage}
      >
        {t(($) => $['inputField.manage'], { ns: 'pipeline' })}
      </button>
    </div>
  )
}

export default ManageInputField
