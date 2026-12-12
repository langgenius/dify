import type * as FileTreeModule from '@langgenius/dify-ui/file-tree'
import type { DifyOwnedAttributes } from '../../../src/pipeline/api/dify-attributes'

export const attributes = {
  FileTreeFile: {
    dataAttributes: [
      {
        name: 'data-selected',
        type: null,
        description: 'Present when the file is the selected row.',
      },
      {
        name: 'data-disabled',
        type: null,
        description: 'Present when the file is disabled.',
      },
    ],
  },
} satisfies DifyOwnedAttributes<typeof FileTreeModule>
