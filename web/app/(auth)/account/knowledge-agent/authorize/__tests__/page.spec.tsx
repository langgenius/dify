import { redirect } from '@/next/navigation'
import OldAuthorizePage from '../page'

vi.mock('@/next/navigation', () => ({ redirect: vi.fn() }))

describe('the knowledge consent page URL', () => {
  it('redirects the old consent URL to the new page and keeps the query', async () => {
    await OldAuthorizePage({
      searchParams: Promise.resolve({ client_id: 'dfokc_1', state: 's-1' }),
    })
    expect(redirect).toHaveBeenCalledWith('/account/mcp/authorize?client_id=dfokc_1&state=s-1')
  })
})
