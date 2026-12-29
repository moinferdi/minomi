import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { defineComponent, h } from 'vue'

import { ApiError } from '@/api/http'
import { useToast } from '@/composables/useToast'
import App from '@/App.vue'
import PagesView from '@/views/PagesView.vue'
import CollectionsView from '@/views/CollectionsView.vue'
import ComponentsView from '@/views/ComponentsView.vue'
import LayoutsView from '@/views/LayoutsView.vue'

const toastMocks = vi.hoisted(() => ({
  success: vi.fn(),
  info: vi.fn(),
  warning: vi.fn(),
  error: vi.fn(),
}))

vi.mock('vue-sonner', () => ({
  toast: toastMocks,
  Toaster: defineComponent({ name: 'Toaster', render: () => h('div') }),
}))

const routerMock = vi.hoisted(() => ({ push: vi.fn() }))
vi.mock('vue-router', () => ({
  useRouter: () => routerMock,
  useRoute: () => ({ fullPath: '/pages/3' }),
  RouterView: defineComponent({ name: 'RouterView', render: () => h('div') }),
}))

describe('useToast', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('delegates to vue-sonner', () => {
    const { showSuccess, showInfo, showWarning } = useToast()
    showSuccess('Gespeichert.')
    showInfo('Hinweis.')
    showWarning('Achtung.')
    expect(toastMocks.success).toHaveBeenCalledWith('Gespeichert.')
    expect(toastMocks.info).toHaveBeenCalledWith('Hinweis.')
    expect(toastMocks.warning).toHaveBeenCalledWith('Achtung.')
  })

  it('shows API error messages and a fallback', () => {
    const { showError } = useToast()
    showError(new ApiError(409, 'Bereits vergeben.'))
    expect(toastMocks.error).toHaveBeenLastCalledWith('Bereits vergeben.')
    showError(new Error('kaputt'))
    expect(toastMocks.error).toHaveBeenLastCalledWith('kaputt')
    showError('kein Fehlerobjekt')
    expect(toastMocks.error).toHaveBeenLastCalledWith('Ein unerwarteter Fehler ist aufgetreten.')
  })
})

describe('App', () => {
  it('logs out and redirects when the session expires', async () => {
    setActivePinia(createPinia())
    const { useAuthStore } = await import('@/stores/auth')
    const store = useAuthStore()
    store.token = 'token'
    store.user = {
      id: 1,
      email: 'a@b.de',
      name: 'A',
      role: 'editor',
      is_active: true,
      created_at: '',
      updated_at: '',
    }
    const wrapper = mount(App, { attachTo: document.body })
    window.dispatchEvent(new CustomEvent('auth:expired'))
    await flushPromises()

    expect(store.isLoggedIn).toBe(false)
    expect(toastMocks.warning).toHaveBeenCalledWith(
      'Deine Sitzung ist abgelaufen. Bitte melde dich erneut an.',
    )
    expect(routerMock.push).toHaveBeenCalledWith({ name: 'login', query: { redirect: '/pages/3' } })

    // Listener is removed on unmount.
    routerMock.push.mockClear()
    wrapper.unmount()
    window.dispatchEvent(new CustomEvent('auth:expired'))
    await flushPromises()
    expect(routerMock.push).not.toHaveBeenCalled()
  })
})

describe('placeholder views', () => {
  const cases = [
    [PagesView, 'Seiten'],
    [CollectionsView, 'Sammlungen'],
    [ComponentsView, 'Blöcke'],
    [LayoutsView, 'Layouts'],
  ] as const

  for (const [component, title] of cases) {
    it(`${title} renders the placeholder`, () => {
      const wrapper = mount(component)
      expect(wrapper.get('h2').text()).toBe(title)
      expect(wrapper.text()).toContain('Kommt in einer späteren Phase')
    })
  }
})

describe('App duplicate expiry handling', () => {
  it('handles parallel expiry events only once', async () => {
    setActivePinia(createPinia())
    const { useAuthStore } = await import('@/stores/auth')
    const store = useAuthStore()
    store.token = 'token'
    toastMocks.warning.mockClear()
    routerMock.push.mockClear()
    routerMock.push.mockResolvedValue(undefined)
    const wrapper = mount(App, { attachTo: document.body })
    window.dispatchEvent(new CustomEvent('auth:expired'))
    window.dispatchEvent(new CustomEvent('auth:expired'))
    await flushPromises()
    expect(toastMocks.warning).toHaveBeenCalledTimes(1)
    expect(routerMock.push).toHaveBeenCalledTimes(1)
    expect(store.isLoggedIn).toBe(false)
    wrapper.unmount()
  })
})
