import type { ApproverConfig, DeliveryMethod, HumanInputNodeType } from '../types'
import useHumanInputSharedConfig from '../shared/use-config'

const useConfig = (id: string, payload: HumanInputNodeType) => {
  const sharedConfig = useHumanInputSharedConfig(id, payload)
  const { setInputs, ...config } = sharedConfig

  const handleDeliveryMethodChange = (deliveryMethods: DeliveryMethod[]) => {
    setInputs({
      ...config.inputs,
      delivery_methods: deliveryMethods,
    })
  }

  const handleApproversChange = (approvers: ApproverConfig | null) => {
    setInputs({
      ...config.inputs,
      approvers,
    })
  }

  return {
    ...config,
    handleDeliveryMethodChange,
    handleApproversChange,
  }
}

export default useConfig
