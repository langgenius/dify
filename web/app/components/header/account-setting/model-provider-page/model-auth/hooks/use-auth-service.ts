import type {
  CustomModel,
  ModelCredentialPayload,
  ModelTypeEnum,
  ProviderCredential,
} from '@/app/components/header/account-setting/model-provider-page/declarations'
import { skipToken, useMutation, useQuery } from '@tanstack/react-query'
import { useCallback } from 'react'
import { consoleQuery } from '@/service/console'

type ModelCredentialRef = { credential_id: string; model: string; model_type: ModelTypeEnum }

export const useGetCredential = (
  provider: string,
  isModelCredential?: boolean,
  credentialId?: string,
  model?: CustomModel,
  configFrom?: string,
) => {
  const modelProvider = consoleQuery.workspaces.current.modelProviders.byProvider
  const providerData = useQuery(
    modelProvider.credentials.get.queryOptions({
      input:
        !isModelCredential && credentialId
          ? { params: { provider }, query: { credential_id: credentialId } }
          : skipToken,
    }),
  )
  const modelData = useQuery(
    modelProvider.models.credentials.get.queryOptions({
      input:
        isModelCredential && model
          ? {
              params: { provider },
              query: {
                model: model.model,
                model_type: model.model_type,
                config_from: configFrom,
                credential_id: credentialId,
              },
            }
          : skipToken,
    }),
  )
  return isModelCredential ? modelData : providerData
}

export const useAuthService = (provider: string) => {
  const modelProvider = consoleQuery.workspaces.current.modelProviders.byProvider

  const { mutateAsync: addProviderCredential } = useMutation(
    modelProvider.credentials.post.mutationOptions({ networkMode: 'always' }),
  )
  const { mutateAsync: editProviderCredential } = useMutation(
    modelProvider.credentials.put.mutationOptions({ networkMode: 'always' }),
  )
  const { mutateAsync: deleteProviderCredential } = useMutation(
    modelProvider.credentials.delete.mutationOptions({ networkMode: 'always' }),
  )
  const { mutateAsync: activeProviderCredential } = useMutation(
    modelProvider.credentials.switch.post.mutationOptions({ networkMode: 'always' }),
  )

  const { mutateAsync: addModelCredential } = useMutation(
    modelProvider.models.credentials.post.mutationOptions({ networkMode: 'always' }),
  )
  const { mutateAsync: editModelCredential } = useMutation(
    modelProvider.models.credentials.put.mutationOptions({ networkMode: 'always' }),
  )
  const { mutateAsync: deleteModelCredential } = useMutation(
    modelProvider.models.credentials.delete.mutationOptions({ networkMode: 'always' }),
  )
  const { mutateAsync: activeModelCredential } = useMutation(
    modelProvider.models.credentials.switch.post.mutationOptions({ networkMode: 'always' }),
  )

  const getAddCredentialService = useCallback(
    (isModel: boolean) => {
      return isModel
        ? (body: ModelCredentialPayload) => addModelCredential({ params: { provider }, body })
        : (body: ProviderCredential) => addProviderCredential({ params: { provider }, body })
    },
    [addModelCredential, addProviderCredential, provider],
  )

  const getEditCredentialService = useCallback(
    (isModel: boolean) => {
      return isModel
        ? (body: ModelCredentialPayload & { credential_id: string }) =>
            editModelCredential({ params: { provider }, body })
        : (body: ProviderCredential) => editProviderCredential({ params: { provider }, body })
    },
    [editModelCredential, editProviderCredential, provider],
  )

  const getDeleteCredentialService = useCallback(
    (isModel: boolean) => {
      // The model credential delete endpoint takes its fields as query parameters.
      return isModel
        ? (query: ModelCredentialRef) => deleteModelCredential({ params: { provider }, query })
        : (body: { credential_id: string }) =>
            deleteProviderCredential({ params: { provider }, body })
    },
    [deleteModelCredential, deleteProviderCredential, provider],
  )

  const getActiveCredentialService = useCallback(
    (isModel: boolean) => {
      return isModel
        ? (body: ModelCredentialRef) => activeModelCredential({ params: { provider }, body })
        : (body: { credential_id: string }) =>
            activeProviderCredential({ params: { provider }, body })
    },
    [activeModelCredential, activeProviderCredential, provider],
  )

  return {
    getAddCredentialService,
    getEditCredentialService,
    getDeleteCredentialService,
    getActiveCredentialService,
  }
}
