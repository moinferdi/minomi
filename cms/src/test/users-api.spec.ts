import { describe, expect, it, vi } from 'vitest'

import { createUser, deleteUser, listUsers, updateUser } from '@/api/users'
import * as http from '@/api/http'

describe('users api module', () => {
  it('calls the expected endpoints', async () => {
    const fetchMock = vi.spyOn(http, 'apiFetch').mockResolvedValue([] as never)

    await listUsers()
    expect(fetchMock).toHaveBeenCalledWith('/users', { params: { limit: 100 } })

    await createUser({ email: 'a@b.de', name: 'A', role: 'editor', password: 'Password123!' })
    expect(fetchMock).toHaveBeenCalledWith('/users', {
      method: 'POST',
      body: { email: 'a@b.de', name: 'A', role: 'editor', password: 'Password123!' },
    })

    await updateUser(3, { name: 'B' })
    expect(fetchMock).toHaveBeenCalledWith('/users/3', { method: 'PATCH', body: { name: 'B' } })

    await deleteUser(3)
    expect(fetchMock).toHaveBeenCalledWith('/users/3', { method: 'DELETE' })
  })
})
