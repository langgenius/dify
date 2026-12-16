'use client'
import type { CredentialFormSchema } from '@/app/components/header/account-setting/model-provider-page/declarations'
import type { Event } from '@/app/components/tools/types'
import type { TriggerWithProvider } from '@/app/components/workflow/block-selector/types'
import type { ResourceVarInputs } from '@/app/components/workflow/nodes/_base/types'
import { TriggerFormItem } from './item'

type Props = {
  readOnly: boolean
  nodeId: string
  schema: CredentialFormSchema[]
  value: ResourceVarInputs
  onChange: (value: ResourceVarInputs) => void
  onOpen?: (index: number) => void
  currentEvent?: Event
  currentProvider?: TriggerWithProvider
  extraParams?: Record<string, any>
  disableVariableInsertion?: boolean
}

const TriggerForm = ({
  readOnly,
  nodeId,
  schema,
  value,
  onChange,
  currentEvent,
  currentProvider,
  extraParams,
  disableVariableInsertion = false,
}: Props) => {
  return (
    <div className="space-y-1">
      {schema.map((schema, index) => (
        <TriggerFormItem
          key={index}
          readOnly={readOnly}
          nodeId={nodeId}
          schema={schema}
          value={value}
          onChange={onChange}
          currentEvent={currentEvent}
          currentProvider={currentProvider}
          extraParams={extraParams}
          disableVariableInsertion={disableVariableInsertion}
        />
      ))}
    </div>
  )
}
export default TriggerForm
