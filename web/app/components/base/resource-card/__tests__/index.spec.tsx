import { render, screen } from '@testing-library/react'
import {
  ResourceCard,
  ResourceCardDescription,
  ResourceCardLink,
  ResourceCardStatus,
  ResourceCardTitle,
} from '..'

function Card({ description, status }: { description?: string; status?: string }) {
  return (
    <ul>
      <ResourceCard>
        <ResourceCardLink href="#">
          <ResourceCardTitle>Handbook</ResourceCardTitle>
          <ResourceCardDescription>{description}</ResourceCardDescription>
        </ResourceCardLink>
        {status && <ResourceCardStatus>{status}</ResourceCardStatus>}
      </ResourceCard>
    </ul>
  )
}

const describedByIds = () =>
  screen.getByRole('link', { name: 'Handbook' }).getAttribute('aria-describedby')?.split(' ') ?? []

it('describes the link with the status and description that are currently rendered', () => {
  const { rerender } = render(<Card status="Draft" description="Team rules" />)
  const link = screen.getByRole('link', { name: 'Handbook' })
  expect(link).toHaveAccessibleDescription('Draft Team rules')

  // A stale id has no text, so only the ids themselves show that the status let go of the link.
  rerender(<Card description="Team rules" />)
  expect(link).toHaveAccessibleDescription('Team rules')
  expect(describedByIds()).toHaveLength(1)

  rerender(<Card />)
  expect(link).not.toHaveAttribute('aria-describedby')
})

it('keeps the status that is still rendered when another one goes away', () => {
  const card = (statuses: string[]) => (
    <ul>
      <ResourceCard>
        <ResourceCardLink href="#">
          <ResourceCardTitle>Handbook</ResourceCardTitle>
        </ResourceCardLink>
        {statuses.map((status) => (
          <ResourceCardStatus key={status}>{status}</ResourceCardStatus>
        ))}
      </ResourceCard>
    </ul>
  )
  const { rerender } = render(card(['Old', 'New']))
  rerender(card(['New']))
  expect(screen.getByRole('link', { name: 'Handbook' })).toHaveAccessibleDescription('New')
})
