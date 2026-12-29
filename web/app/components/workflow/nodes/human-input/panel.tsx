import type { HumanInputNodeType } from './types'
import type { NodePanelProps, Var } from '@/app/components/workflow/types'
import { Separator } from '@langgenius/dify-ui/separator'
import useAvailableVarList from '@/app/components/workflow/nodes/_base/hooks/use-available-var-list'
import { VarType } from '@/app/components/workflow/types'
import Approvers from './components/approvers'
import DeliveryMethod from './components/delivery-method'
import useConfig from './hooks/use-config'
import HumanInputSharedPanelSections from './shared/panel-sections'

const Panel = ({ id, data }: NodePanelProps<HumanInputNodeType>) => {
  const config = useConfig(id, data)
  const { availableVars, availableNodesWithParent } = useAvailableVarList(id, {
    onlyLeafNodeVar: false,
    filterVar: (varPayload: Var) => {
      const supportedVariableTypes: readonly VarType[] = [
        VarType.string,
        VarType.number,
        VarType.secret,
        VarType.arrayString,
      ]
      return supportedVariableTypes.includes(varPayload.type)
    },
  })

  return (
    <div className="py-2">
      <DeliveryMethod
        nodeId={id}
        value={config.inputs.delivery_methods || []}
        formContent={config.inputs.form_content}
        formInputs={config.inputs.inputs}
        nodesOutputVars={availableVars}
        availableNodes={availableNodesWithParent}
        onChange={config.handleDeliveryMethodChange}
        readonly={config.readOnly}
      />
      <Approvers
        value={config.inputs.approvers}
        onChange={config.handleApproversChange}
        readOnly={config.readOnly}
      />
      <div className="px-4 py-2">
        <Separator className="my-0 bg-divider-subtle" />
      </div>
      <HumanInputSharedPanelSections
        id={id}
        config={config}
        availableVars={availableVars}
        availableNodes={availableNodesWithParent}
      />
    </div>
  )
}

export default Panel
