import type { Datasource } from '@/app/components/rag-pipeline/components/panel/test-run/types'
import type { DataSourceNodeType } from '@/app/components/workflow/nodes/data-source/types'
import type { Node } from '@/app/components/workflow/types'
import { useCallback, useEffect, useEffectEvent } from 'react'
import { useDatasourceOptions } from '../hooks/use-datasource-options'
import OptionCard from './option-card'

type DataSourceOptionsProps = {
  pipelineNodes: Node<DataSourceNodeType>[]
  datasourceNodeId: string
  onSelect: (option: Datasource) => void
}

const DataSourceOptions = ({
  pipelineNodes,
  datasourceNodeId,
  onSelect,
}: DataSourceOptionsProps) => {
  const options = useDatasourceOptions(pipelineNodes)

  const handelSelect = useCallback(
    (value: string) => {
      const selectedOption = options.find((option) => option.value === value)
      if (!selectedOption) return
      const datasource = {
        nodeId: selectedOption.value,
        nodeData: selectedOption.data,
      }
      onSelect(datasource)
    },
    [onSelect, options],
  )

  const firstOptionValue = options[0]?.value
  const selectFirstOption = useEffectEvent((value: string) => {
    handelSelect(value)
  })

  useEffect(() => {
    if (firstOptionValue && !datasourceNodeId) selectFirstOption(firstOptionValue)
  }, [firstOptionValue, datasourceNodeId])

  return (
    <div className="grid w-full grid-cols-4 gap-1">
      {options.map((option) => (
        <OptionCard
          key={option.value}
          label={option.label}
          selected={datasourceNodeId === option.value}
          nodeData={option.data}
          onClick={handelSelect.bind(null, option.value)}
        />
      ))}
    </div>
  )
}

export default DataSourceOptions
