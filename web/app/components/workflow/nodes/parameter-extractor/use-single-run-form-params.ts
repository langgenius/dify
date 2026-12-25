import type { RefObject } from 'react'
import type { ParameterExtractorNodeType } from './types'
import type { Props as FormProps } from '@/app/components/workflow/nodes/_base/components/before-run-form/form'
import type { InputVar, Var, Variable } from '@/app/components/workflow/types'
import { noop } from 'es-toolkit/function'
import { useCallback } from 'react'
import { useTranslation } from 'react-i18next'
import { InputVarType, VarType } from '@/app/components/workflow/types'
import useConfigVision from '../../hooks/use-config-vision'
import useAvailableVarList from '../_base/hooks/use-available-var-list'
import useNodeCrud from '../_base/hooks/use-node-crud'
import { findVariableWhenOnLLMVision } from '../utils'

const i18nPrefix = 'nodes.parameterExtractor'

type FormValues = Parameters<FormProps['onChange']>[0]

type Params = {
  id: string
  payload: ParameterExtractorNodeType
  runInputData: Record<string, any>
  runInputDataRef: RefObject<Record<string, any>>
  getInputVars: (textList: string[]) => InputVar[]
  setRunInputData: (data: Record<string, any>) => void
  toVarInputs: (variables: Variable[]) => InputVar[]
}
const useSingleRunFormParams = ({
  id,
  payload,
  runInputData,
  runInputDataRef,
  getInputVars,
  setRunInputData,
}: Params) => {
  const { t } = useTranslation(['workflow', 'workflowModels'])
  const { inputs } = useNodeCrud<ParameterExtractorNodeType>(id, payload)

  const model = inputs.model

  const { isVisionModel } = useConfigVision(model, {
    payload: inputs.vision,
    onChange: noop,
  })

  const visionFiles = runInputData['#files#']
  const setVisionFiles = useCallback(
    (newFiles: unknown[]) => {
      setRunInputData?.({
        ...runInputDataRef.current,
        '#files#': newFiles,
      })
    },
    [runInputDataRef, setRunInputData],
  )

  const varInputs = getInputVars([inputs.instruction])

  const inputVarValues = (() => {
    const vars: Record<string, any> = {}
    Object.keys(runInputData)
      .filter((key) => !['#context#', '#files#'].includes(key))
      .forEach((key) => {
        vars[key] = runInputData[key]
      })
    return vars
  })()

  const setInputVarValues = useCallback(
    (newPayload: Record<string, unknown>) => {
      const newVars = {
        ...newPayload,
        '#context#': runInputDataRef.current['#context#'],
        '#files#': runInputDataRef.current['#files#'],
      }
      setRunInputData?.(newVars)
    },
    [runInputDataRef, setRunInputData],
  )

  const filterVisionInputVar = useCallback((varPayload: Var) => {
    const fileVariableTypes: readonly VarType[] = [VarType.file, VarType.arrayFile]

    return fileVariableTypes.includes(varPayload.type)
  }, [])
  const { availableVars: availableVisionVars } = useAvailableVarList(id, {
    onlyLeafNodeVar: false,
    filterVar: filterVisionInputVar,
  })

  const visionSelector =
    isVisionModel && payload.vision?.enabled ? payload.vision.configs?.variable_selector : undefined
  const currentVisionVariable = visionSelector
    ? findVariableWhenOnLLMVision(visionSelector, availableVisionVars)
    : undefined
  const forms: FormProps[] = [
    {
      label: t(($) => $['nodes.llm.singleRun.variable'], { ns: 'workflowModels' }),
      inputs: [
        {
          label: t(($) => $[`${i18nPrefix}.inputVar`], { ns: 'workflow' }),
          variable: 'query',
          type: InputVarType.paragraph,
          required: true,
        },
        ...varInputs,
      ],
      values: inputVarValues,
      onChange: setInputVarValues,
    },
    ...(visionSelector
      ? [
          {
            label: t(($) => $['nodes.llm.vision'], { ns: 'workflowModels' }),
            inputs: [
              {
                label: currentVisionVariable?.variable as any,
                variable: '#files#',
                type: currentVisionVariable?.formType as any,
                required: false,
              },
            ],
            values: { '#files#': visionFiles },
            onChange: (keyValue: FormValues) => setVisionFiles(keyValue['#files#']),
          },
        ]
      : []),
  ]

  const getDependentVars = () => {
    const promptVars = varInputs
      .map((item) => {
        // Guard against null/undefined variable to prevent app crash
        if (!item.variable || typeof item.variable !== 'string') return []

        return item.variable.slice(1, -1).split('.')
      })
      .filter((arr) => arr.length > 0)
    const vars = [payload.query, ...promptVars]
    if (isVisionModel && payload.vision?.enabled && payload.vision?.configs?.variable_selector) {
      const visionVar = payload.vision.configs.variable_selector
      vars.push(visionVar)
    }
    return vars
  }

  const getDependentVar = (variable: string) => {
    if (variable === 'query') return payload.query
    if (variable === '#files#') return payload.vision.configs?.variable_selector

    return false
  }

  return {
    forms,
    getDependentVars,
    getDependentVar,
  }
}

export default useSingleRunFormParams
