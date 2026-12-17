'use client'

import type {
  KnowledgeFsRetrievalCustomMetadataCondition as Condition,
  KnowledgeFsRetrievalCustomMetadataFilter as Filter,
} from '@dify/contracts/api/console/knowledge-fs/types.gen'
import type { PopoverActions } from '@langgenius/dify-ui/popover'
import { Button } from '@langgenius/dify-ui/button'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Input } from '@langgenius/dify-ui/input'
import {
  Popover,
  PopoverClose,
  PopoverContent,
  PopoverTitle,
  PopoverTrigger,
} from '@langgenius/dify-ui/popover'
import { useQuery } from '@tanstack/react-query'
import { useAtomValueRawSync, useSetAtom } from 'jotai'
import { useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { v4 as uuid4 } from 'uuid'
import { intersectKnowledgeFsMetadataFields } from '@/app/components/workflow/nodes/knowledge-retrieval-v2/metadata-filtering'
import AddCondition from '@/app/components/workflow/nodes/knowledge-retrieval/components/metadata/add-condition'
import ConditionDate from '@/app/components/workflow/nodes/knowledge-retrieval/components/metadata/condition-list/condition-date'
import ConditionOperator from '@/app/components/workflow/nodes/knowledge-retrieval/components/metadata/condition-list/condition-operator'
import {
  comparisonOperatorNotRequireValue,
  getOperators,
} from '@/app/components/workflow/nodes/knowledge-retrieval/components/metadata/condition-list/utils'
import { knowledgeFsMetadataFieldsQueryOptions } from '@/service/knowledge-fs/metadata'
import { updateRetrievalComposerMetadataAtom } from './state/graph'
import { retrievalKnowledgeSpaceIdAtom } from './state/inputs'

export function RetrievalMetadataFilter({
  disabled,
  value,
}: {
  disabled: boolean
  value?: Filter
}) {
  const { t } = useTranslation(['workflowModels'])
  const count = value?.conditions?.length ?? 0
  const actionsRef = useRef<PopoverActions>(null)
  const label = t(($) => $['nodes.knowledgeRetrieval.metadata.title'])
  return (
    <Popover actionsRef={actionsRef}>
      <PopoverTrigger
        render={
          count > 0 ? (
            <Button
              variant="secondary-accent"
              disabled={disabled}
              aria-label={`${label} (${count})`}
            >
              <span aria-hidden className="i-ri-filter-3-line size-4" />
              {count}
            </Button>
          ) : (
            <IconButton aria-label={label} size="lg" variant="secondary" disabled={disabled}>
              <span aria-hidden className="i-ri-filter-3-line size-4" />
            </IconButton>
          )
        }
      />
      <PopoverContent align="end" className="w-96 max-w-(--available-width) p-3">
        <MetadataEditor value={value} close={() => actionsRef.current?.close()} />
      </PopoverContent>
    </Popover>
  )
}

function hasValue(condition: Condition) {
  return (
    comparisonOperatorNotRequireValue(condition.comparisonOperator) ||
    (typeof condition.value === 'string'
      ? condition.value.trim().length > 0
      : Number.isFinite(condition.value))
  )
}

// The editor mounts only while open. Dismissal discards unconfirmed changes.
function MetadataEditor({ value, close }: { value?: Filter; close: () => void }) {
  const { t } = useTranslation(['workflowModels', 'common', 'evaluation'])
  const space = useAtomValueRawSync(retrievalKnowledgeSpaceIdAtom)
  const fields = useQuery(knowledgeFsMetadataFieldsQueryOptions(space))
  const apply = useSetAtom(updateRetrievalComposerMetadataAtom)
  const [logicalOperator, setLogicalOperator] = useState(value?.logicalOperator ?? 'and')
  const [rows, setRows] = useState(() =>
    (value?.conditions ?? []).map((condition) => ({ id: uuid4(), condition })),
  )
  const update = (id: string, condition: Condition) =>
    setRows((current) => current.map((row) => (row.id === id ? { id, condition } : row)))
  const [submitted, setSubmitted] = useState(false)
  const available =
    rows.length > 0 &&
    rows.every(({ condition }) =>
      fields.data?.some(
        (field) => field.type === condition.fieldType && field.name === condition.name,
      ),
    )
  return (
    <form
      className="flex flex-col gap-3"
      onSubmit={(event) => {
        event.preventDefault()
        event.stopPropagation()
        setSubmitted(true)
        if (!available || rows.some(({ condition }) => !hasValue(condition))) return
        apply({ logicalOperator, conditions: rows.map(({ condition }) => condition) })
        close()
      }}
    >
      <PopoverTitle className="system-md-semibold text-text-primary">
        {t(($) => $['nodes.knowledgeRetrieval.metadata.panel.title'])}
      </PopoverTitle>
      {rows.length > 1 && (
        <Button
          size="small"
          variant="secondary"
          className="self-start"
          onClick={() => setLogicalOperator(logicalOperator === 'and' ? 'or' : 'and')}
        >
          {t(($) => $[`conditions.logical.${logicalOperator}`], { ns: 'evaluation' })}
          <span aria-hidden className="i-ri-loop-left-line size-3.5" />
        </Button>
      )}
      {rows.length > 0 && (
        <div className="flex max-h-64 flex-col gap-2 overflow-y-auto p-0.5">
          {rows.map(({ id, condition }) => (
            <div key={id} className="flex flex-col gap-1">
              <div className="flex items-center gap-1">
                <span className="grow truncate system-sm-semibold">{condition.name}</span>
                <ConditionOperator
                  variableType={condition.fieldType}
                  value={condition.comparisonOperator}
                  onSelect={(operator) => {
                    const comparisonOperator = getOperators(condition.fieldType).find(
                      (item) => item === operator,
                    )
                    if (comparisonOperator)
                      update(id, {
                        ...condition,
                        comparisonOperator,
                        value: comparisonOperatorNotRequireValue(operator)
                          ? undefined
                          : condition.value,
                      })
                  }}
                />
                <IconButton
                  size="sm"
                  variant="ghost"
                  aria-label={`${t(($) => $['operation.remove'], { ns: 'common' })} ${condition.name}`}
                  onClick={() => setRows((current) => current.filter((row) => row.id !== id))}
                >
                  <span aria-hidden className="i-ri-close-line size-4" />
                </IconButton>
              </div>
              {!comparisonOperatorNotRequireValue(condition.comparisonOperator) &&
                (condition.fieldType === 'time' ? (
                  <ConditionDate
                    value={typeof condition.value === 'number' ? condition.value : undefined}
                    onChange={(value) => update(id, { ...condition, value })}
                  />
                ) : (
                  <Input
                    aria-label={condition.name}
                    aria-invalid={submitted && !hasValue(condition)}
                    aria-describedby={submitted && !hasValue(condition) ? `error-${id}` : undefined}
                    {...(condition.fieldType === 'number'
                      ? { type: 'number', step: 'any' }
                      : { maxLength: 512 })}
                    value={condition.value ?? ''}
                    placeholder={t(($) => $['nodes.knowledgeRetrieval.metadata.panel.placeholder'])}
                    onChange={(event) =>
                      update(id, {
                        ...condition,
                        value:
                          condition.fieldType === 'number'
                            ? event.target.value === ''
                              ? undefined
                              : event.target.valueAsNumber
                            : event.target.value,
                      })
                    }
                  />
                ))}
              {submitted && !hasValue(condition) && (
                <span
                  id={`error-${id}`}
                  role="alert"
                  className="system-xs-regular text-text-destructive"
                >
                  {t(($) => $['errorMsg.fieldRequired'], { ns: 'common', field: condition.name })}
                </span>
              )}
            </div>
          ))}
        </div>
      )}
      <div className="flex flex-wrap items-center gap-2">
        {fields.isPending ? (
          t(($) => $.loading, { ns: 'common' })
        ) : fields.isError ? (
          <Button size="small" onClick={() => void fields.refetch()}>
            {t(($) => $['operation.retry'], { ns: 'common' })}
          </Button>
        ) : (
          rows.length < 50 && (
            <AddCondition
              metadataList={intersectKnowledgeFsMetadataFields([fields.data])}
              handleAddCondition={({ name, type }) => {
                if (type !== 'string' && type !== 'time' && type !== 'number') return
                const condition: Condition = {
                  name,
                  fieldType: type,
                  comparisonOperator: type === 'number' ? '=' : 'is',
                }
                setRows([...rows, { id: uuid4(), condition }])
              }}
            />
          )
        )}
        <PopoverClose
          render={<Button size="small" variant="ghost" className="ms-auto" />}
          onClick={() => apply(undefined)}
        >
          {t(($) => $['operation.clear'], { ns: 'common' })}
        </PopoverClose>
        <Button size="small" variant="primary" type="submit" disabled={!available}>
          {t(($) => $['operation.confirm'], { ns: 'common' })}
        </Button>
      </div>
    </form>
  )
}
