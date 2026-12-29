<script setup lang="ts">
import { computed } from 'vue'

import { useAuthStore } from '@/stores/auth'

const auth = useAuthStore()

// Counts are filled in later phases once the resources exist.
const stats = computed(() => [
  { label: 'Seiten', value: '–' },
  { label: 'Sammlungen', value: '–' },
  { label: 'Blöcke', value: '–' },
  { label: 'Layouts', value: '–' },
])

const today = new Date().toLocaleDateString('de-DE')
</script>

<template>
  <div class="flex flex-col gap-8">
    <div>
      <h2 class="text-[30px] leading-[34px]">Willkommen, {{ auth.user?.name }}.</h2>
      <p class="mt-1 text-sm text-slate">
        Deine Werkstatt für Inhalte. Heute ist der {{ today }}.
      </p>
    </div>

    <!-- Werkstatt panel: large serif numbers separated by hairlines -->
    <section aria-labelledby="werkstatt-heading" class="rounded-[10px] border border-line bg-paper">
      <h2 id="werkstatt-heading" class="sr-only">Bestand</h2>
      <dl class="grid grid-cols-2 md:grid-cols-4">
        <div
          v-for="(stat, index) in stats"
          :key="stat.label"
          class="flex flex-col gap-1 px-5 py-5"
          :class="{
            'border-l border-line': index % 4 !== 0,
            'border-t border-line md:border-t-0': index >= 2,
          }"
        >
          <dt class="order-2 text-[12.5px] leading-[17px] text-slate">{{ stat.label }}</dt>
          <dd class="order-1 font-serif text-[44px] leading-[48px]">{{ stat.value }}</dd>
        </div>
      </dl>
    </section>

    <section class="rounded-[10px] border border-line bg-paper p-5">
      <h2 class="text-[18px] leading-[24px]">Zuletzt bearbeitet</h2>
      <p class="mt-1 text-sm text-slate">
        Sobald Seiten und Einträge angelegt sind, erscheinen hier die letzten Änderungen.
      </p>
    </section>
  </div>
</template>
