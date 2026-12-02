'use client'

import { createLocalStorageState } from 'foxact/create-local-storage-state'
import { isShowManageMetadataLocalStorageKey } from './types'

const [_useShowManageMetadata, useShowManageMetadataValue, useSetShowManageMetadata] =
  createLocalStorageState<boolean>(isShowManageMetadataLocalStorageKey, false, {
    serializer: (value) => (value ? 'true' : 'false'),
    deserializer: (value) => value === 'true',
  })

export { useSetShowManageMetadata, useShowManageMetadataValue }
