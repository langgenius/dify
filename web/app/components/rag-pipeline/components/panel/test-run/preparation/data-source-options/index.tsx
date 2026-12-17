import type { Datasource } from '../../types'
import { RadioGroup } from '@langgenius/dify-ui/radio-group'
import { useCallback, useEffect, useEffectEvent } from 'react'
import { useTranslation } from 'react-i18next'
import { useDatasourceOptions } from '../hooks'
import OptionCard from './option-card'

type DataSourceOptionsProps = {
  dataSourceNodeId: string
  onSelect: (option: Datasource) => void
}

const DataSourceOptions = ({ dataSourceNodeId, onSelect }: DataSourceOptionsProps) => {
  const options = useDatasourceOptions()
  const { t } = useTranslation(['datasetPipeline'])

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
    if (firstOptionValue && !dataSourceNodeId) selectFirstOption(firstOptionValue)
  }, [firstOptionValue, dataSourceNodeId])

  return (
    <RadioGroup
      value={dataSourceNodeId}
      onValueChange={handelSelect}
      aria-label={t(($) => $['testRun.steps.dataSource'], { ns: 'datasetPipeline' })}
      className="grid w-full grid-cols-4 gap-1"
    >
      {options.map((option) => (
        <OptionCard
          key={option.value}
          label={option.label}
          value={option.value}
          nodeData={option.data}
          selected={dataSourceNodeId === option.value}
        />
      ))}
    </RadioGroup>
  )
}

export default DataSourceOptions
