<script setup lang="ts">
import { DeclarativeGroup, GameBindingBlock } from '@auto-mas/blocks'
import ScriptPanel from '../features/script/ScriptPanel.vue'
import type { HostPluginPanelContext } from '../shared/bridge'

defineProps<{ panel: HostPluginPanelContext }>()
</script>

<template>
  <div class="maafw-page">
    <ScriptPanel :panel="panel" />
    <GameBindingBlock :panel="panel" />
    <DeclarativeGroup :panel="panel" :groups="['Update']" />
  </div>
</template>

<style scoped>
.maafw-page {
  display: flex;
  flex-direction: column;
  gap: 20px;
}
</style>
