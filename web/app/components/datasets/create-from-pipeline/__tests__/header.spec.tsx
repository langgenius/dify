import { render, screen } from '@testing-library/react'
import { createRef } from 'react'
import Header from '../header'

vi.mock('react-router', async (importOriginal) => {
  const { createRouterMock } = await import('@/test/router-mock')
  return createRouterMock(await importOriginal<typeof import('react-router')>())
})

describe('Header', () => {
  it('links back to the dataset list', () => {
    render(<Header backLinkRef={createRef<HTMLAnchorElement>()} />)

    expect(
      screen.getByRole('link', { name: 'datasetPipeline.creation.backToKnowledge' }),
    ).toHaveAttribute('href', '/datasets')
  })
})
