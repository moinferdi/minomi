<script setup lang="ts">
import { Button } from '@/components/ui/button'

withDefaults(
  defineProps<{
    title: string
    text: string
    actionLabel?: string
  }>(),
  { actionLabel: undefined },
)

defineEmits<{
  action: []
}>()
</script>

<template>
  <div class="flex flex-col items-center gap-3 px-6 py-12 text-center" data-testid="empty-state">
    <h3 class="text-[22px] leading-tight">{{ title }}</h3>
    <p class="max-w-[420px] text-sm text-slate">{{ text }}</p>
    <Button v-if="actionLabel" variant="outline" class="mt-1" @click="$emit('action')">
      {{ actionLabel }}
    </Button>
  </div>
</template>
