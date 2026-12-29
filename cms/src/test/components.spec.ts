import { describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'

import EmptyState from '@/components/EmptyState.vue'
import PlaceholderView from '@/components/PlaceholderView.vue'
import StatusBadge from '@/components/StatusBadge.vue'

describe('EmptyState', () => {
  it('renders title, text and optional action', async () => {
    const wrapper = mount(EmptyState, {
      props: { title: 'Nichts da', text: 'Lege etwas an.', actionLabel: 'Anlegen' },
    })
    expect(wrapper.text()).toContain('Nichts da')
    expect(wrapper.text()).toContain('Lege etwas an.')
    await wrapper.get('button').trigger('click')
    expect(wrapper.emitted('action')).toHaveLength(1)
  })

  it('hides the button without actionLabel', () => {
    const wrapper = mount(EmptyState, { props: { title: 'Leer', text: 'Text' } })
    expect(wrapper.find('button').exists()).toBe(false)
  })
})

describe('PlaceholderView', () => {
  it('renders heading and placeholder text', () => {
    const wrapper = mount(PlaceholderView, {
      props: { title: 'Seiten', text: 'Kommt bald.' },
    })
    expect(wrapper.find('h2').text()).toBe('Seiten')
    expect(wrapper.text()).toContain('Kommt bald.')
    expect(wrapper.text()).toContain('Kommt in einer späteren Phase')
  })
})

describe('StatusBadge', () => {
  it('renders published and draft labels', () => {
    const published = mount(StatusBadge, { props: { status: 'published' } })
    expect(published.text()).toBe('Veröffentlicht')
    expect(published.classes().join(' ')).toContain('bg-status-published-bg')

    const draft = mount(StatusBadge, { props: { status: 'draft' } })
    expect(draft.text()).toBe('Entwurf')
    expect(draft.classes().join(' ')).toContain('bg-status-draft-bg')
  })
})
