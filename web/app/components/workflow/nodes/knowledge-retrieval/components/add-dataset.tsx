'use client'
import type { DatasetDetailWithPartialMembersResponse } from '@dify/contracts/api/console/datasets/types.gen'
import type { FC } from 'react'
import * as React from 'react'
import { useCallback, useState } from 'react'
import { useTranslation } from 'react-i18next'
import SelectDataset from '@/app/components/app/configuration/dataset-config/select-dataset'

type Props = Readonly<{
  selectedIds: string[]
  modal?: boolean
  onChange: (dataSets: DatasetDetailWithPartialMembersResponse[]) => void
}>

const AddDataset: FC<Props> = ({ selectedIds, modal, onChange }) => {
  const { t } = useTranslation(['common', 'workflow'])
  const [isShowModal, setIsShowModal] = useState(false)

  const handleSelect = useCallback(
    (datasets: DatasetDetailWithPartialMembersResponse[]) => {
      onChange(datasets)
      setIsShowModal(false)
    },
    [onChange],
  )
  return (
    <div>
      <button
        type="button"
        aria-label={`${t(($) => $['operation.add'], { ns: 'common' })} ${t(($) => $['nodes.knowledgeRetrieval.knowledge'], { ns: 'workflow' })}`}
        className="rounded-md border-none bg-transparent p-1 outline-hidden select-none hover:bg-state-base-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
        onClick={() => setIsShowModal(true)}
      >
        <span aria-hidden="true" className="i-ri-add-line size-4 text-text-tertiary" />
      </button>
      <SelectDataset
        isShow={isShowModal}
        modal={modal}
        onClose={() => setIsShowModal(false)}
        selectedIds={selectedIds}
        onSelect={handleSelect}
      />
    </div>
  )
}
export default React.memo(AddDataset)
