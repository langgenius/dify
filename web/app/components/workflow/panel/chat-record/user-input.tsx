import { memo, useState } from 'react'
import { useTranslation } from 'react-i18next'

type UserInputVariable = {
  variable: string
}

type UserInputProps = {
  variables?: UserInputVariable[]
  initialExpanded?: boolean
}

const EMPTY_VARIABLES: NonNullable<UserInputProps['variables']> = []

const UserInput = ({ variables = EMPTY_VARIABLES, initialExpanded = true }: UserInputProps) => {
  const { t } = useTranslation(['workflow'])
  const [expanded, setExpanded] = useState(initialExpanded)

  if (!variables.length) return null

  return (
    <div
      className={`rounded-xl border ${!expanded ? 'border-components-panel-border-subtle bg-components-panel-on-panel-item-bg shadow-none' : 'border-transparent bg-components-panel-bg shadow-xs'} `}
    >
      <button
        type="button"
        className={`flex h-4.5 w-full items-center px-2 pt-4 text-start text-[13px] font-semibold focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid ${!expanded ? 'text-text-accent-secondary' : 'text-text-secondary'} `}
        onClick={() => setExpanded(!expanded)}
      >
        <span
          aria-hidden="true"
          className={`me-1 i-ri-arrow-down-s-line size-3 ${!expanded ? '-rotate-90 text-text-accent' : 'text-text-tertiary'}`}
        />
        {t(($) => $['panel.userInputField'], { ns: 'workflow' }).toLocaleUpperCase()}
      </button>
      <div className="px-2 pt-1 pb-3">
        {expanded && (
          <div className="py-2 text-[13px] text-text-primary">
            {variables.map((variable) => (
              <div key={variable.variable} className="mb-2 last-of-type:mb-0"></div>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}

export default memo(UserInput)
