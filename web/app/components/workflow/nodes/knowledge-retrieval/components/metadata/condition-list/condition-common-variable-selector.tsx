import type { VarType } from '@/app/components/workflow/types'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { useCallback, useState } from 'react'
import { useTranslation } from 'react-i18next'

type ConditionCommonVariableSelectorProps = {
  variables?: { name: string; type: string; value: string }[]
  value?: string | number
  varType?: VarType
  onChange: (v: string) => void
}

const ConditionCommonVariableSelector = ({
  variables = [],
  value,
  onChange,
  varType,
}: ConditionCommonVariableSelectorProps) => {
  const { t } = useTranslation(['workflowModels'])
  const [open, setOpen] = useState(false)

  const selected = variables.find((v) => v.value === value)
  const handleChange = useCallback(
    (v: string) => {
      onChange(v)
      setOpen(false)
    },
    [onChange],
  )

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger
        render={
          <div className="flex h-6 grow cursor-pointer items-center">
            {selected && (
              <div className="inline-flex h-6 items-center rounded-md border-[0.5px] border-components-panel-border-subtle bg-components-badge-white-to-dark ps-1.25 pe-1.5 system-xs-medium text-text-secondary shadow-xs">
                <span
                  aria-hidden
                  className="me-1 i-custom-vender-solid-development-variable-02 size-3.5 text-text-accent"
                />
                {selected.value}
              </div>
            )}
            {!selected && (
              <>
                <div className="flex grow items-center system-sm-regular text-components-input-text-placeholder">
                  <span
                    aria-hidden
                    className="me-1 i-custom-vender-solid-development-variable-02 size-4"
                  />
                  {t(($) => $['nodes.knowledgeRetrieval.metadata.panel.select'], {
                    ns: 'workflowModels',
                  })}
                </div>
                <div className="flex h-5 shrink-0 items-center rounded-[5px] border border-divider-deep px-1.25 system-2xs-medium text-text-tertiary">
                  {varType}
                </div>
              </>
            )}
          </div>
        }
        onClick={(e) => {
          if (!variables.length) e.preventDefault()
        }}
      />
      <PopoverContent
        align="start"
        sideOffset={4}
        className="border-none bg-transparent p-0 shadow-none backdrop-blur-none"
      >
        <div className="w-50 rounded-lg border-[0.5px] border-components-panel-border bg-components-panel-bg-blur p-1 shadow-lg">
          {variables.map((v) => (
            <button
              type="button"
              key={v.value}
              className="flex h-6 w-full items-center rounded-md px-2 text-start system-xs-medium text-text-secondary hover:bg-state-base-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
              onClick={() => handleChange(v.value)}
            >
              <span
                aria-hidden
                className="me-1 i-custom-vender-solid-development-variable-02 size-4 text-text-accent"
              />
              {v.value}
            </button>
          ))}
        </div>
      </PopoverContent>
    </Popover>
  )
}

export default ConditionCommonVariableSelector
