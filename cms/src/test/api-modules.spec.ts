import { describe, expect, it, vi } from 'vitest'

import * as authApi from '@/api/auth'
import * as http from '@/api/http'

describe('auth api module', () => {
  it('logs in with form data and returns the access token', async () => {
    const fetchMock = vi.spyOn(http, 'apiFetch').mockResolvedValue({
      access_token: 'jwt-1',
      token_type: 'bearer',
    })
    await expect(authApi.login('a@b.de', 'secret')).resolves.toBe('jwt-1')
    expect(fetchMock).toHaveBeenCalledWith('/auth/login', {
      method: 'POST',
      form: { username: 'a@b.de', password: 'secret' },
    })
  })

  it('fetches the current user', async () => {
    const fetchMock = vi.spyOn(http, 'apiFetch').mockResolvedValue({ id: 1 } as never)
    await authApi.fetchMe()
    expect(fetchMock).toHaveBeenCalledWith('/auth/me')
  })

  it('logs out via the backend without triggering the expiry event', async () => {
    const fetchMock = vi.spyOn(http, 'apiFetch').mockResolvedValue(undefined as never)
    await authApi.logout()
    expect(fetchMock).toHaveBeenCalledWith('/auth/logout', {
      method: 'POST',
      skipAuthExpired: true,
    })
  })

  it('ignores logout failures so the local session still ends', async () => {
    vi.spyOn(http, 'apiFetch').mockRejectedValue(new Error('offline'))
    await expect(authApi.logout()).resolves.toBeUndefined()
  })
})
