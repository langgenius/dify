'use client'
import type { FC } from 'react'
import { cn } from '@langgenius/dify-ui/cn'
import * as React from 'react'
import { useTranslation } from 'react-i18next'

type Props = Readonly<{
  className?: string
  isVariable?: boolean
  onIsVariableChange?: (isVariable: boolean) => void
}>

const TypeSwitch: FC<Props> = ({ className, isVariable, onIsVariableChange }) => {
  const { t } = useTranslation(['workflowHumanInput'])
  return (
    <button
      type="button"
      className={cn(
        'inline-flex h-6 items-center space-x-1 rounded-md border-none bg-transparent py-0 ps-1.5 pe-2 text-start text-text-tertiary select-none hover:bg-components-button-ghost-bg-hover focus-visible:outline-1 focus-visible:outline-offset-0 focus-visible:outline-components-input-border-active focus-visible:outline-solid',
        className,
      )}
      onClick={() => onIsVariableChange?.(!isVariable)}
    >
      <span aria-hidden="true" className="i-custom-vender-solid-development-variable-02 size-3.5" />
      <div className="system-xs-medium">
        {t(
          ($) =>
            $[
              `nodes.humanInput.insertInputField.${isVariable ? 'useConstantInstead' : 'useVarInstead'}`
            ],
          { ns: 'workflowHumanInput' },
        )}
      </div>
    </button>
  )
}
export default React.memo(TypeSwitch)
