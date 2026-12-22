import type * as FileDropModule from '@langgenius/dify-ui/file-drop'
import type { DifyOwnedAttributes } from '../../../src/pipeline/api/dify-attributes'

const dropState = {
  dataAttributes: [
    {
      name: 'data-dragging',
      type: null,
      description: 'Present while files are being dragged over the drop area.',
    },
    {
      name: 'data-disabled',
      type: null,
      description: 'Present when the drop area is disabled.',
    },
  ],
}

export const attributes = {
  FileDrop: dropState,
  FileDropTrigger: dropState,
} satisfies DifyOwnedAttributes<typeof FileDropModule>
