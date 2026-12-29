import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises } from '@vue/test-utils'

import * as authApi from '@/api/auth'
import { getToken, setToken } from '@/api/http'
import { useAuthStore } from '@/stores/auth'
import router from '@/router'

const adminUser = {
  id: 1,
  email: 'admin@minomi.example',
  name: 'Admin',
  role: 'admin' as const,
  is_active: true,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
}

beforeEach(() => {
  setActivePinia(createPinia())
})

describe('router guards', () => {
  it('redirects unauthenticated users to login and keeps the target', async () => {
    await router.push('/pages')
    await flushPromises()
    expect(router.currentRoute.value.name).toBe('login')
    expect(router.currentRoute.value.query.redirect).toBe('/pages')
  })

  it('sends logged-in users from /login to the dashboard', async () => {
    setToken('jwt')
    vi.spyOn(authApi, 'fetchMe').mockResolvedValue(adminUser)
    await router.push('/login')
    await flushPromises()
    expect(router.currentRoute.value.name).toBe('dashboard')
  })

  it('allows admins into /users and blocks editors', async () => {
    setToken('jwt')
    const fetchMe = vi.spyOn(authApi, 'fetchMe').mockResolvedValue(adminUser)
    await router.push('/users')
    await flushPromises()
    expect(router.currentRoute.value.name).toBe('users')

    // New session as editor
    setActivePinia(createPinia())
    fetchMe.mockResolvedValue({ ...adminUser, id: 2, role: 'editor', name: 'Editor' })
    await router.push('/pages')
    await flushPromises()
    expect(router.currentRoute.value.name).toBe('pages')
    await router.push('/users')
    await flushPromises()
    expect(router.currentRoute.value.name).toBe('dashboard')
  })

  it('redirects unknown routes to the dashboard', async () => {
    setToken('jwt')
    vi.spyOn(authApi, 'fetchMe').mockResolvedValue(adminUser)
    await router.push('/does-not-exist')
    await flushPromises()
    expect(router.currentRoute.value.name).toBe('dashboard')
  })

  it('logs out when the stored token is invalid', async () => {
    setToken('invalid')
    const { ApiError } = await import('@/api/http')
    vi.spyOn(authApi, 'fetchMe').mockRejectedValue(new ApiError(401, 'abgelaufen'))
    await router.push('/pages')
    await flushPromises()
    expect(router.currentRoute.value.name).toBe('login')
    expect(getToken()).toBeNull()
    expect(useAuthStore().isLoggedIn).toBe(false)
  })
})

describe('lazy route components', () => {
  it('resolves and renders every route', async () => {
    const { mount } = await import('@vue/test-utils')
    const { default: App } = await import('@/App.vue')
    const usersApi = await import('@/api/users')
    const usersSpy = vi.spyOn(usersApi, 'listUsers').mockResolvedValue([])
    setToken('jwt')
    vi.spyOn(authApi, 'fetchMe').mockResolvedValue(adminUser)
    await router.push('/')
    await flushPromises()
    const wrapper = mount(App, { global: { plugins: [router] } })
    for (const path of ['/', '/pages', '/collections', '/components', '/layouts', '/media', '/users']) {
      await router.push(path)
      await flushPromises()
      expect(wrapper.find('main').exists()).toBe(true)
    }
    expect(usersSpy).toHaveBeenCalled()
    wrapper.unmount()
  })
})
