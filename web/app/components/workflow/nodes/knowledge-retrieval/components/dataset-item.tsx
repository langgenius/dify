'use client'
import type { DatasetDetailWithPartialMembersResponse } from '@dify/contracts/api/console/datasets/types.gen'
import type { SheetActions } from '@langgenius/dify-ui/sheet'
import type { MouseEvent } from 'react'
import { Badge } from '@langgenius/dify-ui/badge'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Sheet, SheetContent, SheetTrigger } from '@langgenius/dify-ui/sheet'
import { memo, useCallback, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import SettingsModal from '@/app/components/app/configuration/dataset-config/settings-modal'
import AppIcon from '@/app/components/base/app-icon'
import { ModelFeatureEnum } from '@/app/components/header/account-setting/model-provider-page/declarations'
import FeatureIcon from '@/app/components/header/account-setting/model-provider-page/model-selector/feature-icon'
import { useKnowledge } from '@/hooks/use-knowledge'

type Props = {
  payload: DatasetDetailWithPartialMembersResponse
  onRemove: () => void
  onChange: (dataSet: DatasetDetailWithPartialMembersResponse) => void
  readonly?: boolean
  editable?: boolean
}

const DatasetItem = ({ payload, onRemove, onChange, readonly, editable = true }: Props) => {
  const { t } = useTranslation(['common', 'dataset'])
  const { formatIndexingTechniqueAndMethod } = useKnowledge()
  const [isDeleteHovered, setIsDeleteHovered] = useState(false)

  const settingsSheetActionsRef = useRef<SheetActions>(null)

  const handleSave = useCallback(
    (newDataset: DatasetDetailWithPartialMembersResponse) => {
      onChange(newDataset)
      settingsSheetActionsRef.current?.close()
    },
    [onChange],
  )

  const handleRemove = useCallback(
    (e: MouseEvent) => {
      e.stopPropagation()
      onRemove()
    },
    [onRemove],
  )

  const iconInfo = payload.icon_info || {
    icon: '📙',
    icon_type: 'emoji',
    icon_background: '#FFF4ED',
    icon_url: '',
  }

  return (
    <div
      className={`group/dataset-item flex h-10 cursor-pointer items-center justify-between rounded-lg border-[0.5px] border-components-panel-border-subtle px-2 ${
        isDeleteHovered
          ? 'border-state-destructive-border bg-state-destructive-hover'
          : 'bg-components-panel-on-panel-item-bg hover:bg-components-panel-on-panel-item-bg-hover'
      }`}
    >
      <div className="flex w-0 grow items-center space-x-1.5">
        <AppIcon size="tiny" icon={iconInfo} />
        <div className="w-0 grow truncate system-sm-medium text-text-secondary">{payload.name}</div>
      </div>
      {!readonly && (
        <div className="ms-2 hidden shrink-0 items-center space-x-1 group-hover/dataset-item:flex">
          {editable && (
            <Sheet actionsRef={settingsSheetActionsRef}>
              <SheetTrigger
                render={
                  <IconButton
                    aria-label={t(($) => $['operation.edit'], { ns: 'common' })}
                    onClick={(e) => e.stopPropagation()}
                  >
                    <span
                      aria-hidden
                      className="i-ri-edit-line size-4 shrink-0 text-text-tertiary"
                    />
                  </IconButton>
                }
              />
              <SheetContent className="w-160">
                <SettingsModal currentDataset={payload} onSave={handleSave} />
              </SheetContent>
            </Sheet>
          )}
          <IconButton
            aria-label={t(($) => $['operation.remove'], { ns: 'common' })}
            onClick={handleRemove}
            tone="destructive"
            onMouseEnter={() => setIsDeleteHovered(true)}
            onMouseLeave={() => setIsDeleteHovered(false)}
          >
            <span aria-hidden className="i-ri-delete-bin-line size-4 shrink-0" />
          </IconButton>
        </div>
      )}
      {payload.is_multimodal && (
        <div className="me-1 shrink-0 group-hover/dataset-item:hidden">
          <FeatureIcon feature={ModelFeatureEnum.vision} />
        </div>
      )}
      {!!payload.indexing_technique && (
        <Badge className="group-hover/dataset-item:hidden">
          {formatIndexingTechniqueAndMethod(
            payload.indexing_technique,
            payload.retrieval_model_dict?.search_method,
          )}
        </Badge>
      )}
      {payload.provider === 'external' && (
        <Badge className="group-hover/dataset-item:hidden">
          {t(($) => $.externalTag, { ns: 'dataset' })}
        </Badge>
      )}
    </div>
  )
}
export default memo(DatasetItem)
