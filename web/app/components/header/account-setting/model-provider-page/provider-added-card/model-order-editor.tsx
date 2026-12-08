'use client'

import type { ModelProviderSummaryResponse } from '@dify/contracts/api/console/workspaces/types.gen'
import type { ModelItem, ModelProvider } from '../declarations'
import type { ModelOrderGroup } from './model-order'
import { Button } from '@langgenius/dify-ui/button'
import {
  DialogBody,
  DialogClose,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogHeaderCloseButton,
  DialogTitle,
} from '@langgenius/dify-ui/dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { useMutation } from '@tanstack/react-query'
import { useId, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ReactSortable } from 'react-sortablejs'
import { useKeyboardSortable } from '@/app/components/base/keyboard-sortable/use-keyboard-sortable'
import { consoleQuery } from '@/service/console'
import ModelIcon from '../model-icon'
import ModelName from '../model-name'
import { modelTypeFormat } from '../utils'

type ProviderSummary = ModelProvider | ModelProviderSummaryResponse

type SortableModelListProps = {
  provider: ProviderSummary
  models: ModelItem[]
  disabled: boolean
  onChange: (models: ModelItem[]) => void
}

const SortableModelList = ({ provider, models, disabled, onChange }: SortableModelListProps) => {
  const { items, getHandleProps, getItemKey, isSorting, announcement } = useKeyboardSortable({
    items: models,
    onChange,
    disabled,
    getItemLabel: (model) => model.model,
  })
  const sortableList = useMemo(() => items.map((model) => ({ id: model.model, model })), [items])

  return (
    <>
      {announcement}
      <ReactSortable
        className="flex flex-col gap-1"
        list={sortableList}
        setList={(list) => {
          if (!isSorting && list.some((item, index) => item.model !== models[index]))
            onChange(list.map((item) => item.model))
        }}
        disabled={disabled || isSorting}
        handle=".handle"
        ghostClass="opacity-50"
        animation={150}
      >
        {items.map((model, index) => (
          <div
            key={getItemKey(index)}
            className="flex h-9 items-center gap-1 rounded-lg border border-components-panel-border-subtle bg-components-panel-on-panel-item-bg ps-1 pe-2"
          >
            <IconButton
              {...getHandleProps(index)}
              className="handle shrink-0 cursor-grab aria-pressed:bg-state-accent-hover"
            >
              <span aria-hidden="true" className="i-ri-draggable size-4 text-text-quaternary" />
            </IconButton>
            <ModelIcon className="shrink-0" provider={provider} modelName={model.model} />
            <ModelName
              className="grow system-md-regular text-text-secondary"
              modelItem={model}
              showMode
              showContextSize
            />
          </div>
        ))}
      </ReactSortable>
    </>
  )
}

type ModelOrderEditorProps = {
  provider: ProviderSummary
  groups: ModelOrderGroup[]
  onSaved: () => void
}

const ModelOrderEditor = ({ provider, groups, onSaved }: ModelOrderEditorProps) => {
  const { t } = useTranslation(['common', 'modelProvider'])
  const headingId = useId()
  const [draft, setDraft] = useState(groups)
  const { mutateAsync: saveOrder, isPending: isSaving } = useMutation(
    consoleQuery.workspaces.current.modelProviders.byProvider.models.order.patch.mutationOptions(),
  )
  const changedGroups = draft.filter((group, index) =>
    group.models.some((model, position) => model !== groups[index]?.models[position]),
  )

  // One request per model type; a failure stops the rest and keeps the dialog open.
  const saveChangedGroups = async () => {
    for (const group of changedGroups) {
      await saveOrder({
        params: { provider: provider.provider },
        body: { model_type: group.modelType, models: group.models.map((model) => model.model) },
      })
    }
  }

  return (
    <form
      className="contents"
      onSubmit={(event) => {
        event.preventDefault()
        if (isSaving) return
        saveChangedGroups().then(onSaved, () => {})
      }}
    >
      <DialogHeader>
        <DialogTitle>
          {t(($) => $['modelProvider.modelOrder.title'], { ns: 'modelProvider' })}
        </DialogTitle>
        <DialogDescription>
          {t(($) => $['modelProvider.modelOrder.description'], { ns: 'modelProvider' })}
        </DialogDescription>
        <DialogHeaderCloseButton
          disabled={isSaving}
          aria-label={t(($) => $['operation.close'], { ns: 'common' })}
        />
      </DialogHeader>
      <DialogBody className="flex flex-col gap-4">
        {draft.map((group, index) => (
          <section
            key={group.modelType}
            aria-labelledby={`${headingId}-${group.modelType}`}
            className="flex flex-col gap-2"
          >
            <h3
              id={`${headingId}-${group.modelType}`}
              className="system-xs-medium-uppercase text-text-tertiary"
            >
              {modelTypeFormat(group.modelType)}
            </h3>
            <SortableModelList
              provider={provider}
              models={group.models}
              disabled={isSaving}
              onChange={(models) =>
                setDraft((current) =>
                  current.map((item, position) =>
                    position === index ? { ...item, models } : item,
                  ),
                )
              }
            />
          </section>
        ))}
      </DialogBody>
      <DialogFooter>
        <DialogClose render={<Button className="min-w-18" disabled={isSaving} />}>
          {t(($) => $['operation.cancel'], { ns: 'common' })}
        </DialogClose>
        <Button
          className="min-w-18"
          variant="primary"
          type="submit"
          loading={isSaving}
          disabled={changedGroups.length === 0}
        >
          {t(($) => $['operation.save'], { ns: 'common' })}
        </Button>
      </DialogFooter>
    </form>
  )
}

export default ModelOrderEditor
