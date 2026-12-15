import type * as CoachmarkModule from '@langgenius/dify-ui/coachmark'
import type { DifyOwnedAttributes } from '../../../src/pipeline/api/dify-attributes'

const stepState = {
  dataAttributes: [
    {
      name: 'data-pending',
      type: null,
      description:
        'Present while the next step waits for its target; the previous step stays in place.',
    },
    {
      name: 'data-gliding',
      type: null,
      description: 'Present while the coachmark moves from the previous target to a new one.',
    },
  ],
}

const highlightGeometry = 'Highlight geometry the coachmark measures and writes on every frame.'

const targetGeometry = 'Target geometry the coachmark measures and writes on every frame.'

export const attributes = {
  CoachmarkSpotlight: {
    ...stepState,
    internal: [
      '--coachmark-top',
      '--coachmark-left',
      '--coachmark-width',
      '--coachmark-height',
    ].map((name) => ({ name, reason: highlightGeometry })),
  },
  CoachmarkPositioner: {
    ...stepState,
    internal: [
      '--coachmark-target-top',
      '--coachmark-target-left',
      '--coachmark-target-width',
      '--coachmark-target-height',
    ].map((name) => ({ name, reason: targetGeometry })),
  },
  CoachmarkPopup: stepState,
} satisfies DifyOwnedAttributes<typeof CoachmarkModule>
