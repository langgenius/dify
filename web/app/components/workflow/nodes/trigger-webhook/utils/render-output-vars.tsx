import type { Variable } from '@/app/components/workflow/types'

type OutputVariablesContentProps = {
  variables?: Variable[]
}

// Define the display order for variable labels to match the table order in the UI
const LABEL_ORDER = { raw: 0, param: 1, header: 2, body: 3 } as const

const getLabelPrefix = (label: string): string => {
  const prefixMap: Record<string, string> = {
    raw: 'payload',
    param: 'query_params',
    header: 'header_params',
    body: 'req_body_params',
  }
  return prefixMap[label] || label
}

type VarItemProps = {
  prefix: string
  name: string
  type: string
}

const VarItem = ({ prefix, name, type }: VarItemProps) => {
  return (
    <div className="py-1">
      <div className="flex items-center leading-4.5">
        <span className="code-sm-regular text-text-tertiary">{prefix}.</span>
        <span className="code-sm-semibold text-text-secondary">{name}</span>
        <span className="ms-2 system-xs-regular text-text-tertiary">{type}</span>
      </div>
    </div>
  )
}

const EMPTY_VARIABLES: NonNullable<OutputVariablesContentProps['variables']> = []

export const OutputVariablesContent = ({
  variables = EMPTY_VARIABLES,
}: OutputVariablesContentProps) => {
  if (!variables || variables.length === 0) {
    return <div className="py-2 system-sm-regular text-text-tertiary">No output variables</div>
  }

  // Sort variables by label to match the table display order: param → header → body
  // Unknown labels are placed at the end (order value 999)
  const sortedVariables = [...variables].sort((a, b) => {
    const labelA = typeof a.label === 'string' ? a.label : ''
    const labelB = typeof b.label === 'string' ? b.label : ''
    return (
      (LABEL_ORDER[labelA as keyof typeof LABEL_ORDER] || 999) -
      (LABEL_ORDER[labelB as keyof typeof LABEL_ORDER] || 999)
    )
  })

  return (
    <div>
      {sortedVariables.map((variable, index) => {
        const label = typeof variable.label === 'string' ? variable.label : ''
        const varName = typeof variable.variable === 'string' ? variable.variable : ''

        return (
          <VarItem
            key={`${label}-${varName}-${index}`}
            prefix={getLabelPrefix(label)}
            name={varName}
            type={variable.value_type || 'string'}
          />
        )
      })}
    </div>
  )
}
