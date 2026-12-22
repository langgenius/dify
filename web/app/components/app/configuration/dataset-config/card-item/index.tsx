'use client'
import type { DatasetDetailWithPartialMembersResponse } from '@dify/contracts/api/console/datasets/types.gen'
import type { SheetActions } from '@langgenius/dify-ui/sheet'
import { Badge } from '@langgenius/dify-ui/badge'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Sheet, SheetContent, SheetTrigger } from '@langgenius/dify-ui/sheet'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import AppIcon from '@/app/components/base/app-icon'
import { useKnowledge } from '@/hooks/use-knowledge'
import SettingsModal from '../settings-modal'

type ItemProps = {
  className?: string
  config: DatasetDetailWithPartialMembersResponse
  onRemove: (id: string) => void
  readonly?: boolean
  onSave: (newDataset: DatasetDetailWithPartialMembersResponse) => void
  editable?: boolean
}

const Item = ({ config, onSave, onRemove, readonly = false, editable = true }: ItemProps) => {
  const settingsSheetActionsRef = useRef<SheetActions>(null)
  const { formatIndexingTechniqueAndMethod } = useKnowledge()
  const { t } = useTranslation(['common', 'dataset'])

  const handleSave = (newDataset: DatasetDetailWithPartialMembersResponse) => {
    onSave(newDataset)
    settingsSheetActionsRef.current?.close()
  }

  const [isDeleting, setIsDeleting] = useState(false)

  const iconInfo = config.icon_info || {
    icon: '📙',
    icon_type: 'emoji',
    icon_background: '#FFF4ED',
    icon_url: '',
  }

  return (
    <div
      className={cn(
        'group relative mb-1 flex h-10 w-full cursor-pointer items-center justify-between rounded-lg border-[0.5px] border-components-panel-border-subtle bg-components-panel-on-panel-item-bg px-2 last-of-type:mb-0 hover:bg-components-panel-on-panel-item-bg-hover',
        isDeleting && 'border-state-destructive-border hover:bg-state-destructive-hover',
        readonly && 'cursor-not-allowed',
      )}
    >
      <div className="flex w-0 grow items-center space-x-1.5">
        <AppIcon size="tiny" icon={iconInfo} />
        <div className="w-0 grow truncate system-sm-medium text-text-secondary" title={config.name}>
          {config.name}
        </div>
      </div>
      <div className="ms-2 hidden shrink-0 items-center space-x-1 group-hover:flex">
        {editable && !readonly && (
          <Sheet actionsRef={settingsSheetActionsRef}>
            <SheetTrigger
              render={
                <IconButton
                  aria-label={t(($) => $['operation.edit'], { ns: 'common' })}
                  onClick={(e) => e.stopPropagation()}
                >
                  <span
                    aria-hidden="true"
                    className="i-ri-edit-line size-4 shrink-0 text-text-tertiary"
                  />
                </IconButton>
              }
            />
            <SheetContent className="w-160">
              <SettingsModal currentDataset={config} onSave={handleSave} />
            </SheetContent>
          </Sheet>
        )}
        {!readonly && (
          <IconButton
            aria-label={t(($) => $['operation.remove'], { ns: 'common' })}
            tone="destructive"
            onClick={() => onRemove(config.id)}
            onMouseEnter={() => setIsDeleting(true)}
            onMouseLeave={() => setIsDeleting(false)}
          >
            <span aria-hidden="true" className="i-ri-delete-bin-line size-4 shrink-0" />
          </IconButton>
        )}
      </div>
      {!!config.indexing_technique && (
        <Badge className="group-hover:hidden">
          {formatIndexingTechniqueAndMethod(
            config.indexing_technique,
            config.retrieval_model_dict?.search_method,
          )}
        </Badge>
      )}
      {config.provider === 'external' && (
        <Badge className="group-hover:hidden">{t(($) => $.externalTag, { ns: 'dataset' })}</Badge>
      )}
    </div>
  )
}

export default Item
