import type {
  FormValue,
  ModelParameterRule,
} from '@/app/components/header/account-setting/model-provider-page/declarations'
import { normalizeModelParameterRule } from '@/app/components/header/account-setting/model-provider-page/utils'

export const mergeValidCompletionParams = (
  oldParams: FormValue | undefined,
  rules: ModelParameterRule[],
  isAdvancedMode: boolean = false,
  /**
   * Parameter rules of the model the user is switching _from_.
   *
   * When provided, only parameters that were actually configurable for the
   * previous model (i.e. present in `oldRules`) but are not supported by the
   * new model produce a removal warning. Parameters that were in neither
   * model's rules — such as default values carried over from the node
   * template — are silently dropped instead of surfacing a misleading
   * "unsupported" toast.
   *
   * When omitted the function behaves exactly as before (every parameter
   * not in `rules` triggers a warning), preserving backward compatibility.
   */
  oldRules?: ModelParameterRule[],
): { params: FormValue; removedDetails: Record<string, string> } => {
  if (!oldParams || Object.keys(oldParams).length === 0) return { params: {}, removedDetails: {} }

  const ruleMap: Record<string, ModelParameterRule> = {}
  rules.forEach((r) => {
    ruleMap[r.name] = r
  })

  // Build a set of old rule names so we can tell whether a parameter was
  // actually configurable for the previous model.  When `oldRules` is not
  // supplied we treat every parameter as potentially user-configured, which
  // preserves the original warn-on-everything behaviour.
  const oldRuleNames = oldRules ? new Set(oldRules.map((r) => r.name)) : null

  const nextParams: FormValue = {}
  const removedDetails: Record<string, string> = {}

  Object.entries(oldParams).forEach(([key, value]) => {
    if (key === 'stop' && isAdvancedMode) {
      // keep stop in advanced mode
      nextParams[key] = value
      return
    }
    const rule = ruleMap[key]
    if (!rule) {
      // Only warn about parameters that were genuinely configurable for the
      // previous model. If `oldRules` was supplied and the key is not among
      // them, the value was most likely a template default (e.g. the
      // `temperature: 0.7` that ships with every new LLM node) rather than a
      // user-chosen setting, so drop it silently.
      if (oldRuleNames === null || oldRuleNames.has(key)) removedDetails[key] = 'unsupported'
      return
    }

    switch (rule.type) {
      case 'int':
      case 'float': {
        if (
          typeof value !== 'number' ||
          !Number.isFinite(value) ||
          (rule.type === 'int' && !Number.isInteger(value))
        ) {
          removedDetails[key] = 'invalid type'
          return
        }
        const min = rule.min ?? Number.NEGATIVE_INFINITY
        const max = rule.max ?? Number.POSITIVE_INFINITY
        if (value < min || value > max) {
          removedDetails[key] = `out of range (${min}-${max})`
          return
        }
        nextParams[key] = value
        return
      }
      case 'boolean': {
        if (typeof value !== 'boolean') {
          removedDetails[key] = 'invalid type'
          return
        }
        nextParams[key] = value
        return
      }
      case 'string':
      case 'text': {
        if (typeof value !== 'string') {
          removedDetails[key] = 'invalid type'
          return
        }
        if (Array.isArray(rule.options) && rule.options.length) {
          if (!rule.options.includes(value)) {
            removedDetails[key] = 'unsupported option'
            return
          }
        }
        nextParams[key] = value
        return
      }
      default: {
        removedDetails[key] = `unsupported rule type: ${(rule as any)?.type ?? 'unknown'}`
      }
    }
  })

  return { params: nextParams, removedDetails }
}

export const fetchModelParameterRulesForModel = async (
  provider: string,
  modelId: string,
): Promise<ModelParameterRule[]> => {
  const { consoleClient } = await import('@/service/console')
  const { data: parameterRules } =
    await consoleClient.workspaces.current.modelProviders.byProvider.models.parameterRules.get({
      params: { provider },
      query: { model: modelId },
    })
  return (parameterRules ?? []).map(normalizeModelParameterRule)
}

export const fetchAndMergeValidCompletionParams = async (
  provider: string,
  modelId: string,
  oldParams: FormValue | undefined,
  isAdvancedMode: boolean = false,
  /**
   * Identity of the model the user is switching _from_.
   *
   * When both values are supplied the function fetches the old model's
   * parameter rules so that `mergeValidCompletionParams` can distinguish
   * between genuinely-removed settings and template defaults that were never
   * configurable to begin with.
   */
  oldProvider?: string,
  oldModelId?: string,
): Promise<{ params: FormValue; removedDetails: Record<string, string> }> => {
  const parameterRules = await fetchModelParameterRulesForModel(provider, modelId)

  let oldRules: ModelParameterRule[] | undefined
  if (oldProvider && oldModelId) {
    try {
      oldRules = await fetchModelParameterRulesForModel(oldProvider, oldModelId)
    } catch {
      // If we cannot fetch the old model's rules (e.g. the provider was
      // uninstalled), fall back to the original warn-on-everything behaviour
      // so the user is never silently left with stale parameters.
    }
  }

  return mergeValidCompletionParams(oldParams, parameterRules, isAdvancedMode, oldRules)
}
