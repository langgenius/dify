import type { DatasetDetailWithPartialMembersResponse } from '@dify/contracts/api/console/datasets/types.gen'
import { produce } from 'immer'
import { useAtomValue } from 'jotai'
import { memo, useCallback, useMemo } from 'react'
import { useTranslation } from 'react-i18next'
import { permissionContextAtom } from '@/context/permission-state'
import { getDatasetACLCapabilities } from '@/utils/permission'
import Item from './dataset-item'

type Props = {
  list: DatasetDetailWithPartialMembersResponse[]
  onChange: (list: DatasetDetailWithPartialMembersResponse[]) => void
  readonly?: boolean
}

const DatasetList = ({ list, onChange, readonly }: Props) => {
  const { t } = useTranslation(['appDebug'])
  const permissionContext = useAtomValue(permissionContextAtom)

  const handleRemove = useCallback(
    (index: number) => {
      return () => {
        const newList = produce(list, (draft) => {
          draft.splice(index, 1)
        })
        onChange(newList)
      }
    },
    [list, onChange],
  )

  const handleChange = useCallback(
    (index: number) => {
      return (value: DatasetDetailWithPartialMembersResponse) => {
        const newList = produce(list, (draft) => {
          draft[index] = value
        })
        onChange(newList)
      }
    },
    [list, onChange],
  )

  const formattedList = useMemo(() => {
    return list.map((item) => {
      const datasetACLCapabilities = getDatasetACLCapabilities(item, permissionContext)
      return {
        ...item,
        editable: datasetACLCapabilities.canEdit,
      }
    })
  }, [list, permissionContext])

  return (
    <div className="space-y-1">
      {formattedList.length ? (
        formattedList.map((item, index) => {
          return (
            <Item
              key={index}
              payload={item}
              onRemove={handleRemove(index)}
              onChange={handleChange(index)}
              readonly={readonly}
              editable={item.editable}
            />
          )
        })
      ) : (
        <div className="cursor-default rounded-lg bg-background-section p-3 text-center text-xs text-text-tertiary select-none">
          {t(($) => $['datasetConfig.knowledgeTip'], { ns: 'appDebug' })}
        </div>
      )}
    </div>
  )
}
export default memo(DatasetList)
