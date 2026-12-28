import { render as renderWithoutRouter, screen } from '@testing-library/react'
import { createRef } from 'react'
import { createRouterTestRenderer } from '@/test/navigation'
import Header from '../header'

const render = createRouterTestRenderer(renderWithoutRouter)

describe('Header', () => {
  it('links back to the dataset list', () => {
    render(<Header backLinkRef={createRef<HTMLAnchorElement>()} />)

    expect(
      screen.getByRole('link', { name: 'datasetPipeline.creation.backToKnowledge' }),
    ).toHaveAttribute('href', '/datasets')
  })
})
