import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'

import { useAuthStore } from '@/stores/auth'
import AppSidebar from '@/components/AppSidebar.vue'
import AppTopbar from '@/components/AppTopbar.vue'
import DefaultLayout from '@/layouts/DefaultLayout.vue'

const adminUser = {
  id: 1,
  email: 'admin@minomi.example',
  name: 'Admin',
  role: 'admin' as const,
  is_active: true,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
}

const routerMock = vi.hoisted(() => ({ push: vi.fn(), back: vi.fn() }))
const routeState = vi.hoisted(() => ({
  query: {} as Record<string, string>,
  path: '/',
  name: 'dashboard',
  fullPath: '/',
}))

vi.mock('vue-router', () => ({
  useRouter: () => routerMock,
  useRoute: () => routeState,
  RouterLink: { template: '<a><slot /></a>', props: ['to'] },
}))

beforeEach(() => {
  setActivePinia(createPinia())
  routerMock.push.mockClear()
  routerMock.back.mockClear()
  routeState.name = 'dashboard'
  routeState.path = '/'
})

describe('DefaultLayout mobile navigation', () => {
  it('opens the mobile sheet and closes it on navigation', async () => {
    const store = useAuthStore()
    store.token = 'jwt'
    store.user = adminUser
    const wrapper = mount(DefaultLayout, {
      attachTo: document.body,
      global: {
        stubs: { RouterView: { template: '<div />' } },
      },
    })

    await wrapper.get('[data-testid="mobile-nav-button"]').trigger('click')
    await flushPromises()
    // Desktop sidebar + mobile sheet sidebar
    expect(document.querySelectorAll('[data-testid="app-sidebar"]').length).toBe(2)
    expect(wrapper.find('[data-testid="page-title"]').text()).toBe('Übersicht')

    const sheetLinks = document.querySelectorAll('[data-testid="app-sidebar"] a')
    ;(sheetLinks[sheetLinks.length - 1] as HTMLElement).click()
    await flushPromises()
    expect(document.querySelectorAll('[data-testid="app-sidebar"]').length).toBe(1)
    wrapper.unmount()
  })
})

describe('AppTopbar user menu', () => {
  it('shows the user and logs out', async () => {
    const store = useAuthStore()
    store.token = 'jwt'
    store.user = adminUser
    const wrapper = mount(AppTopbar, { props: { title: 'Übersicht' }, attachTo: document.body })
    await wrapper.get('[data-testid="user-menu"]').trigger('click')
    await flushPromises()
    expect(document.body.textContent).toContain('admin@minomi.example')
    const logout = document.querySelector('[data-testid="logout"]') as HTMLElement
    logout.click()
    await flushPromises()
    expect(store.isLoggedIn).toBe(false)
    expect(routerMock.push).toHaveBeenCalledWith({ name: 'login' })
    wrapper.unmount()
  })
})

describe('AppSidebar collapsed tooltips', () => {
  it('renders tooltip triggers for every item', async () => {
    const store = useAuthStore()
    store.token = 'jwt'
    store.user = adminUser
    const wrapper = mount(AppSidebar, { props: { collapsed: true }, attachTo: document.body })
    expect(wrapper.findAll('a')).toHaveLength(7)
    expect(wrapper.text()).not.toContain('Benutzer')
    wrapper.unmount()
  })
})

describe('DefaultLayout mobile sheet toggling', () => {
  it('updates the sheet open state', async () => {
    const store = useAuthStore()
    store.token = 'jwt'
    store.user = adminUser
    const wrapper = mount(DefaultLayout, {
      attachTo: document.body,
      global: { stubs: { RouterView: { template: '<div />' } } },
    })
    await wrapper.get('[data-testid="mobile-nav-button"]').trigger('click')
    await flushPromises()
    expect(document.querySelectorAll('[data-testid="app-sidebar"]').length).toBe(2)
    wrapper.unmount()
  })
})
