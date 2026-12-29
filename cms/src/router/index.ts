import { createRouter, createWebHistory } from 'vue-router'

import { useAuthStore } from '@/stores/auth'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    {
      path: '/login',
      name: 'login',
      component: () => import('@/views/LoginView.vue'),
      meta: { public: true },
    },
    {
      path: '/',
      component: () => import('@/layouts/DefaultLayout.vue'),
      children: [
        {
          path: '',
          name: 'dashboard',
          component: () => import('@/views/DashboardView.vue'),
        },
        {
          path: 'pages',
          name: 'pages',
          component: () => import('@/views/PagesView.vue'),
        },
        {
          path: 'collections',
          name: 'collections',
          component: () => import('@/views/CollectionsView.vue'),
        },
        {
          path: 'components',
          name: 'components',
          component: () => import('@/views/ComponentsView.vue'),
        },
        {
          path: 'layouts',
          name: 'layouts',
          component: () => import('@/views/LayoutsView.vue'),
        },
        {
          path: 'media',
          name: 'media',
          component: () => import('@/views/MediaView.vue'),
        },
        {
          path: 'users',
          name: 'users',
          component: () => import('@/views/UsersView.vue'),
          meta: { requiresAdmin: true },
        },
      ],
    },
    { path: '/:pathMatch(.*)*', redirect: '/' },
  ],
})

router.beforeEach(async (to) => {
  const auth = useAuthStore()
  await auth.ensureUserLoaded()

  // Public pages (login): logged-in users go to the dashboard
  if (to.meta.public === true) {
    if (to.name === 'login' && auth.isLoggedIn) return { name: 'dashboard' }
    return true
  }

  if (!auth.isLoggedIn) {
    return { name: 'login', query: { redirect: to.fullPath } }
  }

  // Admin areas (user management) are locked for editors
  if (to.meta.requiresAdmin === true && !auth.isAdmin) {
    return { name: 'dashboard' }
  }

  return true
})

export default router
