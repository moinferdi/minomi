<script setup lang="ts">
import { ref } from 'vue'
import { useRoute } from 'vue-router'

import AppSidebar from '@/components/AppSidebar.vue'
import AppTopbar from '@/components/AppTopbar.vue'
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetTitle,
} from '@/components/ui/sheet'

const route = useRoute()

// Desktop starts with an expanded sidebar; mobile navigation uses a sheet.
const collapsed = ref(false)
const mobileNavOpen = ref(false)

const titles: Record<string, string> = {
  dashboard: 'Übersicht',
  pages: 'Seiten',
  collections: 'Sammlungen',
  components: 'Blöcke',
  layouts: 'Layouts',
  media: 'Medien',
  users: 'Benutzer',
}

const title = () => titles[String(route.name)] ?? 'minomi CMS'
</script>

<template>
  <div class="flex min-h-screen bg-porcelain text-ink">
    <!-- Desktop sidebar -->
    <aside class="hidden md:block">
      <div class="sticky top-0 h-screen">
        <AppSidebar v-model:collapsed="collapsed" />
      </div>
    </aside>

    <!-- Mobile navigation (Sheet) -->
    <Sheet v-model:open="mobileNavOpen">
      <SheetContent side="left" class="w-[272px] p-0">
        <SheetTitle class="sr-only">Navigation</SheetTitle>
        <SheetDescription class="sr-only">Hauptnavigation des CMS</SheetDescription>
        <AppSidebar mobile @close="mobileNavOpen = false" />
      </SheetContent>
    </Sheet>

    <div class="flex min-w-0 flex-1 flex-col">
      <AppTopbar :title="title()" :show-back="route.name !== 'dashboard'" @open-mobile-nav="mobileNavOpen = true">
        <slot name="actions" />
      </AppTopbar>

      <main class="flex-1 px-4 py-6 md:px-6">
        <div class="page-container">
          <router-view :key="route.fullPath" />
        </div>
      </main>
    </div>
  </div>
</template>
