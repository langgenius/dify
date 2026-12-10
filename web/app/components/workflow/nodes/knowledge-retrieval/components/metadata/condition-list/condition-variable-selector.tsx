import type { Node, NodeOutPutVar, ValueSelector, Var } from '@/app/components/workflow/types'
import { Badge } from '@langgenius/dify-ui/badge'
import { Popover, PopoverContent, PopoverTrigger } from '@langgenius/dify-ui/popover'
import { useCallback, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import VariableTag from '@/app/components/workflow/nodes/_base/components/variable-tag'
import VarReferenceVars from '@/app/components/workflow/nodes/_base/components/variable/var-reference-vars'
import { VarType } from '@/app/components/workflow/types'

type ConditionVariableSelectorProps = {
  valueSelector?: ValueSelector
  varType?: VarType
  availableNodes?: Node[]
  nodesOutputVars?: NodeOutPutVar[]
  onChange: (valueSelector: ValueSelector, varItem: Var) => void
}

const EMPTY_VALUE_SELECTOR: ValueSelector = []
const EMPTY_NODES: Node[] = []
const EMPTY_NODES_OUTPUT_VARS: NodeOutPutVar[] = []

const ConditionVariableSelector = ({
  valueSelector = EMPTY_VALUE_SELECTOR,
  varType = VarType.string,
  availableNodes = EMPTY_NODES,
  nodesOutputVars = EMPTY_NODES_OUTPUT_VARS,
  onChange,
}: ConditionVariableSelectorProps) => {
  const searchInputRef = useRef<HTMLInputElement>(null)
  const { t } = useTranslation(['workflowModels'])
  const [open, setOpen] = useState(false)

  const handleChange = useCallback(
    (nextValueSelector: ValueSelector, varItem: Var) => {
      onChange(nextValueSelector, varItem)
      setOpen(false)
    },
    [onChange],
  )

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger
        nativeButton={false}
        render={
          <div className="flex h-6 grow cursor-pointer items-center">
            {!!valueSelector.length && (
              <VariableTag
                valueSelector={valueSelector}
                varType={varType}
                availableNodes={availableNodes}
                isShort
              />
            )}
            {!valueSelector.length && (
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
                <Badge>{varType}</Badge>
              </>
            )}
          </div>
        }
      />
      <PopoverContent
        initialFocus={searchInputRef}
        align="start"
        sideOffset={4}
        className="border-none bg-transparent p-0 shadow-none backdrop-blur-none"
      >
        <div className="w-74 rounded-lg border-[0.5px] border-components-panel-border bg-components-panel-bg-blur shadow-lg">
          <VarReferenceVars
            searchInputRef={searchInputRef}
            vars={nodesOutputVars}
            isSupportFileVar
            onChange={handleChange}
          />
        </div>
      </PopoverContent>
    </Popover>
  )
}

export default ConditionVariableSelector
