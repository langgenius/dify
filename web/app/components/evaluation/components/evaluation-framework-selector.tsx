'use client'

import type { EvaluationFramework, EvaluationResourceProps } from '../types'
import {
  Select,
  SelectContent,
  SelectIcon,
  SelectItem,
  SelectItemIndicator,
  SelectItemText,
  SelectTrigger,
  SelectValue,
} from '@langgenius/dify-ui/select'
import { useTranslation } from 'react-i18next'
import { useEvaluationResource, useEvaluationStore } from '../store'
import EvaluationFrameworkLabel from './evaluation-framework-label'

const FRAMEWORK_OPTIONS: Array<{ value: EvaluationFramework; label: string }> = [
  { value: 'ragas', label: 'Ragas' },
  { value: 'deepeval', label: 'DeepEval' },
]

const EvaluationFrameworkSelector = ({ resourceType, resourceId }: EvaluationResourceProps) => {
  const { t } = useTranslation(['evaluation'])
  const resource = useEvaluationResource(resourceType, resourceId)
  const setEvaluationFramework = useEvaluationStore((state) => state.setEvaluationFramework)

  return (
    <Select<EvaluationFramework>
      required
      value={resource.evaluationFramework}
      onValueChange={(framework) => {
        if (framework) setEvaluationFramework(resourceType, resourceId, framework)
      }}
    >
      <EvaluationFrameworkLabel />
      <SelectTrigger aria-label={t(($) => $['judgeFramework.title'])} className="mt-1.5">
        <SelectValue<EvaluationFramework>>
          {(value) => FRAMEWORK_OPTIONS.find((option) => option.value === value)?.label}
        </SelectValue>
        <SelectIcon />
      </SelectTrigger>
      <SelectContent>
        {FRAMEWORK_OPTIONS.map((option) => (
          <SelectItem key={option.value} value={option.value}>
            <SelectItemText>{option.label}</SelectItemText>
            <SelectItemIndicator />
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  )
}

export default EvaluationFrameworkSelector
