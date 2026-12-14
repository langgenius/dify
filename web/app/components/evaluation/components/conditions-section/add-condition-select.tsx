'use client'

import type { ConditionMetricOptionGroup, EvaluationResourceProps } from '../../types'
import { Button } from '@langgenius/dify-ui/button'
import {
  Menu,
  MenuContent,
  MenuGroup,
  MenuGroupLabel,
  MenuItem,
  MenuTrigger,
} from '@langgenius/dify-ui/menu'
import { useTranslation } from 'react-i18next'
import { useEvaluationStore } from '../../store'
import {
  getConditionMetricValueTypeTranslationKey,
  shouldShowConditionGroupLabel,
} from '../../utils'

type AddConditionSelectProps = EvaluationResourceProps & {
  metricOptionGroups: ConditionMetricOptionGroup[]
  disabled: boolean
}

const AddConditionSelect = ({
  resourceType,
  resourceId,
  metricOptionGroups,
  disabled,
}: AddConditionSelectProps) => {
  const { t } = useTranslation(['evaluation'])
  const addCondition = useEvaluationStore((state) => state.addCondition)

  return (
    <Menu disabled={disabled}>
      <MenuTrigger
        render={
          <Button
            variant="ghost-accent"
            aria-label={t(($) => $['conditions.addCondition'])}
            disabled={disabled}
          >
            <span aria-hidden="true" className="me-1 i-ri-add-line h-4 w-4" />
            {t(($) => $['conditions.addCondition'])}
          </Button>
        }
      />
      <MenuContent side="bottom" align="start" className="max-h-90 w-80">
        {metricOptionGroups.map((group) => {
          const showGroupLabel = shouldShowConditionGroupLabel(group)
          return (
            <MenuGroup key={group.label} aria-label={showGroupLabel ? undefined : group.label}>
              {showGroupLabel && <MenuGroupLabel>{group.label}</MenuGroupLabel>}
              {group.options.map((option) => (
                <MenuItem
                  key={option.id}
                  className="gap-3"
                  onClick={() => {
                    addCondition(resourceType, resourceId, option.variableSelector)
                  }}
                >
                  <span className="min-w-0 flex-1 truncate system-sm-medium text-text-secondary">
                    {option.itemLabel}
                  </span>
                  <span className="ms-auto shrink-0 system-xs-medium text-text-tertiary">
                    {t(($) => $[getConditionMetricValueTypeTranslationKey(option.valueType)])}
                  </span>
                </MenuItem>
              ))}
            </MenuGroup>
          )
        })}
      </MenuContent>
    </Menu>
  )
}

export default AddConditionSelect
