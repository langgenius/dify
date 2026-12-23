'use client'

import type { ReactNode } from 'react'
import type { RetrievalSettingsDraft } from './model'
import type { DefaultModel } from '@/app/components/header/account-setting/model-provider-page/declarations'
import { Alert, AlertDescription, AlertTitle } from '@langgenius/dify-ui/alert'
import {
  AlertDialog,
  AlertDialogCancelButton,
  AlertDialogConfirmButton,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  createAlertDialogHandle,
} from '@langgenius/dify-ui/alert-dialog'
import {
  NumberField,
  NumberFieldControls,
  NumberFieldDecrement,
  NumberFieldGroup,
  NumberFieldIncrement,
  NumberFieldInput,
} from '@langgenius/dify-ui/number-field'
import { Skeleton } from '@langgenius/dify-ui/skeleton'
import {
  Slider,
  SliderControl,
  SliderIndicator,
  SliderLabel,
  SliderThumb,
  SliderTrack,
} from '@langgenius/dify-ui/slider'
import { Switch, SwitchSkeleton } from '@langgenius/dify-ui/switch'
import { useQuery } from '@tanstack/react-query'
import { useAtomValue, useSetAtom } from 'jotai'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ModelTypeEnum } from '@/app/components/header/account-setting/model-provider-page/declarations'
import { ModelSelector } from '@/app/components/header/account-setting/model-provider-page/model-selector'
import { consoleQuery } from '@/service/console'
import { RetrievalModeSegmentedControl } from '../components/retrieval-mode-segmented-control'
import {
  modelFingerprint,
  retrievalDraftFromSettings,
  SCORE_THRESHOLD_MAX,
  SCORE_THRESHOLD_MIN,
  TOP_K_MAX,
  TOP_K_MIN,
} from './model'
import {
  knowledgeSettingsRetrievalDraftAtom,
  updateKnowledgeSettingsRetrievalDraftAtom,
} from './state/draft'
import { knowledgeSettingsSettingsAtom, knowledgeSettingsSpaceAtom } from './state/queries'
import { knowledgeSettingsInteractionLockedAtom } from './state/workflow'

const REASONING_MODEL_LABEL_ID = 'knowledge-reasoning-model-label'
const REASONING_MODEL_ERROR_ID = 'knowledge-reasoning-model-error'
const EMBEDDING_MODEL_LABEL_ID = 'knowledge-embedding-model-label'
const EMBEDDING_MODEL_ERROR_ID = 'knowledge-embedding-model-error'
const RERANK_MODEL_LABEL_ID = 'knowledge-rerank-model-label'
const RERANK_MODEL_ERROR_ID = 'knowledge-rerank-model-error'

function RetrievalSettingsLayout({
  embeddingModel,
  reasoningModel,
  rerankModel,
  retrievalDepth,
  scoreThreshold,
  scoreThresholdSwitch,
  topK,
}: {
  embeddingModel: ReactNode
  reasoningModel: ReactNode
  rerankModel: ReactNode
  retrievalDepth: ReactNode
  scoreThreshold: ReactNode
  scoreThresholdSwitch: ReactNode
  topK: ReactNode
}) {
  const { t } = useTranslation(['knowledgeSpace', 'knowledgeSettings'])
  const { t: tModel } = useTranslation(['modelProvider'])
  const { t: tAppDebug } = useTranslation(['appDebug'])

  return (
    <>
      <div className="h-px bg-divider-subtle" />
      <section className="flex min-w-0 flex-col gap-4 sm:flex-row sm:gap-1">
        <div className="w-full shrink-0 sm:w-45">
          <h2 className="flex h-8 items-center system-sm-semibold text-text-secondary">
            {t(($) => $['settings.retrievalTitle'], { ns: 'knowledgeSettings' })}
          </h2>
          <p className="body-xs-regular text-text-tertiary">
            {t(($) => $['settings.retrievalDescription'], { ns: 'knowledgeSettings' })}
          </p>
        </div>
        <div className="flex min-w-0 flex-1 flex-col gap-3.5">
          <div>
            <RequiredFieldLabel id={REASONING_MODEL_LABEL_ID}>
              {t(($) => $['settings.systemReasoningModelLabel'], { ns: 'knowledgeSettings' })}
            </RequiredFieldLabel>
            {reasoningModel}
          </div>
          <div>
            <RequiredFieldLabel id={EMBEDDING_MODEL_LABEL_ID}>
              {t(($) => $['settings.embeddingModelLabel'], { ns: 'knowledgeSettings' })}
            </RequiredFieldLabel>
            {embeddingModel}
          </div>
          <div>
            <RequiredFieldLabel id={RERANK_MODEL_LABEL_ID}>
              {tModel(($) => $['modelProvider.rerankModel.key'], { ns: 'modelProvider' })}
            </RequiredFieldLabel>
            {rerankModel}
          </div>
          <div>
            <div
              id="knowledge-retrieval-depth-label"
              className="flex h-7 items-center system-sm-medium text-text-secondary"
            >
              {t(($) => $['settings.retrievalDepth'], { ns: 'knowledgeSettings' })}
            </div>
            {retrievalDepth}
          </div>
          <div className="flex flex-col gap-4 lg:flex-row">
            <div className="min-w-0 flex-1">
              <label
                htmlFor="knowledge-top-k"
                className="flex h-7 items-center system-sm-medium text-text-secondary"
              >
                {t(($) => $['settings.topKLabel'], { ns: 'knowledgeSpace' })}
              </label>
              <div className="flex items-center gap-3">{topK}</div>
              <p className="mt-1 system-xs-regular text-text-tertiary">
                {t(($) => $['settings.topKMinimum'], { ns: 'knowledgeSettings' })}
              </p>
            </div>
            <div className="min-w-0 flex-1">
              <div className="flex h-7 items-center gap-2">
                {scoreThresholdSwitch}
                <label
                  htmlFor="knowledge-score-threshold"
                  className="system-sm-medium text-text-secondary"
                >
                  {tAppDebug(($) => $['datasetConfig.score_threshold'])}
                </label>
              </div>
              <div className="flex items-center gap-3">{scoreThreshold}</div>
              <p className="mt-1 system-xs-regular text-text-tertiary">
                {t(($) => $['settings.scoreRange'], { ns: 'knowledgeSettings' })}
              </p>
            </div>
          </div>
        </div>
      </section>
    </>
  )
}

function RequiredFieldLabel({ children, id }: { children: ReactNode; id: string }) {
  return (
    <div id={id} className="flex h-7 items-center system-sm-medium text-text-secondary">
      {children}
      <span aria-hidden className="ms-0.5 text-text-destructive">
        *
      </span>
    </div>
  )
}

export function RetrievalSettingsSkeleton() {
  return (
    <RetrievalSettingsLayout
      reasoningModel={<Skeleton className="h-8 rounded-lg" />}
      embeddingModel={<Skeleton className="h-8 rounded-lg" />}
      rerankModel={<Skeleton className="h-8 rounded-lg" />}
      retrievalDepth={<Skeleton className="h-8 w-44 rounded-lg" />}
      topK={
        <>
          <Skeleton className="h-8 w-18 rounded-lg" />
          <Skeleton className="h-1 min-w-0 flex-1 rounded-full" />
        </>
      }
      scoreThresholdSwitch={<SwitchSkeleton />}
      scoreThreshold={
        <>
          <Skeleton className="h-8 w-20 rounded-lg" />
          <Skeleton className="h-1 min-w-0 flex-1 rounded-full" />
        </>
      }
    />
  )
}

export function RetrievalSettingsSection() {
  const { t } = useTranslation(['knowledgeSpace', 'knowledgeSettings'])
  const { t: tCommon } = useTranslation(['common', 'modelProvider'])
  const { t: tSettings } = useTranslation(['datasetSettings'])
  const { t: tAppDebug } = useTranslation(['appDebug'])
  const space = useAtomValue(knowledgeSettingsSpaceAtom)
  const settings = useAtomValue(knowledgeSettingsSettingsAtom)
  const current = useAtomValue(knowledgeSettingsRetrievalDraftAtom)
  const updateDraft = useSetAtom(updateKnowledgeSettingsRetrievalDraftAtom)
  const interactionLocked = useAtomValue(knowledgeSettingsInteractionLockedAtom)
  const { data: reasoningModelList = [] } = useQuery(
    consoleQuery.workspaces.current.models.modelTypes.byModelType.get.queryOptions({
      input: { params: { model_type: ModelTypeEnum.textGeneration } },
      select: (response) => response.data,
    }),
  )
  const { data: embeddingModelList = [] } = useQuery(
    consoleQuery.workspaces.current.models.modelTypes.byModelType.get.queryOptions({
      input: { params: { model_type: ModelTypeEnum.textEmbedding } },
      select: (response) => response.data,
    }),
  )
  const { data: rerankModelList = [] } = useQuery(
    consoleQuery.workspaces.current.models.modelTypes.byModelType.get.queryOptions({
      input: { params: { model_type: ModelTypeEnum.rerank } },
      select: (response) => response.data,
    }),
  )
  const [embeddingDialog] = useState(() => createAlertDialogHandle<DefaultModel>())

  if (!space || !settings || !current) return null
  const canEdit = space.permission_keys.includes('knowledge_space_edit') && !interactionLocked
  const embeddingDirty =
    modelFingerprint(current.embeddingModel) !==
    modelFingerprint(retrievalDraftFromSettings(settings).embeddingModel)
  const retrievalFieldsDisabled = !canEdit
  const updateRetrievalDraft = (patch: Partial<RetrievalSettingsDraft>) => {
    if (canEdit) updateDraft(patch)
  }
  const readinessFieldLabel = (field: (typeof settings.issues)[number]['field']) => {
    if (field === 'embedding') return tSettings(($) => $['form.embeddingModel'])
    if (field === 'reasoning')
      return tCommon(($) => $['modelProvider.systemReasoningModel.key'], { ns: 'modelProvider' })
    if (field === 'rerank')
      return tCommon(($) => $['modelProvider.rerankModel.key'], { ns: 'modelProvider' })
    return t(($) => $['overview.attention.modelReadiness.bindingMissing'])
  }

  return (
    <>
      {settings.configuration_state !== 'pending-validation' &&
        settings.configuration_state !== 'active' && (
          <Alert
            type={settings.configuration_state === 'validation-failed' ? 'error' : 'warning'}
            className="mb-3"
          >
            <AlertTitle>
              {settings.configuration_state === 'validation-failed'
                ? tCommon(($) => $['api.actionFailed'])
                : tCommon(($) => $['modelProvider.toBeConfigured'], { ns: 'modelProvider' })}
            </AlertTitle>
            {(settings.issues.length > 0 || settings.active_profile_available) && (
              <AlertDescription>
                {settings.issues.length > 0
                  ? settings.issues.map(({ field }) => readinessFieldLabel(field)).join(' · ')
                  : t(($) => $['overview.attention.modelReadiness.description'])}
              </AlertDescription>
            )}
          </Alert>
        )}

      <RetrievalSettingsLayout
        reasoningModel={
          <>
            <ModelSelector
              ariaDescribedBy={!current.reasoningModel ? REASONING_MODEL_ERROR_ID : undefined}
              ariaInvalid={!current.reasoningModel}
              ariaLabelledBy={REASONING_MODEL_LABEL_ID}
              ariaRequired
              value={current.reasoningModel}
              models={reasoningModelList}
              disabled={retrievalFieldsDisabled}
              className="w-full"
              onValueChange={(reasoningModel) => updateRetrievalDraft({ reasoningModel })}
            />
            {!current.reasoningModel && (
              <p
                id={REASONING_MODEL_ERROR_ID}
                className="mt-1 system-xs-regular text-text-destructive"
              >
                {t(($) => $['settings.systemReasoningModelRequired'], { ns: 'knowledgeSettings' })}
              </p>
            )}
          </>
        }
        embeddingModel={
          <>
            <ModelSelector
              ariaDescribedBy={!current.embeddingModel ? EMBEDDING_MODEL_ERROR_ID : undefined}
              ariaInvalid={!current.embeddingModel}
              ariaLabelledBy={EMBEDDING_MODEL_LABEL_ID}
              ariaRequired
              value={current.embeddingModel}
              models={embeddingModelList}
              disabled={!canEdit}
              className="w-full"
              onValueChange={(model) => {
                if (!canEdit) return
                if (modelFingerprint(model) === modelFingerprint(current.embeddingModel)) return
                if ((space.technical_summary?.document_count ?? 0) > 0) {
                  embeddingDialog.openWithPayload(model)
                  return
                }
                updateRetrievalDraft({ embeddingModel: model })
              }}
            />
            {!current.embeddingModel && (
              <p
                id={EMBEDDING_MODEL_ERROR_ID}
                className="mt-1 system-xs-regular text-text-destructive"
              >
                {t(($) => $['settings.embeddingModelRequired'], { ns: 'knowledgeSettings' })}
              </p>
            )}
            {embeddingDirty && (space.technical_summary?.document_count ?? 0) > 0 && (
              <p className="mt-1 flex items-start gap-1 system-xs-regular text-text-warning-secondary">
                <span aria-hidden className="mt-0.5 i-ri-alert-fill size-3.5 shrink-0" />
                {t(($) => $['settings.embeddingChangeWarning'], { ns: 'knowledgeSettings' })}
              </p>
            )}
          </>
        }
        rerankModel={
          <>
            <ModelSelector
              ariaDescribedBy={!current.rerankModel ? RERANK_MODEL_ERROR_ID : undefined}
              ariaInvalid={!current.rerankModel}
              ariaLabelledBy={RERANK_MODEL_LABEL_ID}
              ariaRequired
              value={current.rerankModel}
              models={rerankModelList}
              disabled={retrievalFieldsDisabled}
              className="w-full"
              onValueChange={(rerankModel) => updateRetrievalDraft({ rerankModel })}
            />
            {!current.rerankModel && (
              <p
                id={RERANK_MODEL_ERROR_ID}
                className="mt-1 system-xs-regular text-text-destructive"
              >
                {t(($) => $['settings.rerankModelRequired'], { ns: 'knowledgeSettings' })}
              </p>
            )}
          </>
        }
        retrievalDepth={
          <RetrievalModeSegmentedControl
            aria-labelledby="knowledge-retrieval-depth-label"
            disabled={retrievalFieldsDisabled}
            value={current.retrievalMode}
            onChange={(retrievalMode) => updateRetrievalDraft({ retrievalMode })}
          />
        }
        topK={
          <>
            <NumberField
              id="knowledge-top-k"
              min={TOP_K_MIN}
              max={TOP_K_MAX}
              step={1}
              value={current.topK}
              disabled={retrievalFieldsDisabled}
              onValueChange={(value) => updateRetrievalDraft({ topK: value ?? TOP_K_MIN })}
            >
              <NumberFieldGroup className="w-18 shrink-0">
                <NumberFieldInput
                  aria-label={t(($) => $['settings.topKLabel'], { ns: 'knowledgeSpace' })}
                  autoComplete="off"
                />
                <NumberFieldControls>
                  <NumberFieldIncrement />
                  <NumberFieldDecrement />
                </NumberFieldControls>
              </NumberFieldGroup>
            </NumberField>
            <Slider
              min={TOP_K_MIN}
              max={TOP_K_MAX}
              value={current.topK}
              disabled={retrievalFieldsDisabled}
              onValueChange={(topK) => updateRetrievalDraft({ topK })}
            >
              <SliderLabel className="sr-only w-px p-0">
                {t(($) => $['settings.topKLabel'], { ns: 'knowledgeSpace' })}
              </SliderLabel>
              <SliderControl>
                <SliderTrack>
                  <SliderIndicator />
                  <SliderThumb />
                </SliderTrack>
              </SliderControl>
            </Slider>
          </>
        }
        scoreThresholdSwitch={
          <Switch
            aria-label={tAppDebug(($) => $['datasetConfig.score_threshold'])}
            checked={current.scoreThresholdEnabled}
            disabled={retrievalFieldsDisabled || !current.rerankModel}
            onCheckedChange={(scoreThresholdEnabled) => {
              if (current.rerankModel) updateRetrievalDraft({ scoreThresholdEnabled })
            }}
          />
        }
        scoreThreshold={
          <>
            <NumberField
              id="knowledge-score-threshold"
              min={SCORE_THRESHOLD_MIN}
              max={SCORE_THRESHOLD_MAX}
              step={0.01}
              value={current.scoreThreshold}
              disabled={retrievalFieldsDisabled || !current.scoreThresholdEnabled}
              onValueChange={(value) => {
                if (current.scoreThresholdEnabled)
                  updateRetrievalDraft({ scoreThreshold: value ?? SCORE_THRESHOLD_MIN })
              }}
            >
              <NumberFieldGroup className="w-20 shrink-0">
                <NumberFieldInput
                  aria-label={tAppDebug(($) => $['datasetConfig.score_threshold'])}
                  autoComplete="off"
                />
                <NumberFieldControls>
                  <NumberFieldIncrement />
                  <NumberFieldDecrement />
                </NumberFieldControls>
              </NumberFieldGroup>
            </NumberField>
            <Slider
              min={SCORE_THRESHOLD_MIN}
              max={SCORE_THRESHOLD_MAX}
              step={0.01}
              largeStep={0.1}
              value={current.scoreThreshold}
              disabled={retrievalFieldsDisabled || !current.scoreThresholdEnabled}
              onValueChange={(scoreThreshold) => {
                if (current.scoreThresholdEnabled) updateRetrievalDraft({ scoreThreshold })
              }}
            >
              <SliderLabel className="sr-only w-px p-0">
                {tAppDebug(($) => $['datasetConfig.score_threshold'])}
              </SliderLabel>
              <SliderControl>
                <SliderTrack>
                  <SliderIndicator />
                  <SliderThumb />
                </SliderTrack>
              </SliderControl>
            </Slider>
          </>
        }
      />

      <AlertDialog
        handle={embeddingDialog}
        onOpenChange={(open, details) => {
          if (open && !canEdit) details.cancel()
        }}
      >
        {({ payload }) => (
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>{tSettings(($) => $['form.embeddingModel'])}</AlertDialogTitle>
              <AlertDialogDescription>
                {t(($) => $['settings.embeddingChangeWarning'], { ns: 'knowledgeSettings' })}
              </AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancelButton type="button">
                {tCommon(($) => $['operation.cancel'])}
              </AlertDialogCancelButton>
              <AlertDialogConfirmButton
                type="button"
                tone="default"
                disabled={!canEdit}
                onClick={() => {
                  embeddingDialog.close()
                  if (!payload) return
                  updateRetrievalDraft({ embeddingModel: payload })
                }}
              >
                {tCommon(($) => $['operation.confirm'])}
              </AlertDialogConfirmButton>
            </AlertDialogFooter>
          </AlertDialogContent>
        )}
      </AlertDialog>
    </>
  )
}
