import type {
  ParametersSchema,
  PluginTriggerSubscriptionConstructor,
} from '@/app/components/plugins/types'

/** The trigger plugin subscriptions are created for. */
export type TriggerPlugin = {
  pluginId: string
  name: string
  provider: string
  subscriptionSchema?: ParametersSchema[]
  subscriptionConstructor?: PluginTriggerSubscriptionConstructor | null
}

export type SimpleSubscription = {
  id: string
  name: string
}
